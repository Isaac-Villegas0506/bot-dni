"""Servicio local de envío de promociones (Gmail SMTP + contraseña de aplicación).

Por qué existe
--------------
Render bloquea la salida SMTP en el plan gratuito (puertos 25, 465 y 587), así que
el backend alojado allí no puede hablar con smtp.gmail.com. Este proceso corre en
la máquina del administrador, donde Gmail sí es alcanzable, y expone un endpoint
protegido por token que el backend llama por HTTPS/HTTP en la red local.

Arranque
--------
    set GMAIL_EMAIL=PromosInfodni@gmail.com
    set GMAIL_APP_PASSWORD=xxxxxxxxxxxxxxxx
    set EMAIL_SERVICE_TOKEN=<token largo aleatorio>
    python backend/email_worker_service.py            # escucha en 127.0.0.1:8100

Endpoints (todos salvo /health exigen la cabecera X-Service-Token)
-----------------------------------------------------------------
    GET  /health                 -> {"ok": true, "remitente": "...", "configurado": bool}
    POST /send                   -> envía UN correo de promoción
         body {"to", "subject", "html", "unsubscribe_url"}
    POST /send-batch             -> envía una lista (mismo contrato) y devuelve un
         resultado por destinatario, para que el worker clasifique rebotes.

Seguridad
---------
- Las credenciales de Gmail viven SOLO en el entorno de este proceso: nunca se
  devuelven en respuestas ni se escriben en logs.
- La comparación del token es en tiempo constante (hmac.compare_digest).
- El proceso escucha únicamente en 127.0.0.1 salvo que se pida otro host.
"""
from __future__ import annotations

import logging
import os
import secrets
import smtplib
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from email_utils import (
    EmailMarketingConfigError,
    construir_mensaje_marketing,
    enviar_marketing_sync,
    gmail_marketing_config,
    clasificar_error_smtp,
)

logger = logging.getLogger("email_worker_service")

app = FastAPI(title="Info DNI · servicio de envío de promociones", docs_url=None, redoc_url=None)


def _token_esperado() -> str:
    return (os.getenv("EMAIL_SERVICE_TOKEN") or "").strip()


def _autorizar(token_recibido: str | None) -> None:
    esperado = _token_esperado()
    if not esperado:
        raise HTTPException(503, "EMAIL_SERVICE_TOKEN no configurado en el servicio de envío.")
    if not token_recibido or not secrets.compare_digest(str(token_recibido), esperado):
        logger.warning("Petición rechazada: token del servicio inválido.")
        raise HTTPException(401, "Token de servicio inválido.")


class Correo(BaseModel):
    to: str
    subject: str
    html: str
    unsubscribe_url: str | None = None


@app.get("/health")
async def health() -> dict[str, Any]:
    """Diagnóstico sin secretos: solo dice si Gmail está configurado."""
    cfg = gmail_marketing_config()
    return {
        "ok": True,
        "configurado": bool(cfg.get("configurado")),
        "remitente": cfg.get("email"),
        "errores": cfg.get("errores") or [],
    }


@app.post("/send")
async def send(correo: Correo, x_service_token: str | None = Header(default=None)) -> dict[str, Any]:
    """Envía un correo de promoción. Devuelve ok/error sin exponer secretos."""
    _autorizar(x_service_token)
    try:
        msg = construir_mensaje_marketing(
            destinatario=correo.to,
            asunto=correo.subject,
            html=correo.html,
            unsubscribe_url=correo.unsubscribe_url,
        )
        enviar_marketing_sync(msg)
    except EmailMarketingConfigError as exc:
        logger.error("Configuración de Gmail incompleta: %s", exc)
        return {"ok": False, "clase": "config", "mensaje": str(exc)[:300]}
    except ValueError as exc:
        return {"ok": False, "clase": "config", "mensaje": str(exc)[:300]}
    except Exception as exc:  # noqa: BLE001
        clase = clasificar_error_smtp(exc)
        logger.error("Fallo SMTP (%s, código %s)", clase["tipo"], clase["codigo"])
        return {
            "ok": False,
            "clase": clase["tipo"],
            "codigo": clase["codigo"],
            "mensaje": clase["mensaje"][:300],
            "retry_after": clase.get("retry_after"),
        }
    return {"ok": True}


@app.post("/send-batch")
async def send_batch(correos: list[Correo], x_service_token: str | None = Header(default=None)) -> dict[str, Any]:
    """Envía un lote pequeño y devuelve un resultado por destinatario."""
    _autorizar(x_service_token)
    if len(correos) > 50:
        raise HTTPException(413, "Máximo 50 correos por lote.")
    resultados = []
    for correo in correos:
        resultado = await send(correo, x_service_token)
        resultados.append({"to": correo.to, **resultado})
        # Pausa corta entre correos del mismo lote (Gmail penaliza ráfagas).
        import asyncio
        await asyncio.sleep(0.5)
    return {"ok": True, "resultados": resultados}


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    host = os.getenv("EMAIL_SERVICE_HOST", "127.0.0.1")
    port = int(os.getenv("EMAIL_SERVICE_PORT", "8100"))
    if host not in ("127.0.0.1", "localhost", "0.0.0.0.0"):
        logger.warning("Escuchando en %s: limita el acceso con firewall.", host)
    uvicorn.run(app, host=host, port=port)
