from __future__ import annotations
import asyncio
import hashlib
import re
import time
from pathlib import Path
from telegram.guards import check_antispam
from telegram.error_classifier import (
    BOT_NO_RESPONSE,
    BOT_UNAVAILABLE,
    INVALID_INPUT,
    NO_DATA_FOUND,
    NO_RESULTS,
    OK,
    PROVIDER_ERROR,
    UNKNOWN_ERROR,
    classify_bot_response,
    log_bot_event,
)
from config.bots import FREE_BOTS
from bot_pool import BotsNoDisponiblesError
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

_WAIT_KWS = ["procesando", "wait", "recopilando", "buscando", "cargando", "analizando", "espere", "moment"]

# Un nombre sólo puede tener letras (con acentos/ñ), espacios, guion y apóstrofo.
# Nada de `|` (separa campos del comando del bot), `/`, `\` ni `..`.
_RE_PARTE_NOMBRE = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' .\-]{1,60}$")


def _clientes_para(clients, bot):
    if callable(clients):
        try:
            return list(clients(bot) or [])
        except Exception:
            return []
    return list(clients or [])


def _error_cuenta_fatal(msg: str) -> bool:
    m = (msg or "").lower()
    return any(k in m for k in (
        "authkeyduplicated", "authkeyunregistered", "authkeyinvalid",
        "userdeactivated", "sessionrevoked", "sessionexpired",
        "user is banned", "banned", "session file", "authorization key",
    ))


def _limpiar_parte(valor: str) -> str:
    """Devuelve la parte del nombre saneada o "" si no es un nombre válido."""
    texto = " ".join((valor or "").split())
    if texto and _RE_PARTE_NOMBRE.match(texto):
        return texto
    return ""

def _parse_sirius_re(text: str) -> list[dict]:
    """Parser de resultados de búsqueda por nombre."""
    results = []
    text = text.replace("➾", ":").replace("=>", ":").replace("*", "")
    parts = re.split(r"(?:DNI|DOC)[\s\W]*[:\-\s]+", text, flags=re.IGNORECASE)
    for part in parts[1:]:
        part = part.strip().replace("`", "").strip()
        if not part:
            continue
        m_dni = re.match(r"^(\d{8})", part)
        if not m_dni:
            continue
        dni = m_dni.group(1)
        nombres = apellidos = edad = ""
        mn = re.search(r"NOMBRES[\s\W]*[:\-\s]+([^\n]+)", part, re.IGNORECASE)
        if mn:
            nombres = mn.group(1).strip()
        ma = re.search(r"APELLIDOS[\s\W]*[:\-\s]+([^\n]+)", part, re.IGNORECASE)
        if ma:
            apellidos = ma.group(1).strip()
        me = re.search(r"EDAD[\s\W]*[:\-\s]+(\d+)", part, re.IGNORECASE)
        if me:
            edad = me.group(1).strip()
        full = f"{nombres} {apellidos}".strip() or nombres
        results.append({
            "documento": dni,
            "nombres": nombres,
            "apellidos": apellidos,
            "nombre_completo": full,
            "edad": edad,
        })
    return results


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


async def _consultar_en(bot: str, active_client, query: str, static_base_dir: Path) -> dict:
    inicio = time.monotonic()
    print(f"🚀 Enviando {query} a {bot}...")
    await active_client.send_message(bot, query)
    await asyncio.sleep(2)

    found_result = False
    found_spam = None
    file_path_rel = None
    all_results = []
    total_count = 0
    ultimo_texto = ""

    for i in range(10):
        msgs = await active_client.get_messages(bot, limit=1)
        if not msgs:
            await asyncio.sleep(2)
            continue

        msg = msgs[0]
        text = msg.text or ""
        ultimo_texto = text

        spam = check_antispam(text)
        if spam:
            found_spam = spam
            log_bot_event(
                bot_name=bot, query_type="name", classification=BOT_UNAVAILABLE,
                latency_ms=(time.monotonic() - inicio) * 1000,
                has_valid_data=False, final_result="antispam", response_snippet=text,
            )
            break

        if any(k in text.lower() for k in _WAIT_KWS):
            await asyncio.sleep(2)
            continue

        clasif = classify_bot_response(text, bot_name=bot, has_media=bool(msg.document))
        lat_ms = (time.monotonic() - inicio) * 1000

        if clasif.code == INVALID_INPUT:
            log_bot_event(
                bot_name=bot, query_type="name", classification=INVALID_INPUT,
                latency_ms=lat_ms, has_valid_data=False, final_result="invalid_input",
                response_snippet=text,
            )
            raise Exception(
                "INVALID_INPUT: El proveedor no aceptó ese nombre. Escribe solo nombres "
                "y apellidos reales, sin frases ni signos. Ejemplo: JUAN PEREZ GARCIA."
            )

        if clasif.code == NO_DATA_FOUND:
            log_bot_event(
                bot_name=bot, query_type="name", classification=NO_DATA_FOUND,
                latency_ms=lat_ms, has_valid_data=False, final_result="no_data_found",
                response_snippet=text,
            )
            raise Exception("NO_DATA_FOUND: No se encontraron datos asociados a ese nombre.")

        if clasif.code == NO_RESULTS:
            log_bot_event(
                bot_name=bot, query_type="name", classification=NO_RESULTS,
                latency_ms=lat_ms, has_valid_data=False, final_result="no_results",
                response_snippet=text,
            )
            return {"resultados": [], "archivo_url": None, "total_count": 0, "error_code": NO_RESULTS}

        if clasif.code in (BOT_UNAVAILABLE, PROVIDER_ERROR):
            log_bot_event(
                bot_name=bot, query_type="name", classification=clasif.code,
                latency_ms=lat_ms, has_valid_data=False, final_result="provider_error",
                response_snippet=text,
            )
            raise RuntimeError(f"{clasif.code}: {clasif.reason}")

        text_lower = text.lower()
        is_success = msg.document or "resultados" in text_lower or "coincidencias" in text_lower or "dni" in text_lower
        if is_success or clasif.code == OK:
            found_result = True
            if msg.document:
                files_dir = static_base_dir / "files"
                files_dir.mkdir(parents=True, exist_ok=True)
                huella = hashlib.sha256(
                    f"{query}|{time.time_ns()}".encode("utf-8")
                ).hexdigest()[:32]
                clean_name = f"{huella}.txt"
                abs_path = files_dir / Path(clean_name).name
                await msg.download_media(file=abs_path)
                file_path_rel = f"files/{abs_path.name}"

            if text:
                mc = re.search(r"RESULTADOS[^\d]+(\d+)", text, re.IGNORECASE)
                if mc:
                    total_count = int(mc.group(1))
                results = _parse_sirius_re(text)
                if results:
                    all_results.extend(results)
            log_bot_event(
                bot_name=bot, query_type="name", classification=OK,
                latency_ms=lat_ms, has_valid_data=True, final_result="ok",
                response_snippet=text,
            )
            break

        if clasif.code == UNKNOWN_ERROR:
            log_bot_event(
                bot_name=bot, query_type="name", classification=UNKNOWN_ERROR,
                latency_ms=lat_ms, has_valid_data=False, final_result="unknown_response",
                response_snippet=text,
            )
            raise RuntimeError(f"{UNKNOWN_ERROR}: Respuesta no reconocida de {bot}")

        await asyncio.sleep(2)

    if found_spam:
        raise RuntimeError(found_spam)
    if not found_result:
        log_bot_event(
            bot_name=bot, query_type="name", classification=BOT_NO_RESPONSE,
            latency_ms=(time.monotonic() - inicio) * 1000,
            has_valid_data=False, final_result="timeout",
            response_snippet=ultimo_texto,
        )
        raise RuntimeError(f"{BOT_NO_RESPONSE}: {bot} no devolvió respuesta a tiempo")

    return {
        "resultados": all_results,
        "archivo_url": file_path_rel,
        "total_count": total_count if total_count else len(all_results),
    }


async def busqueda_por_nombre(
    clients,
    bot_pool,
    nombres: str,
    paterno: str,
    materno: str,
    static_base_dir: Path,
    solo_bot: str | None = None,
) -> dict:
    """
    Búsqueda por nombre usando /nmdb en bots gratuitos.

    `clients` es la lista de cuentas habilitadas para lo gratis (la decide
    AccountManager), en orden de prioridad. `solo_bot` limita la consulta a un
    bot concreto (prueba individual del panel).

    Returns:
        {"resultados": [...], "archivo_url": str|None, "total_count": int}
    """
    if not clients:
        raise Exception("No hay ninguna cuenta de Telegram habilitada para consultas gratuitas.")

    # Los nombres llegan del usuario: si se interpolan tal cual, un `|` añade
    # campos al comando del bot y un `../` se propaga al nombre del fichero
    # descargado (ver clean_name más abajo). Se limpian aquí y también en la
    # API; el nombre del archivo pasa a ser un hash.
    n = _limpiar_parte(nombres)
    p = _limpiar_parte(paterno)
    m = _limpiar_parte(materno)
    if not n:
        raise Exception("INVALID_FORMAT: El nombre no es válido.")
    n = n.replace(" ", ",")
    p = p.replace(" ", "+")
    m = m.replace(" ", "+")
    query = f"/nmdb {n}|{p}|{m}"

    if solo_bot:
        candidatos = [solo_bot]
    elif bot_pool is not None and hasattr(bot_pool, "candidates_for"):
        # Solo bots de nombre (o "todas"); nunca un bot exclusivo de DNI.
        candidatos = bot_pool.candidates_for("nombre")
    elif bot_pool is not None and getattr(bot_pool, "orden", None):
        candidatos = list(bot_pool.orden)
    else:
        candidatos = list(dict.fromkeys([b for b in FREE_BOTS if b]))
    if not candidatos:
        print("[POOL] Sin bot asignado para nombre: se requiere un bot de tipo 'nombre' o 'todas'.")
        raise BotsNoDisponiblesError(
            "La búsqueda por nombre no está disponible en este momento. "
            "Inténtalo más tarde.",
            reintentar_en=60,
        )
    last_error = None
    en_espera: list[tuple[str, object]] = []
    intentados = 0
    pares = construir_pares(candidatos, lambda bot: _clientes_para(clients, bot))
    if not pares:
        raise BotsNoDisponiblesError(
            "No hay cuentas de Telegram disponibles para la búsqueda por nombre.",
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
            data = await _consultar_en(bot, active_client, query, static_base_dir)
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

        except Exception as e:
            err_str = str(e)
            last_error = err_str
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(active_client),
                account_label=account_manager.label_of(active_client),
                duration_ms=(time.monotonic() - inicio_intento) * 1000,
                outcome=attempt_outcome_for_exception(e), attempted=True,
                response_complete=False, error_code=type(e).__name__,
                error_message=err_str, reason_discarded=err_str,
            )
            if _error_cuenta_fatal(err_str):
                try:
                    await account_manager.mark_unavailable(active_client, err_str, fatal=True)
                except Exception:
                    pass
            if any(tag in err_str for tag in ("NO_FOUND_404", "NO_DATA_FOUND", "INVALID_FORMAT", "INVALID_INPUT")):
                marcar_pareja(bot_pool, bot, active_client, "sin_resultados")
                marcado = True
                await _liberar(bot_pool, bot, "sin_resultados", aplicar_cooldown=False)
                raise
            if "POR FAVOR ESPERA" in err_str:
                segundos = _segundos(err_str)
                marcar_pareja(
                    bot_pool, bot, active_client, "antispam",
                    error=err_str, segundos=segundos,
                )
                marcado = True
                await _liberar(
                    bot_pool, bot, "antispam", error=err_str,
                    segundos=segundos, aplicar_cooldown=False,
                )
            else:
                marcar_pareja(bot_pool, bot, active_client, "error", error=err_str)
                marcado = True
                await _liberar(
                    bot_pool, bot, "error", error=err_str, aplicar_cooldown=False
                )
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
    if last_error and "POR FAVOR ESPERA" in last_error:
        raise Exception(last_error)
    raise Exception(str(last_error) if last_error else "Todos los bots fallaron")
