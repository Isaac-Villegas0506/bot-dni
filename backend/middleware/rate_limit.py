"""
middleware/rate_limit.py
────────────────────────
Rate limiting en memoria por IP + ventana deslizante fija de 60 s.

MOTIVACIÓN
──────────
El backend no tenía ningún límite de peticiones: solo los créditos y Turnstile
(que está apagado en muchos entornos). Un atacante podía enumerar
/api/dni/{dni} en ráfaga, agotar el pool de bots de Telegram (6 locks) y
disparar el anti-spam de los bots externos.

ALCANCE
───────
Este middleware es deliberadamente simple y SIN dependencias externas:
- Ventana fija de 60 s por (IP, bucket).
- Buckets distintos por tipo de endpoint para no penalizar la navegación normal.
- Estado en memoria: válido para el despliegue actual con 1 worker
  (gunicorn -w 1 en Render). Si se escala a varios workers/instancias, hay que
  sustituir el store por Redis.
- IP del cliente: `X-Forwarded-For` solo se tiene en cuenta si el socket viene
  de un proxy de confianza (`TRUSTED_PROXY_IPS`, por defecto loopback y redes
  privadas). Antes se confiaba en la cabecera siempre, así que cualquiera podía
  rotar `X-Forwarded-For: 1.2.3.N` y saltarse el límite (y envenenar
  banned_ips). De la cabecera se usa la IP MÁS A LA DERECHA que no sea de un
  proxy de confianza: la añade la infraestructura, no el cliente.

CONFIGURACIÓN (variables de entorno, opcionales)
─────────────────────────────────────────────────
RATE_LIMIT_ENABLED        "true"/"false"  (default: true)
RATE_LIMIT_SEARCH_MAX     peticiones/min para endpoints de consulta (default: 20)
RATE_LIMIT_LOGIN_MAX      peticiones/min para login (default: 10)
RATE_LIMIT_UPLOAD_MAX     peticiones/min para uploads (default: 10)
RATE_LIMIT_WRITE_MAX      peticiones/min para escrituras (default: 60)
"""

from __future__ import annotations

import ipaddress
import os
import threading
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse


# ── IP del cliente: proxies de confianza ─────────────────────────────────────
# Render (y Vercel) añaden X-Forwarded-For desde su balanceador. Solo se confía
# en esa cabecera si la conexión TCP viene de un proxy de la lista; si el
# cliente habla directo con el backend, su propia cabecera se ignora.
_DEFAULT_TRUSTED = "127.0.0.0/8,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"


def _redes_confiables() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    valor = os.getenv("TRUSTED_PROXY_IPS", _DEFAULT_TRUSTED)
    redes = []
    for trozo in valor.split(","):
        trozo = trozo.strip()
        if not trozo:
            continue
        try:
            redes.append(ipaddress.ip_network(trozo, strict=False))
        except ValueError:
            continue
    return redes


def _es_ip_confiable(direccion: str) -> bool:
    try:
        ip = ipaddress.ip_address(direccion.split('%')[0])
    except ValueError:
        return False
    if ip.is_loopback:
        return True
    return any(ip in red for red in _redes_confiables() if red.version == ip.version)


def _primer_ip_valida(segmentos) -> str | None:
    for segmento in segmentos:
        candidato = segmento.strip().strip('"')
        if not candidato:
            continue
        if candidato.startswith('[') and ']' in candidato:      # [::1]:443
            candidato = candidato[1:candidato.index(']')]
        elif candidato.count(':') == 1:                        # 1.2.3.4:5678
            candidato = candidato.split(':')[0]
        try:
            ipaddress.ip_address(candidato.split('%')[0])
        except ValueError:
            continue
        return candidato
    return None


def _ip_de_cabecera(valor: str) -> str | None:
    """
    IP real a partir de X-Forwarded-For.

    Se recorre de derecha a izquierda y se devuelve la primera IP que NO sea de
    un proxy de confianza: `cliente, proxy1, proxy2`. Lo que el cliente escriba
    a la izquierda no se usa, así que rotar la cabecera ya no cambia la IP
    contabilizada cuando hay al menos un proxy de confianza delante.
    """
    if not valor:
        return None
    candidatos = [t for t in valor.split(',') if t.strip()]
    for trozo in reversed(candidatos):
        ip = _primer_ip_valida([trozo])
        if ip and not _es_ip_confiable(ip):
            return ip
    # Todos los saltos son de confianza (o no parseables): el más a la izquierda.
    for trozo in candidatos:
        ip = _primer_ip_valida([trozo])
        if ip:
            return ip
    return None


def ip_del_cliente(request) -> str:
    """
    IP del cliente para rate limit, baneos e histórico.

    - Si el socket es de un proxy de confianza, manda X-Forwarded-For
      (interpretada como se explica arriba).
    - Si no lo es, se usa la IP del socket: la cabecera es del atacante.
    """
    socket_ip = request.client.host if request.client else None
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and (socket_ip is None or _es_ip_confiable(socket_ip)):
        ip = _ip_de_cabecera(forwarded)
        if ip:
            return ip
        real_ip = _primer_ip_valida([request.headers.get("x-real-ip") or ""])
        if real_ip:
            return real_ip
    if socket_ip:
        return socket_ip
    return "unknown"


# ── Clasificación de rutas en buckets ─────────────────────────────────────────
# Se evalúa en orden; la primera regla que coincide gana.

_SEARCH_PREFIXES = (
    "/api/dni/",
    "/api/search/",
    "/api/fiscalia/",
    "/api/delitos/",
    "/api/facial/",
    "/api/familiares/",
    "/api/reniec/",
    "/api/penales/",
    "/api/judiciales/",
    "/api/policiales/",
    "/api/telefono/",
    "/api/vehiculos/",
    "/api/metadata",
)

_LOGIN_PREFIXES = (
    "/api/auth/firebase-login",
    "/api/auth/dev-login",
    "/api/auth/check-disposable",
)

_UPLOAD_PREFIXES = (
    "/api/purchases/",
    "/api/admin/banners",
)

_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _bucket_for(path: str, method: str) -> str | None:
    """
    Devuelve el bucket de rate limit para una petición, o None si no se limita.

    Las lecturas de catálogo (settings, banners, anuncios, packages) NO se
    limitan para no romper la carga inicial de la SPA.
    """
    if path.startswith(_LOGIN_PREFIXES):
        return "login"
    if path.startswith(_UPLOAD_PREFIXES):
        return "upload"
    if path.startswith(_SEARCH_PREFIXES):
        return "search"
    if method in _WRITE_METHODS and path.startswith("/api/"):
        return "write"
    return None


def _limits() -> dict[str, int]:
    return {
        "search": int(os.getenv("RATE_LIMIT_SEARCH_MAX", "20")),
        "login": int(os.getenv("RATE_LIMIT_LOGIN_MAX", "10")),
        "upload": int(os.getenv("RATE_LIMIT_UPLOAD_MAX", "10")),
        "write": int(os.getenv("RATE_LIMIT_WRITE_MAX", "60")),
    }


def _client_ip(request) -> str:
    """IP real del cliente (ver `ip_del_cliente`)."""
    return ip_del_cliente(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Middleware ASGI de rate limiting por IP y bucket.

    Responde 429 con cabecera Retry-After cuando se excede el límite.
    """

    def __init__(self, app):
        super().__init__(app)
        self.enabled = os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true"
        self._counters: dict[tuple[str, str], tuple[int, float]] = {}
        self._lock = threading.Lock()
        self._last_cleanup = time.time()

    def _prune(self, now: float) -> None:
        """Elimina entradas de ventanas caducadas para acotar la memoria."""
        if now - self._last_cleanup < 300:
            return
        expired = [k for k, (_, reset) in self._counters.items() if reset <= now]
        for key in expired:
            self._counters.pop(key, None)
        self._last_cleanup = now

    def _hit(self, ip: str, bucket: str, limit: int) -> tuple[bool, int]:
        """
        Registra un hit y devuelve (permitido, segundos_para_reset).
        """
        now = time.time()
        with self._lock:
            self._prune(now)
            key = (ip, bucket)
            count, reset = self._counters.get(key, (0, now + 60))

            if now >= reset:
                count, reset = 0, now + 60

            count += 1
            self._counters[key] = (count, reset)

            if count > limit:
                return False, max(1, int(reset - now))
            return True, max(1, int(reset - now))

    async def dispatch(self, request, call_next):
        if not self.enabled:
            return await call_next(request)
        # El navegador envía un preflight por cada consulta con Authorization.
        # Contarlo consumía el doble del límite y, al agotarse, el preflight
        # recibía 429 sin cabeceras CORS. Nunca se limita OPTIONS.
        if request.method == "OPTIONS":
            return await call_next(request)

        path = request.url.path
        bucket = _bucket_for(path, request.method)
        if bucket is None:
            return await call_next(request)

        limit = _limits().get(bucket, 60)
        ip = _client_ip(request)

        allowed, retry_after = self._hit(ip, bucket, limit)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Demasiadas solicitudes. Espera un momento antes de volver a intentar.",
                    "retry_after": retry_after,
                },
                headers={"Retry-After": str(retry_after)},
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(
            max(0, limit - self._counters.get((ip, bucket), (0, 0))[0])
        )
        return response
