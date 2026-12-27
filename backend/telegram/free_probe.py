"""
Sondeo administrativo de bots gratuitos.

Envía un comando a un bot y registra durante N segundos todos los mensajes
nuevos, editados y borrados. Sirve para ver el ciclo real del bot (mensajes de
estado que cambian y se borran, y la respuesta final con datos + foto) antes de
ajustar el parser de producción.
"""

from __future__ import annotations

import asyncio
import time

_LOCK = asyncio.Lock()


def _snapshot(msg) -> dict:
    archivo = getattr(msg, "file", None)
    botones = []
    for fila in (msg.buttons or []):
        for b in fila:
            botones.append({"texto": getattr(b, "text", None), "data": getattr(b, "data", None) if not isinstance(getattr(b, "data", None), bytes) else getattr(b, "data").decode("utf-8", "replace")})
    return {
        "id": msg.id,
        "texto": msg.text or "",
        "editado": msg.edit_date.isoformat() if getattr(msg, "edit_date", None) else None,
        "tipo": "foto" if msg.photo else "documento" if msg.document else "texto",
        "archivo": getattr(archivo, "name", None),
        "mime": getattr(archivo, "mime_type", None),
        "botones": botones,
    }


async def probe_messages(client, bot_username: str, text: str, duration: float = 60.0) -> dict:
    if not text.startswith("/"):
        raise ValueError("El texto debe ser un comando que empiece por '/'.")
    async with _LOCK:
        prior = await client.get_messages(bot_username, limit=1)
        baseline = prior[0].id if prior else 0
        sent = await client.send_message(bot_username, text)
        inicio = time.monotonic()
        conocido: dict[int, dict] = {}
        eventos: list[dict] = []
        while time.monotonic() - inicio < duration:
            mensajes = await client.get_messages(bot_username, limit=60)
            actual: dict[int, dict] = {}
            for m in mensajes:
                if m.id <= baseline:
                    continue
                snap = _snapshot(m)
                actual[m.id] = snap
                if m.id not in conocido:
                    eventos.append({"evento": "nuevo", "t": round(time.monotonic() - inicio, 1), **snap})
                elif conocido[m.id] != snap:
                    eventos.append({
                        "evento": "editado",
                        "t": round(time.monotonic() - inicio, 1),
                        "anterior": conocido[m.id],
                        **snap,
                    })
            for mid, snap in list(conocido.items()):
                if mid not in actual:
                    eventos.append({
                        "evento": "borrado",
                        "t": round(time.monotonic() - inicio, 1),
                        **snap,
                    })
            conocido = actual
            await asyncio.sleep(0.6)
        return {
            "bot": bot_username,
            "sent_id": sent.id,
            "baseline": baseline,
            "duration": duration,
            "eventos": eventos,
            "final": list(conocido.values()),
        }
