"""
security/audit.py
─────────────────
Bitácora administrativa inmutable.

REGLAS QUE CUMPLE
─────────────────
* Todo evento importante deja fila en `admin_audit_log`: inicio y cierre de
  sesión, intentos fallidos, verificaciones OTP (correctas e incorrectas),
  concesión y retirada de créditos, cambios de saldo, bloqueo y desbloqueo,
  cambios de rol, de permisos, activación/desactivación de cuentas, cambios de
  configuración, administración de bots, modificación de credenciales,
  cambios en cuentas de Telegram y accesos no autorizados.
* Cada fila lleva fecha UTC, identificador del administrador, acción,
  usuario afectado (si aplica), resultado, IP, agente de usuario y un
  identificador de petición.
* **Inmutabilidad**: a nivel de PostgreSQL se revocan UPDATE/DELETE. La app
  sólo tiene permiso de INSERT y SELECT. Ni un administrador ni una inyección
  desde la aplicación pueden borrar o reescribir el rastro.
* **Jamás se registran** contraseñas, códigos OTP, tokens JWT completos ni
  secretos. `sanear_detalle()` es la última barrera antes de escribir.

Si la escritura de la bitácora falla, NO se rompe la operación: se avisa por
log del proceso. `negocio_requiere_auditoria()` permite que una operación
crítica exija el registro para completarse (decisión del endpoint).
"""

from __future__ import annotations

import logging
import os
import uuid

logger = logging.getLogger(__name__)

# Claves que NUNCA deben aparecer en `detalle`.
_CLAVES_PROHIBIDAS = {
    "password", "password_hash", "contraseña", "contrasena", "passwd", "pwd",
    "otp", "codigo", "codigo_otp", "secret", "secreto", "secret_cifrado",
    "token", "access_token", "refresh_token", "jwt", "authorization",
    "session_string", "api_hash", "api_key", "secret_key", "recovery_code",
    "codigos_recuperacion", "cookie", "set-cookie",
}

_MAX_DETALLE_CADENA = 500


class Accion:
    """Catálogo de acciones auditables (evita cadenas sueltas divergentes)."""

    LOGIN_OK = "login_administrativo"
    LOGIN_FALLIDO = "login_fallido"
    LOGOUT = "logout"
    SESION_REVOCADA = "sesion_revocada"
    SESIONES_CERRADAS_TODAS = "sesiones_cerradas_todas"
    SESIONES_ADMIN_INVALIDADAS = "sesiones_admin_invalidadas"
    ACCESO_DENEGADO = "acceso_administrativo_denegado"
    CREDITOS_OTORGADOS = "creditos_otorgados"
    CREDITOS_RETIRADOS = "creditos_retirados"
    SALDO_AJUSTADO = "saldo_ajustado"
    USUARIO_BANEADO = "usuario_baneado"
    USUARIO_DESBANEADO = "usuario_desbaneado"
    IP_BANEADA = "ip_baneada"
    IP_DESBANEADA = "ip_desbaneada"
    AUTO_BAN = "auto_ban"
    CONSULTA_BANEADO_REPETIDA = "consulta_baneado_repetida"
    TEST_DNI_USED = "test_dni_used"
    TEST_DNI_AGREGADO = "test_dni_agregado"
    TEST_DNI_ELIMINADO = "test_dni_eliminado"
    TEST_DNI_PROTECCION_ACTIVADA = "test_dni_proteccion_activada"
    TEST_DNI_PROTECCION_DESACTIVADA = "test_dni_proteccion_desactivada"
    CUENTA_PRUEBA_AUTORIZADA = "cuenta_prueba_autorizada"
    CUENTA_PRUEBA_RETIRADA = "cuenta_prueba_retirada"
    COMPRA_APROBADA = "compra_aprobada"
    COMPRA_RECHAZADA = "compra_rechazada"
    PROMO_RECHAZADA = "promo_rechazada"
    ADMIN_OPERACION = "operacion_administrativa"
    ARCHIVOS_LIMPIADOS = "archivos_limpiados"
    CAMPANA_EMAIL = "campana_email"
    GEO_BLOCKED = "geo_bloqueado"
    GEO_LOOKUP_FAILED = "geo_verificacion_fallida"
    PREMIUM_CAMBIADO = "premium_cambiado"
    ILIMITADO_OTORGADO = "ilimitado_otorgado"
    ILIMITADO_REVOCADO = "ilimitado_revocado"
    USUARIO_BLOQUEADO = "usuario_bloqueado"
    USUARIO_DESBLOQUEADO = "usuario_desbloqueado"
    ROL_CAMBIADO = "rol_cambiado"
    PERMISOS_CAMBIADOS = "permisos_cambiados"
    CUENTA_ACTIVADA = "cuenta_activada"
    CUENTA_DESACTIVADA = "cuenta_desactivada"
    CONFIG_CAMBIADA = "configuracion_cambiada"
    BOT_CREADO = "bot_creado"
    BOT_MODIFICADO = "bot_modificado"
    BOT_ELIMINADO = "bot_eliminado"
    BOT_PROBADO = "bot_probado"
    CUENTA_TELEGRAM_MODIFICADA = "cuenta_telegram_modificada"
    CREDENCIALES_MODIFICADAS = "credenciales_modificadas"
    OTP_VERIFICADO = "otp_verificado"
    OTP_FALLIDO = "otp_fallido"
    OTP_BLOQUEADO = "otp_bloqueado"
    OTP_CONFIGURADO = "otp_configurado"
    OTP_DESACTIVADO = "otp_desactivado"
    OTP_RECUPERACION_USADA = "otp_recuperacion_usada"
    OTP_RECUPERACION_GENERADA = "otp_recuperacion_generada"
    ADMIN_AUTORIZADO = "admin_autorizado"
    ADMIN_REVOCADO = "admin_revocado"


class Resultado:
    OK = "ok"
    FALLIDO = "fallido"
    DENEGADO = "denegado"
    BLOQUEADO = "bloqueado"


def id_peticion(request=None) -> str:
    """
    Identificador corto para correlacionar eventos de una misma petición.

    Se toma de `X-Request-ID` si el cliente o el proxy lo envía; si no, se
    genera uno. Nunca se usa para autorizar, sólo para agrupar en la bitácora.
    """
    if request is not None:
        try:
            # El middleware asigna un id estable por petición para correlacionar
            # la auditoría de ruta con la auditoría genérica de respaldo.
            estado = getattr(request, "state", None)
            asignado = getattr(estado, "request_id", None) if estado is not None else None
            if asignado:
                return str(asignado)[:64]
            cabecera = request.headers.get("x-request-id")
            if cabecera:
                return str(cabecera)[:64]
        except Exception:  # noqa: BLE001
            pass
    return uuid.uuid4().hex[:16]


def _datos_peticion(request) -> tuple[str | None, str | None]:
    """(IP, User-Agent) sin reventar si `request` es None o un doble de test."""
    if request is None:
        return None, None
    ip = None
    try:
        # Preferimos cabeceras de proxy (Render/Cloudflare) y caemos a la
        # conexión directa. `ip_del_cliente` vive en main.py; aquí se evita
        # importar main para no crear un ciclo.
        for cabecera in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip"):
            valor = request.headers.get(cabecera)
            if valor:
                ip = valor.split(",")[0].strip()
                break
        if not ip and getattr(request, "client", None):
            ip = getattr(request.client, "host", None)
    except Exception:  # noqa: BLE001
        ip = None
    agente = None
    try:
        agente = request.headers.get("user-agent")
        if agente:
            agente = str(agente)[:400]
    except Exception:  # noqa: BLE001
        agente = None
    return (str(ip)[:45] if ip else None), agente


def enmascarar_dni(dni) -> str:
    """Enmascara un DNI para alertas/auditoría: 72****76 (nunca completo)."""
    limpio = "".join(ch for ch in str(dni or "") if ch.isdigit())
    if len(limpio) == 8:
        return f"{limpio[:2]}****{limpio[-2:]}"
    if len(limpio) > 4:
        return f"{limpio[:2]}****{limpio[-2:]}"
    return "***"


def _sanear_valor(clave: str, valor):
    """Aplica enmascarado a DNI que puedan llegar en campos genéricos."""
    if isinstance(valor, str):
        clave_lower = str(clave).lower()
        digitos = "".join(ch for ch in valor if ch.isdigit())
        if (clave_lower in ("dni", "documento", "search_term", "termino", "target")
                and len(digitos) == 8 and len(valor.strip()) == 8):
            return enmascarar_dni(digitos)
        if "*" in valor:
            return sanitize_str(valor)
    return valor


def sanitize_str(valor: str) -> str:
    return str(valor)[:500]


def sanear_detalle(detalle: dict | None) -> dict | None:
    """
    Elimina del detalle cualquier clave sensible y recorta cadenas largas.

    Es la última barrera: si alguien pasa por error un campo `password` o
    `otp`, aquí desaparece antes de llegar a la base de datos.
    """
    if not detalle:
        return None
    limpio: dict = {}
    for clave, valor in detalle.items():
        if str(clave).strip().lower() in _CLAVES_PROHIBIDAS:
            limpio[str(clave)] = "[oculto]"
            continue
        valor = _sanear_valor(str(clave), valor)
        if isinstance(valor, str) and len(valor) > _MAX_DETALLE_CADENA:
            limpio[clave] = valor[:_MAX_DETALLE_CADENA] + "…"
        elif isinstance(valor, (str, int, float, bool)) or valor is None:
            limpio[clave] = valor
        elif isinstance(valor, (list, tuple)):
            limpio[clave] = [str(v)[:120] for v in valor][:20]
        elif isinstance(valor, dict):
            limpio[clave] = sanear_detalle(valor)
        else:
            limpio[clave] = str(valor)[:120]
    return limpio


def datos_peticion(request) -> tuple[str | None, str | None]:
    """(IP, User-Agent) de forma pública para los métodos transaccionales."""
    return _datos_peticion(request)


def requiere_bitacora() -> bool:
    """
    Si la bitácora debe considerarse obligatoria (por defecto: en producción).

    En desarrollo se permite seguir operando aunque falle la escritura, para no
    bloquear el trabajo local. En producción la variable se puede dejar en
    `false` explícitamente, pero el valor seguro es el de por defecto.
    """
    crudo = os.getenv("AUDIT_REQUIRED", "").strip().lower()
    if crudo in ("0", "false", "no"):
        return False
    if crudo in ("1", "true", "yes"):
        return True
    en_produccion = (
        os.getenv("ENVIRONMENT", "development").strip().lower() in ("production", "prod")
        or os.getenv("RENDER", "").strip().lower() == "true"
    )
    return en_produccion


async def registrar(db, accion: str, resultado: str, actor: dict | None = None,
                    objetivo: dict | None = None, detalle: dict | None = None,
                    request=None, request_id: str | None = None) -> bool:
    """
    Escribe un evento en la bitácora.

    Devuelve `True` si quedó registrado. Si falla, anota en log del proceso y
    devuelve `False`; el endpoint decide si eso debe abortar la operación
    (ver `requiere_bitacora()`).
    """
    ip, agente = _datos_peticion(request)
    try:
        await db.registrar_evento_auditoria(
            actor_user_id=(actor or {}).get("id"),
            actor_email=(actor or {}).get("email"),
            accion=accion,
            resultado=resultado,
            objetivo_user_id=(objetivo or {}).get("id"),
            objetivo_email=(objetivo or {}).get("email"),
            detalle=sanear_detalle(detalle),
            ip=ip,
            user_agent=agente,
            request_id=request_id or id_peticion(request),
        )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "[AUDITORIA] no se pudo registrar '%s' (%s): %s",
            accion, resultado, exc,
        )
        return False
