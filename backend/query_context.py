"""Contexto por petición para el historial detallado, alertas e incidentes.

Los endpoints y el cliente de Telegram aportan metadatos sobre la consulta
(tipo, dato buscado, bot, cuenta, resultado de la reserva gratuita) sin tener
que conocer el middleware ni la base de datos. `QueryHistoryMiddleware` lee
este diccionario al terminar la petición para guardar el historial, emitir la
alerta de WhatsApp y registrar un incidente detallado si la consulta no
terminó entregando los datos al usuario.
"""
from __future__ import annotations

import contextvars
import traceback
from typing import Any

QUERY_META: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "query_meta", default=None
)

_MAX_BOT_ATTEMPTS = 80


def current_meta() -> dict | None:
    return QUERY_META.get()


def get_correlation_id() -> str | None:
    meta = QUERY_META.get()
    if not meta:
        return None
    return meta.get("operation_id") or meta.get("correlation_id")


def set_query_meta(user_id=None, term=None, search_type=None, provider=None) -> bool:
    """Aporta los datos básicos de la consulta (compatibilidad con api_log_search)."""
    meta = QUERY_META.get()
    if meta is None:
        return False
    if user_id is not None:
        meta["user_id"] = user_id
    if term is not None:
        meta["term"] = str(term)[:500]
    if search_type:
        meta["search_type"] = str(search_type)[:64]
    if provider:
        meta["provider"] = str(provider)[:80]
    return True


def set_execution_meta(
    *,
    bot_username: str | None = None,
    account_label: str | None = None,
    account_id: int | None = None,
    query_payload: dict | None = None,
    result: Any = None,
    response_raw: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    query_status: str | None = None,
    service: str | None = None,
    module: str | None = None,
) -> bool:
    """Guarda qué bot/cuenta procesó la consulta y datos de ejecución."""
    meta = QUERY_META.get()
    if meta is None:
        return False
    if bot_username:
        meta["bot_username"] = str(bot_username)[:80]
    if account_label:
        meta["account_label"] = str(account_label)[:120]
    if account_id is not None:
        try:
            meta["account_id"] = int(account_id)
        except (TypeError, ValueError):
            pass
    if query_payload is not None:
        meta["query_payload"] = query_payload
    if result is not None:
        meta["result"] = result
    if response_raw is not None:
        meta["response_raw"] = str(response_raw)[:200_000]
    if error_code:
        meta["error_code"] = str(error_code)[:64]
        _merge_incident_error(meta, code=str(error_code)[:64])
    if error_message:
        meta["error_detalle"] = str(error_message)[:2000]
        _merge_incident_error(meta, message=str(error_message)[:2000])
    if query_status:
        meta["query_status"] = str(query_status)[:32]
    if service:
        meta["service"] = str(service)[:80]
    if module:
        meta["module"] = str(module)[:64]
    return True


def _merge_incident_error(meta: dict, **campos) -> None:
    actual = meta.get("incident_error")
    if not isinstance(actual, dict):
        actual = {}
        meta["incident_error"] = actual
    for k, v in campos.items():
        if v is not None and (not actual.get(k) or k in ("stack_trace", "exception_type")):
            actual[k] = v


def record_bot_attempt(
    *,
    bot: str,
    service: str = "telegram",
    account_id: int | None = None,
    account_label: str | None = None,
    command: str | None = None,
    duration_ms: float | int | None = None,
    outcome: str = "unknown",
    attempted: bool = True,
    responded: bool | None = None,
    response_complete: bool | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    reason_discarded: str | None = None,
    retry: bool = False,
    response_excerpt: str | None = None,
    metadata: dict | None = None,
) -> bool:
    """Anota un intento individual contra un bot/servicio en la petición actual.

    Se llama también para intentos exitosos: si la consulta final termina bien
    el registro completo se descarta y NO se guarda como incidente. Si falla,
    el incidente conserva el orden y el resultado de cada bot probado.
    """
    meta = QUERY_META.get()
    if meta is None:
        return False
    try:
        lista = meta.setdefault("bot_attempts", [])
        if len(lista) >= _MAX_BOT_ATTEMPTS:
            return False
        intento = {
            "orden": len(lista) + 1,
            "bot": str(bot or "")[:120] or None,
            "service": str(service or "telegram")[:80],
            "account_id": account_id,
            "account_label": str(account_label)[:120] if account_label else None,
            "command": str(command)[:80] if command else None,
            "duration_ms": int(duration_ms) if duration_ms is not None else None,
            "outcome": str(outcome or "unknown")[:40],
            "attempted": bool(attempted),
            "responded": responded,
            "response_complete": response_complete,
            "error_code": str(error_code)[:64] if error_code else None,
            "error_message": str(error_message)[:2000] if error_message else None,
            "reason_discarded": str(reason_discarded)[:1000] if reason_discarded else None,
            "retry": bool(retry),
            "response_excerpt": str(response_excerpt)[:600] if response_excerpt else None,
            "metadata": metadata if isinstance(metadata, dict) else None,
        }
        lista.append(intento)
        if attempted and bot:
            # El último bot que realmente atendió la consulta.
            meta["bot_username"] = str(meta.get("bot_username") or bot)[:80]
            if account_label:
                meta["account_label"] = str(account_label)[:120]
            if account_id is not None:
                try:
                    meta["account_id"] = int(account_id)
                except (TypeError, ValueError):
                    pass
        return True
    except Exception:
        return False


def attempt_outcome_for_exception(exc: BaseException) -> str:
    """Resultado factual de un intento fallido a partir de la excepción."""
    nombre = type(exc).__name__
    if nombre == "SinResultadosError":
        return "no_results"
    code = str(getattr(exc, "code", "") or "").upper()
    msg = str(exc or "")
    up = msg.upper()
    if code == "BOT_NO_RESPONSE":
        return "no_response"
    if code == "BOT_UNAVAILABLE":
        return "unavailable"
    if code == "INVALID_INPUT":
        return "invalid_input"
    if code == "PROVIDER_ERROR":
        return "provider_error"
    if code in ("UNKNOWN_ERROR", "SERVER_ERROR"):
        return "unexpected_response"
    if code == "SERVER_TIMEOUT":
        return "timeout"
    if "INVALID_INPUT" in up or "INVALID_FORMAT" in up:
        return "invalid_input"
    if "NO_FOUND_404" in up or "NO_DATA_FOUND" in up or "NO_RESULTS" in up:
        return "no_results"
    if "POR FAVOR ESPERA" in up or "ANTI-SPAM" in up or "ANTISPAM" in up:
        return "antispam"
    if ("NO RESPONDIÓ" in up or "NO RESPONDIO" in up or "TIMEOUT" in up
            or "NO DEVOLVIÓ" in up or "NO DEVOLVIO" in up or "NO RESPONDE" in up):
        return "no_response"
    if "MANTENIMIENTO" in up or "NO DISPONIBLE" in up or "OCUPADO" in up:
        return "unavailable"
    if any(k in up for k in ("CONNECTION", "CONEXIÓN", "CONEXION", "NETWORK", "AUTHKEY", "TELETHON")):
        return "connection_error"
    return "error"


def set_incident_error(
    *,
    stage: str | None = None,
    source: str | None = None,
    code: str | None = None,
    message: str | None = None,
    exception: BaseException | None = None,
    stack_trace: str | None = None,
    server_response: str | None = None,
    user_message: str | None = None,
    error_duration_ms: float | int | None = None,
) -> bool:
    """Guarda el contexto técnico del error sin duplicarlo entre capas."""
    meta = QUERY_META.get()
    if meta is None:
        return False
    try:
        campos: dict[str, Any] = {
            "stage": stage,
            "source": source,
            "code": code,
            "message": message,
            "stack_trace": stack_trace,
            "server_response": server_response,
            "user_message": user_message,
            "error_duration_ms": int(error_duration_ms) if error_duration_ms is not None else None,
        }
        if exception is not None:
            campos["exception_type"] = type(exception).__name__
            campos["exception_message"] = str(exception)
            if not stack_trace:
                campos["stack_trace"] = "".join(
                    traceback.format_exception(type(exception), exception, exception.__traceback__)
                )
        _merge_incident_error(meta, **campos)
        return True
    except Exception:
        return False


def mark_incident_cancelled(message: str | None = None) -> bool:
    meta = QUERY_META.get()
    if meta is None:
        return False
    meta["cancelled"] = True
    if message:
        _merge_incident_error(meta, message=message, stage=meta.get("stage") or "query_recovery")
    return True


def mark_incident_force(message: str | None = None) -> bool:
    """Fuerza el registro aunque el estado HTTP sea 2xx (p. ej. cancelaciones)."""
    meta = QUERY_META.get()
    if meta is None:
        return False
    meta["incident_force"] = True
    if message:
        _merge_incident_error(meta, message=message)
    return True


def registrar_reserva_credito(user_id, reserva_id) -> bool:
    """Anota la reserva de crédito de esta petición para liberarla al terminar.

    Si la consulta falla o se rechaza antes de cobrar, el middleware libera
    exactamente esta reserva. Sin esto, un fallo dejaba el crédito bloqueado
    4 minutos y otro intento con 1 crédito respondía «necesitas 1 y tienes 1».
    """
    meta = QUERY_META.get()
    if meta is None:
        return False
    try:
        meta.setdefault("credit_reservations", []).append([int(user_id), str(reserva_id)])
    except Exception:
        return False
    return True


def set_quota_meta(
    *,
    reservation: dict | None = None,
    consumed: bool = False,
    kind: str | None = None,
    remaining: int | None = None,
    limit: int | None = None,
    exempt: bool = False,
) -> bool:
    """Marca la reserva de búsqueda gratuita que el middleware debe finalizar."""
    meta = QUERY_META.get()
    if meta is None:
        return False
    if reservation is not None:
        meta["free_reservation"] = reservation
    meta["free_search_consumed"] = bool(consumed)
    if kind is not None:
        meta["free_search_kind"] = str(kind)[:24]
    if remaining is not None:
        meta["free_search_remaining"] = int(remaining)
    if limit is not None:
        meta["free_search_limit"] = int(limit)
    meta["free_search_exempt"] = bool(exempt)
    return True
