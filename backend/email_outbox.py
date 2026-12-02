"""Worker de la cola de correos transaccionales.

La compra y el aviso al administrador son operaciones separadas. Si Brevo o
SMTP fallan, la compra sigue siendo válida y el correo se reintenta desde
PostgreSQL sin duplicar el aviso de una misma solicitud.
"""
import asyncio
import json
import logging

from email_utils import (
    send_purchase_admin_notification,
    send_purchase_rejected_email,
)

logger = logging.getLogger(__name__)


def _payload(fila):
    datos = fila.get('payload') or {}
    if isinstance(datos, str):
        try:
            return json.loads(datos)
        except Exception:
            return {}
    return datos


async def process_email_outbox(db, limit=10):
    """Procesa un lote y devuelve cuántos correos se enviaron."""
    filas = await db.claim_pending_emails(limit=limit)
    enviados = 0
    for fila in filas:
        event_type = fila.get('event_type')
        payload = _payload(fila)
        ok = False
        detalle = 'Tipo de correo no reconocido'
        try:
            if event_type == 'purchase_admin':
                ok, detalle = await send_purchase_admin_notification(
                    fila['recipient'], payload
                )
            elif event_type == 'purchase_rejected':
                ok = await send_purchase_rejected_email(
                    to_email=payload.get('to_email') or fila['recipient'],
                    plan_name=payload.get('plan_label', 'Paquete'),
                    amount_soles=payload.get('amount_soles', '0.00'),
                    reason=payload.get('reason', 'No especificado'),
                )
                detalle = 'ok' if ok else 'El proveedor rechazó el envío'
            else:
                ok = False
        except Exception as exc:
            detalle = str(exc)
            logger.exception('Error inesperado procesando outbox id=%s', fila.get('id'))

        attempts = int(fila.get('attempts') or 1)
        if ok:
            await db.mark_email_sent(fila['id'])
            enviados += 1
        else:
            await db.mark_email_failed(fila['id'], detalle, attempts)
            logger.warning(
                'Correo id=%s (%s) no enviado en intento %s: %s',
                fila.get('id'), event_type, attempts, detalle[:300]
            )
    return enviados


async def email_outbox_worker(db, stop_event=None):
    """Bucle de reintento; se detiene limpiamente al apagar la app."""
    # Un primer barrido al arrancar recupera correos pendientes de un reinicio.
    while True:
        try:
            await process_email_outbox(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception('Fallo el worker de correos')
        try:
            if stop_event is not None:
                await asyncio.wait_for(stop_event.wait(), timeout=30)
                break
            await asyncio.sleep(30)
        except asyncio.TimeoutError:
            continue
        except asyncio.CancelledError:
            raise
