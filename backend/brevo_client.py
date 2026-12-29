"""
Envío de correo por Brevo (API REST v3).

Por qué Brevo
-------------
Gmail SMTP limita a ~500 destinatarios/día y puede suspender la cuenta al
pasarse. Además Render bloquea los puertos SMTP (25/465/587), así que las
campañas solo funcionaban con el PC encendido.

Brevo permite 300 correos/día gratis y su API va por HTTPS (puerto 443), así
que funciona igual en local y en Render.

Cómo se comporta
----------------
- Si `BREVO_API_KEY` está configurada, se usa la API.
- Si no, se cae al SMTP de siempre: el proyecto sigue funcionando sin Brevo.
"""
from __future__ import annotations

import logging
import os

import httpx

logger = logging.getLogger(__name__)

API_URL = "https://api.brevo.com/v3/smtp/email"

# Remitente por defecto. Debe ser un email verificado en Brevo (Settings →
# Senders, domains, IPs). Si no está verificado, Brevo rechaza el envío con 400.
REMITENTE_DEFECTO = "Bot DNI <isaacvillegas922@gmail.com>"


def api_key() -> str | None:
    return os.getenv("BREVO_API_KEY") or None


def brevo_configurado() -> bool:
    return api_key() is not None


def enviar(
    destinatario: str,
    asunto: str,
    html: str,
    remitente: str | None = None,
    responder_a: str | None = None,
    etiquetas: list[str] | None = None,
    texto: str | None = None,
) -> tuple[bool, str]:
    """
    Envía un correo por la API de Brevo.

    Returns:
        (exito, detalle). `detalle` es el id del mensaje si fue bien, o el
        motivo del fallo.

    Es síncrona a propósito: se llama desde `asyncio.to_thread` o desde los
    scripts de campaña, donde el bucle no aporta nada.
    """
    clave = api_key()
    if not clave:
        return False, "BREVO_API_KEY no configurada"

    cuerpo = {
        "sender": {"name": _nombre(remitente), "email": _correo(remitente)},
        "to": [{"email": destinatario}],
        # str(): el asunto puede llegar como email.header.Header, que no es
        # serializable a JSON y hacía fallar el envío.
        "subject": str(asunto),
        "htmlContent": html,
    }
    if texto:
        cuerpo["textContent"] = texto
    if responder_a:
        cuerpo["replyTo"] = {"email": responder_a}
    if etiquetas:
        cuerpo["tags"] = etiquetas

    try:
        with httpx.Client(timeout=30.0) as cliente:
            resp = cliente.post(
                API_URL,
                headers={
                    "api-key": clave,
                    "content-type": "application/json",
                    "accept": "application/json",
                },
                json=cuerpo,
            )
    except Exception as e:
        return False, f"Error de red: {e}"

    if resp.status_code in (200, 201, 202):
        try:
            return True, resp.json().get("messageId", "ok")
        except Exception:
            return True, "ok"

    # Brevo devuelve {code, message} en los errores.
    try:
        detalle = resp.json().get("message", resp.text[:200])
    except Exception:
        detalle = resp.text[:200]
    return False, f"{resp.status_code}: {detalle}"


def _nombre(remitente: str | None) -> str:
    if remitente and "<" in remitente:
        return remitente.split("<")[0].strip().strip('"') or "Bot DNI"
    return "Bot DNI"


def _correo(remitente: str | None) -> str:
    if remitente:
        if "<" in remitente:
            return remitente.split("<")[1].split(">")[0].strip()
        if "@" in remitente:
            return remitente.strip()
    # Se toma del remitente por defecto o del SMTP_USER configurado.
    return _correo(REMITENTE_DEFECTO) if remitente is None else (
        os.getenv("SMTP_USER") or _correo(REMITENTE_DEFECTO)
    )
