"""
telegram/bots/operadora_bot.py
──────────────────────────────
Consulta de operadora telefónica — extraído de BotClient.query_operadora()
"""
from __future__ import annotations
import asyncio
import re
from telegram.exceptions import SinResultadosError, BotResponseError
from telegram.error_classifier import (
    BOT_NO_RESPONSE,
    BOT_UNAVAILABLE,
    INVALID_INPUT,
    NO_DATA_FOUND,
    NO_RESULTS,
    PROVIDER_ERROR,
    UNKNOWN_ERROR,
    classify_bot_response,
    log_bot_event,
)
from telegram.guards import is_sin_resultados, check_antispam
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
from bot_pool import BotsNoDisponiblesError

_WAIT_KWS = ["procesando", "wait", "buscando", "cargando", "espere", "moment"]
_BRAND_MAP = {
    "ENTEL":    ["ENTEL"],
    "CLARO":    ["CLARO", "AMERICA MOVIL", "AMERICATEL"],
    "MOVISTAR": ["MOVISTAR", "TELEFONICA", "TELEFÓNICA"],
    "BITEL":    ["BITEL", "VIETTEL"],
}


def _detect_brand(s: str) -> str | None:
    u = (s or "").upper()
    for brand, kws in _BRAND_MAP.items():
        if any(kw in u for kw in kws):
            return brand
    return None


async def _liberar(bot_pool, bot: str, outcome: str, error: str | None = None,
                   segundos: int | None = None, aplicar_cooldown: bool = True) -> None:
    if not bot_pool:
        return
    try:
        await bot_pool.release_bot(
            bot, outcome=outcome, error=error, cooldown_segundos=segundos,
            aplicar_cooldown=aplicar_cooldown,
        )
    except TypeError:
        await bot_pool.release_bot(bot)


def _segundos(texto: str):
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*s", texto or "", re.IGNORECASE)
    if not m:
        return None
    try:
        return int(float(m.group(1).replace(",", "."))) or 60
    except ValueError:
        return None


async def _consultar_en(bot: str, active_client, phone: str) -> dict:
    inicio = time.monotonic()
    try:
        prior = await active_client.get_messages(bot, limit=1)
        baseline_id = prior[0].id if prior else 0
    except Exception:
        baseline_id = 0

    print(f"📡 Enviando /op {phone} a {bot}...")
    await active_client.send_message(bot, f"/op {phone}")
    await asyncio.sleep(3)
    ultimo_texto = ""

    for i in range(8):
        try:
            msgs = await active_client.get_messages(bot, limit=1)
        except Exception:
            msgs = []
        if not msgs:
            await asyncio.sleep(2)
            continue

        msg = msgs[0]
        text = msg.text or ""
        ultimo_texto = text
        is_new = msg.id > baseline_id

        spam = check_antispam(text)
        if spam:
            log_bot_event(
                bot_name=bot, query_type="operadora", classification=BOT_UNAVAILABLE,
                latency_ms=(time.monotonic() - inicio) * 1000,
                final_result="antispam", response_snippet=text,
            )
            raise RuntimeError(spam)

        if is_sin_resultados(text):
            log_bot_event(
                bot_name=bot, query_type="operadora", classification=NO_DATA_FOUND,
                latency_ms=(time.monotonic() - inicio) * 1000,
                final_result="no_data", response_snippet=text,
            )
            raise SinResultadosError(text)

        if any(k in text.lower() for k in _WAIT_KWS):
            await asyncio.sleep(2)
            continue

        clasif = classify_bot_response(text, bot_name=bot)
        if is_new and clasif.code == INVALID_INPUT:
            log_bot_event(
                bot_name=bot, query_type="operadora", classification=INVALID_INPUT,
                latency_ms=(time.monotonic() - inicio) * 1000,
                final_result="invalid_input", response_snippet=text,
            )
            raise BotResponseError(
                "El número no tiene un formato válido para el proveedor.",
                code=INVALID_INPUT,
            )
        if is_new and clasif.code in (BOT_UNAVAILABLE, PROVIDER_ERROR):
            log_bot_event(
                bot_name=bot, query_type="operadora", classification=clasif.code,
                latency_ms=(time.monotonic() - inicio) * 1000,
                final_result="provider_error", response_snippet=text,
            )
            raise BotResponseError(clasif.reason, code=clasif.code)
        if is_new and clasif.code in (NO_DATA_FOUND, NO_RESULTS) and "OPERADOR" not in text.upper():
            raise SinResultadosError(text)

        text_upper = text.upper()
        is_op = (
            ("OPERADOR" in text_upper or "OPERADORA" in text_upper) and
            ("TELEFON" in text_upper or "NÚMERO" in text_upper or "NUMERO" in text_upper)
        )
        if is_op and is_new:
            clean = re.sub(r"[\*_`~]+", "", text)

            def rx_field(label_pattern, txt):
                pat = rf"(?im)^[ \t]*(?:{label_pattern})[ \t]*[^a-zA-Z0-9\n\r]{{1,10}}[ \t]*(.+?)[ \t]*$"
                m = re.search(pat, txt)
                if m:
                    val = re.sub(r"[\*_`~]+", "", m.group(1).strip()).strip()
                    return val if val and val not in ("—", "-") else ""
                return ""

            raw_tel  = rx_field(r"TELEFONO|N[ÚU]MERO", clean)
            raw_op   = rx_field(r"OPERADOR(?!A)", clean)
            raw_emp  = rx_field(r"EMPRESA", clean)
            raw_ruc  = rx_field(r"RUC", clean)
            raw_fec  = rx_field(r"FECHA", clean)
            brand = _detect_brand(raw_op) or _detect_brand(raw_emp) or raw_op

            return {
                "telefono": raw_tel or phone,
                "operador": brand,
                "empresa":  raw_emp,
                "ruc":      raw_ruc,
                "fecha":    raw_fec,
                "raw_text": text,
            }

        if is_new:
            print(f"⏳ {bot} ({i+1}/8): respuesta intermedia...")
        await asyncio.sleep(2)

    codigo = UNKNOWN_ERROR if ultimo_texto else BOT_NO_RESPONSE
    log_bot_event(
        bot_name=bot, query_type="operadora", classification=codigo,
        latency_ms=(time.monotonic() - inicio) * 1000,
        final_result="unknown_response" if ultimo_texto else "timeout",
        response_snippet=ultimo_texto,
    )
    raise BotResponseError(
        f"{bot} no respondió con datos" if not ultimo_texto
        else f"Respuesta no reconocida de {bot}",
        code=codigo,
    )


async def query_operadora(
    clients,
    phone: str,
    bot_pool=None,
    solo_bot: str | None = None,
) -> dict:
    """
    Verifica la operadora de un número usando /op en bots gratuitos.

    `clients` es la lista de cuentas habilitadas para lo gratis. `solo_bot`
    limita la consulta a un bot concreto (prueba individual del panel).

    Returns:
        {"telefono", "operador", "empresa", "ruc", "fecha", "raw_text"}
    Raises:
        SinResultadosError, Exception
    """
    if not clients:
        raise Exception("No hay ninguna cuenta de Telegram habilitada para consultas gratuitas.")

    if solo_bot:
        candidatos = [solo_bot]
    elif bot_pool is not None and hasattr(bot_pool, "candidates_for"):
        candidatos = bot_pool.candidates_for("operadora")
    elif bot_pool is not None and getattr(bot_pool, "orden", None):
        candidatos = list(bot_pool.orden)
    else:
        candidatos = list(dict.fromkeys([b for b in FREE_BOTS if b]))
    if not candidatos:
        print("[POOL] Sin bot asignado para operadora: se requiere un bot de tipo 'operadora' o 'todas'.")
        raise BotsNoDisponiblesError(
            "El servicio de verificación de operadora no está disponible en este momento. "
            "Inténtalo más tarde.",
            reintentar_en=60,
        )
    last_err = None
    en_espera: list[tuple[str, object]] = []
    intentados = 0
    pares = construir_pares(candidatos, clients)
    if not pares:
        raise BotsNoDisponiblesError(
            "No hay cuentas de Telegram disponibles para verificar la operadora.",
            reintentar_en=60,
        )

    for bot, active_client in pares:
        if not par_disponible(
            bot_pool, bot, active_client, ignorar_cooldown=bool(solo_bot)
        ):
            en_espera.append((bot, active_client))
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(active_client),
                account_label=account_manager.label_of(active_client),
                outcome="skipped", attempted=False,
                reason_discarded="bot ocupado o en espera; no se contactó",
            )
            continue
        if not reservar_pareja(
            bot_pool, bot, active_client, ignorar_cooldown=bool(solo_bot)
        ):
            en_espera.append((bot, active_client))
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(active_client),
                account_label=account_manager.label_of(active_client),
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
                account_label=account_manager.label_of(active_client),
                account_id=account_manager.id_of(active_client),
            )
            data = await _consultar_en(bot, active_client, phone)
            marcar_pareja(bot_pool, bot, active_client, "success")
            marcado = True
            await _liberar(bot_pool, bot, "success", aplicar_cooldown=False)
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(active_client),
                account_label=account_manager.label_of(active_client),
                duration_ms=(time.monotonic() - inicio_intento) * 1000,
                outcome="success", attempted=True, responded=True, response_complete=True,
            )
            return data

        except SinResultadosError as e:
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(active_client),
                account_label=account_manager.label_of(active_client),
                duration_ms=(time.monotonic() - inicio_intento) * 1000,
                outcome="no_results", attempted=True, responded=True,
                response_complete=True, error_message=str(e),
            )
            marcar_pareja(bot_pool, bot, active_client, "sin_resultados")
            marcado = True
            await _liberar(bot_pool, bot, "sin_resultados", aplicar_cooldown=False)
            raise
        except BotResponseError as e:
            msg = str(e)
            print(f"⚠️ Error {bot}: {msg}")
            outcome = attempt_outcome_for_exception(e)
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(active_client),
                account_label=account_manager.label_of(active_client),
                duration_ms=(time.monotonic() - inicio_intento) * 1000,
                outcome=outcome, attempted=True,
                responded=outcome not in ("no_response", "timeout", "unavailable"),
                response_complete=False, error_code=getattr(e, "code", None),
                error_message=msg,
                reason_discarded=None if e.code == INVALID_INPUT else msg,
            )
            if e.code == INVALID_INPUT:
                # Formato inválido: no se penaliza al bot ni se rota.
                marcar_pareja(bot_pool, bot, active_client, "sin_resultados")
                marcado = True
                await _liberar(bot_pool, bot, "sin_resultados", aplicar_cooldown=False)
                raise
            marcar_pareja(bot_pool, bot, active_client, "error", error=msg)
            marcado = True
            await _liberar(bot_pool, bot, "error", error=msg, aplicar_cooldown=False)
            last_err = msg
            continue
        except Exception as e:
            print(f"⚠️ Error {bot}: {e}")
            msg = str(e)
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(active_client),
                account_label=account_manager.label_of(active_client),
                duration_ms=(time.monotonic() - inicio_intento) * 1000,
                outcome=attempt_outcome_for_exception(e), attempted=True,
                response_complete=False, error_code=type(e).__name__,
                error_message=msg, reason_discarded=msg,
            )
            if "POR FAVOR ESPERA" in msg:
                segundos = _segundos(msg)
                marcar_pareja(
                    bot_pool, bot, active_client, "antispam",
                    error=msg, segundos=segundos,
                )
                marcado = True
                await _liberar(
                    bot_pool, bot, "antispam", error=msg,
                    segundos=segundos, aplicar_cooldown=False,
                )
            else:
                marcar_pareja(bot_pool, bot, active_client, "error", error=msg)
                marcado = True
                await _liberar(bot_pool, bot, "error", error=msg, aplicar_cooldown=False)
            last_err = msg
            continue
        finally:
            if not marcado:
                soltar_pareja(bot_pool, bot, active_client)

    if intentados == 0 and en_espera:
        esperas = [espera_pareja(bot_pool, b, c) for b, c in en_espera]
        espera = min([x for x in esperas if x > 0] or [60])
        raise BotsNoDisponiblesError(
            "Todos los bots gratis están atendiendo otras consultas. "
            "Vuelve a intentarlo en unos segundos.",
            reintentar_en=espera,
        )
    if last_err and "POR FAVOR ESPERA" in str(last_err):
        raise RuntimeError(last_err)
    # Ningún proveedor respondió: es un fallo técnico, no «sin resultados».
    raise BotResponseError(
        last_err or "No se pudo verificar la operadora en los proveedores disponibles.",
        code=BOT_NO_RESPONSE,
    )
