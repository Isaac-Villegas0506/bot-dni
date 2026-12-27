from __future__ import annotations
import asyncio
import re
import uuid
from pathlib import Path
from telegram.exceptions import SinResultadosError
from telegram.guards import is_sin_resultados, check_antispam
from config.bots import FREE_BOTS
from bot_pool import BotsNoDisponiblesError

_WAIT_KWS = ["procesando", "wait", "recopilando", "buscando", "cargando", "analizando", "espere", "moment"]

# Turno entre cuentas gratuitas. Antes cada consulta empezaba siempre por la
# misma (clients[0]); con una sola cuenta rota el trabajo y la otra nunca se
# usaba. Ahora se alterna el inicio entre las cuentas habilitadas.
_ACCOUNT_TURN = 0


async def _liberar(bot_pool, bot: str, outcome: str, error: str | None = None,
                   segundos: int | None = None, aplicar_cooldown: bool = True) -> None:
    """Libera la reserva sin que un fallo del pool tumbe la consulta."""
    if not bot_pool:
        return
    try:
        await bot_pool.release_bot(
            bot, outcome=outcome, error=error, cooldown_segundos=segundos,
            aplicar_cooldown=aplicar_cooldown,
        )
    except TypeError:
        # Pool antiguo (pruebas o integraciones externas): solo libera.
        await bot_pool.release_bot(bot)


async def _consultar_en(bot: str, active_client, dni: str, static_base_dir: Path) -> tuple[str, str | None]:
    """Una pasada completa contra un bot concreto."""
    try:
        prior = await active_client.get_messages(bot, limit=1)
        baseline_id = prior[0].id if prior else 0
    except Exception:
        baseline_id = 0

    await active_client.send_message(bot, f"/dni {dni}")
    await asyncio.sleep(2)

    found_spam = None
    text = ""

    for i in range(10):
        msgs = await active_client.get_messages(bot, limit=1)
        if not msgs:
            await asyncio.sleep(2)
            continue

        msg = msgs[0]
        text = msg.text or ""
        is_new = msg.id > baseline_id

        spam = check_antispam(text)
        if spam:
            found_spam = spam
            break

        if any(k in text.lower() for k in _WAIT_KWS):
            await asyncio.sleep(2)
            continue

        if is_sin_resultados(text):
            raise SinResultadosError(
                f"No se encontraron datos para el DNI {dni}. "
                "Verifica que el numero este bien escrito."
            )

        text_upper = text.upper()
        has_data = any(k in text_upper for k in ["NOMBRES", "APELLIDOS", "DOCUMENTO", "FECHA", "DIRECCION", "DISTRITO"])

        if has_data and is_new:
            is_na = (
                ("NOMBRES" in text_upper and "N/A" in text_upper) or
                ("NOMBRES" in text_upper and "NO ESPECIFICADO" in text_upper) or
                ("DOCUMENTO" in text_upper and "NONE" in text_upper)
                # Varios bots del pool rellenan con datos inventados los
                # DNI inexistentes y marcan el documento como "N - 0".
                or re.search(r"DOCUMENTO\D{0,8}\d{8}\s*-\s*0", text_upper)
            )
            if is_na:
                raise SinResultadosError(
                    f"No se encontraron datos para el DNI {dni}. "
                    "Verifica que el numero este bien escrito."
                )

            img_path = None
            if msg.media:
                images_dir = static_base_dir / "images"
                images_dir.mkdir(parents=True, exist_ok=True)
                # PRIVACIDAD: nombre no adivinable. Antes era "{dni}.jpg"
                # y se servía sin auth en /api/static/images/{dni}.jpg.
                filename = f"{dni}_{uuid.uuid4().hex}.jpg"
                abs_path = images_dir / filename
                await msg.download_media(file=abs_path)
                img_path = f"images/{filename}"

            print(f"✅ Éxito con {bot}")
            return text, img_path

        if is_new:
            print(f"⏳ {bot} ({i+1}/10): respuesta intermedia...")
        await asyncio.sleep(2)

    if found_spam:
        raise RuntimeError(found_spam)
    raise RuntimeError(f"{bot} no respondió con datos")


async def query_dni_gratis(
    clients,
    bot_pool,
    dni: str,
    static_base_dir: Path,
    solo_bot: str | None = None,
) -> tuple[str, str | None]:
    """
    Consulta DNI gratuita con rotación y cooldown por bot.

    `clients` es la lista de cuentas habilitadas para lo gratis (la decide
    AccountManager). Se rota entre ellas por consulta en vez de usar
    `random.choice`, que mandaba la mitad del tráfico a una cuenta caída.

    `solo_bot` limita la consulta a ese bot (prueba individual del panel).

    Returns:
        (texto_respuesta, ruta_imagen_relativa_o_None)
    Raises:
        SinResultadosError
        bot_pool.BotsNoDisponiblesError
        Exception
    """
    if not clients:
        raise Exception("No hay ninguna cuenta de Telegram habilitada para consultas gratuitas.")

    if solo_bot:
        candidatos = [solo_bot]
    elif bot_pool is not None and getattr(bot_pool, "orden", None):
        # El pool es la fuente de verdad (incluye lo que el panel da de alta).
        candidatos = list(bot_pool.orden)
    else:
        candidatos = list(dict.fromkeys([b for b in FREE_BOTS if b]))
    if not candidatos:
        raise Exception("No hay ningún bot configurado para consultas gratuitas.")

    global _ACCOUNT_TURN
    last_err = None
    turno = 0
    probados = 0
    inicio_cuenta = _ACCOUNT_TURN
    _ACCOUNT_TURN += 1

    while probados < len(candidatos):
        if bot_pool:
            bot = await bot_pool.acquire_bot(candidatos, timeout=3.0, ignorar_cooldown=bool(solo_bot))
            if not bot:
                raise _sin_bots(bot_pool)
        else:
            bot = candidatos[probados]
        probados += 1

        try:
            active_client = clients[(inicio_cuenta + turno) % len(clients)]
            turno += 1
            print(f"🤖 Consultando DNI {dni} en {bot}...")
            texto, img = await _consultar_en(bot, active_client, dni, static_base_dir)
            await _liberar(bot_pool, bot, "success", aplicar_cooldown=not solo_bot)
            return texto, img

        except SinResultadosError:
            await _liberar(bot_pool, bot, "sin_resultados")
            raise
        except Exception as e:
            print(f"⚠️ Err {bot}: {e}")
            msg = str(e)
            if "POR FAVOR ESPERA" in msg:
                await _liberar(bot_pool, bot, "antispam", error=msg,
                               segundos=_segundos(msg), aplicar_cooldown=not solo_bot)
            else:
                await _liberar(bot_pool, bot, "error", error=msg,
                               aplicar_cooldown=not solo_bot)
            last_err = msg
            continue

    if last_err and "POR FAVOR ESPERA" in str(last_err):
        raise Exception(last_err)
    raise Exception(f"No results: {last_err}")


def _segundos(texto: str):
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*s", texto or "", re.IGNORECASE)
    if not m:
        return None
    try:
        return int(float(m.group(1).replace(",", "."))) or 60
    except ValueError:
        return None


def _sin_bots(bot_pool):
    """Error uniforme cuando no queda ningún bot libre."""
    return BotsNoDisponiblesError(
        "Todos los bots gratis están en espera. Vuelve a intentarlo en unos segundos.",
        reintentar_en=bot_pool.espera_minima() if hasattr(bot_pool, "espera_minima") else 60,
    )
