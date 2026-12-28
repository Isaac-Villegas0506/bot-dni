"""Cliente del servicio de promociones en Google Apps Script (MailApp).

El envío de promociones lo hace la web app de ``backend/apps_script``: corre en
Google con la cuenta PromosInfodni@gmail.com y usa MailApp. No hay SMTP ni
contraseña de aplicación en ninguna parte, y el backend de Render no necesita
salir a los puertos 25/465/587 (que bloquea el plan gratuito).

Contrato
--------
``EMAIL_SERVICE_URL`` es la URL ``/exec`` de la implementación.
``EMAIL_SERVICE_TOKEN`` es el mismo valor que la propiedad ``SHARED_TOKEN``
del proyecto Apps Script.

Cada POST firma la petición:

    X-Infodni-Token: <token>
    X-Infodni-Ts:    <epoch en segundos>
    X-Infodni-Sign:  HMAC-SHA256(token + "\\n" + ts, clave=token)

Apps Script siempre responde HTTP 200; el resultado real va en el cuerpo
(``ok`` / ``clase``). Una respuesta que no sea JSON se trata como fallo de red.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)

TIMEOUT_SEGUNDOS = 120   # hasta 6 min por ejecución; un lote corto tarda menos


def url_servicio() -> str:
    """URL ``/exec`` de la web app (sin barra final)."""
    return (os.getenv("EMAIL_SERVICE_URL") or "").strip().rstrip("/")


def disponible() -> bool:
    """True si el envío va por Apps Script (no hay SMTP directo)."""
    return bool(url_servicio() and (os.getenv("EMAIL_SERVICE_TOKEN") or "").strip())


def _token() -> str:
    token = (os.getenv("EMAIL_SERVICE_TOKEN") or "").strip()
    if not token:
        raise RuntimeError(
            "EMAIL_SERVICE_URL está definido pero falta EMAIL_SERVICE_TOKEN."
        )
    return token


def _firma(token: str, ts: str) -> str:
    return hmac.new(
        token.encode("utf-8"), f"{token}\n{ts}".encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _auth_firmada() -> dict[str, str]:
    """Bloque de autenticación que viaja DENTRO del cuerpo JSON.

    Apps Script no expone las cabeceras HTTP en doPost(e) (solo postData,
    parameter y pathInfo), así que la firma va en `auth: {token, ts, sign}`.
    """
    token = _token()
    ts = str(int(time.time()))
    return {
        "token": token,
        "ts": ts,
        "sign": _firma(token, ts),
    }


def estado() -> dict[str, Any]:
    """GET a la web app: cupo restante y diagnóstico, sin secretos ni envíos."""
    base = url_servicio()
    if not base:
        return {"ok": False, "disponible": False,
                "mensaje": "EMAIL_SERVICE_URL no configurado"}
    try:
        res = requests.get(base, timeout=30, allow_redirects=True)
        datos = res.json()
        return {"ok": True, "disponible": True, **datos}
    except Exception as exc:  # noqa: BLE001
        logger.warning("No se pudo consultar el servicio de promociones: %s", exc)
        return {"ok": False, "disponible": False, "mensaje": str(exc)[:200]}


def _interpretar(datos: dict) -> dict:
    """Normaliza la respuesta del web app al contrato del motor."""
    if datos.get("ok"):
        return {"ok": True}
    return {
        "ok": False,
        "clase": datos.get("clase") or "transitorio",
        "mensaje": datos.get("mensaje") or "El servicio de promociones rechazó el envío.",
    }


def enviar(destinatario: str, asunto: str, html: str,
           unsubscribe_url: str | None = None) -> dict:
    """Envía UN correo por la web app. Devuelve ``{"ok": True}`` o el fallo clasificado."""
    base = url_servicio()
    if not base:
        raise RuntimeError("EMAIL_SERVICE_URL no configurado")
    cuerpo = {
        "auth": _auth_firmada(),
        "correos": [{
            "to": destinatario,
            "subject": asunto,
            "html": html,
            "unsubscribe_url": unsubscribe_url,
        }]
    }
    try:
        res = requests.post(
            base, json=cuerpo, timeout=TIMEOUT_SEGUNDOS, allow_redirects=True,
        )
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Servicio de promociones inaccesible: {exc}") from exc

    try:
        datos = res.json()
    except ValueError:
        # Redirección a la pantalla de acceso de Google o HTML de error.
        raise RuntimeError(
            "El servicio de promociones no devolvió JSON (revisa que la web app "
            "esté implementada con acceso «Cualquier usuario»)."
        )

    resultados = datos.get("resultados")
    if isinstance(resultados, list) and resultados:
        uno = resultados[0]
        if uno.get("ok"):
            return {"ok": True}
        return {
            "ok": False,
            "clase": uno.get("clase") or "transitorio",
            "mensaje": uno.get("mensaje") or "Fallo enviando el correo.",
        }
    return _interpretar(datos)
