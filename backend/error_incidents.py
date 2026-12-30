"""Registro centralizado de incidentes de consultas.

Guarda un registro estructurado por cada solicitud que NO termina entregando
al usuario la información solicitada. Los registros se guardan:

* en PostgreSQL (tabla `error_incidents`) para que sobrevivan a reinicios y
  despliegues de Render;
* en archivos JSONL privados (`backend/private/error_incidents/`) como espejo
  local y respaldo si la base de datos no está disponible. Los archivos se
  dividen por día y por tamaño.

Privacidad
──────────
* Nunca se guardan contraseñas, tokens, API keys, cookies ni cabeceras de
  autenticación: se eliminan antes de escribir.
* Los datos personales (DNI, teléfonos, correos, nombres) se enmascaran.
* El payload original necesario para reproducir el fallo se guarda cifrado
  con AES-256-GCM (clave `ERROR_INCIDENT_ENCRYPTION_KEY` o, si falta,
  `SECRET_KEY`) en el campo `request.original_encrypted`.
* El directorio de almacenamiento no puede estar dentro de `static/` ni del
  frontend, y no existe ningún endpoint público para leerlo.

Un fallo al guardar un incidente NUNCA debe tumbar la consulta principal:
todas las funciones públicas capturan sus excepciones y las registran solo
en el log del servidor.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
_DEFAULT_RETENTION_DAYS = 30
_DEFAULT_MAX_FILE_BYTES = 20 * 1024 * 1024
_MAX_TEXT = 4000
_MAX_STACK = 12000
_MAX_RESPONSE_EXCERPT = 4000
_MAX_ATTEMPTS = 80

_LOCK = threading.Lock()

# Claves cuyo valor NUNCA se guarda en claro.
_SENSITIVE_KEY_RE = re.compile(
    r"(pass(?:word|wd)?|secret|token|authorization|cookie|api[_-]?key|"
    r"session(?:[_-]?string)?|otp|turnstile|credential|private[_-]?key|"
    r"access[_-]?key|refresh[_-]?token|id[_-]?token|^key$)",
    re.IGNORECASE,
)
# Claves que identifican a una persona o documento.
_NAME_KEYS = {
    "nombres", "nombre", "nombre_completo", "apellidos", "apellido",
    "ap_paterno", "ap_materno", "paterno", "materno", "titular",
    "razon_social", "denominacion",
}
_ID_KEYS = {
    "dni", "documento", "ruc", "cedula", "placa", "phone", "telefono",
    "numero", "celular", "target", "search_term", "termino", "objetivo",
    "dni_ella", "dni_el",
}

_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
_KV_SECRET_RE = re.compile(
    r"\b(token|access_token|refresh_token|id_token|api[_-]?key|apikey|"
    r"password|passwd|secret|otp|session[_-]?string|authorization)\s*"
    r"[:=]\s*([^\s,;&\"'<>]+)",
    re.IGNORECASE,
)
_AUTH_HEADER_RE = re.compile(
    r"(authorization|cookie|set-cookie|x-turnstile-token)\s*:\s*[^\r\n]+",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_DNI_RE = re.compile(r"\b\d{8}\b")
_PHONE_RE = re.compile(r"\b9\d{8}\b")
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def storage_dir() -> Path:
    """Devuelve el directorio privado de incidentes, fuera de `static/`."""
    base = Path(__file__).parent.resolve()
    default = base / "private" / "error_incidents"
    raw = (os.getenv("ERROR_INCIDENT_DIR") or "").strip()
    candidate = Path(raw).expanduser() if raw else default
    if not candidate.is_absolute():
        candidate = (base / candidate).resolve()
    else:
        candidate = candidate.resolve()
    prohibidos = [base / "static", base.parent / "frontend", base.parent]
    # `base.parent` (raíz del proyecto) tampoco es un lugar privado: el
    # almacenamiento debe vivir en una subcarpeta privada del backend.
    seguro = True
    for prohibido in prohibidos:
        try:
            if candidate == prohibido or prohibido in candidate.parents:
                # Permitir explícitamente `backend/private/...`.
                if base / "private" not in (candidate, *candidate.parents):
                    seguro = False
                    break
        except Exception:
            seguro = False
            break
    if not seguro:
        logger.error(
            "[ERROR_INCIDENTS] directorio %s no permitido por seguridad; se usa %s",
            candidate, default,
        )
        candidate = default
    candidate.mkdir(parents=True, exist_ok=True)
    return candidate


def _max_file_bytes() -> int:
    try:
        return max(1024 * 1024, int(os.getenv("ERROR_INCIDENT_MAX_FILE_BYTES", str(_DEFAULT_MAX_FILE_BYTES))))
    except (TypeError, ValueError):
        return _DEFAULT_MAX_FILE_BYTES


def retention_days() -> int:
    try:
        return max(1, int(os.getenv("ERROR_INCIDENT_RETENTION_DAYS", str(_DEFAULT_RETENTION_DAYS))))
    except (TypeError, ValueError):
        return _DEFAULT_RETENTION_DAYS


# ── Privacidad ───────────────────────────────────────────────────────────────

def _mask_name(value: str) -> str:
    texto = " ".join(str(value or "").split())
    if not texto:
        return ""
    partes = []
    for parte in texto.split(" ")[:8]:
        if len(parte) <= 1:
            partes.append("*")
        else:
            partes.append(parte[0].upper() + "*" * min(len(parte) - 1, 8))
    return " ".join(partes)


def _mask_identifier(value: Any) -> str:
    texto = str(value or "").strip()
    if not texto:
        return ""
    limpio = re.sub(r"\s+", "", texto)
    if len(limpio) <= 4:
        return "*" * len(limpio)
    visibles = 2
    return "*" * (len(limpio) - visibles) + limpio[-visibles:]


def sanitize_text(value: Any, *, max_len: int = _MAX_TEXT) -> str:
    """Elimina secretos y enmascara datos personales en texto libre."""
    if value is None:
        return ""
    texto = str(value)
    texto = _AUTH_HEADER_RE.sub("[CABECERA_SENSIBLE_REDACTADA]", texto)
    texto = _BEARER_RE.sub("Bearer [REDACTADO]", texto)
    texto = _JWT_RE.sub("[JWT_REDACTADO]", texto)
    texto = _KV_SECRET_RE.sub(lambda m: f"{m.group(1)}=[REDACTADO]", texto)
    texto = _EMAIL_RE.sub("[CORREO]", texto)
    # Números largos: orden importante (tarjeta > teléfono > DNI genérico).
    texto = _CARD_RE.sub("[NUMERO_LARGO]", texto)
    texto = _PHONE_RE.sub(lambda m: m.group(0)[0] + "*" * 8, texto)
    texto = _DNI_RE.sub(lambda m: "******" + m.group(0)[-2:], texto)
    if len(texto) > max_len:
        texto = texto[:max_len] + "…[recortado]"
    return texto


def sanitize_value(value: Any, key: str | None = None) -> Any:
    """Sanea recursivamente un valor para guardarlo en claro."""
    if key and _SENSITIVE_KEY_RE.search(str(key)):
        return "[REDACTADO]"
    if isinstance(value, dict):
        return {str(k)[:120]: sanitize_value(v, str(k)) for k, v in list(value.items())[:120]}
    if isinstance(value, (list, tuple, set)):
        return [sanitize_value(v) for v in list(value)[:120]]
    if isinstance(value, bytes):
        return f"<bytes:{len(value)}>"
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    texto = str(value)
    if key and str(key).lower() in _NAME_KEYS:
        return _mask_name(texto)
    if key and str(key).lower() in _ID_KEYS:
        return _mask_identifier(texto)
    return sanitize_text(texto, max_len=6000)


def _encryption_key() -> bytes | None:
    raw = (os.getenv("ERROR_INCIDENT_ENCRYPTION_KEY") or os.getenv("SECRET_KEY") or "").strip()
    if not raw:
        return None
    return hashlib.sha256(b"infodni-error-incidents-v1:" + raw.encode("utf-8")).digest()


def encrypt_original(payload: Any) -> str | None:
    """Cifra el original ya libre de secretos. Devuelve None si no hay clave."""
    key = _encryption_key()
    if key is None or payload is None:
        return None
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except Exception:
        return None
    try:
        claro = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        nonce = os.urandom(12)
        paquete = AESGCM(key).encrypt(nonce, claro, None)
        return "enc:v1:" + base64.b64encode(nonce + paquete).decode("ascii")
    except Exception:
        logger.warning("[ERROR_INCIDENTS] no se pudo cifrar el original", exc_info=True)
        return None


def _scrub_secrets_only(value: Any) -> Any:
    """Quita secretos pero conserva datos personales (para cifrarlos)."""
    if isinstance(value, dict):
        out = {}
        for k, v in list(value.items())[:120]:
            if _SENSITIVE_KEY_RE.search(str(k)):
                continue
            out[str(k)[:120]] = _scrub_secrets_only(v)
        return out
    if isinstance(value, (list, tuple, set)):
        return [_scrub_secrets_only(v) for v in list(value)[:120]]
    if isinstance(value, bytes):
        return None
    if isinstance(value, str):
        texto = _AUTH_HEADER_RE.sub("", value)
        texto = _BEARER_RE.sub("Bearer [REDACTADO]", texto)
        texto = _JWT_RE.sub("[JWT_REDACTADO]", texto)
        texto = _KV_SECRET_RE.sub(lambda m: f"{m.group(1)}=[REDACTADO]", texto)
        return texto[:20000]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:20000]


def _masked_ip(ip: str | None) -> tuple[str | None, str | None]:
    if not ip:
        return None, None
    texto = str(ip).strip()
    digest = hashlib.sha256(("ip:" + texto).encode("utf-8")).hexdigest()[:16]
    if ":" in texto:
        partes = texto.split(":")
        visible = ":".join(partes[:3])
        return f"{visible}:****", digest
    partes = texto.split(".")
    if len(partes) == 4:
        return f"{partes[0]}.{partes[1]}.***.***", digest
    return "***", digest


def pseudonym_user(user_id: Any) -> str | None:
    if user_id is None or str(user_id).strip() == "":
        return None
    return "u_" + hashlib.sha256(f"user:{user_id}".encode("utf-8")).hexdigest()[:16]


# ── Clasificación factual de la respuesta ────────────────────────────────────

def describe_response_issue(
    status_code: int,
    parsed: Any,
    raw_body: str | None,
    *,
    content_type: str | None = None,
) -> dict:
    """Detecta si una respuesta 2xx está vacía, incompleta o es inesperada.

    No inventa categorías definitivas: devuelve hechos observables.
    """
    ct = (content_type or "").lower()
    raw = raw_body or ""
    issue = None
    if 200 <= status_code < 300:
        capturable = ("json" in ct) or ct.startswith("text/") or not ct
        if parsed is None and raw_body is None and not capturable:
            # Descarga binaria (PDF/imagen) no leída en memoria: es exitosa.
            issue = None
        elif parsed is None and raw.strip() == "" and not capturable and raw_body is None:
            issue = None
        elif parsed is None and raw.strip() == "":
            issue = "empty_body"
        elif parsed is None and ("json" in ct or raw.strip()[:1] in ("{", "[")):
            issue = "invalid_json"
        elif isinstance(parsed, dict):
            if not parsed:
                issue = "empty_json_object"
            elif parsed.get("success") is False or parsed.get("ok") is False:
                issue = "error_flag_in_2xx"
            elif parsed.get("status") == "error":
                issue = "error_status_in_2xx"
            elif parsed.get("error") and not any(
                k in parsed for k in ("data", "resultados", "result", "file_path", "imagen_url")
            ):
                issue = "error_payload_in_2xx"
            elif set(parsed.keys()) <= {"detail"} and parsed.get("detail") in ("", None):
                issue = "empty_detail"
        elif isinstance(parsed, list) and not parsed:
            issue = "empty_list"
    return {
        "es_vacia": issue in ("empty_body", "empty_json_object", "empty_list", "empty_detail"),
        "es_incompleta": issue in ("empty_body", "empty_json_object", "error_flag_in_2xx", "empty_detail"),
        "formato_inesperado": issue in ("invalid_json", "error_flag_in_2xx", "error_status_in_2xx", "error_payload_in_2xx"),
        "motivo": issue,
        "content_type": ct[:120] or None,
        "bytes": len(raw.encode("utf-8", errors="ignore")) if raw else 0,
    }


def _summarize_payload(parsed: Any, raw_body: str | None) -> dict:
    resumen: dict[str, Any] = {"tipo": None, "claves": [], "tamano": 0}
    if isinstance(parsed, dict):
        resumen["tipo"] = "dict"
        resumen["claves"] = [str(k)[:80] for k in list(parsed.keys())[:40]]
    elif isinstance(parsed, list):
        resumen["tipo"] = "list"
        resumen["tamano"] = len(parsed)
    elif parsed is not None:
        resumen["tipo"] = type(parsed).__name__
    elif raw_body:
        resumen["tipo"] = "texto_no_json"
    if raw_body:
        resumen["bytes"] = len(raw_body.encode("utf-8", errors="ignore"))
    return resumen


# ── Construcción del registro uniforme ───────────────────────────────────────

def _source_for(code: str | None, status_code: int, flags: dict, explicit: str | None) -> str:
    if explicit:
        return str(explicit)[:40]
    c = (code or "").upper()
    if flags.get("cancelled"):
        return "frontend"
    if flags.get("blocked"):
        return "security"
    if c in ("BOT_NO_RESPONSE", "BOT_UNAVAILABLE", "NO_RESPONSE", "BOT_BUSY"):
        return "bot"
    if c in ("PROVIDER_ERROR", "UNKNOWN_ERROR", "SERVICE_UNAVAILABLE", "BOT_ERROR"):
        return "bot"
    if c in ("INVALID_INPUT", "INVALID_FORMAT", "NO_DATA_FOUND", "NO_RESULTS", "VALIDATION_ERROR"):
        return "user_input"
    if flags.get("no_results"):
        return "query"
    if 200 <= status_code < 300:
        return "backend" if flags.get("technical_failure") or flags.get("unexpected_response") else "unknown"
    if status_code == 429:
        return "rate_limit"
    if status_code in (401, 403):
        return "security"
    if 400 <= status_code < 500:
        return "frontend"
    if status_code >= 500:
        # Si hubo intentos con bots, el fallo viene del proveedor/bot aunque
        # el backend lo haya traducido a 500.
        return "bot" if flags.get("bot_attempted") else "backend"
    return "unknown"


def build_incident(
    *,
    meta: dict,
    request,
    usuario: dict | None,
    status_code: int,
    duration_ms: int,
    estado: str,
    error_code: str | None,
    error_message: str | None,
    parsed_json: Any = None,
    raw_body: str | None = None,
    content_type: str | None = None,
    exception: BaseException | None = None,
    stack_trace: str | None = None,
    cancelled: bool = False,
) -> dict:
    """Crea el registro uniforme de un incidente a partir del contexto."""
    issue = describe_response_issue(status_code, parsed_json, raw_body, content_type=content_type)
    detail_code = str(error_code or meta.get("error_code") or "").upper() or None
    no_results = estado == "no_results" or detail_code in ("NO_RESULTS", "NO_DATA_FOUND")
    blocked = estado == "blocked" or bool(meta.get("blocked_security_code"))
    invalid_input = estado == "rejected" or detail_code in ("INVALID_INPUT", "INVALID_FORMAT")
    unexpected = bool(issue.get("motivo")) and not no_results
    attempts_raw = list(meta.get("bot_attempts") or [])
    attempts = []
    for idx, att in enumerate(attempts_raw[:_MAX_ATTEMPTS], start=1):
        if not isinstance(att, dict):
            continue
        attempts.append({
            "orden": int(att.get("orden") or idx),
            "bot": sanitize_text(att.get("bot") or "", max_len=120) or None,
            "servicio": sanitize_text(att.get("service") or "telegram", max_len=80),
            "cuenta_id": att.get("account_id"),
            "cuenta_etiqueta": sanitize_text(att.get("account_label") or "", max_len=120) or None,
            "comando": sanitize_text(att.get("command") or "", max_len=80) or None,
            "duracion_ms": att.get("duration_ms"),
            "intento": bool(att.get("attempted", True)),
            "respondio": att.get("responded"),
            "respuesta_completa": att.get("response_complete"),
            "resultado": sanitize_text(att.get("outcome") or "unknown", max_len=40),
            "codigo_error": sanitize_text(att.get("error_code") or "", max_len=64) or None,
            "mensaje_error": sanitize_text(att.get("error_message") or "", max_len=_MAX_TEXT) or None,
            "motivo_descarte": sanitize_text(att.get("reason_discarded") or "", max_len=1000) or None,
            "reintento": bool(att.get("retry", False)),
            "extracto_respuesta": sanitize_text(att.get("response_excerpt") or "", max_len=600) or None,
            "metadatos": sanitize_value(att.get("metadata") or {}, "metadata") if att.get("metadata") else None,
        })
    attempted_bots = [a["bot"] for a in attempts if a.get("intento")]
    technical_failure = (
        not no_results and not blocked and not invalid_input and (
            not (200 <= status_code < 300) or unexpected or cancelled
            or bool(meta.get("incident_force"))
        )
    )
    flags = {
        "no_results": no_results,
        "technical_failure": technical_failure,
        "unexpected_response": unexpected,
        "blocked": blocked,
        "invalid_input": invalid_input,
        "cancelled": cancelled,
        "bot_attempted": bool(attempted_bots),
        "recovered": bool(meta.get("recovered")),
        "retry_succeeded": bool(meta.get("retry_succeeded")),
    }
    inc_error = dict(meta.get("incident_error") or {})
    if error_message and not inc_error.get("message"):
        inc_error["message"] = error_message
    if error_code and not inc_error.get("code"):
        inc_error["code"] = error_code
    source = _source_for(detail_code, status_code, flags, inc_error.get("source"))
    if cancelled and not inc_error.get("message"):
        inc_error["message"] = "La solicitud se canceló antes de entregar la respuesta."

    timestamp = _now_iso()
    incident_id = str(uuid.uuid4())
    correlation_id = str(meta.get("operation_id") or meta.get("correlation_id") or uuid.uuid4())
    raw_path = str(getattr(getattr(request, "url", None), "path", "") or "")
    # La ruta puede llevar el DNI/teléfono consultado (/api/dni/12345678): se
    # guarda enmascarada para no almacenar datos personales en claro.
    path = sanitize_text(raw_path, max_len=300)
    method = str(getattr(request, "method", "") or "")
    user_id = (usuario or {}).get("id") if usuario else meta.get("user_id")
    authenticated = bool(usuario) or bool(meta.get("authenticated"))
    ip = meta.get("ip")
    ip_mask, ip_hash = _masked_ip(ip)

    query_payload = meta.get("query_payload") or {
        "termino": meta.get("term"),
        "tipo": meta.get("search_type"),
        "ruta": path[:200],
        "metodo": method,
    }
    payload_masked = sanitize_value(query_payload, "query_payload")
    response_masked = sanitize_value(meta.get("result"), "result") if meta.get("result") is not None else None
    raw_excerpt = sanitize_text(raw_body or "", max_len=_MAX_RESPONSE_EXCERPT)
    original_payload = {
        "query_payload": _scrub_secrets_only(query_payload),
        "response_excerpt": _scrub_secrets_only(raw_body[:20000]) if raw_body else None,
    }
    original_encrypted = encrypt_original(original_payload) if (query_payload or raw_body) else None
    server_response = sanitize_text(
        inc_error.get("server_response") or raw_excerpt or "", max_len=_MAX_RESPONSE_EXCERPT
    )
    exc_type = inc_error.get("exception_type") or (type(exception).__name__ if exception else None)
    exc_msg = sanitize_text(
        inc_error.get("exception_message") or (str(exception) if exception else ""), max_len=_MAX_TEXT
    ) or None
    stack = sanitize_text(stack_trace or inc_error.get("stack_trace") or "", max_len=_MAX_STACK) or None

    expected = meta.get("expected_result") or ("respuesta con los datos solicitados" if not no_results else "datos para la consulta")
    received = meta.get("received_result") or (
        "sin resultados" if no_results else
        "respuesta vacía/incompleta/inesperada" if unexpected else
        f"HTTP {status_code} sin datos válidos" if technical_failure else "respuesta válida"
    )
    record = {
        "schema_version": SCHEMA_VERSION,
        "incident_id": incident_id,
        "dedupe_key": f"backend:{correlation_id}:{method}:{path}"[:500],
        "timestamp": timestamp,
        "correlation_id": correlation_id,
        "request_id": str(getattr(getattr(request, "state", None), "request_id", "") or "")[:80] or None,
        "duration_ms": int(duration_ms or 0),
        "request": {
            "metodo": method[:10],
            "ruta": path[:300],
            "modulo": sanitize_text(meta.get("module") or meta.get("search_type") or "consulta", max_len=64),
            "tipo_consulta": sanitize_text(meta.get("search_type") or "consulta", max_len=64),
            "origen": meta.get("origin") or "backend",
            "autenticado": authenticated,
            "usuario_id_interno": user_id,
            "usuario_ref": pseudonym_user(user_id) if user_id is not None else None,
            "ip_enmascarada": ip_mask,
            "ip_hash": ip_hash,
            "device": meta.get("device"),
            "browser": meta.get("browser"),
            "os": meta.get("os"),
            "user_agent": sanitize_text(meta.get("user_agent") or "", max_len=300) or None,
            "datos_solicitud": payload_masked,
            "original_cifrado": original_encrypted,
        },
        "bots": {
            "servicio": sanitize_text(meta.get("service") or "telegram", max_len=80),
            "cantidad_intentados": len(attempted_bots),
            "orden_probados": attempted_bots,
            "intentos": attempts,
            "total_reintentos": sum(1 for a in attempts if a.get("reintento")),
            "bot_final": meta.get("bot_username") or (attempted_bots[-1] if attempted_bots else None),
        },
        "error": {
            "etapa": sanitize_text(inc_error.get("stage") or meta.get("stage") or "middleware", max_len=80),
            "generado_por": source,
            "http_status": status_code,
            "codigo_interno": sanitize_text(detail_code or "", max_len=64) or None,
            "mensaje_original": sanitize_text(
                inc_error.get("message") or error_message or meta.get("error_detalle") or "", max_len=_MAX_TEXT
            ) or None,
            "tipo_excepcion": exc_type[:120] if exc_type else None,
            "mensaje_excepcion": exc_msg,
            "stack_trace": stack,
            "respuesta_servidor": server_response or None,
            "duracion_ms": int(meta.get("error_duration_ms") or duration_ms or 0),
        },
        "resultado": {
            "esperado": expected,
            "recibido": sanitize_text(str(received), max_len=1000),
            "resumen_respuesta": _summarize_payload(parsed_json, raw_body),
            "respuesta_enmascarada": response_masked,
            "extracto_respuesta": raw_excerpt or None,
            "mensaje_mostrado_usuario": sanitize_text(error_message or inc_error.get("user_message") or "", max_len=2000) or None,
            "flags": flags,
            "estado_final": (
                "cancelada" if cancelled else
                "sin_resultados" if no_results and not technical_failure else
                "fallida" if technical_failure else
                "completada" if 200 <= status_code < 300 else "rechazada"
            ),
        },
        "entorno": {
            "environment": (os.getenv("ENVIRONMENT") or "development")[:20],
            "schema_version": SCHEMA_VERSION,
        },
    }
    return record


def build_client_incident(
    *,
    payload: dict,
    request,
    usuario: dict | None,
    ip: str | None,
) -> dict:
    """Registro de un fallo detectado en el frontend (red/timeout/cancelación)."""
    query_id = str(payload.get("query_id") or "").strip()[:80] or str(uuid.uuid4())
    mensaje = sanitize_text(payload.get("message") or "", max_len=2000)
    nombre = sanitize_text(payload.get("error_name") or "FrontendError", max_len=120)
    status = payload.get("status")
    try:
        status_int = int(status) if status is not None else 0
    except (TypeError, ValueError):
        status_int = 0
    try:
        duration = int(payload.get("duration_ms") or 0)
    except (TypeError, ValueError):
        duration = 0
    path = sanitize_text(payload.get("url_path") or "/", max_len=300)
    module = sanitize_text(payload.get("module") or "frontend", max_len=64)
    query_type = sanitize_text(payload.get("query_type") or "consulta", max_len=64)
    user_id = (usuario or {}).get("id") if usuario else None
    ip_mask, ip_hash = _masked_ip(ip)
    timestamp = _now_iso()
    incident_id = str(uuid.uuid4())
    original = {
        "query_payload": _scrub_secrets_only(payload.get("details") or {}),
        "error_message": _scrub_secrets_only(payload.get("message")),
    }
    record = {
        "schema_version": SCHEMA_VERSION,
        "incident_id": incident_id,
        "dedupe_key": f"frontend:{query_id}:{path}"[:500],
        "timestamp": timestamp,
        "correlation_id": query_id,
        "request_id": None,
        "duration_ms": duration,
        "request": {
            "metodo": "FRONTEND",
            "ruta": path,
            "modulo": module,
            "tipo_consulta": query_type,
            "origen": "frontend",
            "autenticado": bool(usuario),
            "usuario_id_interno": user_id,
            "usuario_ref": pseudonym_user(user_id) if user_id is not None else None,
            "ip_enmascarada": ip_mask,
            "ip_hash": ip_hash,
            "device": sanitize_text(payload.get("device") or "", max_len=40) or None,
            "browser": sanitize_text(payload.get("browser") or "", max_len=40) or None,
            "os": sanitize_text(payload.get("os") or "", max_len=40) or None,
            "user_agent": sanitize_text(payload.get("user_agent") or "", max_len=300) or None,
            "datos_solicitud": sanitize_value(payload.get("details") or {}, "details"),
            "original_cifrado": encrypt_original(original),
        },
        "bots": {
            "servicio": "frontend",
            "cantidad_intentados": 0,
            "orden_probados": [],
            "intentos": [],
            "total_reintentos": 0,
            "bot_final": None,
        },
        "error": {
            "etapa": sanitize_text(payload.get("stage") or "cliente", max_len=80),
            "generado_por": "frontend",
            "http_status": status_int or None,
            "codigo_interno": sanitize_text(payload.get("error_code") or nombre, max_len=64),
            "mensaje_original": mensaje,
            "tipo_excepcion": nombre,
            "mensaje_excepcion": mensaje,
            "stack_trace": sanitize_text(payload.get("stack") or "", max_len=_MAX_STACK) or None,
            "respuesta_servidor": None,
            "duracion_ms": duration,
        },
        "resultado": {
            "esperado": "respuesta de la consulta",
            "recibido": sanitize_text(payload.get("received") or "sin respuesta del servidor", max_len=1000),
            "resumen_respuesta": {"tipo": "frontend", "clave": None},
            "respuesta_enmascarada": None,
            "extracto_respuesta": None,
            "mensaje_mostrado_usuario": sanitize_text(payload.get("user_message") or "", max_len=2000) or None,
            "flags": {
                "no_results": False,
                "technical_failure": True,
                "unexpected_response": False,
                "blocked": False,
                "invalid_input": False,
                "cancelled": bool(payload.get("cancelled")),
                "bot_attempted": False,
                "recovered": False,
                "retry_succeeded": False,
            },
            "estado_final": "cancelada" if payload.get("cancelled") else "fallida",
        },
        "entorno": {
            "environment": (os.getenv("ENVIRONMENT") or "development")[:20],
            "schema_version": SCHEMA_VERSION,
        },
    }
    return record


# ── Persistencia JSONL local (espejo y respaldo) ─────────────────────────────

def _daily_file_path(day: str) -> Path:
    return storage_dir() / f"incidents-{day}.jsonl"


def _next_rotated_path(base: Path, size: int) -> Path:
    if not base.exists() or (base.stat().st_size == 0) or (base.stat().st_size + size <= _max_file_bytes()):
        return base
    stem = base.stem
    for idx in range(1, 1000):
        cand = base.with_name(f"{stem}-{idx:03d}.jsonl")
        if not cand.exists() or cand.stat().st_size + size <= _max_file_bytes():
            return cand
    return base.with_name(f"{stem}-{uuid.uuid4().hex[:6]}.jsonl")


def append_jsonl(record: dict) -> bool:
    """Agrega el registro a un archivo JSONL diario con rotación por tamaño."""
    try:
        line = (json.dumps(record, ensure_ascii=False, default=str) + "\n").encode("utf-8")
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with _LOCK:
            base = _daily_file_path(day)
            path = _next_rotated_path(base, len(line))
            with open(path, "ab") as fh:
                fh.write(line)
                fh.flush()
            try:
                os.chmod(path, 0o600)
            except Exception:
                pass
        return True
    except Exception:
        logger.warning("[ERROR_INCIDENTS] no se pudo escribir el JSONL", exc_info=True)
        return False


def _iter_jsonl_files() -> list[Path]:
    try:
        directorio = storage_dir()
        return sorted(directorio.glob("incidents-*.jsonl"))
    except Exception:
        return []


def read_local_incidents() -> list[dict]:
    registros: list[dict] = []
    for path in _iter_jsonl_files():
        try:
            with open(path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                        if isinstance(obj, dict):
                            registros.append(obj)
                    except Exception:
                        continue
        except Exception:
            logger.warning("[ERROR_INCIDENTS] no se pudo leer %s", path, exc_info=True)
    return registros


def _filters_match(record: dict, filters: dict) -> bool:
    if not isinstance(record, dict):
        return False
    req = record.get("request") or {}
    bots = record.get("bots") or {}
    err = record.get("error") or {}
    res = record.get("resultado") or {}
    flags = res.get("flags") or {}
    status = filters.get("status")
    if status and str(err.get("http_status")) != str(status):
        return False
    module = filters.get("module")
    if module and module.lower() not in str(req.get("modulo") or "").lower():
        return False
    qtype = filters.get("query_type")
    if qtype and qtype.lower() not in str(req.get("tipo_consulta") or "").lower():
        return False
    source = filters.get("source")
    if source:
        s = source.lower()
        if s in ("technical_failure", "no_results", "cancelled", "blocked"):
            if not flags.get(s):
                return False
        elif s not in str(err.get("generado_por") or "").lower() and s not in str(req.get("origen") or "").lower():
            return False
    outcome = filters.get("outcome")
    if outcome:
        o = outcome.lower()
        if o in flags:
            if not flags.get(o):
                return False
        elif o not in str(res.get("estado_final") or "").lower():
            return False
    bot = filters.get("bot")
    if bot:
        b = bot.lower().lstrip("@")
        nombres = [str(x or "").lower().lstrip("@") for x in (bots.get("orden_probados") or [])]
        if b not in nombres and b not in str(bots.get("bot_final") or "").lower():
            return False
    q = filters.get("q")
    if q:
        texto = json.dumps(record, ensure_ascii=False, default=str).lower()
        if q.lower() not in texto:
            return False
    return True


def _filter_records(records: Iterable[dict], filters: dict) -> list[dict]:
    out = [r for r in records if _filters_match(r, filters)]
    out.sort(key=lambda r: str(r.get("timestamp") or ""), reverse=True)
    return out


def query_local_incidents(filters: dict, limit: int = 100, offset: int = 0) -> tuple[list[dict], int]:
    filtrados = _filter_records(read_local_incidents(), filters)
    total = len(filtrados)
    return filtrados[offset:offset + limit], total


def purge_local_old(days: int | None = None) -> int:
    """Elimina líneas antiguas de los JSONL locales y archivos vacíos."""
    dias = retention_days() if days is None else max(1, int(days))
    corte = datetime.now(timezone.utc).timestamp() - dias * 86400
    borrados = 0
    for path in _iter_jsonl_files():
        try:
            conservar = []
            with open(path, "r", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                        ts = str(obj.get("timestamp") or "")
                        dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
                    except Exception:
                        dt = 0
                    if dt >= corte:
                        conservar.append(line if line.endswith("\n") else line + "\n")
                    else:
                        borrados += 1
            with open(path, "w", encoding="utf-8") as fh:
                fh.writelines(conservar)
            try:
                os.chmod(path, 0o600)
            except Exception:
                pass
        except Exception:
            logger.warning("[ERROR_INCIDENTS] no se pudo purgar %s", path, exc_info=True)
    return borrados


# ── API pública de grabación / consulta ──────────────────────────────────────

async def save_incident(db, record: dict) -> bool:
    """Guarda en BD (si se puede) y en JSONL local. Nunca lanza excepción."""
    if not isinstance(record, dict):
        return False
    guardado = False
    if db is not None and hasattr(db, "save_error_incident"):
        try:
            ok = await db.save_error_incident(record)
            guardado = bool(ok)
        except Exception:
            logger.warning("[ERROR_INCIDENTS] fallo guardando en BD; queda el JSONL local", exc_info=True)
    try:
        ok_local = append_jsonl(record)
        guardado = guardado or ok_local
    except Exception:
        logger.warning("[ERROR_INCIDENTS] fallo guardando JSONL local", exc_info=True)
    return guardado


async def query_incidents(db, filters: dict | None = None, *, limit: int = 100, offset: int = 0) -> tuple[list[dict], int]:
    """Consulta incidentes desde BD y completa con el espejo JSONL local."""
    filtros = dict(filters or {})
    limit = max(1, min(int(limit or 100), 500))
    offset = max(0, int(offset or 0))
    registros: list[dict] = []
    vistos: set[str] = set()
    if db is not None and hasattr(db, "fetch_error_incidents"):
        try:
            desde = _parse_dt(filtros.get("desde"), end=False)
            hasta = _parse_dt(filtros.get("hasta"), end=True)
            filas = await db.fetch_error_incidents(desde=desde, hasta=hasta)
            for rec in filas or []:
                if isinstance(rec, dict):
                    iid = str(rec.get("incident_id") or "")
                    if iid:
                        vistos.add(iid)
                    registros.append(rec)
        except Exception:
            logger.warning("[ERROR_INCIDENTS] no se pudo consultar la BD; se usa JSONL local", exc_info=True)
    for rec in read_local_incidents():
        iid = str(rec.get("incident_id") or "")
        if iid and iid in vistos:
            continue
        if iid:
            vistos.add(iid)
        registros.append(rec)
    # Filtro por fecha también para los locales.
    desde = _parse_dt(filtros.get("desde"), end=False)
    hasta = _parse_dt(filtros.get("hasta"), end=True)
    filtrados = []
    for rec in registros:
        if not _filters_match(rec, filtros):
            continue
        ts = _parse_dt(rec.get("timestamp"), end=False)
        if desde and ts and ts < desde:
            continue
        if hasta and ts and ts > hasta:
            continue
        filtrados.append(rec)
    filtrados.sort(key=lambda r: str(r.get("timestamp") or ""), reverse=True)
    return filtrados[offset:offset + limit], len(filtrados)


async def export_incidents(db, filters: dict | None = None) -> list[dict]:
    """Devuelve todos los incidentes que cumplen los filtros (para exportar)."""
    filtros = dict(filters or {})
    registros: list[dict] = []
    vistos: set[str] = set()
    if db is not None and hasattr(db, "fetch_error_incidents"):
        try:
            desde = _parse_dt(filtros.get("desde"), end=False)
            hasta = _parse_dt(filtros.get("hasta"), end=True)
            for rec in await db.fetch_error_incidents(desde=desde, hasta=hasta) or []:
                if isinstance(rec, dict):
                    iid = str(rec.get("incident_id") or "")
                    if iid:
                        vistos.add(iid)
                    registros.append(rec)
        except Exception:
            logger.warning("[ERROR_INCIDENTS] no se pudo exportar desde BD; se usa JSONL", exc_info=True)
    for rec in read_local_incidents():
        iid = str(rec.get("incident_id") or "")
        if iid and iid in vistos:
            continue
        if iid:
            vistos.add(iid)
        registros.append(rec)
    desde = _parse_dt(filtros.get("desde"), end=False)
    hasta = _parse_dt(filtros.get("hasta"), end=True)
    filtrados = []
    for rec in registros:
        if not _filters_match(rec, filtros):
            continue
        ts = _parse_dt(rec.get("timestamp"), end=False)
        if desde and ts and ts < desde:
            continue
        if hasta and ts and ts > hasta:
            continue
        filtrados.append(rec)
    filtrados.sort(key=lambda r: str(r.get("timestamp") or ""), reverse=True)
    return filtrados


async def purge_incidents(db, days: int | None = None) -> dict:
    """Aplica la política de conservación: borra lo anterior al corte."""
    dias = retention_days() if days is None else max(1, int(days))
    corte = datetime.now(timezone.utc) - timedelta(days=dias)
    resultado = {"dias": dias, "corte": corte.isoformat(), "db": 0, "jsonl": 0}
    if db is not None and hasattr(db, "delete_error_incidents_before"):
        try:
            resultado["db"] = int(await db.delete_error_incidents_before(corte) or 0)
        except Exception:
            logger.warning("[ERROR_INCIDENTS] no se pudo purgar la BD", exc_info=True)
    try:
        resultado["jsonl"] = purge_local_old(dias)
    except Exception:
        logger.warning("[ERROR_INCIDENTS] no se pudo purgar el JSONL", exc_info=True)
    return resultado


def _parse_dt(value: Any, *, end: bool = False) -> datetime | None:
    if value is None or str(value).strip() == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value).strip()
        try:
            if len(raw) == 10:
                dt = datetime.fromisoformat(raw)
                if end:
                    dt = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
            else:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)
