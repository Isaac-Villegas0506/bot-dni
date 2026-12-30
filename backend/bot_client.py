"""
bot_client.py — Thin wrapper de compatibilidad.
────────────────────────────────────────────────
Este archivo mantiene la API pública original de BotClient para que
main.py no requiera cambios.

DOS FAMILIAS DE BOTS
────────────────────
  PREMIUM  → @Bitxdatabot  (telegram/bitx_client.py + telegram/bitx_parser.py)
             Todas las consultas de pago: RENIEC full, C4, DNI virtuales,
             hogar/familiares, telefonía, denuncias, facial y Seeker.

  GRATIS   → pool de telegram/bots/  (@SeleneSearch_Bot, @DEALERDATABOT,
             @HexDataBOT, @ImperialData_bot...). DNI básico, nombre,
             operadora, récord vehicular, fiscalía.

La migración a BitxData se hizo el 2026-11-26 porque @Infordata1_bot
(que cubría casi todo lo premium) dejó de ser un bot de consultas.
"""

import os
import time
from pathlib import Path
from telethon import TelegramClient
from telethon.sessions import StringSession

# ── Re-exportar SinResultadosError para compatibilidad con main.py ─────────
from telegram.exceptions import SinResultadosError, BotResponseError   # noqa: F401 — usado por main.py

# ── Cliente PREMIUM (BitxData) ─────────────────────────────────────────────
from telegram.bitx_client import run_command as _bitx_run
from telegram.bitx_client import probe_command as _bitx_probe
from telegram.bitx_client import probe_callback as _bitx_probe_callback

# ── Gestor de cuentas (multi-sesión) ──────────────────────────────────────
from telegram.accounts import account_manager

# ── Módulos especializados del POOL GRATUITO ───────────────────────────────
# (todo lo premium vive ahora en telegram/bitx_client.py)
from telegram.bots.reniec.dni_gratis import query_dni_gratis
from telegram.bots.reniec.busqueda_por_nombre import busqueda_por_nombre
from telegram.bots.fiscalia.fiscalia import query_fiscalia
from telegram.bots.telefonia.operadora import query_operadora as _query_operadora
from telegram.bots.telefonia.telefono import (
    query_telx as _query_telx, query_cel as _query_cel, TARGET_BOT as TEL_BOT,
)
from telegram.bots.vehiculos.vehiculos import (
    query_record as _query_record, TARGET_BOT as VEHICLE_BOT,
)
from config.bots import FISCALIA_BOT
from query_context import record_bot_attempt, set_execution_meta


def _static_dir() -> Path:
    """Retorna el directorio static/ del backend."""
    return Path(__file__).parent.absolute() / "static"


class BotClient:
    """
    Wrapper de compatibilidad. Mantiene la API original para que main.py
    no requiera modificaciones.

    Cada método delega a la función especializada del paquete telegram/bots/.
    """

    def __init__(self):
        self.api_id = os.getenv("TELEGRAM_API_ID")
        self.api_hash = os.getenv("TELEGRAM_API_HASH")

        session_string = os.getenv("TELEGRAM_SESSION_STRING")
        if session_string:
            print("[OK] Usando StringSession desde variable de entorno")
            self.client = TelegramClient(
                StringSession(session_string), self.api_id, self.api_hash
            )
        else:
            session_path = str(Path(__file__).parent / "anon")
            self.client = TelegramClient(session_path, self.api_id, self.api_hash)

        self.target_bot = os.getenv("TARGET_BOT_USERNAME")
        self.name_search_bot = os.getenv("NAME_SEARCH_BOT", "@SINGDATA_BOT")
        self.bot_pool = None  # Set externally by main.py

        # Bot PREMIUM (BitxData). Configurable por entorno.
        self.premium_bot = os.getenv("BITX_BOT_USERNAME", "@InfOrDAtaa1_BoT")

        # Cliente secundario para balanceo de carga
        session_string2 = os.getenv("TELEGRAM_SESSION_STRING_2")
        self.client2 = None
        if session_string2:
            print("[OK] Usando StringSession 2 para balanceo de carga")
            api_id2  = int(os.getenv("TELEGRAM_API_ID_2", self.api_id))
            api_hash2 = os.getenv("TELEGRAM_API_HASH_2", self.api_hash)
            self.client2 = TelegramClient(
                StringSession(session_string2), api_id2, api_hash2
            )

        # Gestor multi-cuenta: decide qué cuenta hace lo gratis y cuál lo premium.
        # Se carga desde la base en startup (ver main.py). Si no hay cuentas en
        # la base, cae a los clientes del .env de arriba.
        self.accounts = account_manager

        # Configuración premium
        self.premium_group_id = int(os.getenv("TELEGRAM_GROUP_ID", "0"))
        self.premium_bot_id   = int(os.getenv("TELEGRAM_PREMIUM_BOT_ID", "0"))

    def _usa_legacy(self) -> bool:
        """Sólo se conectan las sesiones antiguas del .env si no hay cuentas en BD.

        En producción las cuentas se cargan de `telegram_accounts` (3 y 5); las
        sesiones legacy `TELEGRAM_SESSION_STRING*` ya no se usan para consultar
        y conectarlas provocaba `AuthKeyDuplicatedError` al compartir la misma
        clave en dos procesos (por ejemplo, una prueba local).
        """
        try:
            return not (self.accounts.loaded and self.accounts.has_clients())
        except Exception:
            return True

    async def start(self):
        print("[BOT] (Re)Iniciando cliente Telegram...")
        try:
            if not self._usa_legacy():
                print("[BOT] Cuentas gestionadas desde PostgreSQL; clientes legacy .env omitidos.")
                return
            if not self.client.is_connected():
                await self.client.connect()
            if not await self.client.is_user_authorized():
                print("❌ ERROR CRÍTICO: Cliente 1 no autorizado o sesión inválida.")
            if self.client2:
                print("🤖 Iniciando cliente Telegram secundario...")
                if not self.client2.is_connected():
                    await self.client2.connect()
                if not await self.client2.is_user_authorized():
                    print("[ERROR] Cliente 2 no autorizado o sesión inválida.")
        except Exception as e:
            print(f"❌ Error conectando: {e}")
            if "AuthKeyDuplicatedError" in str(e):
                print("⚠️ ADVERTENCIA: Sesión duplicada. En Render usa --workers 1.")

    async def stop(self):
        try:
            if self.client.is_connected():
                await self.client.disconnect()
            if self.client2 and self.client2.is_connected():
                await self.client2.disconnect()
        except Exception:
            pass
        await self.accounts.stop_all()

    async def _ensure_connection(self):
        try:
            if self._usa_legacy():
                if not self.client.is_connected():
                    await self.client.connect()
                if self.client2 and not self.client2.is_connected():
                    await self.client2.connect()
            await self.accounts.ensure_connected()
        except Exception as e:
            print(f"🔄 Error en _ensure_connection: {e}. Reconectando...")
            try:
                if self._usa_legacy():
                    await self.client.disconnect()
                    await self.client.connect()
                    if self.client2:
                        await self.client2.disconnect()
                        await self.client2.connect()
                await self.accounts.ensure_connected()
            except Exception:
                pass

    # ── Selección de cuenta ──────────────────────────────────────────────

    def _free_clients(self, consulta: str = "") -> list:
        """
        Cuentas para las consultas gratuitas (rol 'free' o 'both').

        Sin fallback: lo gratis nunca sale por la cuenta premium. Si no hay
        ninguna cuenta gratis, la lista va vacía y cada consulta falla con
        "No hay ninguna cuenta de Telegram habilitada para consultas gratuitas".
        `consulta` solo sirve para dejar en el log qué consulta usa qué cuenta.
        """
        clients = self.accounts.free_clients()
        ids = [self.accounts.label_of(c) for c in clients]
        print(f"[CUENTA] consulta={consulta or '?'} tipo=GRATIS cuentas={ids}")
        return clients

    def _clientes_por_bot(self, kind: str):
        """Devuelve una función (bot) -> cuentas autorizadas para ese bot.

        La selección se guarda por bot en `bot_accounts` (vía BotPool). Sin
        selección explícita se usan todas las cuentas gratuitas habilitadas.
        Si hay selección, solo se devuelven esas cuentas; nunca se cae a otras.
        """
        def resolver(bot):
            permitidas = None
            try:
                if self.bot_pool is not None and hasattr(self.bot_pool, "account_ids_for"):
                    permitidas = self.bot_pool.account_ids_for(bot)
            except Exception:
                permitidas = None
            clientes = self.accounts.clients_for_bot(permitidas)
            ids = [self.accounts.label_of(c) for c in clientes]
            print(f"[CUENTA] bot={bot} cuentas_autorizadas={ids or 'ninguna'}")
            return clientes
        return resolver

    def _premium_client(self, consulta: str = ""):
        """
        Cuenta de las consultas de pago (rol 'premium' o 'both').

        Sin fallback a la sesión del .env: lo premium nunca sale por la cuenta gratis.
        """
        client = self.accounts.premium_client()
        label = self.accounts.label_of(client) if client else None
        print(f"[CUENTA] consulta={consulta or '?'} tipo=PREMIUM cuenta={label}")
        return client


    # ── Helpers de BitxData (PREMIUM) ────────────────────────────────────

    async def _bitx(self, command_key: str, argument: str = "", file_path: str | None = None) -> dict:
        """
        Ejecuta un comando en @Bitxdatabot y devuelve un dict plano.

        Normaliza la respuesta del bot (texto + archivos/fotos) al formato
        que consumen los endpoints de main.py.
        """
        await self._ensure_connection()
        premium = self._premium_client(command_key)
        if premium is None:
            raise Exception("No hay ninguna cuenta de Telegram habilitada para consultas premium.")
        etiqueta_cuenta = self.accounts.label_of(premium)
        cuenta_id = self.accounts.id_of(premium)
        set_execution_meta(
            bot_username=self.premium_bot,
            account_label=etiqueta_cuenta,
            account_id=cuenta_id,
            service="telegram_bitx",
        )
        inicio = time.monotonic()
        try:
            result = await _bitx_run(
                premium,
                command_key,
                argument,
                _static_dir(),
                bot_username=self.premium_bot,
                file_path=file_path,
            )
        except SinResultadosError as exc:
            record_bot_attempt(
                bot=self.premium_bot, service="telegram_bitx",
                account_id=cuenta_id, account_label=etiqueta_cuenta,
                command=command_key, duration_ms=(time.monotonic() - inicio) * 1000,
                outcome="no_results", attempted=True, responded=True,
                response_complete=True, error_message=str(exc),
            )
            raise
        except BotResponseError as exc:
            code = str(getattr(exc, "code", "") or "")
            outcome = {
                "BOT_NO_RESPONSE": "no_response",
                "BOT_UNAVAILABLE": "unavailable",
                "INVALID_INPUT": "invalid_input",
                "PROVIDER_ERROR": "provider_error",
                "UNKNOWN_ERROR": "unexpected_response",
                "SERVER_TIMEOUT": "timeout",
            }.get(code.upper(), "provider_error")
            record_bot_attempt(
                bot=self.premium_bot, service="telegram_bitx",
                account_id=cuenta_id, account_label=etiqueta_cuenta,
                command=command_key, duration_ms=(time.monotonic() - inicio) * 1000,
                outcome=outcome, attempted=True, responded=outcome not in ("no_response", "timeout"),
                response_complete=False, error_code=code or None,
                error_message=str(exc), reason_discarded=str(exc),
            )
            raise
        except Exception as exc:
            record_bot_attempt(
                bot=self.premium_bot, service="telegram_bitx",
                account_id=cuenta_id, account_label=etiqueta_cuenta,
                command=command_key, duration_ms=(time.monotonic() - inicio) * 1000,
                outcome="timeout" if "timeout" in str(exc).lower() else "connection_error",
                attempted=True, responded=False, response_complete=False,
                error_code=type(exc).__name__, error_message=str(exc),
                reason_discarded=str(exc),
            )
            raise
        record_bot_attempt(
            bot=self.premium_bot, service="telegram_bitx",
            account_id=cuenta_id, account_label=etiqueta_cuenta,
            command=command_key, duration_ms=(time.monotonic() - inicio) * 1000,
            outcome="success", attempted=True, responded=True, response_complete=True,
        )
        return result.to_dict()

    async def probe_premium(self, texto: str, duration: float = 60.0) -> dict:
        """Herramienta de diagnóstico: envía un comando y devuelve la respuesta cruda."""
        await self._ensure_connection()
        premium = self._premium_client("probe")
        if premium is None:
            raise Exception("No hay ninguna cuenta de Telegram habilitada para consultas premium.")
        return await _bitx_probe(
            premium,
            texto,
            bot_username=self.premium_bot,
            duration=duration,
        )

    async def probe_premium_callback(self, *, click_data: str | None = None,
                                     click_text: str | None = None,
                                     duration: float = 30.0) -> dict:
        """Diagnóstico: pulsa un botón inline reciente del bot y captura la respuesta."""
        await self._ensure_connection()
        premium = self._premium_client("probe_callback")
        if premium is None:
            raise Exception("No hay ninguna cuenta de Telegram habilitada para consultas premium.")
        return await _bitx_probe_callback(
            premium,
            bot_username=self.premium_bot,
            click_data=click_data,
            click_text=click_text,
            duration=duration,
        )

    async def probe_free_bot(self, account_id: int, texto: str, bot: str = "@SINGDATA_BOT",
                             duration: float = 60.0) -> dict:
        """Diagnóstico: envía un comando a un bot gratuito con una cuenta concreta."""
        await self._ensure_connection()
        client = self.accounts.client_by_id(int(account_id))
        if client is None:
            raise Exception(f"Cuenta {account_id} no cargada.")
        if not client.is_connected():
            await client.connect()
        from telegram.free_probe import probe_messages
        return await probe_messages(client, bot, texto, duration=duration)

    # ── Métodos GRATIS (pool de bots) ────────────────────────────────────

    async def query_bot(self, dni, solo_bot=None):
        """Consulta DNI gratuita — pool de bots gratis con cooldown por bot."""
        await self._ensure_connection()
        return await query_dni_gratis(
            self._clientes_por_bot("dni_gratis"), self.bot_pool, str(dni), _static_dir(),
            solo_bot=solo_bot,
        )

    async def search_with_sirius(self, nombres, paterno, materno, solo_bot=None):
        """Búsqueda por nombre — pool de bots gratis con cooldown por bot."""
        await self._ensure_connection()
        return await busqueda_por_nombre(
            self._clientes_por_bot("nombre"), self.bot_pool,
            nombres, paterno, materno, _static_dir(), solo_bot=solo_bot,
        )

    def parse_sirius_re(self, text):
        """Parser de resultados por nombre — reutilizado desde busqueda_por_nombre."""
        from telegram.bots.reniec.busqueda_por_nombre import _parse_sirius_re
        return _parse_sirius_re(text)

    async def query_fiscalia_bot(self, target: str, option_type: str) -> dict:
        """Consulta Fiscalía — pool de bots gratis."""
        await self._ensure_connection()
        clientes = self._clientes_por_bot("fiscalia")(FISCALIA_BOT)
        return await query_fiscalia(
            clientes, target, option_type, _static_dir(), bot_pool=self.bot_pool
        )

    async def query_operadora(self, phone: str, solo_bot: str | None = None) -> dict:
        """Consulta operadora — pool de bots gratis con cooldown por bot."""
        await self._ensure_connection()
        return await _query_operadora(
            self._clientes_por_bot("operadora"), phone,
            bot_pool=self.bot_pool, solo_bot=solo_bot,
        )

    async def query_telx(self, dni: str) -> dict:
        """Teléfonos por DNI — pool de bots gratis."""
        await self._ensure_connection()
        return await _query_telx(
            self._clientes_por_bot("telx")(TEL_BOT), dni, bot_pool=self.bot_pool
        )

    async def query_cel(self, phone: str) -> dict:
        """Titular por número — pool de bots gratis."""
        await self._ensure_connection()
        return await _query_cel(
            self._clientes_por_bot("cel")(TEL_BOT), phone, bot_pool=self.bot_pool
        )

    async def query_record(self, target: str) -> dict:
        """Récord vehicular — pool de bots gratis."""
        await self._ensure_connection()
        return await _query_record(
            self._clientes_por_bot("record")(VEHICLE_BOT), target, _static_dir(),
            bot_pool=self.bot_pool,
        )

    # ── Vehículos por placa (BitxData) ───────────────────────────────────

    async def query_vehiculo_placa(self, placa: str) -> dict:
        """Datos registrales del vehículo — /implaca"""
        return await self._bitx("vehiculo_placa", str(placa).upper())

    async def query_soat(self, placa: str) -> dict:
        """Certificado SOAT — /soatpdf (devuelve PDF + datos de la póliza)"""
        return await self._bitx("soat", str(placa).upper())

    async def query_revitec(self, placa: str) -> dict:
        """
        Revisión técnica — /revitecpdf

        El bot manda una imagen PNG por cada año de revisión y, al final,
        un texto con el resumen. El texto puede llegar en varios mensajes.
        """
        return await self._bitx("revitec", str(placa).upper())

    async def query_tiveg(self, placa: str) -> dict:
        """TIVE (tarjeta de identificación vehicular) — /tiveg"""
        return await self._bitx("tiveg", str(placa).upper())

    # ── Requisitorias y actas ────────────────────────────────────────────

    async def query_requisitorias(self, dni: str) -> dict:
        """Requisitorias PNP — /rq (devuelve PDF + estado de la consulta)"""
        return await self._bitx("requisitorias", str(dni))

    async def query_acta_nacimiento(self, dni: str) -> dict:
        """Acta de nacimiento — /actana <dni>"""
        return await self._bitx("acta_nacimiento", str(dni))

    async def query_acta_defuncion(self, dni: str, fecha: str) -> dict:
        """
        Acta de defunción — /actdef <dni> <DD-MM-AAAA>

        El bot exige la fecha del acta en formato DD-MM-AAAA.
        """
        return await self._bitx("acta_defuncion", f"{dni} {fecha}")

    # ── SUNAT (RUC) ──────────────────────────────────────────────────────

    async def query_ruc_por_dni(self, dni: str) -> dict:
        """
        RUC 10 asociado a un DNI — /rucdni

        Solo devuelve resultado si la persona tiene RUC de persona natural
        con negocio. Si no, el bot responde "sin resultados".
        """
        return await self._bitx("ruc_por_dni", str(dni))

    async def query_ruc_razon_social(self, razon_social: str) -> dict:
        """
        Busca RUC por nombre de empresa — /rucsocial

        El bot puede devolver varias empresas. Con algunos nombres responde
        "No se pudo completar la consulta" y el sondeo espera hasta agotar el
        timeout, así que se deja un margen amplio.
        """
        return await self._bitx("ruc_razon_social", str(razon_social).strip().upper())

    # ── Propiedades / SUNARP ─────────────────────────────────────────────

    async def query_boleta_informativa(self, placa: str) -> dict:
        """Boleta informativa SUNARP — /bol (PDF)"""
        return await self._bitx("boleta_informativa", str(placa).upper())

    async def query_tarjeta_propiedad(self, placa: str) -> dict:
        """
        Tarjeta de propiedad — /tarjpro

        El bot exige el guion en la placa (ABC-123). Devuelve dos imágenes:
        frontal y trasera.
        """
        return await self._bitx("tarjeta_propiedad", str(placa).upper())

    async def query_propiedades_pdf(self, dni: str) -> dict:
        """Propiedades registradas de una persona — /propdf (PDF)"""
        return await self._bitx("propiedades_pdf", str(dni))

    # ── Recetas médicas ──────────────────────────────────────────────────

    async def query_receta_essalud(self, nombre: str, dni: str, edad: str, medicamentos: str) -> dict:
        """Receta EsSalud — /ressalud Nombre|DNI|Edad|Medicamentos"""
        arg = f"{nombre}|{dni}|{edad}|{medicamentos}"
        return await self._bitx("receta_essalud", arg)

    async def query_receta_laluz(self, nombre: str, dni: str, edad: str, provincia: str,
                                 diagnostico: str, medicamentos: str) -> dict:
        """
        Receta La Luz — /rlaluz Nombre|DNI|Edad|Provincia|Diagnóstico|Medicamentos

        Este comando pide dos campos más que los otros: provincia y diagnóstico.
        """
        arg = f"{nombre}|{dni}|{edad}|{provincia}|{diagnostico}|{medicamentos}"
        return await self._bitx("receta_laluz", arg)

    async def query_receta_minsa(self, nombre: str, dni: str, edad: str, medicamentos: str) -> dict:
        """Receta MINSA — /rminsa Nombre|DNI|Edad|Medicamentos"""
        arg = f"{nombre}|{dni}|{edad}|{medicamentos}"
        return await self._bitx("receta_minsa", arg)

    # ── Pagos reales (vouchers) ──────────────────────────────────────────
    # El formato exacto de cada comando está documentado en el bot. Los campos
    # van separados por «|» y el orden cambia según la entidad: en Yape/Plin el
    # nombre va primero y el monto al final; en los bancos, el monto va primero.

    async def query_voucher_yape(self, nombre: str, numero: str, tipo: str, monto: str) -> dict:
        """Voucher Yape — /yape Nombre | Número | Yape|Plin | Monto"""
        arg = f"{nombre} | {numero} | {tipo} | {monto}"
        return await self._bitx("voucher_yape", arg)

    async def query_voucher_plin(self, nombre: str, numero: str, tipo: str, monto: str) -> dict:
        """Voucher Plin — /plin Nombre | Número | Yape|Plin | Monto"""
        arg = f"{nombre} | {numero} | {tipo} | {monto}"
        return await self._bitx("voucher_plin", arg)

    async def query_voucher_bcp(self, monto: str, nombres: str, apellidos: str,
                                numero: str, tipo: str) -> dict:
        """Voucher BCP — /bcp Monto | Nombres | Apellidos | Número | Tipo"""
        arg = f"{monto} | {nombres} | {apellidos} | {numero} | {tipo}"
        return await self._bitx("voucher_bcp", arg)

    async def query_voucher_ibk(self, monto: str, nombre: str, numero: str,
                                tipo: str) -> dict:
        """Voucher Interbank — /ibk Monto | Nombre completo | Número | Tipo"""
        arg = f"{monto} | {nombre} | {numero} | {tipo}"
        return await self._bitx("voucher_ibk", arg)

    async def query_voucher_sco(self, monto: str, nombre: str, numero: str,
                                tipo: str) -> dict:
        """Voucher Scotiabank — /sco Monto | Nombre completo | Número | Tipo"""
        arg = f"{monto} | {nombre} | {numero} | {tipo}"
        return await self._bitx("voucher_sco", arg)

    async def query_voucher_agora(self, monto: str, nombre: str, numero: str,
                                  opcion: str) -> dict:
        """Voucher Ágora — /agora Monto | Nombre | Número | Opción (1-5)"""
        arg = f"{monto} | {nombre} | {numero} | {opcion}"
        return await self._bitx("voucher_agora", arg)

    async def query_voucher_sipe(self, monto: str, nombre: str, numero: str,
                                 opcion: str) -> dict:
        """Voucher Sipe — /sipe Monto | Nombre | Número | Opción (1-5)"""
        arg = f"{monto} | {nombre} | {numero} | {opcion}"
        return await self._bitx("voucher_sipe", arg)

    # ── Venezuela (SAIME) ────────────────────────────────────────────────
    # El /nmve pide nombres y apellidos separados por «|», sin espacios:
    #   /nmve NOM1|AP1|AP2
    # La cédula va sola y con sus ceros a la izquierda:
    #   /ce 007178890

    async def query_venezolanos_nombres(self, nombres: str, apellido1: str,
                                        apellido2: str) -> dict:
        """Búsqueda por nombres en Venezuela — /nmve NOM1|AP1|AP2"""
        arg = f"{nombres}|{apellido1}|{apellido2}"
        return await self._bitx("nombres_venezuela", arg)

    async def query_cedula_venezolana(self, cedula: str) -> dict:
        """Cédula venezolana — /ce Número (foto, huella y firma)"""
        return await self._bitx("cedula_venezolana", str(cedula))

    # ── Estudios (MINEDU / SUNEDU) ───────────────────────────────────────

    async def query_notas_minedu(self, dni: str) -> dict:
        """Certificados de estudio MINEDU — /minedu <dni> (texto + PDF)"""
        return await self._bitx("notas_minedu", str(dni))

    async def query_titulos_sunedu(self, dni: str) -> dict:
        """Grados y títulos SUNEDU — /sunedu <dni> (solo texto)"""
        return await self._bitx("titulos_sunedu", str(dni))

    # ── Descansos médicos ────────────────────────────────────────────────
    # Los tres comandos usan pipes y fechas; el orden de los campos cambia
    # entre EsSalud/MINSA y La Luz, así que se documenta en cada método.

    async def query_descanso_essalud(self, hospital: str, nombre: str, dni: str,
                                     motivo: str, inicio: str, fin: str) -> dict:
        """Descanso EsSalud — /dessalud Hospital|Nombre|DNI|Motivo|Inicio|Fin"""
        arg = f"{hospital}|{nombre}|{dni}|{motivo}|{inicio}|{fin}"
        return await self._bitx("descanso_essalud", arg)

    async def query_descanso_laluz(self, nombre: str, dni: str, provincia: str,
                                   diagnostico: str, especialidad: str, dias: str,
                                   fecha: str, hora: str) -> dict:
        """Descanso La Luz — /dlaluz Nombre|DNI|Provincia|Diagnostico|Especialidad|Dias|Fecha|Hora"""
        arg = f"{nombre}|{dni}|{provincia}|{diagnostico}|{especialidad}|{dias}|{fecha}|{hora}"
        return await self._bitx("descanso_laluz", arg)

    async def query_descanso_minsa(self, hospital: str, nombre: str, dni: str,
                                   motivo: str, inicio: str, fin: str) -> dict:
        """Descanso MINSA — /dminsa Hospital|Nombre|DNI|Motivo|Inicio|Fin"""
        arg = f"{hospital}|{nombre}|{dni}|{motivo}|{inicio}|{fin}"
        return await self._bitx("descanso_minsa", arg)

    async def query_compras_persona(self, dni: str) -> dict:
        return await self._bitx("compras_sunat", str(dni))

    async def query_historial_trabajos(self, dni: str) -> dict:
        return await self._bitx("historial_trabajos", str(dni))

    async def query_sunat_pdf(self, ruc: str) -> dict:
        """Ficha RUC en PDF — /sunatpdf"""
        return await self._bitx("sunat_pdf", str(ruc))

    async def query_acta_matrimonio(self, dni_ella: str, dni_el: str, fecha: str) -> dict:
        """
        Acta de matrimonio — /actmat <dni_ella> <dni_el> <DD-MM-AAAA>

        El bot pide primero el DNI de ella y luego el de él.
        """
        return await self._bitx("acta_matrimonio", f"{dni_ella} {dni_el} {fecha}")

    # ── Métodos PREMIUM (BitxData) ───────────────────────────────────────

    async def search_premium_group(self, dni) -> dict:
        """DNI Premium / RENIEC Full Biometría — /dnif"""
        return await self._bitx("dni_premium", str(dni))

    async def query_dni_premium_online(self, dni) -> dict:
        """RENIEC Online NV3 — /dni"""
        return await self._bitx("dni", str(dni))

    async def query_metadata(self, dni: str) -> dict:
        """Info Global / Reporte Seeker PDF — /seekerpdf"""
        return await self._bitx("seekerpdf", str(dni))

    async def query_telp(self, phone: str) -> dict:
        """Telefonía completa (titular de línea) — /telp"""
        return await self._bitx("telp", str(phone))

    async def query_fonos(self, dni: str) -> dict:
        """Líneas asociadas a un DNI — /fonos"""
        return await self._bitx("fonos", str(dni))

    async def generate_c4_blue(self, dni) -> dict:
        """Ficha C4 Azul — /c4a"""
        return await self._bitx("c4_azul", str(dni))

    # ── Certificados de antecedentes ─────────────────────────────────────
    # Devuelven los datos del titular en el texto y un PDF con el certificado.

    async def generate_ant_policiales(self, dni) -> dict:
        """Certificado de Antecedentes Policiales — /antpol"""
        return await self._bitx("ant_policiales", str(dni))

    async def generate_ant_penales(self, dni) -> dict:
        """Certificado de Antecedentes Penales — /antpen"""
        return await self._bitx("ant_penales", str(dni))

    async def generate_ant_judiciales(self, dni) -> dict:
        """Certificado de Antecedentes Judiciales — /antjud"""
        return await self._bitx("ant_judiciales", str(dni))

    async def query_medidas_proteccion(self, dni) -> dict:
        """
        Medidas de protección (SIDPOL) — /medprotec

        El bot responde con un formato jerárquico (medida → agresores) y lo
        parte en varios mensajes según la cantidad. El parser plano no sirve
        aquí, así que se usa medidas_parser para reconstruir la estructura.
        """
        result = await self._bitx("medidas_proteccion", str(dni))
        crudo = result.get("raw_text") or ""

        from telegram.medidas_parser import parse_medidas
        datos = parse_medidas(crudo)
        datos["dni_consultado"] = str(dni)
        return datos

    async def generate_c4_inscripcion(self, dni) -> dict:
        """Ficha C4 Inscripción — /c4i"""
        return await self._bitx("c4_inscripcion", str(dni))

    async def generate_dni_electronico(self, dni) -> dict:
        """DNI Electrónico — /dnivel (2 fotos + datos)"""
        return await self._bitx("dni_electronico", str(dni))

    async def generate_dni_azul(self, dni) -> dict:
        """DNI Virtual Azul — /dniv (2 fotos + datos)"""
        return await self._bitx("dni_azul", str(dni))

    async def generate_dni_amarillo(self, dni) -> dict:
        """DNI Amarillo — /dniva (2 fotos + datos)"""
        return await self._bitx("dni_amarillo", str(dni))

    async def generate_hogar(self, dni) -> dict:
        """Reporte SISFOH / Hogar — /hogar"""
        return await self._bitx("hogar", str(dni))

    async def generate_arbol_texto(self, dni) -> dict:
        """Árbol genealógico en texto — /ag"""
        return await self._bitx("arbol_texto", str(dni))

    async def generate_arbol_visual(self, dni) -> dict:
        """Árbol visual (imagen) — /agv"""
        return await self._bitx("arbol_visual", str(dni))

    async def query_arbol_visual_pdf(self, dni: str) -> dict:
        """Árbol visual completo en PDF — /agvpdf"""
        return await self._bitx("arbol_visual_pdf", str(dni))

    async def generate_facial(self, file_path: str) -> dict:
        """Búsqueda facial — /reco (envía la imagen)"""
        return await self._bitx("facial", file_path=file_path)

    async def query_denuncias(self, target: str) -> dict:
        """Denuncias por DNI — /denuncias"""
        return await self._bitx("denuncias", str(target))

    async def query_denuncias_placa(self, placa: str) -> dict:
        """Denuncias por placa — /pladenuncias"""
        return await self._bitx("denuncias_placa", str(placa))

    async def query_delitos(self, query_type: str, target: str) -> dict:
        """
        Denuncias/Delitos.

        ``query_type`` puede ser 'dni'/'antper' (denuncias por DNI) o
        'placa' (denuncias por placa). Antecedentes penales/judiciales/
        policiales NO tienen comando en BitxData: se mantienen desactivados.
        """
        if query_type in ("placa", "denuncias_placa"):
            return await self.query_denuncias_placa(target)
        return await self.query_denuncias(target)
