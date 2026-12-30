"""Contexto por petición para el historial detallado y las alertas.

Los endpoints y el cliente de Telegram aportan metadatos sobre la consulta
(tipo, dato buscado, bot, cuenta, resultado de la reserva gratuita) sin tener
que conocer el middleware ni la base de datos. `QueryHistoryMiddleware` lee
este diccionario al terminar la petición para guardar el historial y emitir la
alerta de WhatsApp.
"""
from __future__ import annotations

import contextvars
from typing import Any

QUERY_META: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "query_meta", default=None
)


def current_meta() -> dict | None:
    return QUERY_META.get()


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
    if error_message:
        meta["error_detalle"] = str(error_message)[:2000]
    if query_status:
        meta["query_status"] = str(query_status)[:32]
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
