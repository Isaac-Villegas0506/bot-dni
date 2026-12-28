"""Cliente del servicio local de envío de promociones (email_worker_service.py).

El backend alojado en Render (plan gratuito) no puede abrir conexiones SMTP:
Render bloquea los puertos 25, 465 y 587 en el plan free. Cuando
``EMAIL_SERVICE_URL`` está definido, el envío de campañas se delega por HTTP a
ese servicio, que corre en la máquina del administrador con Gmail accesible.

Si ``EMAIL_SERVICE_URL`` no está definido, ``disponible()`` devuelve False y el
motor sigue enviando directo por SMTP (funciona en local o en un host con SMTP
permitido). No hay secretos en el cliente: el token viaja en la cabecera
``X-Service-Token`` y nunca se registra.
"""
from __future__ import annotations

import logging
import os
from typing import Any

import requests

logger = logging.getLogger(__name__)

TIMEOUT_SEGUNDOS = 45


def url_base() -> str:
    return (os.getenv("EMAIL_SERVICE_URL") or "").strip().rstrip("/")


def disponible() -> bool:
    return bool(url_base())


def _headers() -> dict[str, str]:
    token = (os.getenv("EMAIL_SERVICE_TOKEN") or "").strip()
    if not token:
        raise RuntimeError(
            "EMAIL_SERVICE_URL está definido pero falta EMAIL_SERVICE_TOKEN."
        )
    return {"X-Service-Token": token, "Content-Type": "application/json"}


def estado() -> dict[str, Any]:
    """Consulta /health del servicio (sin secretos)."""
    base = url_base()
    if not base:
        return {"ok": False, "disponible": False, "mensaje": "EMAIL_SERVICE_URL no configurado"}
    try:
        res = requests.get(f"{base}/health", timeout=10)
        res.raise_for_status()
        datos = res.json()
        return {"ok": True, "disponible": True, **datos}
    except Exception as exc:  # noqa: BLE001
        logger.warning("No se pudo consultar el servicio de envío: %s", exc)
        return {"ok": False, "disponible": False, "mensaje": str(exc)[:200]}


def enviar(destinatario: str, asunto: str, html: str, unsubscribe_url: str | None = None) -> dict:
    """Envía UN correo de promoción a través del servicio local.

    Devuelve la respuesta del servicio: ``{"ok": True}`` o
    ``{"ok": False, "clase", "codigo", "mensaje", "retry_after"}``. Lanza
    RuntimeError si el servicio no responde, para que el worker lo trate como
    fallo transitorio.
    """
    base = url_base()
    if not base:
        raise RuntimeError("EMAIL_SERVICE_URL no configurado")
    try:
        res = requests.post(
            f"{base}/send",
            json={
                "to": destinatario,
                "subject": asunto,
                "html": html,
                "unsubscribe_url": unsubscribe_url,
            },
            headers=_headers(),
            timeout=TIMEOUT_SEGUNDOS,
        )
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Servicio de envío inaccesible: {exc}") from exc

    if res.status_code == 401:
        raise RuntimeError("El servicio de envío rechazó el token (EMAIL_SERVICE_TOKEN).")
    if res.status_code >= 500:
        raise RuntimeError(f"Servicio de envío con error {res.status_code}.")
    return res.json()
