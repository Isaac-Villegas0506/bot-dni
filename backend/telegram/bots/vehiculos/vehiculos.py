"""
telegram/bots/vehiculos_bot.py
───────────────────────────────
Consulta de récord vehicular — extraído de BotClient.query_record()
"""
from __future__ import annotations
import asyncio
import re
import time
import uuid
from pathlib import Path
from telegram.exceptions import SinResultadosError
from telegram.guards import is_sin_resultados
from config.bots import FREE_BOTS
from query_context import (
    attempt_outcome_for_exception,
    record_bot_attempt,
    set_execution_meta,
)
from telegram.accounts import account_manager
from telegram.free_pairs import (
    construir_pares,
    espera_pareja,
    marcar_pareja,
    par_disponible,
    reservar_pareja,
    soltar_pareja,
)

TARGET_BOT = FREE_BOTS[0]


def _segundos(texto: str):
    m = re.search(r"(\d+(?:\.\d+)?)s", texto or "")
    if not m:
        return None
    try:
        return max(1, int(float(m.group(1))))
    except ValueError:
        return None


async def _consultar_en(bot: str, client, target: str, static_base_dir: Path) -> dict:
    """Una consulta completa de récord vehicular con una cuenta concreta."""
    try:
        bot_entity = await client.get_entity(bot)
        target_bot_id = bot_entity.id
    except Exception:
        target_bot_id = 0

    print(f"🚗 Enviando /record {target} al bot {bot}...")
    sent_msg = await client.send_message(bot, f"/record {target}")
    await asyncio.sleep(2)

    received_parts: dict[int, str] = {}
    seen_ids: set[int] = set()
    total_parts = None
    file_path_rel = None

    for attempt in range(12):
        print(f"🔄 record intento {attempt+1}/12...")
        async for message in client.iter_messages(bot, limit=100, min_id=sent_msg.id, reverse=True):
            if message.id in seen_ids:
                continue
            if target_bot_id and message.sender_id != target_bot_id:
                continue
            text = message.text or ""
            if not text:
                continue
            seen_ids.add(message.id)
            text_upper = text.upper()

            # Anti-spam
            if "ANTI-SPAM" in text_upper or "debes esperar" in text.lower():
                wait_time = 15
                try:
                    m = re.search(r"(\d+(?:\.\d+)?)s", text)
                    if m:
                        wait_time = float(m.group(1)) + 2
                except Exception:
                    pass
                print(f"⚠️ Anti-spam record: esperando {wait_time:.0f}s...")
                await asyncio.sleep(wait_time)
                sent_msg = await client.send_message(bot, f"/record {target}")
                await asyncio.sleep(5)
                seen_ids.clear()
                break

            if is_sin_resultados(text):
                raise SinResultadosError(text)

            if any(k in text.lower() for k in ["procesando", "buscando", "cargando", "analizando", "espere", "moment"]):
                continue

            is_valid = "RECORD" in text_upper or "INFRACCIONES" in text_upper or "SANCIONES" in text_upper
            if not is_valid:
                raise Exception("UNKNOWN_RESPONSE: No se encontraron datos.")

            pm = re.search(r"(\d+)\s*/\s*(\d+)", text)
            if pm:
                part_num    = int(pm.group(1))
                total_parts = int(pm.group(2))
            else:
                part_num    = 1
                total_parts = 1
            received_parts[part_num] = text

            # Descargar PDF si existe
            if message.media:
                files_dir = static_base_dir / "files"
                files_dir.mkdir(parents=True, exist_ok=True)
                # PRIVACIDAD: nombre no adivinable (antes incluía la placa/DNI).
                filename = f"RECORD_{uuid.uuid4().hex}.pdf"
                abs_path = files_dir / filename
                await message.download_media(file=abs_path)
                file_path_rel = f"files/{filename}"

        if total_parts is not None and len(received_parts) >= total_parts:
            break
        await asyncio.sleep(1.5)

    if not received_parts:
        raise Exception("UNKNOWN_RESPONSE: No se encontraron datos.")

    combined = "\n\n".join(received_parts[k] for k in sorted(received_parts))
    return {"raw_text": combined, "file_path": file_path_rel}


async def query_record(clients, target: str, static_base_dir: Path, bot_pool=None) -> dict:
    """
    Consulta récord vehicular usando /record en el bot gratuito.

    Reserva una pareja (bot, cuenta) para que dos consultas simultáneas usen
    cuentas distintas del mismo bot.
    """
    if not clients:
        raise Exception("No hay ninguna cuenta de Telegram habilitada para consultas gratuitas.")

    resolver = clients if callable(clients) else (lambda _bot: list(clients or []))
    pares = construir_pares([TARGET_BOT], resolver)
    if not pares:
        raise Exception("No hay cuentas de Telegram disponibles para récord vehicular.")

    last_err = None
    en_espera: list[tuple[str, object]] = []
    intentados = 0

    for bot, client in pares:
        if not par_disponible(bot_pool, bot, client):
            en_espera.append((bot, client))
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(client),
                account_label=account_manager.label_of(client),
                outcome="skipped", attempted=False,
                reason_discarded="bot ocupado o en espera; no se contactó",
            )
            continue
        if not reservar_pareja(bot_pool, bot, client):
            en_espera.append((bot, client))
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(client),
                account_label=account_manager.label_of(client),
                outcome="skipped", attempted=False,
                reason_discarded="no se pudo reservar la combinación bot/cuenta",
            )
            continue

        marcado = False
        intentados += 1
        inicio_intento = time.monotonic()
        try:
            set_execution_meta(
                bot_username=bot,
                account_label=account_manager.label_of(client),
                account_id=account_manager.id_of(client),
            )
            result = await _consultar_en(bot, client, target, static_base_dir)
            marcar_pareja(bot_pool, bot, client, "success")
            marcado = True
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(client),
                account_label=account_manager.label_of(client),
                duration_ms=(time.monotonic() - inicio_intento) * 1000,
                outcome="success", attempted=True, responded=True, response_complete=True,
            )
            return result
        except SinResultadosError as e:
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(client),
                account_label=account_manager.label_of(client),
                duration_ms=(time.monotonic() - inicio_intento) * 1000,
                outcome="no_results", attempted=True, responded=True,
                response_complete=True, error_message=str(e),
            )
            marcar_pareja(bot_pool, bot, client, "sin_resultados")
            marcado = True
            raise
        except Exception as e:
            msg = str(e)
            last_err = msg
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(client),
                account_label=account_manager.label_of(client),
                duration_ms=(time.monotonic() - inicio_intento) * 1000,
                outcome=attempt_outcome_for_exception(e), attempted=True,
                response_complete=False, error_code=type(e).__name__,
                error_message=msg, reason_discarded=msg,
            )
            if "POR FAVOR ESPERA" in msg or "ANTI-SPAM" in msg:
                marcar_pareja(
                    bot_pool, bot, client, "antispam",
                    error=msg, segundos=_segundos(msg),
                )
            else:
                marcar_pareja(bot_pool, bot, client, "error", error=msg)
            marcado = True
            continue
        finally:
            if not marcado:
                soltar_pareja(bot_pool, bot, client)

    if intentados == 0 and en_espera:
        esperas = [espera_pareja(bot_pool, b, c) for b, c in en_espera]
        espera = min([x for x in esperas if x > 0] or [60])
        raise Exception(
            f"El servicio de récord vehicular está ocupado. Vuelve a intentarlo en {espera} segundos."
        )
    raise Exception(last_err or "No se pudo completar la consulta de récord vehicular.")
