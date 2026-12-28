"""
Notificaciones administrativas por WhatsApp.

El backend NO habla con Baileys ni con WhatsApp directamente. Escribe un
evento en la tabla `alert_outbox` (PostgreSQL) y un worker lo entrega al
microservicio `whatsapp-alerts` por HTTPS autenticado. Así una caída de
WhatsApp nunca bloquea ni revierte una consulta, un pago o un cambio de
créditos. El microservicio deduplica por `event_id` y fija el destinatario
con `ADMIN_PHONE`; aquí nunca se acepta un número de destino.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

EVENTOS_VALIDOS = {
    "NEW_USER", "CONSULTATION", "SYSTEM_ERROR", "PAYMENT",
    "SUSPICIOUS_LOGIN", "CREDIT_CHANGE", "SERVER_DOWN", "ADMIN_LOGIN",
    "REPEATED_DNI", "DNI_PATTERN", "TEST_DNI_USED", "AUTO_BAN",
    "ADMIN_SECURITY_CHANGE", "TEST_MESSAGE",
    "GEO_BLOCKED",
}

_CLAVES_PROHIBIDAS = {
    "password", "password_hash", "passwd", "pwd", "token", "access_token",
    "refresh_token", "authorization", "otp", "codigo", "codigo_otp", "secret",
    "secreto", "api_key", "api_hash", "session", "session_string", "cookie",
    "recovery_code", "codigos_recuperacion", "dni", "dni_completo",
    "documento", "termino", "target", "to", "recipient",
    "phone", "numero", "admin_phone", "alerts_token",
}


def configurado() -> bool:
    return bool(
        (os.getenv("WHATSAPP_ALERTS_URL") or "").strip()
        and (os.getenv("WHATSAPP_ALERTS_TOKEN") or "").strip()
    )


def habilitado() -> bool:
    raw = (os.getenv("ALERTS_ENABLED") or "true").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _limpiar_valor(valor: Any, profundidad: int = 0):
    if profundidad > 3:
        return None
    if isinstance(valor, dict):
        limpio = {}
        for k, v in valor.items():
            key = str(k)
            if key.strip().lower() in _CLAVES_PROHIBIDAS:
                continue
            # Una clave `dni_masked` o `documento_enmascarado` sí es segura.
            if key.strip().lower().endswith("_masked") or "enmascarad" in key.lower():
                # Un campo enmascarado ausente no debe convertirse en el
                # texto literal "None" y aparecer así en WhatsApp.
                if v is None or (isinstance(v, str) and not v.strip()):
                    continue
                limpio[key] = str(v)[:80]
                continue
            v2 = _limpiar_valor(v, profundidad + 1)
            if v2 is not None:
                limpio[key] = v2
        return limpio
    if isinstance(valor, (list, tuple)):
        return [_limpiar_valor(v, profundidad + 1) for v in list(valor)[:20]]
    if isinstance(valor, (str, int, float, bool)) or valor is None:
        if isinstance(valor, str):
            return valor[:500]
        return valor
    return str(valor)[:120]


def sanear_payload(payload: dict | None) -> dict:
    return _limpiar_valor(payload or {}) or {}


async def emit(db, event_type: str, payload: dict | None = None,
               event_id: str | None = None, occurred_at: str | None = None) -> dict:
    """Encola una alerta. Nunca lanza: WhatsApp no debe romper la operación."""
    try:
        if event_type not in EVENTOS_VALIDOS:
            logger.warning("[ALERTAS] evento no permitido: %s", event_type)
            return {"encolado": False, "error": "evento_no_permitido"}
        if not habilitado():
            return {"encolado": False, "motivo": "deshabilitado"}
        if not configurado():
            logger.info("[ALERTAS] servicio no configurado; evento %s no encolado", event_type)
            return {"encolado": False, "motivo": "no_configurado"}
        datos = sanear_payload(payload)
        return await db.enqueue_alert(event_type, datos, event_id=event_id,
                                      occurred_at=occurred_at)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[ALERTAS] no se pudo encolar %s: %s", event_type, exc)
        return {"encolado": False, "error": "fallo_cola"}


async def _post_notify(event_id: str, event_type: str, payload: dict,
                       occurred_at: str | None = None) -> tuple[bool, str, bool]:
    """Devuelve (ok, detalle, reintentable)."""
    base = (os.getenv("WHATSAPP_ALERTS_URL") or "").strip().rstrip("/")
    token = (os.getenv("WHATSAPP_ALERTS_TOKEN") or "").strip()
    if not base or not token:
        return False, "Servicio de alertas no configurado", True
    body = {
        "event_id": event_id,
        "event": event_type,
        "payload": sanear_payload(payload),
        "occurred_at": occurred_at or datetime.now(timezone.utc).isoformat(),
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(
                f"{base}/notify", json=body,
                headers={"Authorization": f"Bearer {token}"},
            )
        if 200 <= r.status_code < 300:
            return True, "", False
        detalle = f"HTTP {r.status_code}"
        reintentable = r.status_code >= 500 or r.status_code == 429
        return False, detalle, reintentable
    except Exception as exc:  # noqa: BLE001
        return False, type(exc).__name__, True


async def process_alert_outbox(db, limit: int = 10) -> int:
    if not configurado() or not habilitado():
        return 0
    filas = await db.claim_pending_alerts(limit=limit)
    enviados = 0
    try:
        max_por_minuto = max(1, int(os.getenv("ALERT_MAX_PER_MINUTE", "60")))
    except ValueError:
        max_por_minuto = 60
    pausa = 60.0 / max_por_minuto if len(filas) > 1 else 0.0
    for i, fila in enumerate(filas):
        if i and pausa:
            await asyncio.sleep(pausa)
        payload = fila.get("payload") or {}
        if isinstance(payload, str):
            try:
                import json
                payload = json.loads(payload)
            except Exception:
                payload = {}
        ok, detalle, reintentable = await _post_notify(
            fila["event_id"], fila["event_type"], payload,
            occurred_at=(fila.get("occurred_at").isoformat()
                         if fila.get("occurred_at") and hasattr(fila.get("occurred_at"), "isoformat")
                         else fila.get("occurred_at")),
        )
        if ok:
            await db.mark_alert_sent(fila["id"])
            enviados += 1
        else:
            try:
                attempts = int(fila.get("attempts") or 1)
            except (TypeError, ValueError):
                attempts = 1
            await db.mark_alert_failed(
                fila["id"], detalle, attempts,
                max_attempts=8 if reintentable else 1,
            )
            logger.warning(
                "[ALERTAS] fallo al entregar id=%s evento=%s intento=%s: %s",
                fila.get("id"), fila.get("event_type"), attempts, detalle,
            )
    return enviados


async def alert_outbox_worker(db, stop_event=None):
    while True:
        try:
            await process_alert_outbox(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("[ALERTAS] fallo del worker de alertas")
        try:
            try:
                intervalo = float(os.getenv("ALERT_WORKER_INTERVAL_SECONDS", "5"))
            except ValueError:
                intervalo = 5.0
            if stop_event is not None:
                await asyncio.wait_for(stop_event.wait(), timeout=max(1.0, intervalo))
                break
            await asyncio.sleep(max(1.0, intervalo))
        except asyncio.TimeoutError:
            continue
        except asyncio.CancelledError:
            raise


async def llamar_servicio(method: str, path: str, timeout: float = 10.0):
    """Llamada autenticada al microservicio para el panel (estado/QR/prueba)."""
    if not configurado():
        return {"ok": False, "error": "Servicio de alertas no configurado"}
    base = (os.getenv("WHATSAPP_ALERTS_URL") or "").strip().rstrip("/")
    token = (os.getenv("WHATSAPP_ALERTS_TOKEN") or "").strip()
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.request(
                method, f"{base}{path}",
                headers={"Authorization": f"Bearer {token}"},
            )
        try:
            data = r.json()
        except Exception:
            data = {}
        return {"ok": 200 <= r.status_code < 300, "status": r.status_code, "data": data}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": type(exc).__name__}
