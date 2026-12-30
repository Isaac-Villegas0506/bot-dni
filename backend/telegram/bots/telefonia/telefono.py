"""
telegram/bots/telefono_bot.py
─────────────────────────────
Consultas de teléfonos — extraído de:
  BotClient.query_telx()  → teléfonos por DNI (gratis, @Infordata1_bot)
  BotClient.query_telp()  → línea por número (premium, grupo)
  BotClient.query_cel()   → titular por número (gratis, @Infordata1_bot)
"""
from __future__ import annotations
import asyncio
import os
import re
import time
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

# Bot que atiende /tel y /telx. Antes estaba fijo a @Infordata1_bot, que ya
# no es un bot de consultas (es una tienda de ropa). Se puede sobreescribir
# con TELEFONIA_BOT_USERNAME; por defecto usa el primer bot gratis verificado.
TARGET_BOT = os.getenv("TELEFONIA_BOT_USERNAME") or FREE_BOTS[0]


async def _consultar_telx_en(client, dni: str) -> dict:
    """Consulta /tel completa con una cuenta concreta."""
    try:
        bot_entity = await client.get_entity(TARGET_BOT)
        target_bot_id = bot_entity.id
    except Exception:
        target_bot_id = 0

    for global_attempt in range(2):
        try:
            print(f"📱 Enviando /tel {dni} a {TARGET_BOT} (intento {global_attempt + 1})...")
            sent_msg = await client.send_message(TARGET_BOT, f"/tel {dni}")
            await asyncio.sleep(5)

            total_parts = None
            received_parts = {}
            seen_ids: set[int] = set()

            for attempt in range(12):
                print(f"🔄 tel intento {attempt + 1}/12...")
                async for message in client.iter_messages(TARGET_BOT, limit=100, min_id=sent_msg.id, reverse=True):
                    if message.id in seen_ids:
                        continue
                    if target_bot_id and message.sender_id != target_bot_id:
                        continue
                    text = message.text or ""
                    if not text:
                        continue
                    if any(k in text.lower() for k in ["procesando", "espere", "buscando"]):
                        continue
                    if is_sin_resultados(text):
                        seen_ids.add(message.id)
                        raise SinResultadosError(text)
                    if dni in text and ("error" in text.lower() or "no encontrado" in text.lower()):
                        seen_ids.add(message.id)
                        raise Exception("Ocurrió un error al procesar la consulta.")
                    text_upper = text.upper()
                    is_result = (
                        "TELEFONOS PREMIUM" in text_upper or "OSIPTEL" in text_upper or
                        "DETALLE DE LINEAS" in text_upper or "TELEFONÍA" in text_upper
                    )
                    if not is_result:
                        continue
                    seen_ids.add(message.id)
                    pm = re.search(r"P[aá]gina\s+(\d+)\s+de\s+(\d+)", text, re.IGNORECASE)
                    if pm:
                        part_num    = int(pm.group(1))
                        total_parts = int(pm.group(2))
                    else:
                        part_num    = 1
                        total_parts = 1
                    received_parts[part_num] = text
                    print(f"✅ telx: parte {part_num}/{total_parts}")

                if total_parts is not None and len(received_parts) >= total_parts:
                    break
                await asyncio.sleep(3)

            if not received_parts:
                if global_attempt < 1:
                    print("⚠️ telx: timeout, reintentando...")
                    continue
                raise Exception("Timeout esperando respuesta del bot.")

            combined = "\n\n".join(received_parts[k] for k in sorted(received_parts))
            return {"raw_text": combined, "parts": total_parts or 1}

        except SinResultadosError:
            print("⚠️ telx: Sin resultados, intentando con /telp (fallback)...")
            return await query_telp_gratis(client, dni)
        except Exception as e:
            if global_attempt < 1:
                print(f"⚠️ telx error (intento {global_attempt + 1}): {e}")
                continue
            print(f"⚠️ telx error global: {e}. Intentando con /telp (fallback)...")
            return await query_telp_gratis(client, dni)

    print("⚠️ telx: No se pudo completar tras reintentos, fallback a /telp...")
    return await query_telp_gratis(client, dni)


async def query_telx(clients, dni: str, bot_pool=None) -> dict:
    """
    Consulta números de celular vinculados a un DNI usando /tel.

    `clients` es la lista (o función bot -> lista) de cuentas habilitadas.
    Reserva una pareja (bot, cuenta) para repartir consultas simultáneas.
    """
    if not clients:
        raise Exception("No hay ninguna cuenta de Telegram habilitada para consultas gratuitas.")

    resolver = clients if callable(clients) else (lambda _bot: list(clients or []))
    pares = construir_pares([TARGET_BOT], resolver)
    if not pares:
        raise Exception("No hay cuentas de Telegram disponibles para telefonía.")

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
            result = await _consultar_telx_en(client, dni)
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
            if "POR FAVOR ESPERA" in msg or "anti-spam" in msg.lower():
                marcar_pareja(bot_pool, bot, client, "antispam", error=msg)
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
        raise Exception(f"El servicio de telefonía está ocupado. Vuelve a intentarlo en {espera} segundos.")
    raise Exception(last_err or "No se pudo completar la consulta de telefonía.")


async def query_telp_gratis(client, target: str) -> dict:
    """
    Fallback a /telp para el bot gratuito.
    """
    try:
        bot_entity = await client.get_entity(TARGET_BOT)
        target_bot_id = bot_entity.id
    except Exception:
        target_bot_id = 0
        
    return await query_telp(client, target, TARGET_BOT, target_bot_id)


async def query_telp(client, phone: str, target_group: int, target_bot_id: int) -> dict:
    """
    Consulta línea por número en grupo premium.

    Returns:
        {"raw_text": str}
    """
    print(f"📱 Enviando /telp {phone} al grupo premium...")
    sent_msg = await client.send_message(target_group, f"/telp {phone}")
    await asyncio.sleep(5)

    received_parts: dict[int, str] = {}
    seen_ids: set[int] = set()
    total_parts = None

    for attempt in range(12):
        print(f"🔄 telp premium intento {attempt + 1}/12...")
        async for message in client.iter_messages(target_group, limit=15, reply_to=sent_msg.id):
            if message.id in seen_ids:
                continue
            if target_bot_id and message.sender_id != target_bot_id:
                continue
            text = message.text or ""
            if not text:
                continue
            seen_ids.add(message.id)
            text_upper = text.upper()

            if "ANTI-SPAM" in text_upper or "espere" in text.lower():
                wait_time = 15
                try:
                    m = re.search(r"(\d+(?:\.\d+)?)s", text)
                    if m:
                        wait_time = float(m.group(1)) + 2
                except Exception:
                    pass
                print(f"⚠️ Anti-spam telp: esperando {wait_time:.0f}s...")
                await asyncio.sleep(wait_time)
                sent_msg = await client.send_message(target_group, f"/telp {phone}")
                await asyncio.sleep(5)
                seen_ids.clear()
                break

            if is_sin_resultados(text):
                raise SinResultadosError(text)

            if any(k in text.lower() for k in ["procesando", "buscando", "cargando", "analizando"]):
                continue

            is_valid = ("NÚMERO" in text_upper or "NUMERO" in text_upper or "CONSULTA:" in text_upper or "TITULAR" in text_upper)
            if not is_valid:
                raise Exception("UNKNOWN_RESPONSE: No se encontraron datos. Intente nuevamente en 10 segundos.")

            pm_premium = re.search(r"(\d+)\s*/\s*(\d+)", text)
            pm_gratis = re.search(r"P[aá]gina\s+(\d+)\s+de\s+(\d+)", text, re.IGNORECASE)
            
            if pm_premium:
                part_num    = int(pm_premium.group(1))
                total_parts = int(pm_premium.group(2))
            elif pm_gratis:
                part_num    = int(pm_gratis.group(1))
                total_parts = int(pm_gratis.group(2))
            else:
                part_num    = 1
                total_parts = 1
            received_parts[part_num] = text
            print(f"✅ telp: parte {part_num}/{total_parts}")

        if total_parts is not None and len(received_parts) >= total_parts:
            break
        await asyncio.sleep(3)

    if not received_parts:
        raise Exception("UNKNOWN_RESPONSE: No se encontraron datos. Intente nuevamente en 10 segundos.")

    combined = "\n\n".join(received_parts[k] for k in sorted(received_parts))
    return {"raw_text": combined, "parts": total_parts or 1}


async def _consultar_cel_en(client, phone: str) -> dict:
    """Consulta /telx completa con una cuenta concreta."""
    try:
        bot_entity = await client.get_entity(TARGET_BOT)
        target_bot_id = bot_entity.id
    except Exception:
        target_bot_id = 0

    print(f"📡 Enviando /telx {phone} a {TARGET_BOT}...")
    sent_msg = await client.send_message(TARGET_BOT, f"/telx {phone}")
    await asyncio.sleep(5)

    received_parts: dict[int, str] = {}
    seen_ids: set[int] = set()
    total_parts = None

    try:
        for attempt in range(12):
            print(f"🔄 cel intento {attempt + 1}/12...")
            async for message in client.iter_messages(TARGET_BOT, limit=100, min_id=sent_msg.id, reverse=True):
                if message.id in seen_ids:
                    continue
                if target_bot_id and message.sender_id != target_bot_id:
                    continue
                text = message.text or ""
                if not text:
                    continue
                if any(k in text.lower() for k in ["procesando", "espere", "buscando"]):
                    continue
                if is_sin_resultados(text):
                    seen_ids.add(message.id)
                    raise SinResultadosError(text)
                text_upper = text.upper()
                is_valid = (
                    "KING DATA" in text_upper or "SHIELDGRAM DB" in text_upper or
                    "DETALLE DE LINEAS" in text_upper or "TITULAR" in text_upper or
                    "TELEFONÍA" in text_upper or "OSIPTEL" in text_upper or
                    "TELX" in text_upper or "NÚMERO" in text_upper
                )
                if not is_valid:
                    continue
                seen_ids.add(message.id)
                pm = re.search(r"P[aá]gina\s+(\d+)\s+de\s+(\d+)", text, re.IGNORECASE)
                if pm:
                    part_num    = int(pm.group(1))
                    total_parts = int(pm.group(2))
                else:
                    part_num    = 1
                    total_parts = 1
                received_parts[part_num] = text
                print(f"✅ cel: parte {part_num}/{total_parts}")

            if total_parts is not None and len(received_parts) >= total_parts:
                break
            await asyncio.sleep(3)

        if not received_parts:
            print("⚠️ cel: Sin resultados, intentando con /telp (fallback)...")
            return await query_telp_gratis(client, phone)

        combined = "\n\n".join(received_parts[k] for k in sorted(received_parts))
        return {"raw_text": combined}

    except SinResultadosError:
        print("⚠️ cel: Sin resultados (Exception), intentando con /telp (fallback)...")
        return await query_telp_gratis(client, phone)
    except Exception as e:
        print(f"⚠️ cel error global: {e}. Intentando con /telp (fallback)...")
        return await query_telp_gratis(client, phone)


async def query_cel(clients, phone: str, bot_pool=None) -> dict:
    """
    Consulta titular de un número usando /telx en el bot gratuito.

    `clients` es la lista (o función bot -> lista) de cuentas habilitadas.
    Reserva una pareja (bot, cuenta) para repartir consultas simultáneas.
    """
    if not clients:
        raise Exception("No hay ninguna cuenta de Telegram habilitada para consultas gratuitas.")

    resolver = clients if callable(clients) else (lambda _bot: list(clients or []))
    pares = construir_pares([TARGET_BOT], resolver)
    if not pares:
        raise Exception("No hay cuentas de Telegram disponibles para telefonía.")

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
            result = await _consultar_cel_en(client, phone)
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
            if "POR FAVOR ESPERA" in msg or "anti-spam" in msg.lower():
                marcar_pareja(bot_pool, bot, client, "antispam", error=msg)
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
        raise Exception(f"El servicio de telefonía está ocupado. Vuelve a intentarlo en {espera} segundos.")
    raise Exception(last_err or "No se pudo completar la consulta de telefonía.")
