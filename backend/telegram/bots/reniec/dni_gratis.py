from __future__ import annotations
import asyncio
import re
import uuid
from pathlib import Path
from telegram.exceptions import SinResultadosError
from telegram.guards import is_sin_resultados, check_antispam
from config.bots import DNI_FREE_BOTS
from bot_pool import BotsNoDisponiblesError
from bot_commands import default_command_template, format_command
from query_context import set_execution_meta
from telegram.accounts import account_manager

_WAIT_KWS = ["procesando", "wait", "recopilando", "buscando", "cargando", "analizando", "espere", "moment"]

# Señales de mensaje de error/ayuda de un bot. Se evalúan ANTES de buscar
# campos de datos: un "ERROR: DOCUMENTO inválido" contiene "DOCUMENTO" y antes
# se devolvía como si fuera una ficha válida. También sirve para no confundir
# un menú de ayuda (sin campos) con una respuesta de datos.
_ERROR_KWS = (
    "error", "incorrecto", "incorrecta", "no se pudo", "no se puede",
    "no es valido", "no es válido", "no valido", "no válido",
    "invalido", "inválido", "invalid",
    "formato incorrecto", "formato inválido", "formato invalido",
    "comando incorrecto", "comando no", "comando inválido", "comando invalido",
    "uso correcto", "uso:", "uso :",
    "no autorizado", "no estas autorizado", "no estás autorizado",
    "sin autorización", "sin autorizacion", "no tienes permiso",
    "bloqueado", "baneado", "suspendido", "mantenimiento",
    "fuera de servicio", "no disponible",
    "demasiadas", "limite alcanzado", "límite alcanzado",
    "créditos insuficientes", "creditos insuficientes", "sin créditos", "sin creditos",
    "intenta más tarde", "intenta mas tarde", "intente más tarde", "intente mas tarde",
    "vuelve a intentar", "vuelve a intentarlo",
    "debe tener 8", "8 dígitos", "8 digitos", "solo números", "solo numeros",
)

# Campos que el parser entiende como datos de una ficha. Para considerar que
# un mensaje ES una respuesta de datos debe traer al menos dos líneas
# "CAMPO <separador> VALOR" con un campo conocido; así no basta con que un
# error o un menú mencionen "DNI" o "FECHA".
_CAMPOS_DATO = (
    "NOMBRES", "NOMBRE", "APELLIDOS", "APELLIDO", "DOCUMENTO", "DNI",
    "FECHA", "DIRECCION", "DOMICILIO", "DISTRITO", "SEXO", "GENERO",
    "EDAD", "ESTADO CIVIL", "UBIGEO", "NACIMIENTO",
)
_LINEA_DATO = re.compile(
    r"([A-Za-zÁÉÍÓÚÜÑáéíóúüñ][A-Za-zÁÉÍÓÚÜÑáéíóúüñ\s]{1,39}?)\s*[➾➜>:\-→➺❯➟➣]+\s*(\S.*)",
    re.MULTILINE,
)

# Turno entre cuentas gratuitas. Antes cada consulta empezaba siempre por la
# misma (clients[0]); con una sola cuenta rota el trabajo y la otra nunca se
# usaba. Ahora se alterna el inicio entre las cuentas habilitadas.
_ACCOUNT_TURN = 0


def _clientes_para(clients, bot):
    """Lista de cuentas permitidas para este bot (respeta la selección del panel)."""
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
        try:
            await bot_pool.release_bot(bot)
        except Exception as exc:
            print(f"[POOL] No se pudo liberar {bot}: {exc}")
    except Exception as exc:
        # Un fallo al liberar no debe impedir el respaldo con el siguiente bot.
        print(f"[POOL] No se pudo liberar {bot}: {exc}")


def _clave(bot: str | None) -> str:
    return (bot or "").strip().lstrip("@").lower()


def _resumir(texto: str, maximo: int = 160) -> str:
    """Primera línea del mensaje, sin secretos ni saltos, para logs/errores."""
    limpio = " ".join((texto or "").split())
    return limpio[:maximo]


def _es_mensaje_error(texto: str) -> bool:
    t = (texto or "").lower()
    return any(k in t for k in _ERROR_KWS)


def _contar_campos_dato(texto: str) -> int:
    total = 0
    for linea in (texto or "").splitlines():
        coincidencia = _LINEA_DATO.search(linea)
        if not coincidencia:
            continue
        campo = coincidencia.group(1).upper()
        if any(k in campo for k in _CAMPOS_DATO):
            total += 1
    return total


def _parece_ficha(texto: str) -> bool:
    """True solo si el mensaje trae al menos dos campos de ficha reconocibles."""
    return _contar_campos_dato(texto) >= 2


def _ficha_es_vacia(texto: str) -> bool:
    """Detecta fichas de relleno (N/A, NO ESPECIFICADO, documento '... - 0')."""
    text_upper = (texto or "").upper()
    nombre_vacio = (
        any(k in text_upper for k in ("NOMBRES", "NOMBRE", "APELLIDOS", "APELLIDO"))
        and any(k in text_upper for k in ("N/A", "NO ESPECIFICADO", "NO REGISTRADO", "NONE"))
    )
    documento_inventado = bool(
        re.search(r"(?:DOCUMENTO|DNI)\D{0,8}\d{8}\s*-\s*0", text_upper)
    )
    return nombre_vacio or documento_inventado


def _antispam_msg(texto: str) -> str | None:
    """Normaliza cualquier aviso de espera del bot a 'POR FAVOR ESPERA ...'."""
    mensaje = check_antispam(texto)
    if mensaje:
        return mensaje
    t = (texto or "").lower()
    if (
        "por favor espera" in t
        or "antispam" in t
        or "anti-spam" in t
        or re.search(r"\bespera(?:r)?\s+\d", t)
    ):
        segundos = _segundos(texto)
        if segundos:
            return f"POR FAVOR ESPERA {segundos} SEGUNDOS Y VUELVE A GENERAR TU CONSULTA"
        return "POR FAVOR ESPERA UN MOMENTO Y VUELVE A GENERAR TU CONSULTA"
    return None


async def _consultar_en(
    bot: str,
    active_client,
    dni: str,
    static_base_dir: Path,
    comando: str | None = None,
) -> tuple[str, str | None]:
    """Una pasada completa contra un bot concreto.

    ``comando`` es el mensaje ya formateado según la plantilla configurada
    para ese bot (p. ej. ``/dnix 12345678`` o ``/dni 12345678``). Si se omite
    se mantiene el comportamiento histórico ``/dni <dni>``.

    Solo se clasifican mensajes NUEVOS (id posterior al baseline): una
    respuesta vieja de "sin resultados" o un error anterior no deben decidir
    la consulta actual. Un error nuevo lanza excepción para que
    ``query_dni_gratis`` pase al siguiente bot; nunca se devuelve como ficha.
    """
    comando = comando or f"/dni {dni}"
    try:
        prior = await active_client.get_messages(bot, limit=1)
        baseline_id = prior[0].id if prior else 0
    except Exception:
        baseline_id = 0

    await active_client.send_message(bot, comando)
    await asyncio.sleep(2)

    found_spam = None

    for i in range(10):
        msgs = await active_client.get_messages(bot, limit=1)
        if not msgs:
            await asyncio.sleep(2)
            continue

        msg = msgs[0]
        text = msg.text or ""
        is_new = msg.id > baseline_id
        if not is_new:
            # Mensaje anterior a nuestra consulta: aún no hay respuesta nueva.
            await asyncio.sleep(2)
            continue

        spam = _antispam_msg(text)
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

        if _es_mensaje_error(text):
            # No es una ficha: fallo del bot → el pool pasa al siguiente.
            raise RuntimeError(f"{bot} respondió con error: {_resumir(text)}")

        if _parece_ficha(text):
            if _ficha_es_vacia(text):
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

        print(f"⏳ {bot} ({i+1}/10): respuesta intermedia...")
        await asyncio.sleep(2)

    if found_spam:
        raise RuntimeError(found_spam)
    raise RuntimeError(f"{bot} no respondió con datos a tiempo")


def _candidatos_dni(bot_pool, solo_bot: str | None) -> list[str]:
    """Candidatos DNI deduplicados, en el orden que decide el pool."""
    if solo_bot:
        crudos = [solo_bot]
    elif bot_pool is not None and hasattr(bot_pool, "candidates_for"):
        # Solo DNI usa prioridad/comandos: bots con comando DNI habilitado.
        crudos = bot_pool.candidates_for("dni")
    elif bot_pool is not None and getattr(bot_pool, "orden", None):
        crudos = list(bot_pool.orden)
    else:
        crudos = list(dict.fromkeys([b for b in DNI_FREE_BOTS if b]))
    vistos: set[str] = set()
    salida: list[str] = []
    for bot in crudos or []:
        clave = _clave(bot)
        if not clave or clave in vistos:
            continue
        vistos.add(clave)
        salida.append(bot)
    return salida


def _comando_para(bot_pool, bot: str, dni: str) -> str:
    """Plantilla configurada del bot → mensaje final con el DNI."""
    plantilla = None
    if bot_pool is not None and hasattr(bot_pool, "command_for"):
        try:
            plantilla = bot_pool.command_for(bot, "dni")
        except Exception as exc:
            print(f"[POOL] No se pudo leer el comando de {bot}: {exc}")
    if not plantilla:
        plantilla = default_command_template(bot, "dni")
    return format_command(plantilla, dni)


async def _tomar_siguiente_bot(bot_pool, pendientes: list[str], ignorar_cooldown: bool) -> str | None:
    """Reserva el primer bot disponible en orden de prioridad.

    Se consulta candidato por candidato (no se pasa la lista entera a
    ``acquire_bot``, que rota por el orden del pool e ignoraría la prioridad).
    Un candidato en cooldown u ocupado se salta y se prueba el siguiente; cada
    bot se intenta como máximo una vez por consulta.
    """
    while pendientes:
        candidato = pendientes.pop(0)
        if bot_pool is None:
            return candidato
        try:
            bot = await bot_pool.acquire_bot(
                [candidato], timeout=0, ignorar_cooldown=ignorar_cooldown
            )
        except TypeError:
            bot = await bot_pool.acquire_bot([candidato], timeout=0)
        if bot:
            return bot
        print(f"[POOL] {candidato} no disponible (cooldown/ocupado); se prueba el siguiente.")
    return None


def _sanear_error(texto: str | None) -> str:
    """Evita que el mensaje final active el heurístico de 404 de main.py."""
    limpio = " ".join(str(texto or "").split())
    limpio = re.sub(r"no\s+encontrado[s]?", "sin coincidencia", limpio, flags=re.IGNORECASE)
    limpio = re.sub(r"no\s+results", "sin resultados", limpio, flags=re.IGNORECASE)
    return limpio[:200]


def _mensaje_fallo(intentados: list[str], last_err: str | None) -> str:
    nombres = ", ".join(b.lstrip("@") for b in intentados) if intentados else "ninguno"
    mensaje = (
        "Ningún bot gratuito de DNI pudo completar la consulta "
        f"(probados: {nombres})."
    )
    detalle = _sanear_error(last_err)
    if detalle:
        mensaje += f" Último fallo: {detalle}"
    return mensaje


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

    candidatos = _candidatos_dni(bot_pool, solo_bot)
    if not candidatos:
        print("[POOL] Sin bot asignado para DNI: se requiere un bot de tipo 'dni' o 'todas'.")
        raise BotsNoDisponiblesError(
            "La consulta de DNI gratuita no está disponible en este momento. "
            "Inténtalo más tarde.",
            reintentar_en=60,
        )

    global _ACCOUNT_TURN
    last_err = None
    turno = 0
    pendientes = list(candidatos)
    intentados: list[str] = []
    inicio_cuenta = _ACCOUNT_TURN
    _ACCOUNT_TURN += 1

    while pendientes:
        bot = await _tomar_siguiente_bot(bot_pool, pendientes, bool(solo_bot))
        if not bot:
            if not intentados:
                # Ningún candidato estaba libre (cooldown/ocupado): no es un
                # fallo de datos ni un 404.
                raise _sin_bots(bot_pool)
            break
        intentados.append(bot)
        active_client = None

        try:
            lista_clientes = _clientes_para(clients, bot)
            if not lista_clientes:
                msg = f"El bot {bot} no tiene cuentas autorizadas/disponibles para consultas gratuitas."
                print(f"⚠️ {msg}")
                await _liberar(bot_pool, bot, "sin_resultados")
                last_err = msg
                continue
            active_client = lista_clientes[(inicio_cuenta + turno) % len(lista_clientes)]
            turno += 1
            set_execution_meta(
                bot_username=bot,
                account_label=account_manager.label_of(active_client),
                account_id=account_manager.id_of(active_client),
            )
            comando = _comando_para(bot_pool, bot, dni)
            print(f"🤖 Consultando DNI {dni} en {bot} con {comando!r}...")
            texto, img = await _consultar_en(
                bot, active_client, dni, static_base_dir, comando
            )
            await _liberar(bot_pool, bot, "success", aplicar_cooldown=not solo_bot)
            return texto, img

        except SinResultadosError:
            await _liberar(bot_pool, bot, "sin_resultados")
            raise
        except Exception as e:
            print(f"⚠️ Err {bot}: {e}")
            msg = str(e)
            if active_client is not None and _error_cuenta_fatal(msg):
                try:
                    await account_manager.mark_unavailable(active_client, msg, fatal=True)
                except Exception:
                    pass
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
    # Un fallo de todos los bots (timeout, sin cuentas, error de red) NO es
    # «sin resultados». Antes se lanzaba "No results: ..." y la API lo convertía
    # en 404; el historial lo guardaba como no_results y ocultaba el error real.
    raise Exception(_mensaje_fallo(intentados, last_err))


def _segundos(texto: str):
    m = re.search(
        r"(\d+(?:[.,]\d+)?)\s*(?:s(?:eg|egundos)?)\b", texto or "", re.IGNORECASE
    )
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
