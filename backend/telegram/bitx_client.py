"""
telegram/bitx_client.py
───────────────────────
Cliente para @Bitxdatabot — el bot PREMIUM del sistema.

DIFERENCIAS CLAVE CON EL RESTO DE BOTS
──────────────────────────────────────
1. **Mensajes múltiples**: un comando puede devolver N mensajes.
   Ej. ``/dnif`` → 1 texto + 4 fotos. ``/dnivel`` → 2 fotos + texto.
   ``/denuncias`` → 1 PDF + 1 texto (o varios si hay muchas denuncias).
2. **Mensaje de progreso**: el bot responde ``⏳ GENERANDO ...`` y el
   resultado real llega 20-60 s después. Ese primer mensaje NO es el resultado.
3. **Anti-spam** por cuenta (3 s). Dos comandos seguidos pueden cruzarse.
4. **Coste**: cada comando descuenta créditos de la cuenta de Telegram del
   sistema (no del usuario web). El precio está en ``BOT_COMMANDS``.

Este módulo se comunica con el bot y delega el parseo en ``bitx_parser``.
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from telegram.bitx_parser import (
    is_progress_message,
    is_sin_resultados,
    mensaje_legible,
    merge_numeros,
    parse_bitx_response,
    parse_lineas_txt,
)
from telegram.exceptions import SinResultadosError, BotResponseError
from telegram.error_classifier import (
    BOT_NO_RESPONSE,
    BOT_UNAVAILABLE,
    INVALID_INPUT,
    PROVIDER_ERROR,
    classify_bot_response,
    log_bot_event,
)

# ── Configuración de comandos ────────────────────────────────────────────────
# (comando, tiempo_maximo_segundos, etiqueta)
# `timeout` es el techo de espera total, no una espera fija: el bucle sondea
# cada POLL_INTERVAL y corta en cuanto llega el resultado. Los valores salen de
# medir el bot real (los más lentos: /dniv ~106 s, /seekerpdf ~99 s).
BOT_COMMANDS: dict[str, dict] = {
    # RENIEC
    "dni":              {"cmd": "/dni",   "timeout": 60,  "label": "RENIEC ONLINE"},
    "dni_premium":      {"cmd": "/dnif",  "timeout": 120, "label": "RENIEC FULL BIOMETRIA"},
    "dni_azul":         {"cmd": "/dniv",  "timeout": 210, "label": "DNI VIRTUAL (AZUL)"},
    "dni_electronico":  {"cmd": "/dnivel","timeout": 210, "label": "DNI ELECTRONICO"},
    "dni_amarillo":     {"cmd": "/dniva", "timeout": 150, "label": "DNI AMARILLO"},
    # C4
    "c4_azul":          {"cmd": "/c4a",   "timeout": 120, "label": "C4A AZUL"},
    "c4_inscripcion":   {"cmd": "/c4i",   "timeout": 120, "label": "C4A INSCRIPCION"},
    # Familiares / hogar
    "hogar":            {"cmd": "/hogar", "timeout": 120, "label": "SISFOH HOGAR"},
    "arbol_texto":      {"cmd": "/ag",    "timeout": 120, "label": "ARBOL GENEALOGICO"},
    "arbol_visual":     {"cmd": "/agv",   "timeout": 150, "label": "ARBOL VISUAL"},
    "arbol_visual_pdf": {"cmd": "/agvpdf","timeout": 180, "label": "ARBOL VISUAL PDF"},
    # Telefonía
    "fonos":            {"cmd": "/fonos", "timeout": 60,  "label": "LINEAS POR DNI"},
    "telp":             {"cmd": "/telp",  "timeout": 60,  "label": "TITULAR DE LINEA"},
    # Seeker / metadata
    # Verificado en /cmds el 2026-12-26: el comando vigente es /Seekerpdf.
    "seekerpdf":        {"cmd": "/Seekerpdf", "timeout": 210, "label": "SEEKER PDF"},
    "seeker_texto":     {"cmd": "/seeker",    "timeout": 180, "label": "SEEKER TEXTO"},
    # Denuncias
    "denuncias":        {"cmd": "/denuncias",    "timeout": 120, "label": "DENUNCIAS DNI"},
    "denuncias_placa":  {"cmd": "/pladenuncias", "timeout": 120, "label": "DENUNCIAS PLACA"},
    "requisitorias":    {"cmd": "/rq",           "timeout": 150, "label": "REQUISITORIAS PNP"},
    # Actas (RENIEC). Defunción y matrimonio piden fecha; matrimonio, dos DNI.
    "acta_nacimiento":  {"cmd": "/actana", "timeout": 180, "label": "ACTA DE NACIMIENTO"},
    "acta_defuncion":   {"cmd": "/actdef", "timeout": 180, "label": "ACTA DE DEFUNCION"},
    "acta_matrimonio":  {"cmd": "/actmat", "timeout": 210, "label": "ACTA DE MATRIMONIO"},
    # SUNAT (RUC). Verificadas una por una con el bot real:
    #   /rucdni    OK  → se publica (solo devuelve RUC 10)
    #   /rucsocial OK  → se publica (falla con algunos nombres, pero el bot
    #                    sí opera y devuelve resultados en la mayoría)
    #   /sunatpdf  OK  → se publica (ficha RUC en PDF)
    #   /ruc       DESCARTADA: el bot responde "sin resultados" incluso con
    #                    RUC válidos de empresas reales.
    "ruc_por_dni":      {"cmd": "/rucdni",    "timeout": 180, "label": "RUC POR DNI"},
    "ruc_razon_social": {"cmd": "/rucsocial", "timeout": 180, "label": "RUC POR RAZON SOCIAL"},
    "sunat_pdf":        {"cmd": "/sunatpdf",  "timeout": 210, "label": "FICHA RUC PDF"},
    # Propiedades / SUNARP. Se prueban las tres antes de publicar.
    "boleta_informativa": {"cmd": "/bol",    "timeout": 210, "label": "BOLETA INFORMATIVA"},
    "tarjeta_propiedad":  {"cmd": "/tarjpro", "timeout": 210, "label": "TARJETA DE PROPIEDAD"},
    "propiedades_pdf":    {"cmd": "/propdf",  "timeout": 210, "label": "PROPIEDADES PDF"},
    # Recetas médicas. Formato con pipes: /ressalud Nom|DNI|FNac
    "receta_essalud":     {"cmd": "/ressalud", "timeout": 210, "label": "RECETA ESSALUD"},
    "receta_laluz":       {"cmd": "/rlaluz",   "timeout": 210, "label": "RECETA LA LUZ"},
    "receta_minsa":       {"cmd": "/rminsa",   "timeout": 210, "label": "RECETA MINSA"},
    # Certificados de antecedentes (devuelven un PDF + datos del titular)
    "ant_policiales":   {"cmd": "/antpol", "timeout": 150, "label": "ANTECEDENTES POLICIALES"},
    "ant_penales":      {"cmd": "/antpen", "timeout": 150, "label": "ANTECEDENTES PENALES"},
    "ant_judiciales":   {"cmd": "/antjud", "timeout": 150, "label": "ANTECEDENTES JUDICIALES"},
    # Medidas de protección (SIDPOL): el bot parte la respuesta en varios
    # mensajes cuando hay muchas medidas, con el rango en el encabezado.
    "medidas_proteccion": {"cmd": "/medprotec", "timeout": 180, "label": "SIDPOL MEDIDAS"},
    # Vehículos
    "vehiculo_placa":   {"cmd": "/implaca",    "timeout": 150, "label": "SUNARP VEHICULAR"},
    "soat":             {"cmd": "/soatpdf",    "timeout": 180, "label": "CERTIFICADO SOAT"},
    # Verificado en /cmds el 2026-12-26: /revitec (antes /revitecpdf).
    "revitec":          {"cmd": "/revitec", "timeout": 210, "label": "REVISION TECNICA"},
    "tiveg":            {"cmd": "/tiveg",      "timeout": 180, "label": "TIVE VEHICULAR"},
    # Pagos reales (vouchers de pago). El bot responde con una imagen HD del
    # voucher, así que se deja margen: el anti-spam de 3 s y la generación del
    # comprobante suelen tardar más que una consulta de datos.
    "voucher_yape":     {"cmd": "/yape",  "timeout": 150, "label": "VOUCHER YAPE"},
    "voucher_plin":     {"cmd": "/plin",  "timeout": 150, "label": "VOUCHER PLIN"},
    "voucher_bcp":      {"cmd": "/bcp",   "timeout": 150, "label": "VOUCHER BCP"},
    "voucher_ibk":      {"cmd": "/ibk",   "timeout": 150, "label": "VOUCHER INTERBANK"},
    "voucher_sco":      {"cmd": "/sco",   "timeout": 150, "label": "VOUCHER SCOTIABANK"},
    "voucher_agora":    {"cmd": "/agora", "timeout": 150, "label": "VOUCHER AGORA"},
    "voucher_sipe":     {"cmd": "/sipe",  "timeout": 150, "label": "VOUCHER SIPE"},
    # Venezuela (SAIME). /ce devuelve texto + foto, huella y firma; /nmve,
    # solo el listado de personas que coinciden con los nombres.
    "nombres_venezuela":  {"cmd": "/nmve", "timeout": 180, "label": "NOMBRES VENEZUELA"},
    "cedula_venezolana":  {"cmd": "/ce",   "timeout": 180, "label": "CEDULA VENEZOLANA"},
    # Estudios: /minedu devuelve el historial de matrículas en texto y uno o
    # varios PDF de certificado; /sunedu, solo el listado de grados y títulos.
    "notas_minedu":       {"cmd": "/minedu", "timeout": 180, "label": "NOTAS MINEDU"},
    "titulos_sunedu":     {"cmd": "/sunedu", "timeout": 150, "label": "TITULOS SUNEDU"},
    # Gastos: /consu devuelve el reporte de consumos SUNAT en PDF; /trabajos,
    # el resumen laboral en texto y el historial completo en un .txt adjunto.
    "compras_sunat":      {"cmd": "/consu",    "timeout": 210, "label": "COMPRAS SUNAT"},
    "historial_trabajos": {"cmd": "/trabajos", "timeout": 210, "label": "HISTORIAL LABORAL"},
    # Descansos médicos. Formatos con pipes (verificados con el bot real):
    #   /dessalud Hospital|Nombre|DNI|Motivo|Inicio|Fin
    #   /dlaluz   Nombre|DNI|Provincia|Diagnostico|Especialidad|Dias|Fecha|Hora
    #   /dminsa   Hospital|Nombre|DNI|Motivo|Inicio|Fin
    "descanso_essalud":   {"cmd": "/dessalud", "timeout": 210, "label": "DESCANSO ESSALUD"},
    "descanso_laluz":     {"cmd": "/dlaluz",   "timeout": 210, "label": "DESCANSO LA LUZ"},
    "descanso_minsa":     {"cmd": "/dminsa",   "timeout": 210, "label": "DESCANSO MINSA"},
    # Facial (envía foto, no texto)
    "facial":           {"cmd": "/reco",  "timeout": 150, "label": "REPORTE FACIAL"},
}

# Sondeo de la respuesta. El bot suele contestar en 2-15 s; se consulta cada
# 1.5 s en vez de dormir el `wait` completo. STABLE_CYCLES = cuántos ciclos
# seguidos sin mensajes nuevos se toleran antes de dar la respuesta por cerrada
# (el bot a veces parte el resultado en varios mensajes).
POLL_INTERVAL = 1.5
STABLE_CYCLES = 2
# Comandos donde el bot puede mandar un "sin resultados" y después el PDF
# bueno (resto de una consulta anterior). Ahí se mantiene la espera completa:
# cortar antes perdería el documento.
SIN_RESULTADOS_ESPERA_COMPLETA = {"requisitorias", "acta_defuncion"}
# Si ya hay archivos pero aún no texto, se espera más: el bot manda los PDF
# primero y el listado (denuncias, líneas) unos segundos después.
STABLE_CYCLES_SIN_TEXTO = 6

# Comandos que el bot parte en varios mensajes numerados ("(1-3/4)", "(4-4/4)").
# Para estos no se corta al recibir el primer texto: se espera hasta que no
# lleguen mensajes nuevos, o hasta que el conteo de páginas indique el final.
COMANDOS_PAGINADOS = {"medidas_proteccion"}
# Ciclos quietos que se toleran en un comando paginado (más alto que el normal:
# el bot tarda en mandar el segundo mensaje).
STABLE_CYCLES_PAGINADO = 8

# Prefijos de archivo que devuelve el bot → carpeta destino y extensión
_FILE_KINDS = {
    "C4A_Azul":            ("files", "pdf"),
    "C4A_Inscripcion":     ("files", "pdf"),
    "Consolidado_Seeker":  ("files", "pdf"),
    "Seeker_":             ("files", "txt"),
    "Lineas_":             ("files", "txt"),
    "DENUNCIA-":           ("files", "pdf"),
    "PLA-DENUNCIA-":       ("files", "pdf"),
    "REPORTE_FACIAL":      ("files", "pdf"),
    # Certificados de antecedentes
    "AntPoliciales_":      ("files", "pdf"),
    "AntPenales_":         ("files", "pdf"),
    "AntJudiciales_":      ("files", "pdf"),
    # Vehículos
    "TIVEG_":              ("files", "pdf"),
    "SOAT_":               ("files", "pdf"),
    "REVITEC_":            ("files", "png"),
    "Placa_Img_":          ("images", "jpg"),
    # Requisitorias y actas
    "RQ_PNP_":             ("files", "pdf"),
    "Acta_Nacimiento_":    ("files", "pdf"),
    "Acta_Defuncion_":     ("files", "pdf"),
    "Acta_Matrimonio_":    ("files", "pdf"),
    # Gastos (consumos SUNAT e historial laboral)
    "Consumos_SUNAT_":     ("files", "pdf"),
    "Historial_Trabajos_": ("files", "txt"),
    # Descansos médicos
    "CITT_EsSalud_":       ("files", "pdf"),
    "Descanso_MINSA_":     ("files", "pdf"),
    "ClinicaLaLuz_":       ("files", "pdf"),
    # SUNAT
    "RUC_":                ("files", "pdf"),
    "SUNAT_":              ("files", "pdf"),
    "Ficha_":              ("files", "pdf"),
    # Propiedades / SUNARP (nombres verificados con el bot real)
    "Boleta_Informativa_": ("files", "pdf"),
    "TarjPro_Frontal_":    ("images", "jpg"),
    "TarjPro_Trasera_":    ("images", "jpg"),
    "Propiedades_":        ("files", "pdf"),
    "PROPDF_":             ("files", "pdf"),
    # Recetas medicas (nombres verificados con el bot real)
    "Receta_EsSalud_":     ("files", "pdf"),
    "Receta_MINSA_":       ("files", "pdf"),
    "RecetaLaLuz_":        ("files", "pdf"),
    "DNI_Elect_Frontal":   ("images", "png"),
    "DNI_Elect_Reverso":   ("images", "png"),
    "DNI_Virtual_Frontal": ("images", "png"),
    "DNI_Virtual_Reverso": ("images", "png"),
    "DNI_Amarillo_Frontal":("images", "png"),
    "DNI_Amarillo_Reverso":("images", "png"),
}

# El bot trunca el texto ("...y 1 línea(s) más") y manda el listado completo
# en un .txt adjunto. Sin leerlo, /fonos devolvía 5 de 6 líneas.
_TXT_COMPANIONS = ("Lineas_", "Seeker_")


@dataclass
class BitxResult:
    """
    Resultado normalizado de un comando de BitxData.

    Atributos:
        data:     Campos parseados del texto (dict).
        files:    Rutas relativas de los archivos descargados.
        photos:   Rutas relativas de las fotos del mensaje (no documentos).
        raw_text: Texto crudo del bot. El frontend lo usa para listar las
                  denuncias (numero, condicion, fecha del hecho).
    """

    data: dict = field(default_factory=dict)
    files: list[str] = field(default_factory=list)
    photos: list[str] = field(default_factory=list)
    raw_text: str = ""

    def to_dict(self) -> dict:
        out = dict(self.data)
        if self.raw_text:
            out["raw_text"] = self.raw_text
        if self.files:
            out["file_path"] = self.files[0]
            out["file_paths"] = self.files
        if self.photos:
            out["image_paths"] = self.photos
            if len(self.photos) >= 1:
                out["frontal"] = self.photos[0]
            if len(self.photos) >= 2:
                out["reverso"] = self.photos[1]

            # ── Orden real de las fotos de /dnif (verificado por proporción) ──
            # 1 → retrato vertical 1.40  = rostro
            # 2 → apaisada 0.39          = firma
            # 3 → retrato vertical 1.44  = huella izquierda
            # 4 → retrato vertical 1.3-1.5 = huella derecha
            # Antes se asumía [cara, huella, huella, firma], por eso la firma
            # aparecía en el hueco de la huella izquierda.
            if len(self.photos) >= 4:
                out["foto_rostro"]       = self.photos[0]
                out["firma_imagen"]      = self.photos[1]
                out["huella_izquierda"]  = self.photos[2]
                out["huella_derecha"]    = self.photos[3]
        return out


# ── Serialización de comandos ────────────────────────────────────────────────
# PROBLEMA: BitxData responde de forma asíncrona y sus mensajes se intercalan.
# Si dos usuarios consultan a la vez, el polling de uno puede leer la respuesta
# del otro (se comprobó: /dniv devolvía el título de un /dnif ajeno).
#
# SOLUCIÓN: un lock global. Solo hay una conversación con el bot a la vez, igual
# que hace el BotPool con los bots gratuitos. Con anti-spam de 3 s del bot,
# tampoco se pueden paralelizar más de 1-2 comandos sin que falle.
_BITX_LOCK = asyncio.Lock()


def _target_dir(kind: str, static_base_dir: Path) -> Path:
    d = static_base_dir / kind
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_ext(msg) -> str:
    """Extensión real del archivo del mensaje."""
    if msg.document and getattr(msg.document, "mime_type", ""):
        mime = msg.document.mime_type
        if "pdf" in mime:
            return "pdf"
        if "png" in mime:
            return "png"
        if "jpeg" in mime or "jpg" in mime:
            return "jpg"
    if msg.photo:
        return "jpg"
    if msg.file and getattr(msg.file, "ext", None):
        return msg.file.ext.lstrip(".").lower()
    return "bin"


def _classify(name: str | None, msg) -> tuple[str, str]:
    """Devuelve (carpeta, extensión) según el nombre del archivo del bot."""
    if name:
        for prefix, (folder, ext) in _FILE_KINDS.items():
            if name.startswith(prefix):
                # El nombre del bot puede decir .png/.jpg y el contenido real
                # ser otro formato (p. ej. DNI_Elect_Frontal llega como JPEG
                # con extensión .png). Si se sirve image/png con bytes JPEG y
                # nosniff, el navegador no muestra la imagen. Para imágenes se
                # usa la extensión real del mensaje; los PDF/TXT conservan la
                # del nombre conocido.
                if folder == "images":
                    real = _safe_ext(msg)
                    if real in ("png", "jpg", "jpeg", "webp", "gif"):
                        return folder, ("jpg" if real == "jpeg" else real)
                return folder, ext
    ext = _safe_ext(msg)
    folder = "images" if ext in ("png", "jpg", "jpeg") else "files"
    return folder, ext


def _sniff_ext(contenido: bytes) -> str | None:
    """Detecta el formato real por los primeros bytes del archivo."""
    if contenido.startswith(b"%PDF-"):
        return "pdf"
    if contenido.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if contenido.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if contenido[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if contenido[:4] == b"RIFF" and contenido[8:12] == b"WEBP":
        return "webp"
    return None


async def _download(
    msg,
    name_hint: str | None,
    static_base_dir: Path,
    fallback_prefix: str = "FILE",
) -> str | None:
    """
    Descarga el media del mensaje con nombre NO adivinable (uuid).

    Args:
        name_hint:       Nombre real del archivo si el bot lo envía como documento.
        fallback_prefix: Prefijo a usar cuando es una foto sin nombre
                         (p. ej. "DNIF_FOTO_1" para las biometrías).

    Devuelve la ruta relativa ("images/xxx.png") o None si no hay media.
    """
    if not msg.media:
        return None
    folder, ext = _classify(name_hint, msg)
    base = (name_hint or fallback_prefix).rsplit(".", 1)[0]
    prefix = re.sub(r"[^A-Za-z0-9_-]+", "_", base)[:40]
    unique = uuid.uuid4().hex
    filename = f"{prefix}_{unique}.{ext}"
    dest = _target_dir(folder, static_base_dir) / filename
    await msg.download_media(file=dest)
    # Algunos adjuntos llegan con extensión/mime equivocados (el contenido real
    # puede ser JPEG aunque el nombre diga .png, o PNG aunque diga .jpg). El
    # navegador recibe X-Content-Type-Options: nosniff, así que hay que servir
    # la extensión real para que la imagen se vea.
    try:
        with open(dest, "rb") as fh:
            cabecera = fh.read(16)
        real = _sniff_ext(cabecera)
        if real and real != ext:
            nueva_carpeta = "images" if real in ("jpg", "png", "webp", "gif") else folder
            nuevo_dest = _target_dir(nueva_carpeta, static_base_dir) / f"{prefix}_{unique}.{real}"
            if nuevo_dest != dest:
                dest.replace(nuevo_dest)
                dest = nuevo_dest
                folder = nueva_carpeta
                ext = real
                filename = dest.name
    except Exception as e:
        print(f"   ⚠️  no se pudo normalizar extensión de {filename}: {e}")
    return f"{folder}/{filename}"


async def run_command(
    client,
    command_key: str,
    argument: str,
    static_base_dir: Path,
    *,
    bot_username: str,
    file_path: str | None = None,
) -> BitxResult:
    """
    Ejecuta un comando de BitxData y devuelve el resultado normalizado.

    Args:
        client:          TelegramClient conectado con la cuenta premium.
        command_key:     Clave de ``BOT_COMMANDS``.
        argument:        DNI, placa o teléfono que se envía tras el comando.
        static_base_dir: Directorio backend/static/.
        bot_username:    Username del bot (@Bitxdatabot).
        file_path:       Solo para /reco: ruta de la imagen a enviar.

    Returns:
        BitxResult con data + archivos descargados.

    Raises:
        SinResultadosError: si el bot no encuentra datos o rechaza el formato.
        Exception:          si expira el tiempo de espera.
    """
    cfg = BOT_COMMANDS.get(command_key)
    if not cfg:
        raise ValueError(f"Comando de BitxData desconocido: {command_key}")

    comando = cfg["cmd"]
    timeout = cfg["timeout"]
    etiqueta = cfg["label"]

    # Serializamos TODA la conversación con el bot: los mensajes de comandos
    # concurrentes se cruzan y el resultado acabaría siendo de otra consulta.
    async with _BITX_LOCK:
        print(f"💎 [BITX] {etiqueta}: {comando} {argument}")

        # ── Enviar comando ───────────────────────────────────────────────────
        if file_path:
            sent = await client.send_file(bot_username, file_path, caption=comando)
        else:
            texto = f"{comando} {argument}".strip() if argument else comando
            sent = await client.send_message(bot_username, texto)

        # ── Polling de la respuesta ──────────────────────────────────────────
        # Antes había un sleep fijo de 12-30 s antes de mirar y luego sondeos
        # cada 3 s: aunque el bot respondiera en 3 s, /fonos tardaba >=45 s y
        # /dniv >=82 s. Ahora se consulta cada POLL_INTERVAL y se corta en
        # cuanto llega el resultado definitivo.
        result = BitxResult()
        visto: set[int] = set()
        texto_final = ""
        progreso_visto = False
        ultimo_msg_id = sent.id
        quietos = 0          # ciclos seguidos sin mensajes nuevos
        quietos_sin_resultados = 0    # ciclos quietos tras un "sin resultados"
        sin_resultados_visto = None   # aviso de "sin resultados" a la espera
        motivo_error = None           # aviso de mantenimiento/formato del bot
        inicio = asyncio.get_event_loop().time()
        primer_msg_en = None   # para medir la latencia real del bot

        while asyncio.get_event_loop().time() - inicio < timeout:
            nuevos = 0

            async for msg in client.iter_messages(
                bot_username, limit=20, min_id=ultimo_msg_id, reverse=True
            ):
                if msg.id in visto:
                    continue
                visto.add(msg.id)
                ultimo_msg_id = max(ultimo_msg_id, msg.id)
                nuevos += 1
                texto = msg.text or ""
                if primer_msg_en is None:
                    primer_msg_en = asyncio.get_event_loop().time() - inicio
                    print(f"   ⏱️  primer mensaje del bot a los {primer_msg_en:.1f}s")

                # 1. Mensaje de "generando..." → seguir esperando
                if is_progress_message(texto):
                    progreso_visto = True
                    continue

                # 2. Sin resultados → cortar con mensaje limpio para el usuario.
                #
                # Pero solo si NO hay archivos: en /rq y /actdef el bot manda
                # primero un aviso de "sin resultados" (resto de una consulta
                # anterior del chat) y después el PDF bueno. Antes se abortaba
                # al primer aviso y se perdía el documento.
                if is_sin_resultados(texto):
                    if result.files or result.photos:
                        # Ya tenemos el documento: el aviso es ruido.
                        continue
                    sin_resultados_visto = texto
                    continue

                # 2b. Aviso de mantenimiento o formato inválido del proveedor.
                #    Se clasifica con los filtros del bot para no confundirlo
                #    con una respuesta de datos (solo mensajes de texto sin
                #    la cabecera "➮" del formato Bitx).
                if texto and not msg.media and "➮" not in texto:
                    clasif = classify_bot_response(texto, bot_name=bot_username)
                    if clasif.code in (BOT_UNAVAILABLE, INVALID_INPUT, PROVIDER_ERROR):
                        motivo_error = clasif
                        log_bot_event(
                            bot_name=bot_username, query_type=command_key,
                            classification=clasif.code, has_valid_data=False,
                            final_result="provider_notice", response_snippet=texto,
                        )
                        break

                # 3. Texto con datos → parsear y acumular.
                #    Se procesa ANTES del media: el bot adjunta el título y el
                #    listado en el mismo mensaje que el último PDF
                #    ("DENUNCIA-...-3.pdf ⟨ #BITX ⟩ ➟ DENUNCIAS (1-3/5)").
                if texto and "➮" in texto:
                    parsed = parse_bitx_response(texto)
                    # Comandos paginados: el bot manda varios mensajes con el
                    # mismo título ("(1-3/4)", "(4-4/4)"). Se concatenan para
                    # no perder las medidas de las páginas siguientes.
                    if command_key in COMANDOS_PAGINADOS:
                        texto_final = f"{texto_final}\n\n{texto}".strip() if texto_final else texto
                        result.raw_text = texto_final
                        result.data.update(dict(parsed))
                    # El bot cierra con su propio encabezado. Solo se acepta
                    # si lo trae: un texto suelto sin cabecera pertenece a una
                    # respuesta anterior. No se filtra por DNI porque hay
                    # respuestas que no lo incluyen (/denuncias lista números
                    # de denuncia de 8 cifras y se confundirían con un DNI).
                    elif "_title" in parsed:
                        if not texto_final:
                            texto_final = texto
                            result.raw_text = texto
                            result.data = dict(parsed)
                    elif len(parsed) > 4 and not texto_final:
                        texto_final = texto
                        result.raw_text = texto
                        result.data = dict(parsed)

                # 4. Media → puede ser una de las fotos o un PDF del resultado
                if msg.media:
                    nombre = msg.file.name if msg.file else None
                    # El nombre que envía el bot incluye el DNI: si no coincide
                    # con el que pedimos, es de otra consulta y se descarta.
                    # (En /reco el PDF no lleva DNI, así que solo filtramos si
                    #  el nombre contiene dígitos de 8 cifras.)
                    #
                    # En comandos con varios argumentos (/actdef, /actmat) el
                    # argumento es "dni fecha" o "dni1 dni2 fecha": se comprueba
                    # contra cada DNI por separado, no contra la cadena entera.
                    # Antes "44445555 15-05-2023" no estaba contenido en
                    # "Acta_Defuncion_44445555.pdf" y se descartaba el PDF bueno.
                    dni_pedidos = re.findall(r"\d{8}", str(argument or ""))
                    if nombre and dni_pedidos and re.search(r"\d{8}", nombre) \
                            and not any(d in nombre for d in dni_pedidos):
                        print(f"   ⏭️  descartado {nombre} (no es de {argument})")
                        continue
                    fallback = f"{comando.strip('/').upper()}_FOTO_{len(result.photos) + 1}"
                    ruta = await _download(msg, nombre, static_base_dir, fallback)
                    if ruta:
                        if ruta.startswith("images/"):
                            result.photos.append(ruta)
                        else:
                            result.files.append(ruta)

            # ── Criterio de fin ──────────────────────────────────────────────
            # El bot manda el resultado en varios mensajes (texto + 1-2 fotos o
            # un PDF). Antes se esperaba a "progreso_visto o 2 archivos", lo que
            # forzaba sondeos de más. Ahora:
            #   - texto parseado + al menos un archivo -> listo
            #   - sin mensajes nuevos durante N ciclos -> terminado. N es mayor
            #     si aún no llegó el texto: en /denuncias el bot manda primero
            #     los PDF (DENUNCIA-*.pdf) y el listado de denuncias después.
            paginado = command_key in COMANDOS_PAGINADOS

            # En paginados NO se corta por tener texto: el bot manda la última
            # página en un segundo mensaje. Se espera a que el conteo "(X-Y/Z)"
            # indique Y >= Z, o a que pase el margen de quietud.
            if not paginado and texto_final and (result.files or result.photos):
                break

            if paginado and texto_final:
                conteos = re.findall(r"\((\d+)\s*-\s*(\d+)\s*/\s*(\d+)\)", texto_final)
                if conteos:
                    _, ultimo, total = (int(x) for x in conteos[-1])
                    if ultimo >= total:
                        break

            if texto_final or result.files or result.photos:
                if nuevos == 0:
                    quietos += 1
                    if paginado:
                        # Margen amplio: el bot tarda en enviar el 2.º mensaje.
                        limite = STABLE_CYCLES_PAGINADO
                    else:
                        limite = STABLE_CYCLES if texto_final else STABLE_CYCLES_SIN_TEXTO
                    if quietos >= limite:
                        break
                else:
                    quietos = 0

            # El bot ya avisó de que no encontró información: no tiene sentido
            # esperar el timeout completo (60-210 s) con la web en "buscando".
            # Se corta en el siguiente ciclo quieto. /rq y /actdef quedan fuera
            # porque a veces mandan el aviso antes del PDF bueno.
            if (sin_resultados_visto and not result.files and not result.photos
                    and command_key not in SIN_RESULTADOS_ESPERA_COMPLETA):
                if nuevos == 0:
                    quietos_sin_resultados += 1
                    if quietos_sin_resultados >= 1:
                        break
                else:
                    quietos_sin_resultados = 0

            await asyncio.sleep(POLL_INTERVAL)

        # Aviso explícito de mantenimiento/formato del bot: se respeta su
        # código (BOT_UNAVAILABLE / INVALID_INPUT / PROVIDER_ERROR).
        if motivo_error is not None and not result.files and not result.photos and not texto_final:
            raise BotResponseError(
                f"{etiqueta}: {motivo_error.reason}", code=motivo_error.code,
            )

        # Si el bot avisó de "sin resultados" y nunca llegó un documento, ese
        # es el motivo real (más útil que "no respondió a tiempo").
        if sin_resultados_visto and not result.files and not result.photos:
            raise SinResultadosError(mensaje_legible(sin_resultados_visto))

        if not texto_final and not result.files and not result.photos:
            log_bot_event(
                bot_name=bot_username, query_type=command_key,
                classification=BOT_NO_RESPONSE, has_valid_data=False,
                final_result="timeout",
            )
            raise BotResponseError(
                f"El bot no respondió a tiempo ({etiqueta}). Inténtalo nuevamente.",
                code=BOT_NO_RESPONSE,
            )

        # ── Enriquecer con el .txt adjunto ───────────────────────────────
        # /fonos y /seeker truncan el mensaje ("...y N línea(s) más") y mandan
        # el listado completo en un .txt. Sin leerlo se perdían filas.
        for rel in result.files:
            nombre = os.path.basename(rel)
            if not any(nombre.startswith(p) for p in _TXT_COMPANIONS):
                continue
            try:
                ruta = static_base_dir / rel
                contenido = ruta.read_text(encoding="utf-8", errors="replace")
                txt_data = parse_lineas_txt(contenido)
                numeros = merge_numeros(result.data, txt_data)
                if numeros:
                    result.data["numeros"] = numeros
                    result.data["total_lineas"] = txt_data.get("total") or len(numeros)
                    if txt_data.get("titular"):
                        result.data.setdefault("nombres", txt_data["titular"])
                    print(f"   📄 {nombre}: {len(numeros)} líneas del txt")
            except Exception as e:
                print(f"   ⚠️  no se pudo leer {nombre}: {e}")

        return result


def _brief_message(msg) -> dict:
    """Resumen JSON de un mensaje del bot, con botones y datos de archivo."""
    botones = []
    for fila in (msg.buttons or []):
        for boton in fila:
            datos = getattr(boton, "data", None)
            if isinstance(datos, bytes):
                datos = datos.decode("utf-8", "replace")
            botones.append(
                {
                    "texto": getattr(boton, "text", None),
                    "data": datos,
                    "url": getattr(boton, "url", None),
                }
            )
    archivo = getattr(msg, "file", None)
    return {
        "id": msg.id,
        "fecha": msg.date.isoformat() if msg.date else None,
        "editado": msg.edit_date.isoformat() if getattr(msg, "edit_date", None) else None,
        "texto": msg.text or "",
        "tipo": (
            "foto" if msg.photo else
            "documento" if msg.document else
            "texto"
        ),
        "archivo": getattr(archivo, "name", None),
        "mime": getattr(archivo, "mime_type", None),
        "tamano": getattr(archivo, "size", None),
        "botones": botones,
    }


async def probe_command(
    client,
    text: str,
    *,
    bot_username: str,
    duration: float = 60.0,
) -> dict:
    """
    Envía un comando al bot y devuelve TODOS los mensajes recibidos durante
    `duration` segundos, sin parsear ni descargar archivos.

    Herramienta administrativa de diagnóstico: sirve para ver qué responde
    /cmds y descubrir si un comando cambió de nombre. No altera cuentas,
    créditos ni respuestas de usuario.
    """
    async with _BITX_LOCK:
        sent = await client.send_message(bot_username, text)
        inicio = asyncio.get_event_loop().time()
        mensajes: list[dict] = []
        vistos: set[tuple] = set()

        while asyncio.get_event_loop().time() - inicio < duration:
            async for msg in client.iter_messages(
                bot_username, limit=50, min_id=sent.id, reverse=True
            ):
                entrada = _brief_message(msg)
                botones = entrada["botones"]
                clave = (msg.id, entrada["texto"], str(botones))
                if clave in vistos:
                    continue
                vistos.add(clave)
                mensajes.append(entrada)
            await asyncio.sleep(POLL_INTERVAL)

        return {
            "sent_id": sent.id,
            "duration": duration,
            "mensajes": mensajes,
        }


async def probe_callback(
    client,
    *,
    bot_username: str,
    click_data: str | None = None,
    click_text: str | None = None,
    duration: float = 60.0,
) -> dict:
    """
    Pulsa un botón inline de un mensaje reciente del bot y devuelve los
    mensajes nuevos o editados durante `duration` segundos.

    Se usa para navegar el menú de /cmds sin ejecutar consultas de usuario.
    """
    if not click_data and not click_text:
        raise ValueError("Falta click_data o click_text.")
    async with _BITX_LOCK:
        objetivo = None
        async for msg in client.iter_messages(bot_username, limit=50):
            if not msg.buttons:
                continue
            for fila in msg.buttons:
                for boton in fila:
                    datos = getattr(boton, "data", None)
                    if isinstance(datos, bytes):
                        datos = datos.decode("utf-8", "replace")
                    coincide = (
                        (click_data is not None and datos == click_data)
                        or (click_text is not None and getattr(boton, "text", None) == click_text)
                    )
                    if coincide:
                        objetivo = msg
                        break
                if objetivo:
                    break
            if objetivo:
                break
        if objetivo is None:
            raise ValueError("No se encontró el botón indicado en los mensajes recientes del bot.")

        base: dict[int, tuple] = {}
        async for msg in client.iter_messages(bot_username, limit=30):
            brief = _brief_message(msg)
            base[msg.id] = (brief["texto"], str(brief["botones"]))

        if click_data is not None:
            await objetivo.click(data=click_data)
        else:
            await objetivo.click(text=click_text)

        inicio = asyncio.get_event_loop().time()
        mensajes: list[dict] = []
        vistos: set[tuple] = set()
        while asyncio.get_event_loop().time() - inicio < duration:
            async for msg in client.iter_messages(bot_username, limit=30):
                brief = _brief_message(msg)
                estado = (brief["texto"], str(brief["botones"]))
                if base.get(msg.id) == estado:
                    continue
                clave = (msg.id, estado)
                if clave in vistos:
                    continue
                vistos.add(clave)
                mensajes.append(brief)
            await asyncio.sleep(POLL_INTERVAL)

        return {
            "click_data": click_data,
            "click_text": click_text,
            "target_id": objetivo.id,
            "duration": duration,
            "mensajes": mensajes,
        }
