from __future__ import annotations
import asyncio
import re
import time
import uuid
from pathlib import Path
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
from config.bots import DNI_FREE_BOTS
from bot_pool import BotsNoDisponiblesError
from bot_commands import default_command_template, format_command
from query_context import (
    attempt_outcome_for_exception,
    record_bot_attempt,
    set_execution_meta,
)
from telegram.accounts import account_manager
from telegram.free_pairs import (
    construir_pares as _construir_pares,
    espera_pareja as _espera_pareja,
    marcar_pareja as _marcar_pareja,
    par_disponible as _par_disponible,
    reservar_pareja as _reservar_pareja,
    soltar_pareja as _soltar_pareja,
    soporta_pares as _soporta_pares,
)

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


def _campos_en_texto(texto: str) -> int:
    """Cuántos campos de ficha reconoce el parser en un mensaje (tolerante al formato)."""
    try:
        from parser import campos_reconocidos
        return int(campos_reconocidos(texto or ""))
    except Exception as exc:  # un fallo del parser no debe tumbar la consulta
        print(f"[PARSER] No se pudo contar campos: {exc}")
        return 0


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
    # Antes cualquier "DOCUMENTO ➾ 72928276 - 0" se tomaba por relleno, pero el
    # guion final es el dígito verificador que añaden los proveedores: eso
    # descartaba fichas reales y la consulta salía como «sin resultados».
    # Solo se considera inventado el relleno de ceros (00000000 - 0).
    documento_inventado = bool(
        re.search(r"(?:DOCUMENTO|DNI)\D{0,8}0{6,}\s*-\s*0\b", text_upper)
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
    para ese bot (p. ej. ``/dnix 12345678`` o ``/dni 12345678``).

    Se leen TODOS los mensajes nuevos (id posterior al baseline), no solo el
    último: algunos proveedores parten la ficha en dos mensajes (cabecera con
    estados intermedios y luego el bloque de datos) y otros editan el mensaje
    en el sitio. La ficha se reconoce con ``parse_bot_response``: basta que la
    respuesta contenga campos de identidad reconocibles con estructura libre
    (secciones o lista plana), sin exigir un formato de texto único.
    """
    comando = comando or f"/dni {dni}"
    inicio = time.monotonic()
    try:
        prior = await active_client.get_messages(bot, limit=10)
        baseline_id = max((m.id for m in prior), default=0)
    except Exception:
        baseline_id = 0

    await active_client.send_message(bot, comando)
    await asyncio.sleep(2)

    found_spam = None
    mejor_texto = ""
    mejor_msg = None
    mejor_campos = 0
    no_reconocido = ""

    for i in range(10):
        try:
            msgs = await active_client.get_messages(bot, limit=30)
        except Exception:
            msgs = []
        nuevos = sorted(
            (m for m in msgs or [] if m.id > baseline_id),
            key=lambda m: m.id,
        )
        if not nuevos:
            await asyncio.sleep(2)
            continue

        for msg in nuevos:
            text = msg.text or ""

            spam = _antispam_msg(text)
            if spam:
                found_spam = spam
                break

            # "SIN RESULTADOS" y demás: respuesta válida que dice que no hay datos.
            if is_sin_resultados(text):
                raise SinResultadosError(
                    f"No se encontraron datos para el DNI {dni}. "
                    "Verifica que el numero este bien escrito."
                )

            campos_msg = _campos_en_texto(text)
            if any(k in text.lower() for k in _WAIT_KWS) and campos_msg < 2:
                # Estado intermedio ("procesando...", "buscando..."): se espera.
                continue

            # Clasificación por filtros específicos del bot. Una respuesta
            # válida de no-encontrado NO penaliza al proveedor; un aviso de
            # mantenimiento sí; una respuesta desconocida se registra y se
            # informa como UNKNOWN_ERROR (nunca como «sin resultados»).
            clasif = classify_bot_response(
                text, bot_name=bot,
                has_media=bool(getattr(msg, "media", None)),
            )
            lat_ms = (time.monotonic() - inicio) * 1000
            if campos_msg < 2:
                if clasif.code in (NO_DATA_FOUND, NO_RESULTS):
                    log_bot_event(
                        bot_name=bot, query_type="dni", classification=clasif.code,
                        latency_ms=lat_ms, final_result="no_data", response_snippet=text,
                    )
                    raise SinResultadosError(
                        f"No se encontraron datos para el DNI {dni}. "
                        "Verifica que el numero este bien escrito."
                    )
                if clasif.code == INVALID_INPUT:
                    log_bot_event(
                        bot_name=bot, query_type="dni", classification=INVALID_INPUT,
                        latency_ms=lat_ms, final_result="invalid_input", response_snippet=text,
                    )
                    raise BotResponseError(
                        "El proveedor rechazó el formato del DNI.", code=INVALID_INPUT,
                    )
                if clasif.code in (BOT_UNAVAILABLE, PROVIDER_ERROR):
                    log_bot_event(
                        bot_name=bot, query_type="dni", classification=clasif.code,
                        latency_ms=lat_ms, final_result="provider_error", response_snippet=text,
                    )
                    raise BotResponseError(clasif.reason, code=clasif.code)

            # Mensaje de error del proveedor: no es ficha, se pasa al siguiente.
            if _es_mensaje_error(text):
                if campos_msg == 0:
                    raise RuntimeError(
                        f"{bot} respondió con error: {_resumir(text)}"
                    )

            if clasif.code == UNKNOWN_ERROR and campos_msg < 2 and text.strip():
                no_reconocido = text
                continue

            campos = _campos_en_texto(text)
            if campos >= 2 and campos > mejor_campos:
                mejor_campos = campos
                mejor_texto = text
                mejor_msg = msg

        if found_spam:
            break

        if mejor_msg is not None:
            if _ficha_es_vacia(mejor_texto):
                raise SinResultadosError(
                    f"No se encontraron datos para el DNI {dni}. "
                    "Verifica que el numero este bien escrito."
                )
            img_path = None
            if getattr(mejor_msg, "media", None):
                images_dir = static_base_dir / "images"
                images_dir.mkdir(parents=True, exist_ok=True)
                # PRIVACIDAD: nombre no adivinable. Antes era "{dni}.jpg"
                # y se servía sin auth en /api/static/images/{dni}.jpg.
                filename = f"{dni}_{uuid.uuid4().hex}.jpg"
                abs_path = images_dir / filename
                await mejor_msg.download_media(file=abs_path)
                img_path = f"images/{filename}"
            print(f"✅ Éxito con {bot} ({mejor_campos} campos)")
            return mejor_texto, img_path

        print(f"⏳ {bot} ({i+1}/10): respuesta intermedia...")
        await asyncio.sleep(2)

    if found_spam:
        raise RuntimeError(found_spam)
    if no_reconocido:
        log_bot_event(
            bot_name=bot, query_type="dni", classification=UNKNOWN_ERROR,
            latency_ms=(time.monotonic() - inicio) * 1000,
            final_result="unknown_response", response_snippet=no_reconocido,
        )
        raise BotResponseError(
            f"Respuesta no reconocida de {bot}", code=UNKNOWN_ERROR,
        )
    log_bot_event(
        bot_name=bot, query_type="dni", classification=BOT_NO_RESPONSE,
        latency_ms=(time.monotonic() - inicio) * 1000,
        final_result="timeout",
    )
    raise BotResponseError(f"{bot} no respondió con datos a tiempo", code=BOT_NO_RESPONSE)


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


def _cuenta_id(cliente) -> int | None:
    try:
        return account_manager.id_of(cliente)
    except Exception:
        return None


def _par_esta_libre(bot_pool, bot: str, cliente) -> bool:
    """True si esa cuenta puede usar ese bot ahora mismo."""
    if bot_pool is None or not hasattr(bot_pool, "par_disponible"):
        return True
    cid = _cuenta_id(cliente)
    if cid is None:
        return True
    try:
        return bool(bot_pool.par_disponible(bot, cid))
    except Exception:
        return True


def _marcar_par(bot_pool, bot: str, cliente, outcome: str,
                 error: str | None = None, segundos: int | None = None) -> None:
    """Registra el resultado en la combinación (bot, cuenta)."""
    if bot_pool is None or not hasattr(bot_pool, "marcar_par"):
        return
    cid = _cuenta_id(cliente)
    if cid is None:
        return
    try:
        bot_pool.marcar_par(bot, cid, outcome=outcome, error=error, segundos=segundos)
    except Exception as exc:
        print(f"[POOL] No se pudo marcar la combinación {bot}/{cid}: {exc}")


def _modo_pares(bot_pool) -> bool:
    """True si el pool lleva la disponibilidad por combinación (bot, cuenta).

    Con él el cooldown vive en la pareja y el bot se libera sin espera, para
    que la otra cuenta pueda usar el mismo bot enseguida. Los pools antiguos
    (pruebas, integraciones) conservan el cooldown por bot histórico.
    """
    return bool(bot_pool is not None and hasattr(bot_pool, "marcar_par"))


def _soltar_par(bot_pool, bot: str, cliente) -> None:
    """Suelta la reserva de la combinación sin poner cooldown."""
    if bot_pool is None or not hasattr(bot_pool, "liberar_par"):
        return
    cid = _cuenta_id(cliente)
    if cid is None:
        return
    try:
        bot_pool.liberar_par(bot, cid)
    except Exception as exc:
        print(f"[POOL] No se pudo soltar la combinación {bot}/{cid}: {exc}")


def _espera_minima_combinaciones(bot_pool, pares: list[tuple]) -> int:
    """Segundos hasta que alguna combinación probada vuelva a estar libre."""
    if bot_pool is None or not hasattr(bot_pool, "par_espera"):
        return 0
    esperas = []
    for bot, cliente in pares or []:
        cid = _cuenta_id(cliente)
        if cid is None:
            continue
        try:
            esperas.append(int(bot_pool.par_espera(bot, cid)))
        except Exception:
            continue
    return min(esperas) if esperas else 0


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

    last_err = None
    last_code = None
    intentados: list[str] = []

    # Rotación por COMBINACIÓN (bot, cuenta): se prueba primero la pareja que no
    # está en espera. Si una cuenta recibió un anti-spam con un bot, solo esa
    # pareja entra en cooldown; la otra cuenta puede seguir usando el mismo bot
    # al mismo tiempo. Solo si todas las cuentas de un bot están ocupadas se
    # pasa al siguiente bot.
    pares = _construir_pares(
        candidatos, lambda bot: _clientes_para(clients, bot)
    )
    if not pares:
        raise _sin_bots(bot_pool)

    en_espera: list[tuple[str, object]] = []
    for bot, active_client in pares:
        if not _par_disponible(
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
            print(
                f"[POOL] {bot} con {account_manager.label_of(active_client)} en espera; "
                "se prueba otra combinación."
            )
            continue
        if not _reservar_pareja(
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

        reservado_par = True
        marcado = False
        inicio_intento = time.monotonic()
        try:
            intentados.append(bot)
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
            _marcar_pareja(bot_pool, bot, active_client, "success")
            marcado = True
            await _liberar(bot_pool, bot, "success", aplicar_cooldown=False)
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(active_client),
                account_label=account_manager.label_of(active_client),
                duration_ms=(time.monotonic() - inicio_intento) * 1000,
                outcome="success", attempted=True, responded=True, response_complete=True,
            )
            return texto, img

        except SinResultadosError as e:
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(active_client),
                account_label=account_manager.label_of(active_client),
                duration_ms=(time.monotonic() - inicio_intento) * 1000,
                outcome="no_results", attempted=True, responded=True,
                response_complete=True, error_message=str(e),
            )
            _marcar_pareja(bot_pool, bot, active_client, "sin_resultados")
            marcado = True
            await _liberar(bot_pool, bot, "sin_resultados", aplicar_cooldown=False)
            raise
        except BotResponseError as e:
            print(f"⚠️ Error clasificado {bot}: {e.code}: {e}")
            msg = str(e)
            outcome = attempt_outcome_for_exception(e)
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(active_client),
                account_label=account_manager.label_of(active_client),
                duration_ms=(time.monotonic() - inicio_intento) * 1000,
                outcome=outcome, attempted=True,
                responded=outcome not in ("no_response", "timeout", "unavailable"),
                response_complete=False,
                error_code=getattr(e, "code", None), error_message=msg,
                reason_discarded=None if e.code == INVALID_INPUT else f"{e.code}: {msg}",
            )
            if e.code == INVALID_INPUT:
                # Error de formato del usuario: no penaliza al bot ni rota.
                _marcar_pareja(bot_pool, bot, active_client, "sin_resultados")
                marcado = True
                await _liberar(bot_pool, bot, "sin_resultados", aplicar_cooldown=False)
                raise
            _marcar_pareja(
                bot_pool, bot, active_client, "error", error=f"{e.code}: {msg}"
            )
            marcado = True
            await _liberar(
                bot_pool, bot, "error", error=f"{e.code}: {msg}",
                aplicar_cooldown=False,
            )
            last_err = msg
            last_code = e.code
            continue
        except Exception as e:
            print(f"⚠️ Err {bot}: {e}")
            msg = str(e)
            outcome = attempt_outcome_for_exception(e)
            record_bot_attempt(
                bot=bot, service="telegram",
                account_id=account_manager.id_of(active_client),
                account_label=account_manager.label_of(active_client),
                duration_ms=(time.monotonic() - inicio_intento) * 1000,
                outcome=outcome, attempted=True,
                responded=outcome not in ("no_response", "timeout", "unavailable", "connection_error"),
                response_complete=False,
                error_code=type(e).__name__, error_message=msg,
                reason_discarded=msg,
            )
            if active_client is not None and _error_cuenta_fatal(msg):
                try:
                    await account_manager.mark_unavailable(active_client, msg, fatal=True)
                except Exception:
                    pass
            if "POR FAVOR ESPERA" in msg:
                segundos = _segundos(msg)
                _marcar_pareja(
                    bot_pool, bot, active_client, "antispam",
                    error=msg, segundos=segundos,
                )
                marcado = True
                await _liberar(
                    bot_pool, bot, "antispam", error=msg,
                    segundos=segundos, aplicar_cooldown=False,
                )
            else:
                _marcar_pareja(
                    bot_pool, bot, active_client, "error", error=msg
                )
                marcado = True
                await _liberar(
                    bot_pool, bot, "error", error=msg, aplicar_cooldown=False
                )
            last_err = msg
            continue
        finally:
            if reservado_par and not marcado:
                _soltar_pareja(bot_pool, bot, active_client)

    if last_err and "POR FAVOR ESPERA" in str(last_err):
        # Todas las combinaciones en espera: se informa cuánto falta lo mínimo
        # entre las probadas y las que ya estaban en espera al empezar.
        espera = _espera_minima_combinaciones(bot_pool, pares + en_espera)
        raise BotsNoDisponiblesError(
            "El servicio está temporalmente ocupado. Vuelve a intentarlo en unos segundos.",
            reintentar_en=espera or 60,
        )
    if intentados:
        # Un fallo de todos los bots (timeout, sin cuentas, error de red) NO es
        # «sin resultados». Se conserva el código del último fallo clasificado
        # para que la API responda BOT_NO_RESPONSE / UNKNOWN_ERROR / etc.
        mensaje = _mensaje_fallo(intentados, last_err)
        if last_code:
            raise BotResponseError(mensaje, code=last_code)
        raise Exception(mensaje)
    if en_espera:
        # Ninguna combinación estaba libre: se dice cuándo se podrá reintentar.
        espera = _espera_minima_combinaciones(bot_pool, en_espera)
        raise BotsNoDisponiblesError(
            "El servicio está temporalmente ocupado. Vuelve a intentarlo en unos segundos.",
            reintentar_en=espera or 60,
        )
    raise _sin_bots(bot_pool)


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
