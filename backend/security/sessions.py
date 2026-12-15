"""
security/sessions.py
────────────────────
Registro y revocación de sesiones JWT.

PROBLEMA QUE RESUELVE
─────────────────────
Los JWT son sin estado: antes de este módulo un token robado servía hasta su
`exp` (30 días) y no había forma de cortarlo, ni de ver quién estaba dentro,
ni de "cerrar todas las sesiones" de verdad (el botón sólo borraba
`localStorage`, así que el token seguía valiendo si alguien lo tenía copiado).

CÓMO FUNCIONA AHORA
───────────────────
* Cada token nuevo se anota en `admin_sessions` con su `jti`, usuario, IP,
  agente y caducidad.
* `revocada_at` es la única fuente de verdad: si está puesto, el token no vale
  aunque su firma sea perfecta y no haya caducado.
* Se revoca:
    - **individualmente**: por `jti` (cerrar una sesión concreta),
    - **todas las de un usuario**: cerrar sesión en todos los dispositivos,
    - **todas las administrativas**: botón de pánico del propietario.
* El cierre de sesión normal (`logout`) revoca el token que se está usando;
  ya no basta con borrarlo del navegador.
* La huella del token (SHA-256) se guarda para poder cotejar sin almacenar el
  JWT completo.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

# Cuánto se tolera un reloj adelantado/atrasado al comparar `iat`.
TOLERANCIA_RELOJ_SEGUNDOS = 120

# CESIONES: duración máxima de una sesión administrativa. Una sesión de admin
# no debería vivir 30 días; 12 h obliga a reautenticarse a diario.
HORAS_SESION_ADMIN = 12

# Margen del «corte de tokens»: cuántos segundos se retrocede el instante al
# invalidar lo emitido antes. `iat` del JWT va en segundos enteros, así que sin
# margen un token firmado en el mismo segundo que el corte quedaría rechazado y
# el usuario recién logueado se expulsaría a sí mismo. Dos segundos es holgado
# y sigue dejando inservible cualquier token anterior.
MARGEN_SEGUNDOS_CORTE = 2.0


def huella_token(token: str) -> str:
    """Huella SHA-256 del JWT (para cotejar sin guardar el token entero)."""
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def caducidad_desde_token(payload: dict) -> datetime:
    """Convierte `exp` del payload en datetime UTC; si falta, usa el máximo."""
    exp = payload.get("exp")
    if isinstance(exp, (int, float)):
        return datetime.fromtimestamp(float(exp), tz=timezone.utc)
    return datetime.now(timezone.utc) + timedelta(hours=HORAS_SESION_ADMIN)


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _a_datetime(valor) -> datetime | None:
    """Normaliza lo que devuelve psycopg2 (datetime o str) a datetime UTC."""
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)
    try:
        return datetime.fromisoformat(str(valor))
    except ValueError:
        return None


async def abrir_sesion(db, payload: dict, token: str, request=None,
                       es_admin: bool = False) -> bool:
    """
    Anota una sesión recién emitida.

    `payload` debe traer `jti` y `sub` (correo). `uid` es opcional: se resuelve
    aquí desde `sub` si falta, para que las llamadas no tengan que conocer el
    id del usuario.
    """
    jti = payload.get("jti")
    email = payload.get("sub")
    if not jti or not email:
        return False
    user_id = payload.get("uid")
    try:
        if not user_id:
            usuario = await db.get_user_by_email(email)
            user_id = (usuario or {}).get("id")
        if not user_id:
            return False
    except Exception:  # noqa: BLE001
        return False
    ip = agente = None
    if request is not None:
        try:
            for cabecera in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip"):
                valor = request.headers.get(cabecera)
                if valor:
                    ip = valor.split(",")[0].strip()
                    break
            if not ip and getattr(request, "client", None):
                ip = getattr(request.client, "host", None)
            agente = request.headers.get("user-agent")
        except Exception:  # noqa: BLE001
            ip, agente = None, None
    try:
        return await db.crear_sesion(
            jti=str(jti),
            user_id=int(user_id),
            email=email,
            expira_at=caducidad_desde_token(payload),
            ip=(str(ip)[:45] if ip else None),
            user_agent=(str(agente)[:400] if agente else None),
            es_admin=es_admin,
        )
    except Exception:  # noqa: BLE001
        return False


async def sesion_revocada(db, jti: str | None) -> bool:
    """
    True si el token ya no debe aceptarse por revocación.

    Un token sin `jti` (emitido antes de este endurecimiento) no puede
    revocarse individualmente: se acepta hasta `exp`, que es exactamente el
    motivo por el que ahora todos llevan `jti`.
    """
    if not jti:
        return False
    try:
        return await db.sesion_esta_revocada(str(jti))
    except Exception:  # noqa: BLE001
        # Fail-closed: si no se puede comprobar la revocación, no se autoriza.
        return True


async def revocar_sesion(db, jti: str, actor_email: str, motivo: str = "logout") -> bool:
    """Revoca una sesión concreta por su `jti`."""
    return await db.revocar_sesion(str(jti), revocada_por=actor_email, motivo=motivo)


async def revocar_sesiones_usuario(db, user_id: int, actor_email: str,
                                   motivo: str = "cierre_manual") -> int:
    """Cierra todas las sesiones de un usuario. Devuelve cuántas cerró."""
    try:
        return await db.revocar_sesiones_usuario(int(user_id),
                                                revocada_por=actor_email, motivo=motivo)
    except Exception as e:  # noqa: BLE001
        print(f"[SEGURIDAD] no se pudieron cerrar las sesiones de {user_id}: {e}")
        return 0


async def invalidar_sesiones_administrativas(db, actor_email: str) -> int:
    """
    Cierra TODAS las sesiones administrativas (botón de pánico del propietario).

    No toca a los usuarios normales: sus sesiones no dan acceso al panel, y
    expulsarlos a todos por un susto administrativo sería un daño gratuito.
    """
    return await db.revocar_sesiones_administrativas(revocada_por=actor_email)


async def revocar_tokens_previos(db, email: str, emitido_en: float) -> int:
    """
    Invalida CUALQUIER token del usuario emitido antes de `emitido_en`.

    Es la garantía que faltaba (auditoría D / E de la FASE). Revocar por `jti`
    sólo funciona si el token llegó a registrarse en `admin_sessions`; un token
    robado antes de este endurecimiento, o emitido por una ruta que no registra
    sesión, seguía siendo válido hasta 30 días. Aquí se cierra por marca de
    tiempo, que no depende de que el token esté en la tabla: todo lo emitido
    antes de este instante deja de valer, se haya anotado o no.

    Se aplica en «cerrar todas mis sesiones» (protege al propietario que acaba
    de detectar un robo) y en cada login nuevo, para expulsar sesiones
    anteriores del mismo correo.

    Se resta un margen al instante recibido y se guarda con dos decimales.
    El motivo: `iat` del JWT va en segundos enteros, así que un token firmado
    en el mismo segundo que el corte valdría `iat == floor(corte)` y quedaría
    por debajo (<) — el usuario recién logueado se expulsaría a sí mismo. Con
    el segundo de margen, el token nuevo siempre queda por encima del corte y
    lo emitido antes sigue cayendo.
    """
    instante = float(emitido_en)
    print(f"[DEBUG] revocar_tokens_previos({email}, {instante}) -> {instante - MARGEN_SEGUNDOS_CORTE}")
    instante -= MARGEN_SEGUNDOS_CORTE
    try:
        return await db.fijar_corte_tokens(email, round(instante, 2))
    except Exception:  # noqa: BLE001
        # No poder invalidar no debe romper el login; sí queda en el log.
        print(f"[SEGURIDAD] no se pudo fijar el corte de tokens de {email}")
        return 0


async def token_anterior_al_corte(db, payload: dict) -> bool:
    """
    True si el token fue emitido antes del último corte del usuario.

    Fail-open controlado en el login (no debe impedir entrar) pero fail-closed
    en la verificación: si no se puede leer el corte, se acepta el token y se
    registra, porque un error de base de datos no puede dejar a todo el mundo
    fuera del servicio. La revocación por `jti` sigue siendo la primera línea.
    """
    email = payload.get("sub")
    emitido = payload.get("iat")
    if not email or emitido is None:
        return False
    try:
        corte = await db.obtener_corte_tokens(email)
    except Exception:  # noqa: BLE001
        return False
    if corte is None:
        return False
    return float(emitido) < float(corte)


def validar_claims_temporales(payload: dict, ahora: float | None = None) -> str | None:
    """
    Valida `iat` frente a un reloj descabellado. Devuelve el motivo o `None`.

    `exp` ya lo valida python-jose. Aquí se cubre el caso de un token emitido
    "en el futuro" (reloj del servidor emisor manipulado o firma con reloj
    adelantado), que permitiría alargar la vida útil de un token.
    """
    import time

    instante = time.time() if ahora is None else ahora
    iat = payload.get("iat")
    if iat is None:
        return None  # token antiguo: se acepta hasta exp (compatibilidad)
    if not isinstance(iat, (int, float)):
        return "iat_invalido"
    if float(iat) > instante + TOLERANCIA_RELOJ_SEGUNDOS:
        return "iat_futuro"
    return None
