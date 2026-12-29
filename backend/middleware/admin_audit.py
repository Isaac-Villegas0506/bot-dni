"""
Red de seguridad de auditoría administrativa.

Las rutas críticas escriben su propia fila (con saldo anterior/posterior,
motivo y OTP) dentro de la misma transacción. Este middleware, situado por
fuera, garantiza que NINGUNA mutación administrativa quede sin rastro:
* si la ruta ya anotó una fila con el mismo request_id, no duplica;
* si no lo hizo (ruta antigua, error temprano, rechazo), inserta una fila
  genérica con actor, método, ruta y estado HTTP;
* todo acceso denegado (401/403) a /api/admin queda registrado y genera una
  alerta SUSPICIOUS_LOGIN, incluidos intentos sin token.
"""
from __future__ import annotations

import logging
import re
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from security import admin_auth, audit
import alerts

logger = logging.getLogger(__name__)

_MUTACIONES = {"POST", "PUT", "PATCH", "DELETE"}
_RE_DNI_EN_RUTA = re.compile(r"(?<!\d)(\d{8})(?!\d)")


def _ruta_segura(path: str) -> str:
    """Enmascara DNI de 8 dígitos que aparezcan como parámetro de la ruta."""
    return _RE_DNI_EN_RUTA.sub(
        lambda m: f"{m.group(1)[:2]}****{m.group(1)[-2:]}", str(path or "")
    )[:400]


def _accion_para(path: str, method: str) -> str:
    if path.startswith("/api/admin/clean-files"):
        return audit.Accion.ARCHIVOS_LIMPIADOS
    if path.startswith("/api/admin/email/campaign"):
        return audit.Accion.CAMPANA_EMAIL
    if path.startswith("/api/admin/bots") or path.startswith("/api/admin/free/probe") or path.startswith("/api/admin/bitx/probe"):
        return audit.Accion.BOT_PROBADO
    if path.startswith("/api/admin/accounts"):
        return audit.Accion.CUENTA_TELEGRAM_MODIFICADA
    if path.startswith("/api/admin/announcements"):
        return audit.Accion.CONFIG_CAMBIADA
    return audit.Accion.ADMIN_OPERACION


class AdminAuditMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, db, resolve_user):
        super().__init__(app)
        self.db = db
        self.resolve_user = resolve_user

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not (path == "/api/admin" or path.startswith("/api/admin/")):
            return await call_next(request)

        request_id = (
            getattr(getattr(request, "state", None), "request_id", None)
            or (request.headers.get("x-request-id") or "").strip()[:64]
            or uuid.uuid4().hex[:16]
        )
        request.state.request_id = request_id
        try:
            usuario = await self.resolve_user(request.headers.get("authorization"))
        except Exception:
            usuario = None

        es_admin_valido = bool(
            usuario
            and usuario.get("role") == "admin"
            and admin_auth.es_correo_autorizado(usuario.get("email"))
        )
        # Bloquear inmediatamente IPs baneadas permanentemente en /api/admin/*
        # (nunca bloquea a un administrador válido autenticado).
        if not es_admin_valido:
            ip_cliente = _ip(request)
            if _ip_baneable(ip_cliente):
                try:
                    if await self.db.is_ip_banned(ip_cliente):
                        return JSONResponse(
                            status_code=403,
                            content={"detail": "Esta IP ha sido bloqueada permanentemente."},
                        )
                except Exception:
                    logger.warning("[AUDITORIA] no se pudo verificar is_ip_banned para %s", ip_cliente)

        try:
            response = await call_next(request)
        except Exception:
            # El error subirá al handler global; dejamos el rastro de la
            # operación administrativa fallida antes de propagar.
            await self._registrar(request, usuario, request_id, 500,
                                  detalle_extra={"excepcion": True})
            raise

        auditar = request.method in _MUTACIONES or response.status_code in (401, 403)
        if auditar:
            await self._registrar(request, usuario, request_id, response.status_code)
        return response

    async def _registrar(self, request, usuario, request_id, status_code, detalle_extra=None):
        try:
            if await self.db.existe_auditoria_request(request_id):
                return
            denegado = status_code in (401, 403)
            if denegado and not usuario:
                actor = {"email": None}
            else:
                actor = {"id": (usuario or {}).get("id"), "email": (usuario or {}).get("email")}
            es_denegado_admin = denegado and not (
                usuario and usuario.get("role") == "admin"
            )
            accion = (audit.Accion.ACCESO_DENEGADO if es_denegado_admin
                      else _accion_para(request.url.path, request.method))
            if status_code >= 500:
                resultado = audit.Resultado.FALLIDO
            elif denegado:
                resultado = audit.Resultado.DENEGADO
            elif 200 <= status_code < 400:
                resultado = audit.Resultado.OK
            else:
                resultado = audit.Resultado.FALLIDO
            detalle = {
                "metodo": request.method,
                "ruta": _ruta_segura(request.url.path),
                "status": status_code,
            }
            if detalle_extra:
                detalle.update(detalle_extra)
            ok = await audit.registrar(
                self.db, accion, resultado, actor=actor,
                detalle=detalle, request=request, request_id=request_id,
            )
            if not ok:
                logger.error("[AUDITORIA] fallback administrativo no pudo registrar request_id=%s", request_id)
            if es_denegado_admin:
                ip_cliente = _ip(request)
                ruta_segura = _ruta_segura(request.url.path)
                ip_baneada = False
                motivo_ban = None
                conteo = {"en_ventana": 0, "hoy": 0}
                window_minutes = 15
                ban_threshold = 2
                daily_max = 5

                if _ip_baneable(ip_cliente):
                    try:
                        await self.db.registrar_intento_admin_denegado(
                            ip_cliente, ruta_segura, request.method, status_code,
                            user_id=(usuario or {}).get("id"),
                            user_email=(usuario or {}).get("email"),
                        )
                        cfg = await self.db.get_security_config()
                        def _cfg_val(k, default):
                            v = cfg.get(k)
                            return v.get("value", default) if isinstance(v, dict) else (v if v is not None else default)

                        autoban_activo = bool(_cfg_val("admin_fail_autoban_enabled", True))
                        window_minutes = max(1, min(1440, int(_cfg_val("admin_fail_window_minutes", 15) or 15)))
                        ban_threshold = max(2, min(100, int(_cfg_val("admin_fail_ban_threshold", 2) or 2)))
                        daily_max = max(ban_threshold, min(1000, int(_cfg_val("admin_fail_daily_max", 5) or 5)))

                        conteo = await self.db.contar_intentos_admin_denegados(ip_cliente, window_minutes)
                        if autoban_activo:
                            if conteo["en_ventana"] >= ban_threshold:
                                motivo_ban = (
                                    f"Baneo permanente automático: {conteo['en_ventana']} intentos "
                                    f"no autorizados a administración hoy en {window_minutes} min "
                                    f"({request.method} {ruta_segura})"
                                )[:200]
                            elif conteo["hoy"] >= daily_max:
                                motivo_ban = (
                                    f"Baneo permanente automático: {conteo['hoy']} intentos "
                                    f"no autorizados a administración hoy "
                                    f"({request.method} {ruta_segura})"
                                )[:200]

                            if motivo_ban:
                                ip_baneada = bool(await self.db.ban_ip(ip_cliente, motivo_ban))
                                await audit.registrar(
                                    self.db, audit.Accion.IP_BANEADA,
                                    audit.Resultado.OK if ip_baneada else audit.Resultado.FALLIDO,
                                    actor={"email": "sistema:auto_ban_admin"},
                                    detalle={
                                        "ip": ip_cliente,
                                        "motivo": motivo_ban,
                                        "en_ventana": conteo["en_ventana"],
                                        "hoy": conteo["hoy"],
                                        "window_minutes": window_minutes,
                                        "origen": "acceso_admin_denegado",
                                    },
                                    request=request, request_id=request_id,
                                )
                    except Exception:
                        logger.exception("[AUDITORIA] fallo al evaluar baneo automático por IP")

                resultado_alerta = f"HTTP {status_code}"
                motivo_alerta = "Intento de acceso a ruta administrativa no autorizado"
                if ip_baneada:
                    resultado_alerta = f"HTTP {status_code} · IP BANEADA PERMANENTEMENTE"
                    motivo_alerta = motivo_ban or motivo_alerta
                elif conteo["en_ventana"] == 1:
                    motivo_alerta = (
                        f"Intento de acceso a ruta administrativa no autorizado "
                        f"(1er aviso; al intento #{ban_threshold} hoy en {window_minutes} min se baneará permanentemente)"
                    )

                await alerts.emit(self.db, "SUSPICIOUS_LOGIN", {
                    "user_id": (usuario or {}).get("id"),
                    "user_email": (usuario or {}).get("email"),
                    "ip": ip_cliente,
                    "reason": motivo_alerta,
                    "result": resultado_alerta,
                    "detail": f"{request.method} {ruta_segura}",
                }, event_id=f"denied_{request_id}")
            elif status_code >= 500:
                await alerts.emit(self.db, "SYSTEM_ERROR", {
                    "where": f"admin/{request.url.path}",
                    "reason": f"Error HTTP {status_code} en operación administrativa",
                    "result": "Fallido",
                }, event_id=f"admin_error_{request_id}")
        except Exception:
            logger.exception("[AUDITORIA] fallo en middleware administrativo")


def _ip(request):
    try:
        from middleware.rate_limit import ip_del_cliente
        return ip_del_cliente(request)
    except Exception:
        return None


def _ip_baneable(ip: str | None) -> bool:
    if not ip:
        return False
    limpia = ip.strip().lower()
    if limpia in ("", "unknown", "127.0.0.1", "::1", "localhost"):
        return False
    return True
