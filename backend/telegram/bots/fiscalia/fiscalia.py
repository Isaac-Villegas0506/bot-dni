"""
telegram/bots/fiscalia_bot.py
─────────────────────────────
Consultas de Fiscalía — extraído de BotClient.query_fiscalia_bot()

Tipos soportados: fiscalia_dni, fiscalia_ruc, fiscalia_nombre, caso_fiscal
"""
from __future__ import annotations
import asyncio
import re
import time
from pathlib import Path
from telegram.exceptions import SinResultadosError
from telegram.guards import is_sin_resultados
from config.bots import FISCALIA_BOT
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


_OPTION_MAP = {
    "fiscalia_dni":    ("/fiscaliapdf", "FISCALIAPDF"),
    "fiscalia_ruc":    ("/fisruc",   "FISRUC"),
    "fiscalia_nombre": ("/fisnmpdf", "FISNMPDF"),
    "caso_fiscal":     ("/fiscasopdf", "FISCASOPDF"),
}

_TEXT_MARKERS = {
    "fiscalia_dni":    "FISCALÍA PDF DNI",
    "fiscalia_ruc":    "FISCALÍA PDF RUC",
    "fiscalia_nombre": "FISCALÍA PDF NOMBRES",
    "caso_fiscal":     "FISCALÍA CASO PDF",
}


def _segundos(texto: str):
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*s", texto or "", re.IGNORECASE)
    if not m:
        return None
    try:
        return max(1, int(float(m.group(1).replace(",", "."))))
    except ValueError:
        return None


async def _consultar_en(
    bot: str,
    client,
    target: str,
    option_type: str,
    static_base_dir: Path,
) -> dict:
    """Una consulta completa de Fiscalía usando una cuenta concreta."""
    cmd_prefix, pdf_prefix = _OPTION_MAP[option_type]
    cmd = f"{cmd_prefix} {target}"

    # Obtener ID del bot para filtrar mensajes
    try:
        bot_entity = await client.get_entity(bot)
        target_bot_id = bot_entity.id
    except Exception:
        target_bot_id = 0

    print(f"⚖️ Enviando {cmd} al bot...")
    sent_msg = await client.send_message(bot, cmd)
    await asyncio.sleep(3)

    found_pdf = None
    found_text = None

    for attempt in range(15):
        print(f"🔄 Polling Fiscalía intento {attempt + 1}/15...")
        async for message in client.iter_messages(
            bot, limit=100, min_id=sent_msg.id, reverse=True
        ):
            if target_bot_id and message.sender_id != target_bot_id:
                continue

            text = message.text or ""
            if "procesando" in text.lower() or "espera" in text.lower():
                continue

            if is_sin_resultados(text):
                raise SinResultadosError(text)

            is_our = message.reply_to_msg_id == sent_msg.id
            if not is_our:
                marker = _TEXT_MARKERS.get(option_type, "")
                if marker and marker in text:
                    is_our = True

            if is_our:
                if text and not found_text:
                    found_text = text
                if (
                    message.file
                    and message.file.name
                    and (message.file.name.endswith(".pdf") or message.file.name.endswith(".txt"))
                    and (pdf_prefix in message.file.name.upper() or is_our)
                ):
                    found_pdf = message

        if found_pdf and found_text:
            break
        await asyncio.sleep(3)

    if not found_pdf or not found_text:
        raise Exception("No se obtuvo respuesta completa del bot de Fiscalía.")

    # Guardar PDF
    docs_dir = static_base_dir / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    safe_target = target.replace("|", "_").replace(" ", "_").replace("/", "_")

    ext = ".pdf"
    if found_pdf.file.name and found_pdf.file.name.endswith(".txt"):
        ext = ".txt"

    filename = f"{pdf_prefix}_{safe_target}_{int(time.time())}{ext}"
    file_path = docs_dir / filename
    await found_pdf.download_media(file=file_path)

    return {
        "archivo": f"docs/{filename}",
        "raw_text": found_text,
    }


async def query_fiscalia(
    clients,
    target: str,
    option_type: str,
    static_base_dir: Path,
    bot_pool=None,
) -> dict:
    """
    Consulta datos de Fiscalía via el bot gratuito de Fiscalía.

    `clients` es la lista (o función bot -> lista) de cuentas habilitadas.
    Cada petición reserva una pareja (bot, cuenta): dos consultas simultáneas
    usan cuentas distintas del mismo bot; si todas están ocupadas, se espera.
    """
    if option_type not in _OPTION_MAP:
        raise ValueError(f"Opción de fiscalía no válida: {option_type}")

    if not clients:
        raise Exception("No hay ninguna cuenta de Telegram habilitada para consultas gratuitas.")

    TARGET_BOT = FISCALIA_BOT
    resolver = clients if callable(clients) else (lambda _bot: list(clients or []))
    pares = construir_pares([TARGET_BOT], resolver)
    if not pares:
        raise Exception("No hay cuentas de Telegram disponibles para Fiscalía.")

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
            result = await _consultar_en(
                bot, client, target, option_type, static_base_dir
            )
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
            if "POR FAVOR ESPERA" in msg:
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
            f"El servicio de Fiscalía está ocupado. Vuelve a intentarlo en {espera} segundos."
        )
    raise Exception(last_err or "No se pudo completar la consulta de Fiscalía.")
