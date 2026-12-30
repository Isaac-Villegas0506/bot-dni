from fastapi import FastAPI, HTTPException, Depends, status, Form, Body, Query, Header, Request, UploadFile, File, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from typing import Optional
import re
import os
import time
import json
from dotenv import load_dotenv
from bot_client import BotClient, SinResultadosError
from bot_pool import BotPool, BotsNoDisponiblesError
from database import Database
from parser import parse_bot_response
import asyncio
import uuid
import base64
from pathlib import Path
from urllib.parse import urlparse
import logging
from auth import verify_password, get_password_hash, create_access_token, decode_access_token
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests
import httpx
import image_hosting
import image_convert
import unlimited_expiry
from email_outbox import process_email_outbox, email_outbox_worker
from query_recovery import QueryRecoveryMiddleware, respuesta_desde_fila
from middleware.query_history import QueryHistoryMiddleware, set_query_meta
from query_context import set_execution_meta, set_incident_error
import free_search
import bot_privacy
import error_incidents
from middleware.admin_audit import AdminAuditMiddleware
import alerts
import abuse_detection
from telegram.gastos_parser import parse_consumos_pdf, parse_historial_txt
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from telegram.error_classifier import (
    INVALID_INPUT as ERR_INVALID_INPUT,
    NO_DATA_FOUND as ERR_NO_DATA_FOUND,
    NO_RESULTS as ERR_NO_RESULTS,
    SERVER_ERROR as ERR_SERVER_ERROR,
    SERVER_TIMEOUT as ERR_SERVER_TIMEOUT,
    BOT_NO_RESPONSE as ERR_BOT_NO_RESPONSE,
    BOT_UNAVAILABLE as ERR_BOT_UNAVAILABLE,
    PROVIDER_ERROR as ERR_PROVIDER_ERROR,
    UNKNOWN_ERROR as ERR_UNKNOWN_ERROR,
    classify_http_error,
    decode_error_tags,
)
from telegram.exceptions import BotResponseError

# ─── Endurecimiento administrativo ────────────────────────────────────────
# La autorización de administrador ya no es "role == 'admin'": exige además
# que el correo esté en `ADMIN_EMAILS`, que vive SÓLO en el backend.
from security import admin_auth, audit, sessions as sesiones_seguras, totp as totp_seguro
from datetime import datetime, timezone, timedelta

# pypdf solo se usa para leer el PDF de /consu. Si falta la dependencia, la
# consulta sigue funcionando y la web muestra el aviso de detalle no disponible.
try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover
    PdfReader = None

# --- Setup Logging ---
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

load_dotenv()

ENVIRONMENT = os.getenv("ENVIRONMENT", "development").lower()
# Render expone RENDER=true en todos los servicios. Se usa como red de
# seguridad: si ENVIRONMENT queda sin definir, "producción" sigue siendo
# producción y los atajos de desarrollo permanecen cerrados.
IS_PROD = ENVIRONMENT == "production" or os.getenv("RENDER", "").strip().lower() == "true"

def _parse_allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "")
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    if not origins and not IS_PROD:
        origins = [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    return origins

ALLOWED_ORIGINS = _parse_allowed_origins()
ALLOW_DEV_LOGIN = os.getenv("ALLOW_DEV_LOGIN", "false").lower() == "true"
ALLOW_INSECURE_FIREBASE_FALLBACK = os.getenv("ALLOW_INSECURE_FIREBASE_FALLBACK", "false").lower() == "true"
ENFORCE_TURNSTILE = os.getenv("ENFORCE_TURNSTILE", "true" if IS_PROD else "false").lower() == "true"

# En producción no se publica el esquema interactivo: /docs y /openapi.json
# enumeran todos los endpoints y esquemas de datos sin autenticación.
app = FastAPI(
    title="Bot DNI API",
    version="1.0.0",
    docs_url=None if IS_PROD else "/docs",
    redoc_url=None if IS_PROD else "/redoc",
    openapi_url=None if IS_PROD else "/openapi.json",
)


# Códigos de error -> estado HTTP coherente (ver telegram/error_classifier.py).
_CODE_HTTP_STATUS = {
    ERR_INVALID_INPUT: 400,
    ERR_NO_DATA_FOUND: 404,
    ERR_NO_RESULTS: 404,
    ERR_SERVER_ERROR: 500,
    ERR_SERVER_TIMEOUT: 504,
    ERR_BOT_NO_RESPONSE: 502,
    ERR_BOT_UNAVAILABLE: 503,
    ERR_PROVIDER_ERROR: 502,
    ERR_UNKNOWN_ERROR: 500,
}

# Mensajes seguros para el usuario final (nunca exponen nombres de bots,
# credenciales ni detalles internos del proveedor).
_CODE_SAFE_DETAIL = {
    ERR_INVALID_INPUT: "Los datos enviados no tienen un formato válido. Revisa el campo indicado y vuelve a intentarlo.",
    ERR_NO_DATA_FOUND: "No se encontraron datos para los criterios ingresados.",
    ERR_NO_RESULTS: "La consulta se procesó correctamente, pero no se obtuvieron coincidencias.",
    ERR_SERVER_TIMEOUT: "El servicio tardó demasiado en responder. Vuelve a intentarlo en unos segundos.",
    ERR_BOT_NO_RESPONSE: "El proveedor no devolvió una respuesta a tiempo. El sistema ya cambió a otro proveedor disponible; vuelve a intentarlo en unos segundos.",
    ERR_BOT_UNAVAILABLE: "El proveedor está temporalmente no disponible. Vuelve a intentarlo en unos segundos.",
    ERR_PROVIDER_ERROR: "El proveedor devolvió un error temporal. No es un problema de tus datos; vuelve a intentarlo en unos segundos.",
    ERR_SERVER_ERROR: "No pudimos completar la operación. Nuestro equipo ha recibido el registro del problema.",
    ERR_UNKNOWN_ERROR: "No pudimos interpretar la respuesta del proveedor. El evento quedó registrado; vuelve a intentarlo en unos momentos.",
}


def _http_error(status_code: int, detail, code: str | None = None, *, field: str | None = None, headers: dict | None = None):
    """Crea una HTTPException con su código estandarizado adjunto."""
    exc = HTTPException(status_code=status_code, detail=detail, headers=headers)
    if code:
        exc.error_code = code
    if field:
        exc.field = field
    return exc


def _error_response(status_code: int, detail, code: str | None = None, *, field: str | None = None,
                    headers: dict | None = None, exc: HTTPException | None = None) -> JSONResponse:
    """Respuesta JSON uniforme: conserva `detail` y añade `error_code`."""
    code = (
        code
        or getattr(exc, "error_code", None)
        or (detail.get("code") if isinstance(detail, dict) else None)
    )
    field = field or getattr(exc, "field", None)
    extra = classify_http_error(status_code, detail, code, field)
    contenido = {"detail": detail, **extra}
    # `code` interno de detalles existentes (cupos, créditos) se conserva tal
    # cual dentro de detail; no se duplica en la raíz para no romper el contrato.
    return JSONResponse(
        status_code=status_code,
        content=contenido,
        headers=headers or {},
    )


@app.exception_handler(StarletteHTTPException)
async def _http_exception_handler(request: Request, exc: StarletteHTTPException):
    """Añade `error_code` (y `field` si aplica) a toda HTTPException.

    Antes el frontend tenía que adivinar el error por el status o por el texto;
    ahora el backend es la fuente de verdad con los códigos de error_classifier.
    """
    # Si la HTTPException envuelve una excepción original (internal_server_error),
    # se conserva el tipo, mensaje y stack trace en el incidente de la consulta.
    try:
        original = getattr(exc, "original_exception", None)
        if original is not None:
            set_incident_error(stage="endpoint", exception=original)
    except Exception:
        pass
    return _error_response(
        exc.status_code,
        exc.detail,
        getattr(exc, "error_code", None),
        field=getattr(exc, "field", None),
        headers=dict(getattr(exc, "headers", None) or {}),
        exc=exc,
    )


@app.exception_handler(RequestValidationError)
async def _validation_exception_handler(request: Request, exc: RequestValidationError):
    """Error de formato en el cuerpo/parámetros: 422 con INVALID_INPUT y campo."""
    errores = exc.errors() if hasattr(exc, "errors") else []
    campo = None
    for err in errores:
        loc = [p for p in (err.get("loc") or []) if isinstance(p, (str, int))]
        if loc:
            # Quita "body"/"query"/"path" del inicio si está presente.
            if loc[0] in ("body", "query", "path", "header") and len(loc) > 1:
                loc = loc[1:]
            campo = str(loc[0]) if loc else None
            break
    detalle = (
        f"El campo '{campo}' tiene un formato incorrecto. Revisa el dato e inténtalo de nuevo."
        if campo else
        "Los datos enviados tienen un formato incorrecto. Revisa los campos e inténtalo de nuevo."
    )
    logger.info("[VALIDACION] %s %s campo=%s", request.method, request.url.path, campo)
    try:
        set_incident_error(
            stage="request_validation", message=detalle,
            server_response=json.dumps(errores, ensure_ascii=False, default=str)[:4000],
        )
    except Exception:
        pass
    return _error_response(422, detalle, ERR_INVALID_INPUT, field=campo)


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception):
    """Registra el fallo y avisa por WhatsApp sin bloquear ni filtrar detalles."""
    logger.exception("[SISTEMA] error no controlado en %s %s", request.method, request.url.path)
    try:
        await alerts.emit(db, "SYSTEM_ERROR", {
            "service": "backend",
            "where": f"{request.method} {request.url.path}",
            "error_code": type(exc).__name__,
            "reason": "Excepción no controlada en el backend",
            "result": "HTTP 500",
        }, event_id=f"unhandled_{audit.id_peticion(request)}")
    except Exception:
        logger.error("[ALERTAS] no se pudo emitir SYSTEM_ERROR")
    return JSONResponse(
        status_code=500,
        content={
            "detail": (
                "No pudimos completar la operación. "
                "Nuestro equipo ha recibido el registro del problema."
            ),
            "error_code": ERR_SERVER_ERROR,
            "retryable": True,
        },
    )

# --- Static Directories ---
images_dir = Path(__file__).parent / "static" / "images"
images_dir.mkdir(parents=True, exist_ok=True)

files_dir = Path(__file__).parent / "static" / "files"
files_dir.mkdir(parents=True, exist_ok=True)


def _sin_dni(resto: str) -> str:
    """Quita el DNI del nombre SOLO si va como palabra completa.

    (`re.sub` con `^...$` no quitaba nada: los anclajes se evalúan contra la
    cadena entera, así que "19701579_hash" seguía pareciendo legible.)
    """
    trozos = [t for t in resto.split("_") if not (len(t) == 8 and t.isdigit())]
    return "_".join(trozos).strip("_-")


# Nombres que genera el propio sistema: FILE_uuid.jpg, CE_FOTO_1_uuid.jpg,
# DNIF_FOTO_2_uuid.jpg... El contenido se entrega por los endpoints de consulta.
_NOMBRE_EFIMERO = re.compile(
    r"^(?:FILE|CE_FOTO_\d|DNIF_FOTO_\d|DNIV_FOTO_\d)$", re.IGNORECASE
)
_NOMBRE_EFIMERO_GENERICO = re.compile(r"^(?:file|tmp|temp|upload|blob)$", re.IGNORECASE)
_DNI_SUELTO = re.compile(r"^\d{8}$")
_UUID = re.compile(r"^[0-9a-f]{16,}$", re.IGNORECASE)
_LETRAS = re.compile(r"[^\W\d_]{3,}")
# Raíz del nombre. Se usa fullmatch sobre `resto`, así que "sigae", "acta",
# "customers" o "credenciales" NO pueden pasar por aquí.
_RAIZ = re.compile(r"^[A-Za-z0-9\-]{1,64}$")
# Etiqueta del sistema + hash ("banner_<md5>png", "FILE_<uuid>"): la URL no se
# puede adivinar y la etiqueta no es el nombre de una persona.
_ETIQUETA_HASH = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,16}_[0-9a-f]{16,}[A-Za-z]{0,5}$")
# Nombre opaco: solo letras/dígitos, 16+ caracteres y con algún dígito.
# Deja fuera "credenciales" (sin dígitos) y "sigae"/"acta" (cortos).
_OPACO = re.compile(r"^[A-Za-z0-9]{16,}$")
# Banner de compra público: "banner_" + hash, con o sin punto antes de la
# extensión (la subida añadía la extensión al nombre: "...182png").
_BANNER = re.compile(r"^banner_[0-9a-f]{16,}\.?(?:png|jpe?g|webp|avif|gif)$", re.IGNORECASE)
# Recursos genéricos de la web (logos, banners, guías). Se comparan siempre en
# minúsculas contra el nombre SIN extensión ni uuid.
_RECURSOS_PUBLICOS = frozenset(
    {
        "placeholder", "banner", "ads", "avatar", "logo", "og-image", "favicon",
        "apple-touch-icon", "pwa-192x192", "pwa-512x512", "pwa-maskable-512x512",
        "qr", "reniec", "primera-imagen-incorrecta", "segunda-imagen-incorrecta",
        "tercera-imagen-correcta",
    }
)


def _url_estatica_permitida(nombre_archivo: str) -> bool:
    """
    ¿Se puede entregar este archivo por su URL pública?

    Motivo: `/api/files` y `/api/images` eran StaticFiles sin autenticación, y
    el bot guarda los archivos con el nombre del titular o con su DNI. Es decir:
    una foto de DNI, un certificado o un comprobante quedaban públicos y
    permanentes para cualquiera que tuviera el enlace. Solo se sirve lo que no
    identifica a una persona:

      1. Nunca un DNI suelto ("72827121.jpg"): se enumera a fuerza bruta.
      2. Sí los recursos genéricos de la web (logos, banners, guías).
      3. Sí los nombres efímeros del sistema (FILE_..., CE_FOTO_1_...).
      4. Sí «etiqueta + hash» ("banner_<md5>png"): el hash hace la URL
         impredecible y la etiqueta es del sistema, no de una persona.
      5. Si al quitar el uuid final y el DNI quedan 3+ letras seguidas
         ("JORGE_LUIS_BORGES", "Consumos_SUNAT", "premium") -> 404. Son datos
         personales aunque la URL lleve uuid.
      6. Resto: nombre opaco (hash, número + hash, DNI de otro país...) -> se
         sirve, porque no contiene ningún dato identificativo.
    """
    nombre = nombre_archivo.replace("\\", "/")
    tallo = Path(nombre).stem
    if _DNI_SUELTO.fullmatch(tallo):
        return False
    partes = tallo.split("_")
    tiene_uuid = len(partes) > 1 and bool(_UUID.fullmatch(partes[-1]))
    resto = "_".join(partes[:-1]) if tiene_uuid else tallo

    # Los archivos que devuelven las consultas (PDF, imágenes, TXT) llevan un
    # UUID aleatorio de 128 bits al final: p. ej.
    #   Acta_Nacimiento_72928276_<uuid>.pdf
    #   TarjPro_Frontal_ABC-123_<uuid>.jpg
    # Antes se bloqueaban por tener letras en el prefijo, y la web mostraba el
    # resultado pero no podía abrir/descargar el archivo (404 en /api/static).
    # El UUID hace que la URL sea impredecible; se permite servirla. Los
    # archivos sin UUID (nombres enumerables por DNI) siguen bloqueados.
    if tiene_uuid:
        return True

    resto = _sin_dni(resto)
    if not resto:
        return True
    if _NOMBRE_EFIMERO.fullmatch(resto) or _NOMBRE_EFIMERO_GENERICO.fullmatch(resto):
        return True
    if resto.lower() in _RECURSOS_PUBLICOS:
        return True
    if _ETIQUETA_HASH.fullmatch(tallo):
        return True
    if _LETRAS.search(resto):
        return False
    # Nombre opaco: solo letras/dígitos, sin espacios ni puntos.
    return bool(_RAIZ.fullmatch(resto) or (_OPACO.fullmatch(resto) and any(c.isdigit() for c in resto)))


class _EstaticosProtegidos(StaticFiles):
    """
    StaticFiles con dos puertas cerradas:

    * `receipts/`: los comprobantes de compra solo salen por
      /api/admin/purchases/{id}/receipt (los banners sí son públicos).
    * Cualquier archivo cuyo nombre sea identificable: se responde 404 para no
      confirmar siquiera que existe.

    Toda la decisión vive en `_revisar`, y `lookup_path` es el único punto de
    salida (tanto `get_response` como el 304 condicional pasan por ahí).
    """

    def _revisar(self, path: str) -> None:
        normalized = path.replace('\\', '/')
        if normalized == 'receipts' or normalized.startswith('receipts/'):
            # Los banners son públicos; los comprobantes de compra no. Se
            # reconoce el banner porque sigue el formato que genera la subida
            # ("banner_<hash>.png"), así un comprobante llamado "banner_5150.png"
            # no se hace público solo por el prefijo.
            if not _BANNER.fullmatch(Path(normalized).name):
                raise HTTPException(status_code=404, detail='Not found')
        if not _url_estatica_permitida(normalized):
            raise HTTPException(status_code=404, detail='Not found')

    async def get_response(self, path, scope):
        self._revisar(path)
        return await super().get_response(path, scope)

    def lookup_path(self, path, *args, **kwargs):
        # `get_response` vuelve a consultar lookup_path: aquí se corta también.
        self._revisar(path)
        return super().lookup_path(path, *args, **kwargs)


# Los tres mounts comparten la misma protección (antes /api/files y
# /api/images eran StaticFiles a pelo).
app.mount("/api/images", _EstaticosProtegidos(directory=str(images_dir)), name="images")
app.mount("/api/files", _EstaticosProtegidos(directory=str(files_dir)), name="files_local")

# --- Mount parent static folder as /api/static ---
static_dir = Path(__file__).parent / "static"


class ProtectedStaticFiles(_EstaticosProtegidos):
    """Sirve estáticos públicos sin exponer comprobantes ni datos personales."""


app.mount("/api/static", ProtectedStaticFiles(directory=str(static_dir)), name="static_root")

# --- Rate limiting por IP (ver middleware/rate_limit.py) ---
from middleware.rate_limit import RateLimitMiddleware, ip_del_cliente
app.add_middleware(RateLimitMiddleware)


# --- Cabeceras de seguridad ---
# Se aplican a TODA respuesta (API y estáticos). La API devuelve JSON, así que
# una CSP restrictiva no le afecta; en las páginas que sirve el frontend de
# Vercel, la CSP real la fija Vercel. Aquí se cierran los vectores clásicos:
# sniffing de tipo, encuadre en iframe, fuga de referrer y (en producción)
# downgrade a HTTP.
@app.middleware("http")
async def cabeceras_de_seguridad(request: Request, call_next):
    response = await call_next(request)
    headers = response.headers
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    if IS_PROD:
        headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    # La API no necesita cargar nada: CSP mínima que bloquea todo recurso.
    if request.url.path.startswith("/api/"):
        headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    return response

@app.api_route("/", methods=["GET", "HEAD"])
async def root():
    return {"status": "online", "message": "Bot DNI API is running"}

# --- Initialize Services ---
bot_client = BotClient()
db = Database()
_email_worker_task = None
_alert_worker_task = None

def parse_user_agent(ua_string: str):
    if not ua_string: return {"device": "Desconocido", "browser": "Desconocido", "os": "Desconocido"}
    ua = ua_string.lower()
    if "mobile" in ua or "android" in ua or "iphone" in ua or "ipad" in ua: device = "Mobile"
    elif "tablet" in ua or "ipad" in ua: device = "Tablet"
    else: device = "Desktop"
    if "windows" in ua: os_name = "Windows"
    elif "mac os x" in ua or "macintosh" in ua: os_name = "macOS"
    elif "android" in ua: os_name = "Android"
    elif "iphone os" in ua or "ipad" in ua: os_name = "iOS"
    elif "linux" in ua: os_name = "Linux"
    else: os_name = "Otro"
    if "edg" in ua: browser = "Edge"
    elif "opr" in ua or "opera" in ua: browser = "Opera"
    elif "chrome" in ua and "safari" in ua: browser = "Chrome"
    elif "firefox" in ua: browser = "Firefox"
    elif "safari" in ua and "chrome" not in ua: browser = "Safari"
    else: browser = "Otro"
    return {"device": device, "browser": browser, "os": os_name}

async def api_log_search(request: Request, user_id, term, search_type):
    """Aporta metadatos al middleware; el middleware es quien guarda la fila.

    Se conserva la firma antigua para no tocar decenas de endpoints. Si se
    llama fuera de una petición de consulta (tests o tareas internas), se
    guarda directamente como antes.
    """
    if set_query_meta(user_id=user_id, term=term, search_type=search_type):
        return
    client_ip = ip_del_cliente(request)
    ua_str = request.headers.get("user-agent", "")
    ua_data = parse_user_agent(ua_str)
    try:
        await db.log_search(user_id, term, search_type, client_ip, ua_data["device"], ua_data["browser"], ua_data["os"], ua_str)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[HISTORIAL] no se pudo guardar directamente: %s", exc)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/auth/token", auto_error=False)
AUTH_ERROR_HEADERS = {"WWW-Authenticate": "Bearer"}

# --- Security: Blacklist ---
BANNED_DNIS = ["72928277"]
# Mensaje que ve el usuario cuando consulta un documento vetado.
BANNED_MSG = (
    "Esta consulta no está permitida. "
    "El documento o nombre ingresado está bloqueado en el sistema. "
    "Si crees que es un error, contacta con soporte."
)
MAX_IMAGE_UPLOAD_BYTES = 5 * 1024 * 1024

async def read_limited_image_upload(upload: UploadFile, field_label: str) -> tuple[bytes, str]:
    """
    Valida y normaliza una imagen subida. Devuelve (contenido_jpeg, "jpg").

    Acepta cualquier formato que Pillow abra (JPG, PNG, WebP, GIF, BMP, AVIF):
    las imágenes generadas por IA suelen venir en AVIF o WebP y antes se
    rechazaban con un 400 genérico porque solo se aceptaba image/jpeg y
    image/png según el content_type.
    """
    content = await upload.read(MAX_IMAGE_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(
            400,
            detail=f"{field_label} está vacío. Vuelve a seleccionar el archivo.",
        )
    if len(content) > MAX_IMAGE_UPLOAD_BYTES:
        raise HTTPException(
            413,
            detail=f"{field_label} pesa más de 5 MB. Comprime la imagen o usa una más ligera.",
        )

    formato = image_convert.detectar_formato(content)
    if not formato:
        raise HTTPException(
            400,
            detail=(
                f"{field_label} no parece una imagen. "
                "Usa JPG, PNG, WebP, AVIF, GIF o BMP."
            ),
        )

    try:
        # Se normaliza a JPEG: los banners se muestran con <picture> y JPEG
        # funciona en cualquier navegador, además de pesar menos.
        return image_convert.a_jpeg(content)
    except Exception as e:
        logger.warning(f"No se pudo convertir {field_label} ({formato}): {e}")
        raise HTTPException(
            400,
            detail=(
                f"{field_label} llegó en formato {formato.upper()} y no se pudo leer. "
                "Exporta la imagen como JPG o PNG e intenta de nuevo."
            ),
        )


def check_banned_dni(dni: str):
    """
    Bloquea las consultas de los DNI vetados.

    Cubre los endpoints que reciben un DNI o una placa. El bloqueo por nombre
    se hace en check_banned_nombre(), porque algunas consultas (búsqueda por
    nombres) no llevan documento.
    """
    limpio = str(dni or "").strip()
    if limpio in BANNED_DNIS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=BANNED_MSG,
        )


# Nombres vetados: se comparan normalizados (mayúsculas, sin tildes) y basta
# con que el nombre consultado los contenga en cualquier orden razonable.
BANNED_NOMBRES = ["ISAAC VILLEGAS"]


# Un nombre "de persona": letras (con tildes/ñ), espacios, guion y apóstrofo.
# Bloquea `|` (separador de campos del comando del bot), `/`, `\`, `..`, dígitos.
_RE_NOMBRE_PERSONA = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' .\-]{1,60}$")


def _normalizar_nombre(texto: str) -> str:
    """Mayúsculas, sin tildes y con espacios simples."""
    t = str(texto or "").upper()
    for a, b in (("Á", "A"), ("É", "E"), ("Í", "I"), ("Ó", "O"), ("Ú", "U"), ("Ü", "U"), ("Ñ", "N")):
        t = t.replace(a, b)
    return " ".join(t.split())


def check_banned_nombre(*partes: str):
    """
    Bloquea la búsqueda por nombre de una persona vetada.

    Se le pasa el nombre completo o sus partes (nombres, apellidos) y se
    comprueba si alguna combinación coincide con la lista.
    """
    completo = _normalizar_nombre(" ".join(p for p in partes if p))
    if not completo:
        return
    for vetado in BANNED_NOMBRES:
        if _normalizar_nombre(vetado) in completo:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=BANNED_MSG,
            )

# --- Pydantic Models ---
class UserCreate(BaseModel):
    email: str
    password: str
    full_name: str

class UserLogin(BaseModel):
    email: str
    password: str

class GoogleLogin(BaseModel):
    id_token: str

class Token(BaseModel):
    access_token: str
    token_type: str
    user: dict

# --- Dependencies ---
def internal_server_error(detail: str = (
    "No pudimos completar la operación. Nuestro equipo ha recibido el registro del problema."
), exc: Exception | None = None):
    """HTTPException con clasificación real del fallo cuando se pasa `exc`.

    - BotsNoDisponiblesError -> 503 BOT_UNAVAILABLE (reintentable).
    - BotResponseError / prefijos de código -> estado y código coherentes.
    - Cualquier otro error interno -> 500 SERVER_ERROR (se registra en logs).
    """
    # Los llamados históricos pasan la excepción como primer argumento
    # (`internal_server_error(e)`). Sin esta normalización, `exc` quedaba en
    # None y TODA excepción clasificada terminaba como 500 SERVER_ERROR con la
    # excepción cruda como `detail`.
    if exc is None and isinstance(detail, BaseException):
        exc = detail
        detail = (
            "No pudimos completar la operación. Nuestro equipo ha recibido el registro del problema."
        )
    if exc is not None:
        if isinstance(exc, BotsNoDisponiblesError):
            reintentar = getattr(exc, "reintentar_en", 60)
            error = _http_error(
                503,
                "El servicio está ocupado porque los proveedores están atendiendo otras consultas. "
                "No es un error de tus datos; vuelve a intentarlo en unos segundos.",
                ERR_BOT_UNAVAILABLE,
                headers={"Retry-After": str(reintentar)},
            )
            try:
                error.original_exception = exc
            except Exception:
                pass
            return error
        code, msg = decode_error_tags(exc)
        if isinstance(exc, BotResponseError) or code:
            code = code or ERR_PROVIDER_ERROR
            texto = _CODE_SAFE_DETAIL.get(code) or _CODE_SAFE_DETAIL[ERR_SERVER_ERROR]
            if code == ERR_INVALID_INPUT and msg and len(msg) < 180 and "\n" not in msg:
                texto = msg
            error = _http_error(
                _CODE_HTTP_STATUS.get(code, 500),
                texto,
                code,
            )
            try:
                error.original_exception = exc
            except Exception:
                pass
            return error
    error = _http_error(500, detail, ERR_SERVER_ERROR)
    if exc is not None:
        try:
            error.original_exception = exc
        except Exception:
            pass
    return error

async def _get_user_from_token(token: Optional[str]):
    if not token:
        return None

    payload = decode_access_token(token)
    if not payload:
        # Un token caducado se distingue de uno inválido para que el frontend
        # pueda cerrar la sesión en lugar de dejar al usuario en un limbo.
        if decode_access_token(token, verify_expiration=False):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sesión expirada. Vuelve a iniciar sesión.",
                headers={**AUTH_ERROR_HEADERS, "X-Session-Expired": "1"},
            )
        return None
    user_email = payload.get("sub")
    if not user_email:
        return None

    # Revocación en servidor: un token cuya sesión fue cerrada (logout real,
    # "cerrar todas las sesiones" o revocación individual) deja de valer
    # inmediatamente, aunque su firma siga siendo perfecta y no haya caducado.
    jti = payload.get("jti")
    if jti and await sesiones_seguras.sesion_revocada(db, jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sesión cerrada. Vuelve a iniciar sesión.",
            headers={**AUTH_ERROR_HEADERS, "X-Session-Expired": "1"},
        )

    # Corte por fecha: cubre los tokens que NUNCA se anotaron en
    # `admin_sessions` (robados antes de este endurecimiento, o emitidos por
    # una ruta que no registra). Sin esto, un token sustraído seguía valiendo
    # hasta 30 días aunque el propietario "cerrara todas las sesiones".
    if await sesiones_seguras.token_anterior_al_corte(db, payload):
        logger.warning("[SEGURIDAD] token anterior al corte rechazado: %s", user_email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sesión cerrada. Vuelve a iniciar sesión.",
            headers={**AUTH_ERROR_HEADERS, "X-Session-Expired": "1"},
        )

    # Relojes descabellados: un token emitido "en el futuro" alargaría la vida
    # de la sesión por encima de lo permitido.
    motivo_iat = sesiones_seguras.validar_claims_temporales(payload)
    if motivo_iat:
        logger.warning("[SEGURIDAD] token rechazado por iat (%s)", motivo_iat)
        return None

    user = await db.get_user_by_email(user_email)
    if user:
        # El rol (y con él el acceso al panel) se decide SIEMPRE con el rol
        # actual de la BD: un JWT firmado cuando la cuenta era admin deja de
        # servir en el momento en que se le retira el rol.
        user["_token_role"] = payload.get("role")
    return user

async def _resolve_query_user(authorization: Optional[str]):
    """Resuelve el dueño de una operación recuperable a partir del Bearer."""
    if not authorization:
        return None
    token = authorization[7:].strip() if authorization.lower().startswith('bearer ') else authorization.strip()
    if not token:
        return None
    return await _get_user_from_token(token)


app.add_middleware(QueryRecoveryMiddleware, db=db, resolve_user=_resolve_query_user)
app.add_middleware(QueryHistoryMiddleware, db=db, resolve_user=_resolve_query_user)
app.add_middleware(AdminAuditMiddleware, db=db, resolve_user=_resolve_query_user)

# --- CORS ---
# Se registra DESPUÉS de todos los middlewares para quedar como el más
# exterior (Starlette envuelve en orden inverso). Así también los 429 del
# rate limit y los 403 del bloqueo de IP administrativa llevan cabeceras
# CORS, y el navegador muestra el mensaje real en lugar de "Failed to fetch".
if IS_PROD and not ALLOWED_ORIGINS:
    raise RuntimeError("En producción debes definir ALLOWED_ORIGINS con al menos un origen.")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Turnstile-Token", "X-Query-Id"],
    expose_headers=["X-Query-Id", "X-Correlation-Id", "X-Request-Id", "X-Incident-Id", "X-Incident-Total"],
)


async def _resolver_vencimiento_ilimitado(user: dict) -> dict:
    """Deja el plan ilimitado en un estado coherente, sin tocar saldos.

    Regla única: si `unlimited_until` existe y ya pasó, el plan venció. En ese
    caso se apaga `is_premium` (si no, quedaba TRUE para siempre y la rama
    "Premium permanente" de `check_credits_for_option` lo trataba como
    infinito) y se registra en `credit_log`.

    Antes esto sólo corría en /api/auth/me y únicamente cuando is_premium ya
    era FALSE, así que un plan vencido seguía dando acceso ilimitado en
    cualquier otro endpoint.
    """
    unlimited_until_raw = user.get('unlimited_until')
    if not unlimited_until_raw:
        return user
    from datetime import datetime as dt
    try:
        if isinstance(unlimited_until_raw, str):
            unlimited_until = dt.fromisoformat(unlimited_until_raw.replace('Z', ''))
        else:
            unlimited_until = unlimited_until_raw
        if unlimited_until.tzinfo is not None:
            unlimited_until = unlimited_until.replace(tzinfo=None)
    except (TypeError, ValueError):
        logger.warning('unlimited_until con formato inválido para el usuario %s', user.get('id'))
        return user
    if unlimited_until > dt.utcnow():
        return user

    try:
        await db._ensure_connection()
        cur = db.conn.cursor()
        cur.execute(
            "UPDATE users SET is_premium = FALSE, unlimited_until = NULL, "
            "unlimited_started_at = NULL WHERE id = %s",
            (user['id'],)
        )
        cur.execute(
            "INSERT INTO credit_log (user_id, amount, reason, admin_email) VALUES (%s, %s, %s, %s)",
            (user['id'], 0, "Plan ilimitado vencido — acceso revocado", "sistema")
        )
        db.conn.commit()
        cur.close()
    except Exception as e:
        logger.error(f"Error auto-revoking expired plan: {e}")
    user['is_premium'] = False
    user['unlimited_until'] = None
    user['unlimited_started_at'] = None
    return user


async def get_current_user(token: str = Depends(oauth2_scheme)):
    user = await _get_user_from_token(token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado",
            headers=AUTH_ERROR_HEADERS,
        )
    if str(user.get("status", "")).lower() == "banned":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Has sido baneado: tu cuenta está suspendida.",
        )
    user = await _resolver_vencimiento_ilimitado(user)
    user.pop('_token_role', None)
    user.pop('password_hash', None)
    return user

async def get_optional_user(token: str = Depends(oauth2_scheme)):
    try:
        user = await _get_user_from_token(token)
    except HTTPException:
        # Token caducado en un endpoint opcional: se trata como anónimo.
        return None
    except Exception:
        logger.warning("No se pudo resolver usuario opcional", exc_info=True)
        return None

    if not user:
        return None
    if str(user.get("status", "")).lower() == "banned":
        # Un token de cuenta baneada no debe degradarse a visitante anónimo
        # (podía seguir usando búsquedas gratuitas). Se rechaza siempre.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=("Has sido baneado: tu cuenta está suspendida. "
                    "Si crees que fue un error, contáctanos por WhatsApp."),
        )
    user = await _resolver_vencimiento_ilimitado(user)
    user.pop('_token_role', None)
    return user

async def verify_turnstile(token: Optional[str]):
    secret = os.getenv("TURNSTILE_SECRET_KEY")
    if ENFORCE_TURNSTILE and not secret:
        logger.error("TURNSTILE_SECRET_KEY no configurado con ENFORCE_TURNSTILE=true")
        raise HTTPException(status_code=500, detail="CAPTCHA no disponible por configuración del servidor.")
    if not secret:
        return # Permitir sólo cuando ENFORCE_TURNSTILE=false
    if not token:
        raise HTTPException(status_code=400, detail="Debes completar el CAPTCHA antes de continuar.")
    
    async with httpx.AsyncClient() as client:
        res = await client.post("https://challenges.cloudflare.com/turnstile/v0/siteverify", data={
            "secret": secret,
            "response": token
        })
        data = res.json()
        if not data.get("success"):
            raise HTTPException(status_code=400, detail="CAPTCHA inválido o expirado. Por favor, resuelve uno nuevo.")

    
# --- Cleanup Utility ---
async def clean_static_files():
    """
    Elimina los archivos temporales de static/files/.

    OJO: no borra static/images. La caché de `personas` apunta a esas imágenes,
    así que vaciarlas dejaba las fichas cacheadas sin foto hasta que expiraba la
    entrada. Si se necesita liberar espacio, hay que purgar también la columna
    data de esas personas.
    """
    files_dir = Path(__file__).parent / "static" / "files"
    deleted_count = 0
    if files_dir.exists():
        for item in files_dir.iterdir():
            if item.is_file():
                try:
                    item.unlink()
                    deleted_count += 1
                except Exception as e:
                    logger.error(f"Error borrando archivo {item}: {e}")
    logger.info(f"🧹 Limpieza completada: {deleted_count} archivos eliminados.")
    return deleted_count

# --- Background Task ---
async def cleanup_loop():
    """Bucle infinito que se ejecuta cada minuto y limpia archivos a las 00:00 (hora local)."""
    import pytz
    from datetime import datetime
    
    # Define the timezone, e.g. America/Lima for Peru
    tz = pytz.timezone('America/Lima')
    
    while True:
        try:
            now = datetime.now(tz)
            if now.hour == 0 and now.minute == 0:
                logger.info("🕛 Medianoche detectada. Iniciando limpieza automática...")
                await clean_static_files()
                try:
                    await error_incidents.purge_incidents(db)
                except Exception:
                    logger.warning("[ERROR_INCIDENTS] purga diaria omitida", exc_info=True)
                # Esperar 60 segundos para evitar que se ejecute más de una vez durante el mismo minuto
                await asyncio.sleep(60)
            else:
                # Revisar cada 30 segundos
                await asyncio.sleep(30)
        except Exception as e:
            logger.error(f"Error en loop de limpieza: {e}")
            await asyncio.sleep(60)

async def _admin_notification_emails() -> list[str]:
    """Administradores de la base más destinatarios explícitos del entorno."""
    correos = list(await db.get_admin_emails())
    for correo in os.getenv("ADMIN_NOTIFICATION_EMAILS", "").split(","):
        correo = correo.strip()
        if correo and correo not in correos:
            correos.append(correo)
    return correos


# --- Recuperación de consultas ---------------------------------------------
@app.get("/api/query-status/{query_id}")
async def get_query_status(query_id: str, current_user: Optional[dict] = Depends(get_optional_user)):
    """Entrega el resultado de una consulta aunque el navegador se haya ido.

    El UUID es aleatorio y, cuando la operación tiene dueño, se exige el mismo
    token. Nunca se devuelve el resultado de otra persona.
    """
    try:
        query_uuid = str(uuid.UUID(query_id))
    except Exception:
        raise HTTPException(404, "No encontramos esa consulta.")

    await db.expire_stale_query_operation(query_uuid)
    fila = await db.get_query_operation(query_uuid)
    if not fila:
        raise HTTPException(404, "No encontramos esa consulta.")
    if fila.get('user_id') is not None:
        if not current_user or int(current_user.get('id')) != int(fila['user_id']):
            raise HTTPException(404, "No encontramos esa consulta.")

    estado = fila.get('status')
    if estado == 'completed':
        return respuesta_desde_fila(fila)
    if estado == 'failed':
        return Response(
            status_code=409,
            media_type='application/json',
            content='{"detail":"La consulta anterior no se pudo completar. Inicia una nueva.","code":"QUERY_FAILED"}',
        )
    return Response(
        status_code=202,
        media_type='application/json',
        headers={'Retry-After': '2'},
        content='{"detail":"La consulta sigue procesándose.","code":"QUERY_IN_PROGRESS"}',
    )


async def _sincronizar_pool_bots():
    """Reconstruye el pool con los bots activos de PostgreSQL y sus cuentas."""
    from config.bots import FREE_BOTS
    import bot_privacy
    nombres: list[str] = []
    tipos: dict[str, str] = {}
    try:
        bots_db = await db.get_active_bots()
    except Exception as exc:
        logger.warning(f"No se pudieron leer bots de PostgreSQL: {exc}")
        bots_db = []
    for b in bots_db or []:
        nombre = _nombre_bot(b.get("username"))
        if not nombre:
            continue
        clave = f"@{nombre}"
        if clave not in nombres:
            nombres.append(clave)
            tipos[nombre.lower()] = (b.get("bot_type") or "todas").lower()
    if not nombres:
        nombres = [f"@{_nombre_bot(x)}" for x in FREE_BOTS if _nombre_bot(x)]
    # Los bots dados de alta desde el panel también deben quedar ocultos en
    # las respuestas al usuario (no solo los de config/bots.py).
    bot_privacy.register_bot_names(nombres)
    pool = BotPool(nombres)
    pool.set_bot_types(tipos)
    try:
        pool.set_bot_accounts(await db.get_all_bot_accounts())
    except Exception as exc:
        logger.warning(f"No se pudieron leer cuentas por bot: {exc}")
    pool.bind_db(db)
    # Comandos configurables por bot (tabla bot_commands): se cargan al pool en
    # memoria para que DNI gratuito use /dnix en InferNal y /dni en SINGDATA y
    # respete el orden/edición del panel. Si la BD no responde se conservan los
    # comandos por defecto de bot_commands.default_command_template.
    try:
        import bot_commands
        await bot_commands.sync_pool(pool, db)
    except Exception as exc:
        logger.warning(f"No se pudieron cargar los comandos de bots: {exc}")
    bot_client.bot_pool = pool
    try:
        await pool.restore()
    except Exception as exc:
        logger.warning(f"No se pudo restaurar estado de bots: {exc}")
    logger.info(
        "[POOL] Bots activos: %s",
        ", ".join(f"{b}({pool.type_of(b)})" for b in pool.orden),
    )
    return pool


async def _asegurar_bot_en_pool(username: str) -> str | None:
    """Devuelve la clave del pool; si falta, intenta añadir el bot activo de BD.

    Esto resuelve el caso «El bot 'X' no está en el pool activo» cuando el bot
    se registró en PostgreSQL pero el pool en memoria se construyó antes (por
    ejemplo, un proceso antiguo o una alta que no se aplicó en caliente).
    """
    pool = getattr(bot_client, "bot_pool", None)
    if pool is None:
        return None
    clave = _clave_pool(username)
    if pool.contiene(clave):
        return clave
    nombre = _nombre_bot(username).lower()
    if not nombre:
        return None
    try:
        filas = await db.get_all_bots()
    except Exception as exc:
        logger.warning("No se pudo consultar el bot %s en BD: %s", username, exc)
        return None
    fila = next(
        (b for b in (filas or [])
         if _nombre_bot(b.get("username")).lower() == nombre),
        None,
    )
    if not fila or str(fila.get("status") or "").lower() == "disabled":
        return None
    try:
        cuentas = await db.get_bot_account_ids(username)
    except Exception:
        cuentas = []
    pool.add_bot(
        _nombre_bot(username), str(fila.get("bot_type") or "todas").lower(),
        cuentas or None,
    )
    try:
        import bot_privacy
        bot_privacy.register_bot_names([username])
    except Exception:
        pass
    logger.info("[POOL] Bot %s añadido desde BD al pool en caliente", _nombre_bot(username))
    return _clave_pool(username)


async def _validar_cuentas_bot(account_ids) -> list[int] | None:
    """Valida la selección de cuentas de un bot antes de guardar nada.

    `None` conserva el comportamiento histórico (todas las cuentas gratuitas
    habilitadas). Una lista vacía o con IDs inexistentes se rechaza: antes se
    guardaba como «sin filas» y el pool terminaba usando todas las cuentas.
    """
    if account_ids is None:
        return None
    if not isinstance(account_ids, list) or not account_ids:
        raise HTTPException(422, "Selecciona al menos una cuenta autorizada para el bot.")
    ids: list[int] = []
    for valor in account_ids:
        try:
            ids.append(int(valor))
        except (TypeError, ValueError):
            raise HTTPException(422, "Identificador de cuenta inválido.")
    try:
        cuentas = await db.get_telegram_accounts(include_secrets=False)
    except Exception:
        raise HTTPException(500, "No se pudieron verificar las cuentas seleccionadas.")
    existentes = {int(a["id"]) for a in (cuentas or [])}
    if any(i not in existentes for i in ids):
        raise HTTPException(422, "Alguna de las cuentas seleccionadas no existe.")
    return sorted(set(ids))


# --- Events ---
@app.on_event("startup")
async def startup_event():
    try:
        from firebase_admin_utils import init_firebase_admin
        init_firebase_admin()

        # Se usa la lista central de config/bots.py en lugar de duplicarla aquí:
        # antes estaba hardcodeada, repetía @Infordata1_bot dos veces e incluía
        # bots ya muertos, gastando un intento (hasta 45 s) por consulta.
        from config.bots import FREE_BOTS
        bot_client.bot_pool = BotPool(list(dict.fromkeys(FREE_BOTS)))
        logger.info(f"[OK] Bot pool initialized ({len(FREE_BOTS)} bots)")
    except Exception as e: logger.error(f"❌ Error Bot/Firebase: {e}")
    
    try: 
        await db.connect()
        await db.ensure_default_costs()
        # Las cuentas de Telegram se cargan DESPUÉS de la base: la primera vez
        # se siembran desde el .env y luego mandan las del panel de admin.
        await bot_client.accounts.load(db)
        # Asegura que InferNal_Node_bot y SINGDATA_BOT existan en `bots` (tipo dni)
        # y que la tabla bot_commands tenga su semilla inicial. Es idempotente y
        # nunca reactiva un bot que el admin haya desactivado.
        try:
            import bot_commands
            await bot_commands.ensure_default_bots(db)
            await bot_commands.seed_defaults(db)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Semilla de bots/comandos omitida: {exc}")
        # El pool se construye con los bots activos de PostgreSQL (altas del
        # panel incluidas) y sus tipos/cuentas autorizadas. Si la tabla está
        # vacía se usa FREE_BOTS como respaldo.
        await _sincronizar_pool_bots()
        # Con las cuentas de PostgreSQL ya cargadas, BotClient no conecta las
        # sesiones legacy del .env (evita AuthKeyDuplicatedError y libera
        # conexiones que ya no se usan para consultar).
        await bot_client.start()
    except Exception as e: logger.error(f"❌ Error DB: {e}")

    # Política de conservación de incidentes: limpia lo antiguo al arrancar.
    try:
        await error_incidents.purge_incidents(db)
    except Exception:
        logger.warning("[ERROR_INCIDENTS] purga inicial omitida", exc_info=True)

    # Iniciar tarea de limpieza en background
    asyncio.create_task(cleanup_loop())
    global _email_worker_task, _alert_worker_task
    _email_worker_task = asyncio.create_task(email_outbox_worker(db))
    _alert_worker_task = asyncio.create_task(alerts.alert_outbox_worker(db))

@app.on_event("shutdown")
async def shutdown_event():
    global _email_worker_task, _alert_worker_task
    if _email_worker_task:
        _email_worker_task.cancel()
        try:
            await _email_worker_task
        except asyncio.CancelledError:
            pass
    if _alert_worker_task:
        _alert_worker_task.cancel()
        try:
            await _alert_worker_task
        except asyncio.CancelledError:
            pass
    await bot_client.stop()
    await db.disconnect()

# --- Auth Routes ---

from email_utils import is_disposable_email, send_custom_verification_email, send_purchase_notification_email, send_purchase_approved_email, send_purchase_received_email
from firebase_admin_utils import generate_email_verification_link
import secrets
import string

# ... existing imports ...

@app.get("/api/auth/check-disposable")
async def check_disposable(email: str):
    is_disposable = await is_disposable_email(email)
    if is_disposable:
        raise HTTPException(status_code=400, detail="Dirección de correo no permitida (temporal).")
    return {"message": "Email permitido"}

class FirebaseLogin(BaseModel):
    id_token: str
    referral_code: Optional[str] = None

class PromoRequestCreate(BaseModel):
    tiktok_username: str
    video_url: str

class PromoStatusUpdate(BaseModel):
    status: str
    # Requerido sólo cuando se aprueba (regala 5 días ilimitados).
    otp: Optional[str] = None

@app.post("/api/auth/firebase-login", response_model=Token)
async def firebase_login(login_data: FirebaseLogin, request: Request):
    try:
        email = None
        decoded_token = None
        client_ip = ip_del_cliente(request)
        
        # 1. Try Secure Verification (Firebase Admin SDK)
        try:
             import firebase_admin
             from firebase_admin import auth
             if firebase_admin._apps:
                 decoded_token = auth.verify_id_token(login_data.id_token, clock_skew_seconds=60)
        except Exception as e:
             logger.warning(f"Firebase Admin verify failed (using fallback): {e}")

        # 2. Fallback inseguro sólo si está explícitamente habilitado y NUNCA
        #    en producción: `get_unverified_claims` acepta cualquier JWT con el
        #    email que quieras (incluido el del admin), así que una variable de
        #    entorno mal puesta abría el panel por completo.
        if not decoded_token:
             if not ALLOW_INSECURE_FIREBASE_FALLBACK or IS_PROD:
                 raise HTTPException(401, "No se pudo verificar el token Firebase de forma segura.")
             from jose import jwt as jose_jwt
             try:
                 logger.warning("ALLOW_INSECURE_FIREBASE_FALLBACK=true: usando verificación no segura (solo dev).")
                 decoded_token = jose_jwt.get_unverified_claims(login_data.id_token)
             except Exception as e:
                 logger.error(f"Error decoding token: {e}")
                 raise HTTPException(400, "Token inválido (formato incorrecto)")

        email = decoded_token.get('email')
        uid = decoded_token.get('user_id') or decoded_token.get('sub')
        name = decoded_token.get('name') or (email.split('@')[0] if email else "Usuario")
        picture = decoded_token.get('picture') or decoded_token.get('avatar_url')
        email_verified = decoded_token.get('email_verified', False)
        
        if not email:
            raise HTTPException(400, "Token sin email")

        # ENFORCE EMAIL VERIFICATION for Email/Password providers
        if not email_verified:
             raise HTTPException(403, "Debes verificar tu correo electrónico antes de ingresar. Revisa tu bandeja de entrada.")

        # Create/Update user in MySQL
        existing = await db.get_user_by_email(email)
        is_new_user = (existing is None)

        # IP checks only for NEW user registrations
        if is_new_user:
            if await db.is_ip_banned(client_ip):
                raise HTTPException(403, "Has sido baneado: esta IP está bloqueada. No puedes crear una cuenta desde esta dirección.")

            # Detección y baneo automático de múltiples cuentas desde la misma IP
            # (nunca banea a administradores).
            if not admin_auth.es_correo_autorizado(email):
                sec_cfg = await db.get_security_config()
                def _sc_val(k, default):
                    v = sec_cfg.get(k)
                    return v.get("value", default) if isinstance(v, dict) else (v if v is not None else default)

                env_max = int(os.getenv("MAX_NEW_ACCOUNTS_PER_IP_24H", "0") or "0")
                multi_activo = bool(_sc_val("multi_account_ban_enabled", True))
                max_por_ip = int(_sc_val("multi_account_max_per_ip", env_max or 3) or 0)
                ventana_horas = max(1, int(_sc_val("multi_account_window_hours", 24) or 24))
                if env_max > 0 and max_por_ip <= 0:
                    max_por_ip = env_max

                if multi_activo and max_por_ip > 0 and client_ip and client_ip not in ("unknown", "127.0.0.1", "::1"):
                    recientes = await db.contar_usuarios_creados_desde_ip(client_ip, ventana_horas)
                    if recientes >= max_por_ip:
                        motivo_mc = (
                            f"Creación excesiva de cuentas desde la misma IP "
                            f"({recientes + 1} intentos en {ventana_horas}h)"
                        )
                        res_mc = await db.banear_cuentas_por_ip(
                            {"email": "sistema:auto_ban_multicuenta"},
                            client_ip,
                            motivo_mc,
                            banear_ip=True,
                            horas=ventana_horas,
                            **_ctx_auditoria(request),
                        )
                        if res_mc.get("total_baneadas"):
                            abuse_detection.invalidar_cache_consultas_baneadas()
                        await alerts.emit(db, "AUTO_BAN", {
                            "user_email": email,
                            "ip": client_ip,
                            "reason": motivo_mc,
                            "result": (
                                f"Cuentas baneadas (no-admin): {res_mc.get('total_baneadas', 0)}"
                                + (" · IP bloqueada" if res_mc.get("ip_baneada") else " · IP conservada (admin)")
                            ),
                        }, event_id=f"multi_account_ban_{audit.id_peticion(request)}")
                        raise HTTPException(
                            403,
                            "Se detectó demasiadas cuentas creadas desde esta IP. Las cuentas no administradoras fueron suspendidas.",
                        )

        user = await db.create_firebase_user(email, uid, name, picture, ip_address=client_ip)
        if not user:
             raise HTTPException(500, "Error sincronizando usuario")
             
        # Generate referral code if missing
        await db.get_or_create_referral_code(user['id'])

        # Process referral for new users
        if is_new_user and login_data.referral_code:
            await db.process_referral(user['id'], login_data.referral_code)
             
        if user['status'] == 'banned':
             raise HTTPException(403, "Has sido baneado: tu cuenta está suspendida.")

        es_admin_login = (
            str(user.get('role')) == 'admin'
            and admin_auth.es_correo_autorizado(user.get('email'))
        )
        access_token = create_access_token(
            data={"sub": user['email']},
            expires_delta=(timedelta(hours=sesiones_seguras.HORAS_SESION_ADMIN) if es_admin_login else None),
        )
        # La sesión se anota en el servidor: es lo que permite revocarla luego
        # (logout real, "cerrar todas las sesiones", revocación individual).
        payload = decode_access_token(access_token, verify_expiration=False) or {}
        await sesiones_seguras.abrir_sesion(db, payload, access_token, request,
                                           es_admin=es_admin_login)
        # Un login nuevo invalida lo emitido ANTES para ese correo: si alguien
        # se había copiado el token, deja de valer en cuanto el dueño vuelve a
        # entrar. El corte se toma un segundo ANTES de firmar el token y se
        # guarda con dos decimales: así el token recién emitido (tres) siempre
        # queda por encima del corte. Al revés había una carrera real en la que
        # el propietario se expulsaba a sí mismo al iniciar sesión.
        user.pop('password_hash', None)
        await sesiones_seguras.revocar_tokens_previos(db, user.get('email') or '', time.time())

        # Bitácora: el inicio de sesión de un administrador (o de quien intenta
        # serlo) queda registrado con IP y agente. Antes sólo se anotaban las
        # acciones del panel, no el momento de entrar.
        if str(user.get('role')) == 'admin' or admin_auth.es_correo_autorizado(user.get('email')):
            await audit.registrar(
                db, audit.Accion.LOGIN_OK, audit.Resultado.OK,
                actor=user, request=request,
                detalle={"rol": user.get('role'),
                         "autorizado": admin_auth.es_correo_autorizado(user.get('email')),
                         "sesion": str(payload.get('jti') or '')[:24],
                         "es_admin": es_admin_login},
            )
        if es_admin_login:
            await alerts.emit(db, "ADMIN_LOGIN", {
                "user_id": user.get('id'), "user_email": user.get('email'),
                "ip": ip_del_cliente(request),
                "result": "Inicio de sesión administrativo correcto",
                "detail": f"Sesión {str(payload.get('jti') or '')[:12]}… · dispositivo: {request.headers.get('user-agent', '')[:120]}",
            }, event_id=f"admin_login_{payload.get('jti') or uuid.uuid4().hex}")
            ip_anterior = (existing or {}).get('last_ip')
            if ip_anterior and client_ip and ip_anterior != client_ip:
                await alerts.emit(db, "SUSPICIOUS_LOGIN", {
                    "user_id": user.get('id'), "user_email": user.get('email'),
                    "ip": client_ip,
                    "reason": f"Inicio de sesión administrativo desde una IP distinta a la última conocida ({ip_anterior})",
                    "result": "Sesión iniciada; revisar si fue el propietario",
                    "detail": f"Dispositivo: {request.headers.get('user-agent', '')[:120]}",
                }, event_id=f"admin_new_ip_{payload.get('jti') or uuid.uuid4().hex}")
        if is_new_user:
            await alerts.emit(db, "NEW_USER", {
                "user_id": user.get('id'), "user_email": user.get('email'),
                "plan": "Cuenta gratuita", "credits": user.get('credits'),
                "result": "Usuario registrado",
            }, event_id=f"new_user_{user.get('id')}")
        return {"access_token": access_token, "token_type": "bearer", "user": user}

    except HTTPException as he:
        # Un intento fallido contra un correo administrativo es señal de ataque:
        # se anota aunque la autenticación no llegue a completarse. El registro
        # va en su propio try: si la bitácora falla, la respuesta de auth no
        # debe cambiar ni filtrar el error interno.
        try:
            if email:
                es_admin = admin_auth.es_correo_autorizado(email)
                if not es_admin:
                    fila = await db.get_user_by_email(email)
                    es_admin = str((fila or {}).get('role')) == 'admin'
                if es_admin:
                    await audit.registrar(
                        db, audit.Accion.LOGIN_FALLIDO, audit.Resultado.FALLIDO,
                        actor={"email": email}, request=request,
                        detalle={"motivo": str(he.detail)[:200]},
                    )
                    await alerts.emit(db, "SUSPICIOUS_LOGIN", {
                        "user_email": email,
                        "ip": ip_del_cliente(request),
                        "reason": "Intento fallido de inicio de sesión administrativo",
                        "result": f"Rechazado: {str(he.detail)[:120]}",
                    }, event_id=f"suspicious_login_{audit.id_peticion(request)}")
        except Exception:
            logger.error("[AUDITORIA] no se pudo anotar login fallido", exc_info=True)
        raise he
    except Exception as e:
        logger.error("Firebase Login Error", exc_info=True)
        try:
            if email and admin_auth.es_correo_autorizado(email):
                await audit.registrar(
                    db, audit.Accion.LOGIN_FALLIDO, audit.Resultado.FALLIDO,
                    actor={"email": email}, request=request,
                    detalle={"motivo": "error_interno"},
                )
                await alerts.emit(db, "SUSPICIOUS_LOGIN", {
                    "user_email": email,
                    "ip": ip_del_cliente(request),
                    "reason": "Error interno durante inicio de sesión administrativo",
                    "result": "Fallido",
                }, event_id=f"suspicious_login_{audit.id_peticion(request)}")
        except Exception:
            logger.error("[AUDITORIA] no se pudo anotar login fallido", exc_info=True)
        raise HTTPException(401, "No se pudo autenticar el usuario.")

class DevLogin(BaseModel):
    email: str

@app.post("/api/auth/dev-login")
async def dev_login(login: DevLogin):
    # Nunca en producción: emitía un Bearer válido para CUALQUIER email sin
    # contraseña ni verificación. Bastaba una variable mal puesta para tener
    # acceso total; aquí se cierra en código.
    if not ALLOW_DEV_LOGIN or IS_PROD:
        raise HTTPException(404, "Not found")
    user = await db.get_user_by_email(login.email)
    if not user:
        # Create dummy admin if not exists?
        # For now assume user exists
        raise HTTPException(404, "User not found")

    user.pop('password_hash', None)
    logger.warning(f"[SEGURIDAD] dev-login usado por {login.email}: solo para desarrollo local.")
    access_token = create_access_token(data={"sub": user['email']})
    return {"access_token": access_token, "token_type": "bearer", "user": user}



@app.post("/api/auth/logout")
async def logout(request: Request, token: str = Depends(oauth2_scheme)):
    """
    Cierre de sesión REAL.

    Antes el botón de salir sólo borraba el token de `localStorage`: quien
    hubiera copiado ese token seguía dentro hasta 30 días. Ahora el servidor
    revoca la sesión, y la revocación es lo que manda (el frontend además
    borra la copia local, pero eso es sólo cosmética).
    """
    payload = decode_access_token(token, verify_expiration=False) or {}
    jti = payload.get("jti")
    if not jti:
        raise HTTPException(400, "Token no revocable (emitido antes del endurecimiento).")
    email = payload.get("sub") or ""
    usuario = await db.get_user_by_email(email) if email else None
    ok = await sesiones_seguras.revocar_sesion(db, jti, email or "usuario", "logout")
    if usuario and str(usuario.get("role")) == "admin":
        await audit.registrar(
            db, audit.Accion.LOGOUT, audit.Resultado.OK,
            actor=usuario, request=request,
        )
    return {"ok": ok, "message": "Sesión cerrada en el servidor."}


@app.get("/api/auth/me", response_model=dict)
async def read_users_me(current_user: dict = Depends(get_current_user)):
    if not current_user: raise HTTPException(401, "No autenticado")
    
    try:
        if await db.try_give_daily_credit(current_user['id']):
            # Refetch to get updated credits
            updated = await db.get_user_by_id(current_user['id'])
            if updated: current_user = updated
    except Exception as e:
        logger.error(f"Error updating daily credits: {e}")

    # Auto-revoke expired unlimited plan: misma regla que get_current_user,
    # así /me no puede mostrar un plan vencido como "activo para siempre".
    current_user = await _resolver_vencimiento_ilimitado(current_user)

    current_user.pop('password_hash', None)
    return current_user


@app.get("/api/free-search/status")
async def free_search_status(request: Request, user: Optional[dict] = Depends(get_optional_user)):
    """Cuota de búsquedas gratuitas para el visitante actual (IP o cuenta)."""
    try:
        return await free_search.estado(db, user, ip_del_cliente(request))
    except Exception:
        logger.exception("No se pudo calcular el estado de búsquedas gratuitas")
        return {
            "enabled": False, "authenticated": bool(user), "exempt": False,
            "remaining": 0, "limit": 0, "used": 0, "next_available_at": None,
            "kind": "registered" if user else "anonymous",
            "message": "No se pudo consultar la cuota gratuita.",
        }

# --- Admin Dependencies ---
async def get_current_admin(request: Request, current_user: dict = Depends(get_current_user)):
    """
    Autoriza una petición administrativa. Tres condiciones, todas en servidor.

    1. Sesión válida (JWT firmado, no caducado, no revocado).
    2. Rol `admin` en PostgreSQL.
    3. Correo presente en la lista de administradores del backend
       (`ADMIN_EMAILS`), nunca en datos que envíe el navegador.

    Cualquier tentativa denegada queda en la bitácora: si alguien con un token
    manipulado intenta entrar al panel, el propietario lo ve.
    """
    if not current_user:
        raise HTTPException(401, "No autenticado")

    motivo = admin_auth.motivo_denegacion_administrador(current_user)
    # Segunda barrera en PostgreSQL: el rol admin sólo es válido si el correo
    # está en la lista blanca persistente. Aunque alguien consiguiera poner
    # role='admin' por SQL, sin esta fila no obtiene panel.
    if motivo is None:
        try:
            if not await db.es_admin_autorizado(current_user.get('email')):
                motivo = "correo_fuera_lista_bd"
        except Exception:
            motivo = "no_se_pudo_verificar_autorizacion"
    if motivo is not None:
        # Se registra el intento: es justo la clase de evento que permitió
        # detectar el incidente original, sólo que ahora deja rastro.
        try:
            await audit.registrar(
                db, audit.Accion.ACCESO_DENEGADO, audit.Resultado.DENEGADO,
                actor={"id": current_user.get("id"), "email": current_user.get("email")},
                detalle={
                    "motivo": motivo,
                    "ruta": re.sub(r"(?<!\d)(\d{8})(?!\d)",
                                   lambda m: f"{m.group(1)[:2]}****{m.group(1)[-2:]}",
                                   request.url.path if request is not None else "admin"),
                },
                request=request,
            )
            await alerts.emit(db, "SUSPICIOUS_LOGIN", {
                "user_id": current_user.get("id"),
                "user_email": current_user.get("email"),
                "ip": ip_del_cliente(request) if request is not None else None,
                "reason": f"Acceso denegado a ruta administrativa ({motivo})",
                "result": "Denegado",
                "detail": f"{request.method} {request.url.path}" if request is not None else None,
            }, event_id=f"suspicious_admin_{audit.id_peticion(request)}")
        except Exception:
            pass
        if motivo == "rol_insuficiente":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Se requieren privilegios de administrador")
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Esta cuenta no está autorizada para administrar Info DNI.",
        )
    return current_user


def _propietario_actual(usuario: dict) -> bool:
    """True si el usuario autenticado es el propietario principal."""
    return admin_auth.es_propietario(usuario.get("email"))


def _exigir_propietario(usuario: dict):
    """Puerta de las operaciones que sólo puede hacer el propietario."""
    if not _propietario_actual(usuario):
        raise HTTPException(403, "Sólo el propietario principal puede realizar esta operación.")


def _ctx_auditoria(request) -> dict:
    """Contexto común para las operaciones transaccionales."""
    ip, ua = audit.datos_peticion(request)
    return {
        "request_id": audit.id_peticion(request),
        "ip": ip,
        "user_agent": ua,
    }


def _fecha_filtro(valor, fin: bool = False):
    """Interpreta fechas del panel; una fecha sin hora se toma en hora de Perú."""
    if not valor:
        return None
    try:
        from zoneinfo import ZoneInfo
        texto = str(valor).strip()
        lima = ZoneInfo("America/Lima")
        if len(texto) == 10:
            desde = datetime.strptime(texto, "%Y-%m-%d").replace(tzinfo=lima)
            if fin:
                desde = desde + timedelta(days=1) - timedelta(microseconds=1)
            return desde.astimezone(timezone.utc)
        fecha = datetime.fromisoformat(texto.replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=lima)
        return fecha.astimezone(timezone.utc)
    except Exception:
        return None


# ── Elevación temporal de OTP ─────────────────────────────────────────────────
# Cambiar el precio de una consulta conlleva riesgo bajo y el administrador lo
# hace muchas veces seguidas. Tras un código válido, los propósitos de esta
# lista no vuelven a pedirlo durante unos minutos (por administrador, en este
# proceso). El resto de operaciones sensibles sigue pidiendo el código siempre.
OTP_PROPOSITOS_ELEVABLES: frozenset[str] = frozenset({"cambio_costo_creditos"})

# admin_id -> instante (epoch) en que caduca la elevación.
_otp_elevado: dict[int, float] = {}


def _otp_elevacion_segundos() -> int:
    """Duración de la elevación (por defecto 15 min, configurable con OTP_ELEVACION_MINUTOS)."""
    try:
        minutos = int(os.getenv("OTP_ELEVACION_MINUTOS", "15"))
    except (TypeError, ValueError):
        minutos = 15
    return max(1, min(120, minutos)) * 60


def _otp_elevado_hasta(admin_id) -> float:
    """Instante de caducidad de la elevación, o 0 si no hay o ya venció."""
    try:
        clave = int(admin_id)
    except (TypeError, ValueError):
        return 0.0
    expira = _otp_elevado.get(clave)
    if not expira:
        return 0.0
    if expira <= time.time():
        _otp_elevado.pop(clave, None)
        return 0.0
    return expira


def _elevar_otp(admin_id, proposito: str) -> None:
    if proposito in OTP_PROPOSITOS_ELEVABLES:
        _otp_elevado[int(admin_id)] = time.time() + _otp_elevacion_segundos()


def _retirar_elevacion(admin_id) -> None:
    try:
        _otp_elevado.pop(int(admin_id), None)
    except (TypeError, ValueError):
        pass


async def _verificar_totp_obligatorio(admin: dict, codigo: str | None, request: Request,
                                       proposito: str) -> None:
    """
    Segundo factor para operaciones que mueven créditos.

    Rechaza si:
      * el administrador no tiene OTP configurado (no puede operar: "0 trust"),
      * el código no es válido,
      * el código ya se usó (anti-reutilización por paso de tiempo),
      * hay un bloqueo activo por intentos fallidos.

    Excepción: los propósitos de `OTP_PROPOSITOS_ELEVABLES` (cambio de precio)
    reutilizan la verificación durante unos minutos en vez de pedir el código
    en cada cambio.

    La decisión es 100 % del servidor: `otp_verified` enviado por el navegador
    se ignora por completo (no existe ese campo en el modelo de la petición).
    """
    identificador = f"admin:{admin.get('id')}"

    estado_bloqueo = await db.obtener_bloqueo_totp(admin.get('id'))
    bloqueo = int(estado_bloqueo.get('bloqueado') or 0)
    if bloqueo > 0:
        await audit.registrar(
            db, audit.Accion.OTP_BLOQUEADO, audit.Resultado.BLOQUEADO,
            actor=admin, detalle={"proposito": proposito, "segundos": bloqueo}, request=request,
        )
        raise HTTPException(
            429,
            f"Verificación bloqueada temporalmente por intentos fallidos. "
            f"Reintenta en {max(1, bloqueo // 60)} min.",
        )

    # Elevación vigente: no se vuelve a pedir el código.
    if proposito in OTP_PROPOSITOS_ELEVABLES and _otp_elevado_hasta(admin.get('id')):
        return

    fila = await db.obtener_totp(admin.get('id'))
    if not fila or not fila.get('activo'):
        await audit.registrar(
            db, audit.Accion.OTP_FALLIDO, audit.Resultado.DENEGADO,
            actor=admin, detalle={"proposito": proposito, "motivo": "sin_configurar"},
            request=request,
        )
        raise HTTPException(
            428,
            "Debes configurar el segundo factor (TOTP) en el panel antes de "
            "poder mover créditos.",
        )

    if not codigo:
        # 428 (Precondition Required): el panel distingue "necesito el código"
        # de un error de validación y abre el OtpPrompt.
        raise HTTPException(428, "Introduce el código de tu aplicación autenticadora.")

    try:
        secreto = totp_seguro.descifrar_secreto(fila['secret_cifrado'])
    except totp_seguro.ErrorSeguridad:
        logger.error("[SEGURIDAD] secreto TOTP ilegible para el admin id=%s", admin.get('id'))
        raise HTTPException(500, "El segundo factor está corrupto. Contacta al propietario.")

    paso = totp_seguro.verificar_codigo(secreto, codigo, fila.get('ultimo_paso'))
    if paso is None:
        fallo = await db.registrar_fallo_totp(admin.get('id'))
        bloqueo = int(fallo.get('bloqueado') or 0)
        await audit.registrar(
            db, audit.Accion.OTP_FALLIDO, audit.Resultado.FALLIDO,
            actor=admin, detalle={
                "proposito": proposito, "bloqueo_segundos": bloqueo,
                "intentos_fallidos": fallo.get('intentos', 0),
            },
            request=request,
        )
        if bloqueo:
            raise HTTPException(
                429,
                "Demasiados códigos incorrectos. Verificación bloqueada 15 minutos.",
            )
        raise HTTPException(401, "Código incorrecto o caducado.")

    # Anti-reutilización atómica: si dos peticiones llegan con el mismo código,
    # sólo una consigue marcar el paso.
    if not await db.marcar_paso_totp(admin.get('id'), paso):
        await audit.registrar(
            db, audit.Accion.OTP_FALLIDO, audit.Resultado.BLOQUEADO,
            actor=admin, detalle={"proposito": proposito, "motivo": "reutilizado"},
            request=request,
        )
        raise HTTPException(401, "Ese código ya se utilizó. Espera al siguiente.")

    await db.limpiar_intentos_totp(admin.get('id'))
    # Código válido: se abre la elevación temporal para los propósitos de bajo
    # riesgo (cambio de precio), que no volverán a pedir OTP durante el margen.
    _elevar_otp(admin.get('id'), proposito)
    await audit.registrar(
        db, audit.Accion.OTP_VERIFICADO, audit.Resultado.OK,
        actor=admin, detalle={"proposito": proposito}, request=request,
    )


class FiscaliaSearchRequest(BaseModel):
    type: str
    target: str

@app.post("/api/fiscalia/search")
async def search_fiscalia(req: FiscaliaSearchRequest, request: Request, user: dict = Depends(get_current_user)):
    user_id = user['id']
    target = req.target.strip().upper()
    option_type = req.type
    
    valid_types = ['fiscalia_dni', 'fiscalia_nombre', 'fiscalia_ruc', 'caso_fiscal']
    if option_type not in valid_types:
        raise HTTPException(400, "Tipo de consulta inválido")
        
    check_banned_dni(target)
    client_ip = ip_del_cliente(request)

    try:
        # For name search, replace spaces with |
        bot_target = target
        if option_type == 'fiscalia_nombre':
            bot_target = "|".join([p for p in target.split(" ") if p])

        cost = await db.get_cost_for_option(option_type)
        cost = cost if cost is not None else 1
        
        eligible, user_credits = await db.check_credits_for_option(user_id, cost)
        if not eligible:
            raise HTTPException(402, detail="Créditos insuficientes")

        result = await bot_client.query_fiscalia_bot(bot_target, option_type)
        
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, target, option_type)

        return {
            "status": "success",
            "message": "Consulta de Fiscalía exitosa",
            "data": result
        }

    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error Fiscalia API: {e}")
        raise internal_server_error(e)

# --- Admin Pydantic Models ---
ESTADOS_USUARIO = ('active', 'banned', 'suspended')

class UserStatusUpdate(BaseModel):
    status: str # 'active', 'banned', 'suspended'
    reason: str = ''
    otp: Optional[str] = None

class UserRoleUpdate(BaseModel):
    is_premium: bool
    reason: str = ''
    otp: Optional[str] = None

class AnnouncementCreate(BaseModel):
    title: str
    message: str
    frequency_minutes: Optional[int] = 60

class AnnouncementStatusUpdate(BaseModel):
    is_active: bool

class BanIPRequest(BaseModel):
    ip_address: str
    reason: str
    otp: Optional[str] = None

class CreditUpdate(BaseModel):
    amount: int
    reason: str = ''
    # Segundo factor. NO es un booleano de confianza: es el código de 6 dígitos
    # que el servidor comprueba contra el secreto TOTP del administrador. Un
    # `otp_verified: true` enviado por el navegador no existe en este modelo y
    # sería ignorado por Pydantic.
    otp: Optional[str] = None

class BotCreate(BaseModel):
    username: str
    bot_type: str = 'dni'  # 'dni', 'nombre', 'operadora', 'todas'
    account_ids: Optional[list[int]] = None

class BotTypeUpdate(BaseModel):
    bot_type: Optional[str] = None
    account_ids: Optional[list[int]] = None

class BotTestRequest(BaseModel):
    """Datos de la prueba individual de un bot (solo consultas gratis)."""
    kind: str = 'dni'          # dni | nombre | operadora
    dni: str = ''
    nombres: str = ''
    ap_paterno: str = ''
    ap_materno: str = ''
    phone: str = ''

BOT_TYPES_VALIDOS = ('dni', 'nombre', 'operadora', 'todas')

class CreditDeduct(BaseModel):
    amount: int
    reason: str = ''
    otp: Optional[str] = None

# Topes de crédito (deben coincidir con database.MAX_CREDIT_GRANT).
MAX_CREDIT_GRANT = 100_000
# Tope de días para una concesión manual de acceso ilimitado.
MAX_UNLIMITED_DAYS = 3650
# Tope del bono diario (opción `daily_reward` de credit_costs).
MAX_DAILY_REWARD = 50

class BanIPByUserRequest(BaseModel):
    reason: str = 'Admin ban'
    also_ban_account: bool = False
    otp: Optional[str] = None

# --- Admin Routes ---

@app.get("/api/admin/stats")
async def get_admin_stats(admin: dict = Depends(get_current_admin)):
    stats = await db.get_total_stats()
    daily = await db.get_daily_searches()
    return {"stats": stats, "daily_searches": daily}

@app.get("/api/admin/users")
async def get_users(
    limit: int = 50,
    offset: int = 0,
    q: str = "",
    filtro: str = "todos",
    admin: dict = Depends(get_current_admin),
):
    # Devuelve la página y el total. La búsqueda (`q`) y el filtro se aplican en
    # SQL: antes el panel filtraba solo los usuarios ya cargados, así que buscar
    # a alguien de otra página no devolvía nada.
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    q = (q or "").strip()
    if filtro not in ("todos", "premium", "admin", "banned"):
        filtro = "todos"
    users = await db.get_all_users(limit, offset, q, filtro)
    total = await db.count_users(q, filtro)
    return {"users": users, "total": total, "limit": limit, "offset": offset}

@app.put("/api/admin/users/{user_id}/status")
async def update_user_status(user_id: int, status_update: UserStatusUpdate, request: Request,
                             admin: dict = Depends(get_current_admin)):
    # Validación de servidor: `status` iba directo al UPDATE, así que un valor
    # arbitrario ("admin", "vip"...) dejaba la cuenta en un estado que el resto
    # del código no contempla.
    estado = (status_update.status or '').strip().lower()
    if estado not in ESTADOS_USUARIO:
        raise HTTPException(400, f"Estado no válido. Usa: {', '.join(ESTADOS_USUARIO)}")
    if user_id == admin.get('id'):
        raise HTTPException(403, "Un administrador no puede cambiar su propio estado")
    objetivo = await db.get_user_by_id(user_id)
    # La cuenta del propietario no puede suspenderse ni desactivarse desde el
    # panel: si cayera, nadie podría volver a administrar el sistema.
    bloqueo = admin_auth.proteger_propietario(objetivo, admin)
    if bloqueo == "propietario_no_autodegradable":
        raise HTTPException(403, "La cuenta propietaria no puede cambiar su propio estado.")
    if bloqueo is not None:
        raise HTTPException(403, "La cuenta del propietario está protegida: no puede modificarse desde aquí.")
    if not objetivo:
        raise HTTPException(404, "Usuario no encontrado")
    # Banear/retirar acceso NO pide OTP (así el panel puede cortar un abuso en
    # el momento). Desbanear/activar y suspender sí exigen segundo factor.
    requiere_otp = estado != 'banned'
    if requiere_otp:
        await _verificar_totp_obligatorio(admin, status_update.otp, request, "cambio_estado_usuario")
    antes = (objetivo or {}).get('status') or 'active'
    if estado == 'active':
        accion = (audit.Accion.USUARIO_DESBANEADO
                  if antes in ('banned', 'suspended') else audit.Accion.CUENTA_ACTIVADA)
    elif estado == 'suspended':
        accion = audit.Accion.USUARIO_BLOQUEADO
    else:
        accion = audit.Accion.USUARIO_BANEADO
    motivo = (status_update.reason or f"Cambio de estado a «{estado}» desde el panel").strip()[:200]
    res = await db.admin_cambiar_estado(
        admin, user_id, estado, motivo, accion=accion,
        otp_proposito=("cambio_estado_usuario" if requiere_otp else None),
        **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(int(res.get('status') or 400), res.get('error') or "No se pudo cambiar el estado")
    abuse_detection.invalidar_cache_consultas_baneadas()
    ips_baneadas = res.get('ips_baneadas') or []
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "user_id": user_id, "user_email": res.get('email'),
        "change": f"Estado de cuenta: {res.get('antes')} → {res.get('despues')}",
        "reason": motivo, "result": "Aplicado",
        "detail": (f"Realizado por {admin.get('email')}"
                   + (f" · IPs bloqueadas: {len(ips_baneadas)}" if ips_baneadas else "")),
    }, event_id=f"admin_status_{audit.id_peticion(request)}")
    return {"message": "User status updated", "status": res.get('despues'),
            "before": res.get('antes'), "after": res.get('despues'),
            "ips_baneadas": ips_baneadas}

def _prohibir_autobeneficio(user_id: int, admin: dict, que: str):
    """Un admin no puede darse créditos/Premium/ilimitado a sí mismo.

    Es el control de segregación de funciones que faltaba: con una única
    cuenta admin comprometida (o con el propio dueño del panel) se podía
    "regalar" saldo o Premium sin ninguna autorización externa, y el
    credit_log quedaba atribuido a la misma cuenta que se beneficiaba.
    """
    if user_id == admin.get('id'):
        raise HTTPException(
            403,
            f"Un administrador no puede {que} a su propia cuenta. "
            "Pídeselo a otro administrador.",
        )


@app.put("/api/admin/users/{user_id}/premium")
async def update_user_premium(user_id: int, role_update: UserRoleUpdate, request: Request,
                              admin: dict = Depends(get_current_admin)):
    _prohibir_autobeneficio(user_id, admin, "otorgarse Premium")
    objetivo = await db.get_user_by_id(user_id)
    if not objetivo:
        raise HTTPException(404, "Usuario no encontrado")
    bloqueo = admin_auth.proteger_propietario(objetivo, admin)
    if bloqueo is not None:
        raise HTTPException(403, "La cuenta del propietario está protegida.")
    await _verificar_totp_obligatorio(admin, role_update.otp, request, "premium_cambiado")
    motivo = (role_update.reason or (
        "Premium otorgado por admin" if role_update.is_premium else "Premium retirado por admin"
    )).strip()[:200]
    res = await db.admin_cambiar_premium(
        admin, user_id, role_update.is_premium, motivo,
        otp_proposito="premium_cambiado", **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(int(res.get('status') or 400), res.get('error') or "No se pudo cambiar la membresía")
    await alerts.emit(db, "CREDIT_CHANGE", {
        "user_id": user_id, "user_email": res.get('email'),
        "credits_before": None, "credits_delta": 0, "credits_after": None,
        "reason": motivo,
        "result": "Premium activado" if res.get('despues') else "Premium retirado",
        "detail": f"Membresía anterior: {'Premium' if res.get('antes') else 'Estándar'}",
    }, event_id=f"premium_{audit.id_peticion(request)}")
    return {"message": "User premium status updated", "is_premium": res.get('despues')}

@app.post("/api/admin/users/{user_id}/credits")
async def add_user_credits(user_id: int, credit_update: CreditUpdate, request: Request,
                           admin: dict = Depends(get_current_admin)):
    # Validación de servidor: la cantidad debe ser positiva y acotada. Sin
    # esto, un POST con amount=-500 vaciaba el saldo ("añadir" negativos) y el
    # credit_log decía que se habían regalado 500.
    if credit_update.amount is None or credit_update.amount <= 0:
        raise HTTPException(400, "La cantidad debe ser un número positivo")
    if credit_update.amount > MAX_CREDIT_GRANT:
        raise HTTPException(400, f"La cantidad máxima por operación es {MAX_CREDIT_GRANT}")
    _prohibir_autobeneficio(user_id, admin, "añadirse créditos")
    # Segundo factor ANTES de tocar el saldo. Si esto falla, no se escribe nada.
    await _verificar_totp_obligatorio(admin, credit_update.otp, request, "creditos_otorgados")
    motivo = (credit_update.reason or 'Regalo admin').strip()[:200]
    res = await db.admin_ajustar_creditos(
        admin, user_id, credit_update.amount, motivo,
        accion=audit.Accion.CREDITOS_OTORGADOS, otp_proposito="creditos_otorgados",
        **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(int(res.get('status') or 400), res.get('error') or "No se pudieron añadir los créditos")
    await alerts.emit(db, "CREDIT_CHANGE", {
        "user_id": user_id, "user_email": res.get('email'),
        "credits_before": res.get('antes'), "credits_delta": res.get('efectivo'),
        "credits_after": res.get('despues'), "reason": motivo,
        "result": "Créditos añadidos",
        "detail": f"Autorizado por {admin.get('email')}",
    }, event_id=f"credits_add_{audit.id_peticion(request)}")
    return {"message": "Credits added successfully", "before": res.get('antes'),
            "after": res.get('despues'), "credits": res.get('despues')}

@app.delete("/api/admin/users/{user_id}/credits")
async def deduct_user_credits(user_id: int, body: CreditDeduct, request: Request,
                              admin: dict = Depends(get_current_admin)):
    if body.amount is None or body.amount <= 0:
        raise HTTPException(400, "La cantidad debe ser un número positivo")
    if body.amount > MAX_CREDIT_GRANT:
        raise HTTPException(400, f"La cantidad máxima por operación es {MAX_CREDIT_GRANT}")
    _prohibir_autobeneficio(user_id, admin, "descontarse créditos")
    await _verificar_totp_obligatorio(admin, body.otp, request, "creditos_retirados")
    motivo = (body.reason or 'Deducción admin').strip()[:200]
    res = await db.admin_ajustar_creditos(
        admin, user_id, -body.amount, motivo,
        accion=audit.Accion.CREDITOS_RETIRADOS, otp_proposito="creditos_retirados",
        **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(int(res.get('status') or 400), res.get('error') or "No se pudieron descontar los créditos")
    await alerts.emit(db, "CREDIT_CHANGE", {
        "user_id": user_id, "user_email": res.get('email'),
        "credits_before": res.get('antes'), "credits_delta": res.get('efectivo'),
        "credits_after": res.get('despues'), "reason": motivo,
        "result": "Créditos descontados",
        "detail": f"Autorizado por {admin.get('email')}",
    }, event_id=f"credits_remove_{audit.id_peticion(request)}")
    return {"message": "Credits deducted", "credits": res.get('despues'),
            "before": res.get('antes'), "after": res.get('despues')}

@app.get("/api/admin/users/{user_id}/detail")
async def get_user_detail(user_id: int, admin: dict = Depends(get_current_admin)):
    detail = await db.get_user_detail(user_id)
    if not detail: raise HTTPException(404, "User not found")
    return detail

@app.get("/api/admin/users/{user_id}/history")
async def get_user_history_admin(user_id: int, limit: int = 100, search_type: str = None, admin: dict = Depends(get_current_admin)):
    return await db.get_user_history(user_id, limit, search_type)

@app.post("/api/admin/users/{user_id}/ban-ip")
async def ban_user_ip(user_id: int, body: BanIPByUserRequest, request: Request,
                      admin: dict = Depends(get_current_admin)):
    objetivo = await db.get_user_by_id(user_id)
    if not objetivo:
        raise HTTPException(404, "Usuario no encontrado")
    if admin_auth.proteger_propietario(objetivo, admin) is not None:
        raise HTTPException(403, "La cuenta del propietario está protegida.")
    # Banear no pide OTP; desbanear sí (ver endpoint de desbaneo).
    res = await db.admin_banear_ip(
        admin, "", body.reason, tambien_cuenta_id=user_id,
        otp_proposito=None, **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(int(res.get('status') or 400), res.get('error') or "No se pudo banear la IP")
    if res.get('cuenta_baneada'):
        abuse_detection.invalidar_cache_consultas_baneadas()
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "user_id": user_id, "user_email": res.get('email') or objetivo.get('email'),
        "change": "IP baneada" + (" y cuenta baneada" if res.get('cuenta_baneada') else ""),
        "reason": (body.reason or "Admin ban")[:200],
        "result": "Aplicado", "detail": f"IP: {res.get('ip')}",
    }, event_id=f"admin_ban_ip_{audit.id_peticion(request)}")
    return {"message": f"IP {res.get('ip')} baneada correctamente", "ip": res.get('ip'),
            "cuenta_baneada": res.get('cuenta_baneada')}

# --- Global State ---
MAINTENANCE_MODE = False

@app.post("/api/admin/ban_ip")
async def ban_ip(ban_req: BanIPRequest, request: Request, admin: dict = Depends(get_current_admin)):
    res = await db.admin_banear_ip(
        admin, ban_req.ip_address, ban_req.reason,
        otp_proposito=None, **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(int(res.get('status') or 500), res.get('error') or "Error banning IP")
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "change": "IP baneada", "reason": (ban_req.reason or 'Admin ban')[:200],
        "result": "Aplicado", "detail": f"IP: {res.get('ip')}",
    }, event_id=f"admin_ban_ip_{audit.id_peticion(request)}")
    return {"message": "IP banned", "ip": res.get('ip')}


@app.get("/api/admin/security/ips")
async def admin_listar_ips_baneadas(admin: dict = Depends(get_current_admin)):
    return {"items": await db.listar_ips_baneadas()}


class UnbanIPBody(BaseModel):
    otp: Optional[str] = None
    reason: str = ''


@app.delete("/api/admin/security/ips/{ban_id}")
async def admin_desbanear_ip(ban_id: int, body: UnbanIPBody, request: Request,
                             admin: dict = Depends(get_current_admin)):
    await _verificar_totp_obligatorio(admin, body.otp, request, "desbaneo_ip")
    res = await db.admin_desbanear_ip(
        admin, ban_id, otp_proposito="desbaneo_ip", **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(int(res.get('status') or 400), res.get('error') or "No se pudo desbanear la IP")
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "change": "IP desbaneada", "reason": (body.reason or 'Desbaneo desde el panel')[:200],
        "result": "Aplicado", "detail": f"IP: {res.get('ip')}",
    }, event_id=f"admin_unban_ip_{audit.id_peticion(request)}")
    return {"ok": True, "ip": res.get('ip')}


class IPRulesUpdateBody(BaseModel):
    admin_fail_autoban_enabled: Optional[bool] = None
    admin_fail_ban_threshold: Optional[int] = None
    admin_fail_window_minutes: Optional[int] = None
    admin_fail_daily_max: Optional[int] = None
    multi_account_ban_enabled: Optional[bool] = None
    multi_account_max_per_ip: Optional[int] = None
    multi_account_window_hours: Optional[int] = None
    otp: Optional[str] = None


class MultiAccountBanBody(BaseModel):
    ip_address: Optional[str] = None
    min_accounts: int = 3
    hours: int = 0
    reason: str = "Demasiadas cuentas creadas desde la misma IP"
    ban_ip: bool = True
    otp: Optional[str] = None


@app.get("/api/admin/security/ip-rules")
async def admin_get_ip_rules(admin: dict = Depends(get_current_admin)):
    cfg = await db.get_security_config()
    def _val(k, default):
        v = cfg.get(k)
        return v.get("value", default) if isinstance(v, dict) else (v if v is not None else default)
    return {
        "admin_fail_autoban_enabled": bool(_val("admin_fail_autoban_enabled", True)),
        "admin_fail_ban_threshold": int(_val("admin_fail_ban_threshold", 2) or 2),
        "admin_fail_window_minutes": int(_val("admin_fail_window_minutes", 15) or 15),
        "admin_fail_daily_max": int(_val("admin_fail_daily_max", 5) or 5),
        "multi_account_ban_enabled": bool(_val("multi_account_ban_enabled", True)),
        "multi_account_max_per_ip": int(_val("multi_account_max_per_ip", 3) or 3),
        "multi_account_window_hours": int(_val("multi_account_window_hours", 24) or 24),
    }


@app.put("/api/admin/security/ip-rules")
async def admin_update_ip_rules(body: IPRulesUpdateBody, request: Request,
                                admin: dict = Depends(get_current_admin)):
    await _verificar_totp_obligatorio(admin, body.otp, request, "cambio_reglas_ip")
    cambios = {}
    for campo in ("admin_fail_autoban_enabled", "multi_account_ban_enabled"):
        v = getattr(body, campo)
        if v is not None:
            cambios[campo] = bool(v)
    limites = {
        "admin_fail_ban_threshold": (2, 100),
        "admin_fail_window_minutes": (1, 1440),
        "admin_fail_daily_max": (2, 1000),
        "multi_account_max_per_ip": (2, 100),
        "multi_account_window_hours": (1, 720),
    }
    for campo, (lo, hi) in limites.items():
        v = getattr(body, campo)
        if v is not None:
            if v < lo or v > hi:
                raise HTTPException(400, f"Valor fuera de rango para {campo} ({lo}-{hi})")
            cambios[campo] = int(v)
    if not cambios:
        raise HTTPException(400, "No hay cambios que aplicar")
    aplicados = {}
    for key, value in cambios.items():
        res = await db.set_security_config(
            key, value, admin, accion=audit.Accion.CONFIG_CAMBIADA,
            detalle={"motivo": "Ajuste de reglas de baneo por IP",
                     "otp_verificado": True, "otp_proposito": "cambio_reglas_ip"},
            **_ctx_auditoria(request),
        )
        if not res.get("ok"):
            raise HTTPException(500, res.get("error") or f"No se pudo guardar {key}")
        aplicados[key] = value
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "change": "Reglas de baneo por IP",
        "reason": "Configuración actualizada desde el panel",
        "result": "Aplicado", "detail": str(aplicados)[:400],
    }, event_id=f"ip_rules_{audit.id_peticion(request)}")
    return {"ok": True, "aplicados": aplicados}


@app.get("/api/admin/security/ips/multi-accounts")
async def admin_listar_ips_multicuenta(min_accounts: int = 2, hours: int = 0,
                                       admin: dict = Depends(get_current_admin)):
    horas = int(hours) if hours and int(hours) > 0 else None
    items = await db.listar_ips_multicuenta(min_cuentas=max(2, int(min_accounts or 2)), horas=horas)
    return {"items": items}


@app.post("/api/admin/security/ips/ban-multi-accounts")
async def admin_banear_multicuenta_por_ip(body: MultiAccountBanBody, request: Request,
                                          admin: dict = Depends(get_current_admin)):
    horas = int(body.hours) if body.hours and int(body.hours) > 0 else None
    motivo = (body.reason or "Demasiadas cuentas creadas desde la misma IP").strip()[:200]
    if body.ip_address and body.ip_address.strip():
        ips_objetivo = [body.ip_address.strip()]
    else:
        grupos = await db.listar_ips_multicuenta(
            min_cuentas=max(2, int(body.min_accounts or 3)),
            horas=horas,
        )
        ips_objetivo = [g["ip_address"] for g in grupos]

    total_cuentas = 0
    total_ips_baneadas = 0
    detalles = []
    for target_ip in ips_objetivo:
        res = await db.banear_cuentas_por_ip(
            admin, target_ip, motivo,
            banear_ip=bool(body.ban_ip),
            horas=horas,
            otp_proposito=None,
            **_ctx_auditoria(request),
        )
        if res.get("ok"):
            total_cuentas += int(res.get("total_baneadas") or 0)
            if res.get("ip_baneada"):
                total_ips_baneadas += 1
            detalles.append(res)

    if total_cuentas > 0:
        abuse_detection.invalidar_cache_consultas_baneadas()

    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "change": "Baneo de cuentas por IP (multi-cuenta)",
        "reason": motivo,
        "result": f"{total_cuentas} cuentas baneadas · {total_ips_baneadas} IPs bloqueadas",
        "detail": f"IPs procesadas: {len(ips_objetivo)}",
    }, event_id=f"admin_ban_multi_ip_{audit.id_peticion(request)}")
    return {
        "ok": True,
        "ips_procesadas": len(ips_objetivo),
        "cuentas_baneadas": total_cuentas,
        "ips_baneadas": total_ips_baneadas,
        "detalles": detalles,
    }

def _nombre_bot(username: str) -> str:
    """Normaliza un username de bot: sin '@' (el pool los guarda con '@')."""
    return (username or "").strip().lstrip("@")


def _clave_pool(username: str) -> str:
    """Devuelve la clave del pool ('@Nombre') a partir de un nombre con o sin '@'."""
    pool = getattr(bot_client, "bot_pool", None)
    if not pool:
        return f"@{_nombre_bot(username)}" if username else ""
    buscado = _nombre_bot(username).lower()
    for clave in pool.orden:
        if _nombre_bot(clave).lower() == buscado:
            return clave
    return f"@{_nombre_bot(username)}"


@app.get("/api/admin/bots")
async def get_bots(admin: dict = Depends(get_current_admin)):
    """Lista de bots con su estado real: disponible, procesando o cooldown."""
    db_bots = await db.get_all_bots()
    # Los bots desactivados desde el panel no se listan (soft delete).
    db_bots = [b for b in db_bots if (b.get('status') or '').lower() != 'disabled']
    # Filas antiguas podían guardar '@Nombre' y 'Nombre' por separado.
    vistos = set()
    unicos = []
    for b in db_bots:
        clave = _nombre_bot(b.get('username')).lower()
        if clave and clave not in vistos:
            vistos.add(clave)
            unicos.append(b)
    db_bots = unicos
    pool = getattr(bot_client, "bot_pool", None)
    estado_pool = {_nombre_bot(k).lower(): v for k, v in (pool.get_pool_status().items() if pool else [])}
    try:
        cuentas_por_bot = await db.get_all_bot_accounts()
    except Exception:
        cuentas_por_bot = {}

    for b in db_bots:
        info = estado_pool.pop(_nombre_bot(b.get('username')).lower(), None) or {}
        b['username'] = _nombre_bot(b.get('username'))
        b['locked'] = info.get('locked', False)
        b['status'] = info.get('status', 'available')
        b['disponible'] = info.get('disponible', info.get('status', 'available') == 'available')
        b['cooldown_remaining'] = info.get('cooldown_remaining', 0)
        b['cooldown_until'] = info.get('cooldown_until')
        b['last_error'] = info.get('last_error')
        b['last_ok_at'] = info.get('last_ok_at')
        # Estado del circuit breaker (desactivación temporal y recuperación).
        b['breaker_state'] = info.get('breaker_state', 'closed')
        b['breaker_reason'] = info.get('breaker_reason')
        b['breaker_opened_at'] = info.get('breaker_opened_at')
        b['breaker_trips'] = info.get('breaker_trips', 0)
        b['consecutive_failures'] = info.get('consecutive_failures', 0)
        b['total_failures'] = info.get('total_failures', 0)
        b['total_success'] = info.get('total_success', 0)
        b['is_available'] = b['disponible']
        b['en_pool'] = bool(info)
        b['account_ids'] = cuentas_por_bot.get(_nombre_bot(b.get('username')).lower(), [])
        b['account_ids_explicit'] = _nombre_bot(b.get('username')).lower() in cuentas_por_bot

    # Bots del pool que aún no tienen fila en la tabla.
    for clave, info in (pool.get_pool_status().items() if pool else []):
        nombre = _nombre_bot(clave)
        if any(_nombre_bot(b.get('username')).lower() == nombre.lower() for b in db_bots):
            continue
        db_bots.append({
            'username': nombre,
            'status': info.get('status', 'available'),
            'bot_type': pool.type_of(clave) if pool else 'dni',
            'locked': info.get('locked', False),
            'disponible': info.get('disponible', True),
            'cooldown_remaining': info.get('cooldown_remaining', 0),
            'cooldown_until': info.get('cooldown_until'),
            'last_error': info.get('last_error'),
            'last_ok_at': info.get('last_ok_at'),
            'breaker_state': info.get('breaker_state', 'closed'),
            'breaker_reason': info.get('breaker_reason'),
            'breaker_opened_at': info.get('breaker_opened_at'),
            'breaker_trips': info.get('breaker_trips', 0),
            'consecutive_failures': info.get('consecutive_failures', 0),
            'total_failures': info.get('total_failures', 0),
            'total_success': info.get('total_success', 0),
            'is_available': info.get('disponible', True),
            'en_pool': True,
            'account_ids': cuentas_por_bot.get(nombre.lower(), []),
            'account_ids_explicit': nombre.lower() in cuentas_por_bot,
        })

    return {
        "bots": db_bots,
        "cooldown_segundos": getattr(pool, "cooldown_segundos", 60) if pool else 60,
        "servidor_ms": int(time.time() * 1000),
    }

@app.post("/api/admin/bots")
async def create_bot(bot: BotCreate, request: Request, admin: dict = Depends(get_current_admin)):
    if bot.bot_type not in BOT_TYPES_VALIDOS:
        raise HTTPException(422, f"Tipo de bot inválido. Usa: {', '.join(BOT_TYPES_VALIDOS)}")
    cuentas_validadas = await _validar_cuentas_bot(bot.account_ids)
    ok = await db.create_bot(bot.username, bot.bot_type)
    if not ok:
        raise HTTPException(409, f"El bot '{bot.username}' ya existe o hubo un error al crearlo")
    if cuentas_validadas is not None:
        if not await db.set_bot_accounts(bot.username, cuentas_validadas):
            raise HTTPException(500, "Se creó el bot pero no se pudieron guardar sus cuentas autorizadas.")
    pool = getattr(bot_client, "bot_pool", None)
    if pool is not None:
        try:
            pool.add_bot(_nombre_bot(bot.username), bot.bot_type, cuentas_validadas)
        except Exception as exc:
            logger.warning(f"No se pudo añadir el bot al pool en caliente: {exc}")
            await _asegurar_bot_en_pool(bot.username)
    try:
        import bot_privacy
        bot_privacy.register_bot_names([bot.username])
    except Exception:
        pass
    await audit.registrar(
        db, audit.Accion.BOT_CREADO, audit.Resultado.OK,
        actor=admin, request=request, detalle={"bot": bot.username, "tipo": bot.bot_type},
    )
    return {"ok": True, "message": f"Bot '{bot.username}' registrado",
            "bot_type": bot.bot_type, "account_ids": cuentas_validadas or []}

@app.put("/api/admin/bots/{username}")
async def update_bot(username: str, body: BotTypeUpdate, request: Request,
                     admin: dict = Depends(get_current_admin)):
    if body.bot_type is not None and body.bot_type not in BOT_TYPES_VALIDOS:
        raise HTTPException(422, f"Tipo de bot inválido. Usa: {', '.join(BOT_TYPES_VALIDOS)}")
    if body.bot_type is None and body.account_ids is None:
        raise HTTPException(400, "Indica un tipo de bot o las cuentas autorizadas.")
    cuentas_validadas = await _validar_cuentas_bot(body.account_ids)
    if body.bot_type is not None:
        ok = await db.update_bot_type(username, body.bot_type)
        if not ok:
            raise HTTPException(500, f"No se pudo guardar el tipo del bot '{username}'")
    if cuentas_validadas is not None:
        if not await db.set_bot_accounts(username, cuentas_validadas):
            raise HTTPException(500, "No se pudieron guardar las cuentas autorizadas del bot.")
    pool = getattr(bot_client, "bot_pool", None)
    if pool is not None:
        try:
            pool.update_bot(
                _nombre_bot(username), bot_type=body.bot_type,
                account_ids=cuentas_validadas,
                cambiar_cuentas=cuentas_validadas is not None,
            )
        except Exception as exc:
            logger.warning(f"No se pudo actualizar el bot en el pool: {exc}")
        # Si el bot existía en BD pero faltaba en memoria, se incorpora ahora.
        await _asegurar_bot_en_pool(username)
    await audit.registrar(
        db, audit.Accion.BOT_MODIFICADO, audit.Resultado.OK,
        actor=admin, request=request, detalle={"bot": username, "tipo": body.bot_type},
    )
    return {"ok": True, "message": f"Bot '{username}' actualizado",
            "bot_type": body.bot_type, "account_ids": cuentas_validadas}

@app.delete("/api/admin/bots/{username}")
async def delete_bot(username: str, request: Request, admin: dict = Depends(get_current_admin)):
    """Borra (desactiva) un bot: lo saca del pool y lo marca 'disabled'.

    Antes solo hacía DELETE de la fila en `bots`. Como los bots del pool viven
    en config/bots.py y la mayoría no tenía fila, el borrado respondía 404
    "no encontrado" para bots que sí existían. Ahora funciona para cualquiera.
    """
    pool = getattr(bot_client, "bot_pool", None)
    clave = _clave_pool(username)
    en_pool = bool(pool and pool.contiene(clave))

    ok = await db.delete_bot(username)
    if not ok:
        raise HTTPException(500, f"No se pudo desactivar el bot '{_nombre_bot(username)}'")

    if en_pool:
        pool.quitar(clave)

    await audit.registrar(
        db, audit.Accion.BOT_ELIMINADO, audit.Resultado.OK,
        actor=admin, request=request, detalle={"bot": username, "en_pool": en_pool},
    )
    return {
        "ok": True,
        "en_pool": en_pool,
        "message": f"Bot '{_nombre_bot(username)}' eliminado",
    }

# Prueba individual: solo el bot indicado, solo consultas gratis y sin tocar
# créditos ni aplicar cooldown (es una comprobación manual del administrador).
_PRUEBAS_BOT: dict[str, float] = {}
_PRUEBA_BOT_MIN_SEGUNDOS = 10


@app.post("/api/admin/free/probe")
async def free_probe(body: dict = Body(...), admin: dict = Depends(get_current_admin)):
    """
    Diagnóstico administrativo de un bot gratuito: envía un comando con una
    cuenta concreta y devuelve todos los mensajes nuevos, editados y borrados
    durante `duration` segundos.
    """
    texto = str(body.get("text") or "").strip()
    if not texto.startswith("/"):
        raise HTTPException(400, "El texto debe ser un comando que empiece por '/'.")
    if len(texto) > 300:
        raise HTTPException(400, "El comando es demasiado largo.")
    try:
        account_id = int(body.get("account_id") or 0)
    except (TypeError, ValueError):
        raise HTTPException(400, "account_id inválido.")
    if account_id <= 0:
        raise HTTPException(400, "Indica account_id.")
    bot = str(body.get("bot") or "@SINGDATA_BOT").strip()
    if not bot.startswith("@"):
        bot = "@" + bot
    try:
        duration = float(body.get("duration") or 60)
    except (TypeError, ValueError):
        raise HTTPException(400, "La duración debe ser un número de segundos.")
    if not 5 <= duration <= 90:
        raise HTTPException(400, "La duración debe estar entre 5 y 90 segundos.")
    try:
        return await bot_client.probe_free_bot(account_id, texto, bot=bot, duration=duration)
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error en probe gratuito: %s", e, exc_info=True)
        raise HTTPException(500, str(e))


@app.post("/api/admin/bitx/probe")
async def bitx_probe(body: dict = Body(...), admin: dict = Depends(get_current_admin)):
    """
    Diagnóstico administrativo: envía un comando al bot premium y devuelve
    todos los mensajes crudos recibidos durante `duration` segundos.
    No descarga archivos ni ejecuta el parser de producción.
    """
    texto = str(body.get("text") or "").strip()
    click_data = body.get("click_data")
    click_text = body.get("click_text")
    if click_data is not None:
        click_data = str(click_data)
    if click_text is not None:
        click_text = str(click_text)
    if not texto and not click_data and not click_text:
        raise HTTPException(400, "Indica un comando o un botón a pulsar.")
    if texto and (click_data or click_text):
        raise HTTPException(400, "Usa un comando o un botón, no ambos a la vez.")
    if texto and not texto.startswith("/"):
        raise HTTPException(400, "El texto debe ser un comando que empiece por '/'.")
    if len(texto) > 300:
        raise HTTPException(400, "El comando es demasiado largo.")
    try:
        duration = float(body.get("duration") or 60)
    except (TypeError, ValueError):
        raise HTTPException(400, "La duración debe ser un número de segundos.")
    if not 5 <= duration <= 120:
        raise HTTPException(400, "La duración debe estar entre 5 y 120 segundos.")
    try:
        if texto:
            return await bot_client.probe_premium(texto, duration)
        return await bot_client.probe_premium_callback(
            click_data=click_data,
            click_text=click_text,
            duration=duration,
        )
    except HTTPException:
        raise
    except SinResultadosError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        logger.error("Error en probe premium: %s", e, exc_info=True)
        raise HTTPException(500, str(e))


@app.post("/api/admin/bots/{username}/test")
async def test_bot(username: str, body: BotTestRequest, request: Request,
                   admin: dict = Depends(get_current_admin)):
    pool = getattr(bot_client, "bot_pool", None)
    clave = await _asegurar_bot_en_pool(username) if pool is not None else None
    if not pool or not clave or not pool.contiene(clave):
        raise HTTPException(404, f"El bot '{_nombre_bot(username)}' no está en el pool activo.")

    ahora = time.time()
    ultima = _PRUEBAS_BOT.get(clave, 0)
    if ahora - ultima < _PRUEBA_BOT_MIN_SEGUNDOS:
        raise HTTPException(
            429,
            f"Espera {int(_PRUEBA_BOT_MIN_SEGUNDOS - (ahora - ultima))} s antes de volver a probar este bot.",
        )
    if pool.esta_ocupado(clave):
        raise HTTPException(409, "El bot está procesando una consulta. Inténtalo en unos segundos.")
    _PRUEBAS_BOT[clave] = ahora

    kind = (body.kind or 'dni').lower()
    if kind not in ('dni', 'nombre', 'operadora'):
        raise HTTPException(422, "Tipo de prueba inválido. Usa: dni, nombre u operadora.")

    inicio = time.monotonic()
    try:
        if kind == 'dni':
            if not re.fullmatch(r"\d{8}", body.dni or ''):
                raise HTTPException(422, "El DNI de prueba debe tener 8 dígitos.")
            raw, _img = await bot_client.query_bot(body.dni, solo_bot=clave)
            parsed = parse_bot_response(raw) or {}
            resumen = {
                "documento": parsed.get('documento') or body.dni,
                "nombres": parsed.get('nombres'),
                "apellidos": parsed.get('apellidos'),
            }
        elif kind == 'nombre':
            if not (body.nombres or '').strip():
                raise HTTPException(422, "Escribe al menos el nombre de prueba.")
            data = await bot_client.search_with_sirius(
                body.nombres.strip(), body.ap_paterno.strip(), body.ap_materno.strip(),
                solo_bot=clave,
            )
            resumen = {
                "total_count": (data or {}).get('total_count', 0),
                "archivo": bool((data or {}).get('archivo_url')),
            }
        else:
            if not re.fullmatch(r"\d{9}", body.phone or ''):
                raise HTTPException(422, "El celular de prueba debe tener 9 dígitos.")
            data = await bot_client.query_operadora(body.phone, solo_bot=clave)
            resumen = {
                "telefono": data.get('telefono'),
                "operador": data.get('operador'),
                "empresa": data.get('empresa'),
            }
    except HTTPException:
        raise
    except BotsNoDisponiblesError as e:
        raise HTTPException(409, str(e))
    except SinResultadosError as e:
        # El bot respondió correctamente: la prueba es válida aunque no haya datos.
        return {
            "ok": True,
            "bot": clave,
            "kind": kind,
            "ms": int((time.monotonic() - inicio) * 1000),
            "resumen": {"sin_resultados": str(e)},
        }
    except Exception as e:
        logger.warning(f"Prueba del bot {clave} falló: {e}")
        return {
            "ok": False,
            "bot": clave,
            "kind": kind,
            "ms": int((time.monotonic() - inicio) * 1000),
            "error": str(e),
        }

    await audit.registrar(
        db, audit.Accion.BOT_PROBADO, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"bot": clave, "kind": kind, "ms": int((time.monotonic() - inicio) * 1000)},
    )
    return {
        "ok": True,
        "bot": clave,
        "kind": kind,
        "ms": int((time.monotonic() - inicio) * 1000),
        "resumen": resumen,
    }

# ─── Cuentas de Telegram (panel) ──────────────────────────────────────────────
# Cada cuenta declara su rol: 'free' (solo consultas gratis), 'premium' (solo
# @Bitxdatabot) o 'both'. Así se puede añadir una tercera cuenta solo para lo
# gratis sin tocar la que ya hace lo premium.

class AccountCreate(BaseModel):
    label: str
    api_id: int
    api_hash: str
    session_string: str
    role: str = 'free'
    priority: int = 100

class AccountUpdate(BaseModel):
    label: Optional[str] = None
    role: Optional[str] = None
    enabled: Optional[bool] = None
    priority: Optional[int] = None

class AccountLoginStart(BaseModel):
    api_id: int
    api_hash: str
    phone: str

class AccountLoginVerify(BaseModel):
    login_token: str
    code: str
    password: Optional[str] = None

class AccountLoginSave(BaseModel):
    label: str
    api_id: int
    api_hash: str
    session_string: str
    role: str = 'free'
    priority: int = 100


def _account_payload(row: dict) -> dict:
    """Cuenta para el panel: nunca incluye el session_string."""
    from telegram.accounts import mask_session
    return {
        "id": row["id"],
        "label": row.get("label"),
        "api_id": row.get("api_id"),
        "role": row.get("role"),
        "enabled": row.get("enabled"),
        "priority": row.get("priority"),
        "last_checked": row.get("last_checked"),
        "last_status": row.get("last_status"),
        "session_preview": mask_session(row.get("session_string")) if row.get("session_string") else None,
    }


@app.get("/api/admin/accounts")
async def get_accounts(admin: dict = Depends(get_current_admin)):
    """Lista las cuentas de Telegram con su estado de conexión."""
    from telegram.accounts import account_manager
    # Se leen con secretos para poder mostrar el preview enmascarado; el valor
    # completo del session_string nunca sale de aquí (_account_payload lo tapa).
    rows = await db.get_telegram_accounts(include_secrets=True)
    runtime = {a["id"]: a for a in account_manager.status()}
    accounts = []
    for row in rows:
        item = _account_payload(row)
        live = runtime.get(row["id"], {})
        item["connected"] = live.get("connected", False)
        accounts.append(item)
    return {
        "accounts": accounts,
        "free_count": len(account_manager.free_clients()),
        "has_premium": account_manager.premium_client() is not None,
    }


@app.post("/api/admin/accounts")
async def create_account(body: AccountCreate, request: Request,
                         admin: dict = Depends(get_current_admin)):
    """Registra una cuenta con un session_string ya generado."""
    from telegram.accounts import normalize_role, account_manager
    role = normalize_role(body.role)
    row = await db.create_telegram_account(
        label=body.label.strip(),
        api_id=body.api_id,
        api_hash=body.api_hash.strip(),
        session_string=body.session_string.strip(),
        role=role,
        priority=body.priority,
    )
    if not row:
        raise HTTPException(500, "No se pudo guardar la cuenta")
    await account_manager.reload(db)
    # Nunca se anota el session_string ni el api_hash: sólo la etiqueta y el rol.
    await audit.registrar(
        db, audit.Accion.CUENTA_TELEGRAM_MODIFICADA, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"operacion": "alta", "cuenta_id": row.get("id"), "rol": role},
    )
    return {"ok": True, "account": _account_payload(row)}


@app.put("/api/admin/accounts/{account_id}")
async def update_account(account_id: int, body: AccountUpdate, request: Request,
                         admin: dict = Depends(get_current_admin)):
    """Cambia el rol, el nombre, la prioridad o el estado de una cuenta."""
    from telegram.accounts import normalize_role, account_manager
    fields = body.model_dump(exclude_none=True)
    if "role" in fields:
        fields["role"] = normalize_role(fields["role"])
    ok = await db.update_telegram_account(account_id, fields)
    if not ok:
        raise HTTPException(404, "Cuenta no encontrada o sin cambios")
    await account_manager.reload(db)
    # Sólo se registran los nombres de los campos tocados, jamás sus valores
    # cuando son credenciales.
    await audit.registrar(
        db, audit.Accion.CUENTA_TELEGRAM_MODIFICADA, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"operacion": "edicion", "cuenta_id": account_id,
                 "campos": sorted(fields.keys())},
    )
    return {"ok": True}


@app.delete("/api/admin/accounts/{account_id}")
async def delete_account(account_id: int, request: Request,
                         admin: dict = Depends(get_current_admin)):
    """Elimina una cuenta del sistema."""
    from telegram.accounts import account_manager
    # Si la cuenta es la única autorizada de algún bot activo, borrarla dejaría
    # al bot sin filas en bot_accounts y el pool pasaría a usar TODAS las
    # cuentas (justo lo contrario de la selección guardada).
    bloqueantes = await db.get_bots_with_only_account(account_id)
    if bloqueantes:
        nombres = ", ".join(bloqueantes[:5])
        raise HTTPException(
            409,
            "No se puede eliminar esta cuenta porque es la única autorizada para: "
            f"{nombres}. Asigna otra cuenta a esos bots antes de eliminarla.",
        )
    ok = await db.delete_telegram_account(account_id)
    if not ok:
        raise HTTPException(404, "Cuenta no encontrada")
    await account_manager.reload(db)
    await audit.registrar(
        db, audit.Accion.CUENTA_TELEGRAM_MODIFICADA, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"operacion": "baja", "cuenta_id": account_id},
    )
    return {"ok": True}


@app.post("/api/admin/accounts/{account_id}/test")
async def test_account(account_id: int, admin: dict = Depends(get_current_admin)):
    """Comprueba que la sesión sigue autorizada y devuelve el usuario de Telegram."""
    from telegram.accounts import account_manager
    result = await account_manager.test(account_id)
    status = "OK" if result.get("ok") else f"FALLO: {result.get('error', 'desconocido')}"
    await db.set_telegram_account_status(account_id, status)
    return result


@app.post("/api/admin/accounts/login/start")
async def account_login_start(body: AccountLoginStart, admin: dict = Depends(get_current_admin)):
    """Paso 1 del alta: Telegram envía el código al número indicado."""
    from telegram.accounts import account_manager
    phone = body.phone.strip()
    if not phone.startswith("+"):
        raise HTTPException(400, "El número debe incluir el código de país, por ejemplo +51987654321")
    result = await account_manager.login_start(body.api_id, body.api_hash.strip(), phone)
    if not result.get("ok"):
        raise HTTPException(400, result.get("error") or "No se pudo enviar el código")
    return result


@app.post("/api/admin/accounts/login/verify")
async def account_login_verify(body: AccountLoginVerify, admin: dict = Depends(get_current_admin)):
    """Paso 2 del alta: confirma el código y devuelve el session_string."""
    from telegram.accounts import account_manager
    result = await account_manager.login_verify(
        body.login_token, body.code.strip(), (body.password or "").strip() or None
    )
    if not result.get("ok"):
        raise HTTPException(400, result.get("error") or "No se pudo verificar el código")
    return result


@app.post("/api/admin/accounts/login/save")
async def account_login_save(body: AccountLoginSave, admin: dict = Depends(get_current_admin)):
    """Paso 3 del alta: guarda la sesión verificada como cuenta del sistema."""
    from telegram.accounts import normalize_role, account_manager
    row = await db.create_telegram_account(
        label=body.label.strip(),
        api_id=body.api_id,
        api_hash=body.api_hash.strip(),
        session_string=body.session_string.strip(),
        role=normalize_role(body.role),
        priority=body.priority,
    )
    if not row:
        raise HTTPException(500, "No se pudo guardar la cuenta")
    await account_manager.reload(db)
    return {"ok": True, "account": _account_payload(row)}


@app.post("/api/admin/users/{user_id}/unlimited")
async def admin_grant_unlimited(user_id: int, body: dict, request: Request,
                                admin: dict = Depends(get_current_admin)):
    """Admin: otorga acceso ilimitado por N días a un usuario (1 <= N <= 3650)."""
    try:
        days = int(body.get('days', 1))
    except (TypeError, ValueError):
        raise HTTPException(400, "Días debe ser un número válido")
    if days <= 0 or days > MAX_UNLIMITED_DAYS:
        raise HTTPException(400, f"Los días deben estar entre 1 y {MAX_UNLIMITED_DAYS}")
    _prohibir_autobeneficio(user_id, admin, "activarse el plan ilimitado")
    # El plan ilimitado da acceso sin consumir créditos: altera el saldo igual
    # que un regalo de créditos y por eso exige el mismo segundo factor.
    await _verificar_totp_obligatorio(admin, body.get('otp'), request, "ilimitado_otorgado")
    motivo = (body.get('reason') or f"Acceso ilimitado otorgado por {days} días").strip()[:200]
    res = await db.admin_otorgar_ilimitado(
        admin, user_id, days, motivo, origen="admin",
        otp_proposito="ilimitado_otorgado", **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(int(res.get('status') or 400), res.get('error') or "Error al otorgar acceso")
    await alerts.emit(db, "CREDIT_CHANGE", {
        "user_id": user_id, "user_email": res.get('email'),
        "credits_before": None, "credits_delta": 0, "credits_after": None,
        "reason": motivo,
        "result": f"Acceso ilimitado otorgado por {days} días",
        "detail": f"Vence: {res.get('unlimited_until')}",
    }, event_id=f"unlimited_grant_{audit.id_peticion(request)}")
    return {"ok": True, "unlimited_until": res.get('unlimited_until'), "days": days}

@app.post("/api/admin/users/{user_id}/unlimited/revoke")
async def admin_revoke_unlimited(user_id: int, request: Request,
                                  admin: dict = Depends(get_current_admin)):
    """Admin: revoca el acceso ilimitado a un usuario."""
    # Retirar el plan ilimitado también mueve el saldo disponible del usuario.
    await _verificar_totp_obligatorio(admin, request.query_params.get('otp'), request, "ilimitado_revocado")
    motivo = "Acceso ilimitado revocado por admin"
    res = await db.admin_revocar_ilimitado(
        admin, user_id, motivo, otp_proposito="ilimitado_revocado",
        **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(int(res.get('status') or 400), res.get('error') or "Error al revocar acceso")
    await alerts.emit(db, "CREDIT_CHANGE", {
        "user_id": user_id, "user_email": res.get('email'),
        "credits_before": None, "credits_delta": 0, "credits_after": None,
        "reason": motivo, "result": "Acceso ilimitado revocado",
    }, event_id=f"unlimited_revoke_{audit.id_peticion(request)}")
    return {"ok": True}

@app.delete("/api/admin/clean-files")
async def admin_clean_files(admin: dict = Depends(get_current_admin)):
    try:
        deleted = await clean_static_files()
        return {"status": "success", "message": f"Limpieza manual exitosa. Se eliminaron {deleted} archivos."}
    except Exception as e:
        logger.error(f"Error en limpieza manual: {e}")
        raise HTTPException(500, detail="Error limpiando archivos")
@app.get("/api/admin/history")
async def get_all_history(
    limit: int = 50,
    offset: int = 0,
    search_type: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    provider: Optional[str] = None,
    search_types: Optional[str] = None,
    tipo_usuario: Optional[str] = None,
    desde: Optional[str] = None,
    hasta: Optional[str] = None,
    user_id: Optional[int] = None,
    admin: dict = Depends(get_current_admin),
):
    limit = max(1, min(int(limit or 50), 200))
    offset = max(0, int(offset or 0))
    desde_dt = _fecha_filtro(desde, fin=False)
    hasta_dt = _fecha_filtro(hasta, fin=True)
    lista_tipos = [t.strip() for t in (search_types or "").split(",") if t.strip()]
    tipo_usuario = (tipo_usuario or "").strip().lower() or None
    if tipo_usuario not in (None, "registered", "guest"):
        tipo_usuario = None
    items = await db.get_all_history(
        limit, offset, search_type, status=status, q=q, provider=provider,
        desde=desde_dt, hasta=hasta_dt, user_id=user_id,
        search_types=lista_tipos or None, tipo_usuario=tipo_usuario,
    )
    total = await db.contar_all_history(
        search_type=search_type, status=status, q=q, provider=provider,
        desde=desde_dt, hasta=hasta_dt, user_id=user_id,
        search_types=lista_tipos or None, tipo_usuario=tipo_usuario,
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}

class ClientErrorReport(BaseModel):
    """Fallo detectado en el navegador (red, timeout o cancelación)."""
    query_id: Optional[str] = None
    module: Optional[str] = "frontend"
    query_type: Optional[str] = "consulta"
    error_name: Optional[str] = None
    error_code: Optional[str] = None
    message: Optional[str] = None
    status: Optional[int] = None
    stage: Optional[str] = None
    url_path: Optional[str] = "/"
    duration_ms: Optional[int] = 0
    details: Optional[dict] = None
    user_message: Optional[str] = None
    received: Optional[str] = None
    cancelled: Optional[bool] = False
    device: Optional[str] = None
    browser: Optional[str] = None
    os: Optional[str] = None


@app.post("/api/error-incidents/client")
async def report_client_error(
    body: ClientErrorReport,
    request: Request,
    current_user: Optional[dict] = Depends(get_optional_user),
):
    """Recibe un fallo del frontend para correlacionarlo con la consulta.

    Es un endpoint de solo escritura: nunca devuelve ni expone registros
    guardados. Un fallo al guardar no afecta al navegador.
    """
    incident_id = None
    try:
        payload = body.model_dump()
        payload["device"] = payload.get("device") or parse_user_agent(request.headers.get("user-agent", ""))["device"]
        payload["browser"] = payload.get("browser") or parse_user_agent(request.headers.get("user-agent", ""))["browser"]
        payload["os"] = payload.get("os") or parse_user_agent(request.headers.get("user-agent", ""))["os"]
        payload["user_agent"] = (request.headers.get("user-agent") or "")[:300]
        record = error_incidents.build_client_incident(
            payload=payload, request=request, usuario=current_user,
            ip=ip_del_cliente(request),
        )
        incident_id = record.get("incident_id")
        await error_incidents.save_incident(db, record)
    except Exception:
        logger.exception("[ERROR_INCIDENTS] no se pudo registrar el fallo del frontend")
    return JSONResponse(
        status_code=200,
        content={"ok": True, "incident_id": incident_id},
        headers={"Cache-Control": "no-store"},
    )


def _incident_filters(desde=None, hasta=None, module=None, query_type=None, bot=None,
                      source=None, outcome=None, status=None, q=None) -> dict:
    return {
        "desde": desde, "hasta": hasta, "module": (module or "").strip() or None,
        "query_type": (query_type or "").strip() or None,
        "bot": (bot or "").strip() or None,
        "source": (source or "").strip() or None,
        "outcome": (outcome or "").strip() or None,
        "status": status,
        "q": (q or "").strip() or None,
    }


@app.get("/api/admin/error-incidents")
async def admin_error_incidents(
    desde: Optional[str] = None,
    hasta: Optional[str] = None,
    module: Optional[str] = None,
    query_type: Optional[str] = None,
    bot: Optional[str] = None,
    source: Optional[str] = None,
    outcome: Optional[str] = None,
    status: Optional[int] = None,
    q: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    admin: dict = Depends(get_current_admin),
):
    """Lista incidentes de consultas (solo administradores autenticados)."""
    limit = max(1, min(int(limit or 100), 500))
    offset = max(0, int(offset or 0))
    filtros = _incident_filters(desde, hasta, module, query_type, bot, source, outcome, status, q)
    items, total = await error_incidents.query_incidents(db, filtros, limit=limit, offset=offset)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.get("/api/admin/error-incidents/export")
async def admin_export_error_incidents(
    desde: Optional[str] = None,
    hasta: Optional[str] = None,
    module: Optional[str] = None,
    query_type: Optional[str] = None,
    bot: Optional[str] = None,
    source: Optional[str] = None,
    outcome: Optional[str] = None,
    status: Optional[int] = None,
    q: Optional[str] = None,
    format: str = "jsonl",
    admin: dict = Depends(get_current_admin),
):
    """Exporta los incidentes filtrados para entregarlos a una IA.

    Por defecto JSONL (un incidente por línea). `format=json` devuelve un
    arreglo JSON. Solo administradores autenticados.
    """
    filtros = _incident_filters(desde, hasta, module, query_type, bot, source, outcome, status, q)
    items = await error_incidents.export_incidents(db, filtros)
    fmt = (format or "jsonl").strip().lower()
    if fmt == "json":
        cuerpo = json.dumps(items, ensure_ascii=False, default=str, indent=2)
        media = "application/json"
        ext = "json"
    else:
        cuerpo = "".join(json.dumps(x, ensure_ascii=False, default=str) + "\n" for x in items)
        media = "application/x-ndjson"
        ext = "jsonl"
    sello = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return Response(
        content=cuerpo,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="incidentes-errores-{sello}.{ext}"',
            "Cache-Control": "no-store",
            "X-Incident-Total": str(len(items)),
        },
    )


@app.post("/api/admin/error-incidents/purge")
async def admin_purge_error_incidents(
    days: Optional[int] = None,
    admin: dict = Depends(get_current_admin),
):
    """Aplica manualmente la política de conservación de incidentes."""
    return await error_incidents.purge_incidents(db, days)


@app.get("/api/admin/announcements")
async def get_all_announcements_admin(admin: dict = Depends(get_current_admin)):
    return await db.get_all_announcements()

@app.put("/api/admin/announcements/{id}/status")
async def toggle_announcement(id: int, status: AnnouncementStatusUpdate, admin: dict = Depends(get_current_admin)):
    success = await db.toggle_announcement_status(id, status.is_active)
    if not success: raise HTTPException(500, "Error updating announcement status")
    return {"message": "Status updated"}

@app.post("/api/admin/announcements")
async def create_announcement(ann: AnnouncementCreate, admin: dict = Depends(get_current_admin)):
    success = await db.create_announcement(ann.title, ann.message, admin['id'], ann.frequency_minutes)
    if not success: raise HTTPException(500, "Error creating announcement")
    return {"message": "Announcement created"}

@app.delete("/api/admin/announcements/{id}")
async def delete_announcement(id: int, admin: dict = Depends(get_current_admin)):
    success = await db.delete_announcement(id)
    if not success: raise HTTPException(500, "Error deleting announcement")
    return {"message": "Announcement deleted"}

# --- Maintenance Routes ---

class MaintenanceUpdate(BaseModel):
    enabled: bool
    otp: Optional[str] = None

@app.get("/api/admin/maintenance")
async def get_maintenance_status(admin: dict = Depends(get_current_admin)):
    return {"enabled": MAINTENANCE_MODE}

@app.post("/api/admin/maintenance")
async def set_maintenance_mode(update: MaintenanceUpdate, request: Request,
                               admin: dict = Depends(get_current_admin)):
    global MAINTENANCE_MODE
    await _verificar_totp_obligatorio(admin, update.otp, request, "modo_mantenimiento")
    anterior = MAINTENANCE_MODE
    MAINTENANCE_MODE = update.enabled
    if not await audit.registrar(
        db, audit.Accion.CONFIG_CAMBIADA, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"clave": "maintenance_mode", "anterior": anterior, "nuevo": update.enabled},
    ) and audit.requiere_bitacora():
        logger.error("[AUDITORIA] modo mantenimiento sin bitácora")
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "change": "Modo mantenimiento",
        "reason": f"{'Activado' if update.enabled else 'Desactivado'} desde el panel",
        "result": "Aplicado", "detail": f"Antes: {anterior} · Ahora: {update.enabled}",
    }, event_id=f"maintenance_{audit.id_peticion(request)}")
    return {"enabled": MAINTENANCE_MODE, "message": f"Maintenance mode {'enabled' if MAINTENANCE_MODE else 'disabled'}"}

@app.get("/api/system/status")
async def get_system_status():
    return {"maintenance": MAINTENANCE_MODE}

# --- System Settings Routes ---

class SettingUpdate(BaseModel):
    value: bool
    otp: Optional[str] = None

@app.get("/api/settings")
async def get_system_settings():
    return await db.get_all_settings()

@app.get("/api/admin/settings")
async def get_admin_settings(admin: dict = Depends(get_current_admin)):
    return await db.get_all_settings()

@app.put("/api/admin/settings/{key}")
async def update_system_setting(key: str, update: SettingUpdate, request: Request,
                                 admin: dict = Depends(get_current_admin)):
    await _verificar_totp_obligatorio(admin, update.otp, request, "cambio_configuracion")
    res = await db.admin_update_setting(
        admin, key, update.value, otp_proposito="cambio_configuracion",
        **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(int(res.get('status') or 500), res.get('error') or "Error updating setting")
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "change": f"Configuración: {key}",
        "reason": "Cambio de funcionalidad/seguridad desde el panel",
        "result": f"{res.get('anterior')} → {res.get('nuevo')}",
        "detail": f"Realizado por {admin.get('email')}",
    }, event_id=f"setting_{key}_{audit.id_peticion(request)}")
    return {"message": "Setting updated", "anterior": res.get('anterior'), "nuevo": res.get('nuevo')}


# --- User Routes ---

@app.get("/api/user/referral")
async def get_user_referral(user: dict = Depends(get_current_user)):
    if not user: raise HTTPException(401, "No autenticado")
    code = await db.get_or_create_referral_code(user['id'])
    return {"referral_code": code}

@app.get("/api/user/referrals/history")
async def get_referrals_history(user: dict = Depends(get_current_user)):
    if not user: raise HTTPException(401, "No autenticado")
    referred = await db.get_referred_users(user['id'])
    return {"referred_users": referred}

@app.post("/api/promos/request")
async def submit_promo_request(req: PromoRequestCreate, user: dict = Depends(get_current_user)):
    if not user: raise HTTPException(401, "No autenticado")
    success = await db.create_promo_request(user['id'], req.tiktok_username, req.video_url)
    if not success: raise HTTPException(500, "Error al enviar la solicitud")
    
    # Enviar correo a los administradores
    admin_emails = await db.get_admin_emails()
    configured_admin_emails = [
        email.strip()
        for email in os.getenv("ADMIN_NOTIFICATION_EMAILS", "").split(",")
        if email.strip()
    ]
    for email in configured_admin_emails:
        if email not in admin_emails:
            admin_emails.append(email)
            
    if admin_emails:
        purchase_details = {
            'user_email': user.get('email', 'Desconocido'),
            'plan_label': 'Promo TikTok',
            'amount_soles': 0.0,
            'payment_method': 'TikTok',
            'purchase_id': 'Solicitud Promo'
        }
        for email in admin_emails:
            asyncio.create_task(send_purchase_notification_email(email, purchase_details))
            
    # Enviar correo al usuario
    user_email = user.get('email')
    if user_email:
        asyncio.create_task(send_purchase_received_email(
            to_email=user_email,
            plan_name='Promo TikTok',
            amount_soles='0.0'
        ))

    return {"message": "Solicitud enviada correctamente"}

@app.get("/api/admin/promos")
async def get_all_promos(admin: dict = Depends(get_current_admin)):
    return await db.get_all_promo_requests()

@app.post("/api/admin/promos/{req_id}/status")
async def update_promo_status(req_id: int, body: PromoStatusUpdate, request: Request,
                              admin: dict = Depends(get_current_admin)):
    if body.status not in ('approved', 'rejected'):
        raise HTTPException(400, "Estado inválido")
    # Aprobar una promo regala 5 días ilimitados: mueve el saldo del usuario y
    # por tanto exige el mismo segundo factor que un regalo de créditos.
    if body.status == 'approved':
        await _verificar_totp_obligatorio(admin, body.otp, request, "promo_aprobada")
    res = await db.admin_resolver_promo(
        admin, req_id, body.status,
        otp_proposito="promo_aprobada" if body.status == 'approved' else None,
        **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(int(res.get('status') or 409), res.get('error') or "No se pudo procesar la promo")
    if body.status == 'approved':
        await alerts.emit(db, "CREDIT_CHANGE", {
            "user_id": res.get('user_id'), "user_email": res.get('email'),
            "credits_before": None, "credits_delta": 0, "credits_after": None,
            "reason": "Bono 5 días ilimitados por Promo TikTok",
            "result": "Promo aprobada",
            "detail": f"Solicitud #{req_id}; vence: {res.get('unlimited_until')}",
        }, event_id=f"promo_approved_{req_id}")
    return {"ok": True, "message": f"Solicitud marcada como {body.status}"}

@app.get("/api/promos/history")
async def get_promo_history(user: dict = Depends(get_current_user)):
    return await db.get_promo_history(user['id'])

@app.post("/api/promos/{req_id}/acknowledge")
async def acknowledge_promo(req_id: int, user: dict = Depends(get_current_user)):
    ok = await db.acknowledge_promo(req_id, user['id'])
    if not ok:
        raise HTTPException(400, "Error al actualizar la solicitud")
    return {"ok": True}


@app.post("/api/reniec/c4-blue")
async def generate_c4_blue_api(request: Request, dni_data: dict = Body(...), user: dict = Depends(get_current_user)):
    dni = dni_data.get("dni")
    if not dni: raise HTTPException(status_code=400, detail="DNI requerido")
    check_banned_dni(dni)
    client_ip = ip_del_cliente(request)
    
    try:
        user_id = user['id']
        cost = await db.get_cost_for_option('c4_azul')
        eligible, user_credits = await db.check_credits_for_option(user_id, cost)
        if not eligible:
            raise HTTPException(402, detail="Créditos insuficientes")

        result = await bot_client.generate_c4_blue(dni)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, dni, 'reniec_c4_azul')
        return {
            "status": "success",
            "message": "Documento generado correctamente",
            "file_path": result['file_path'],
            "data": result
        }
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error C4 Blue API: {e}")
        raise internal_server_error(e)

@app.post("/api/reniec/c4-inscripcion")
async def generate_c4_inscripcion_api(request: Request, dni_data: dict = Body(...), user: dict = Depends(get_current_user)):
    dni = dni_data.get("dni")
    if not dni: raise HTTPException(status_code=400, detail="DNI requerido")
    check_banned_dni(dni)
    client_ip = ip_del_cliente(request)
    
    try:
        if await db.try_give_daily_credit(user['id']):
            # Refetch to get updated credits
            updated = await db.get_user_by_id(user['id'])
            if updated: user = updated

        user_id = user['id']
        cost = await db.get_cost_for_option('inscripcion')
        eligible, user_credits = await db.check_credits_for_option(user_id, cost)
        if not eligible:
            raise HTTPException(402, detail="Créditos insuficientes")

        result = await bot_client.generate_c4_inscripcion(dni)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, dni, 'reniec_inscripcion')
        return {
            "status": "success",
            "message": "Ficha de inscripción generada correctamente",
            "file_path": result['file_path'],
            "data": result
        }
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error C4 Inscripcion API: {e}")
        raise internal_server_error(e)

@app.post("/api/reniec/dnie")
async def generate_dnie_api(request: Request, dni_data: dict = Body(...), user: dict = Depends(get_current_user)):
    dni = dni_data.get("dni")
    if not dni: raise HTTPException(status_code=400, detail="DNI requerido")
    check_banned_dni(dni)
    client_ip = ip_del_cliente(request)
    
    try:
        user_id = user['id']
        cost = await db.get_cost_for_option('virtual_electronico')
        cost = cost if cost is not None else 1
        eligible, user_credits = await db.check_credits_for_option(user_id, cost)
        if not eligible:
            raise HTTPException(402, detail="Créditos insuficientes")

        result = await bot_client.generate_dni_electronico(dni)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, dni, 'reniec_dni_electronico')
        return {
            "status": "success",
            "message": "DNI Electrónico Virtual generado correctamente",
            "data": result
        }
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error DNI Electronico API: {e}")
        raise internal_server_error(e)

@app.post("/api/reniec/dni-azul")
async def generate_dni_azul_api(request: Request, dni_data: dict = Body(...), user: dict = Depends(get_current_user)):
    dni = dni_data.get("dni")
    if not dni: raise HTTPException(status_code=400, detail="DNI requerido")
    check_banned_dni(dni)
    client_ip = ip_del_cliente(request)
    
    try:
        user_id = user['id']
        cost = await db.get_cost_for_option('virtual_azul')
        eligible, user_credits = await db.check_credits_for_option(user_id, cost)
        if not eligible:
            raise HTTPException(402, detail="Créditos insuficientes")

        result = await bot_client.generate_dni_azul(dni)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, dni, 'reniec_dni_azul')
        return {
            "status": "success",
            "message": "DNI Azul Virtual generado correctamente",
            "data": result
        }
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error DNI Azul API: {e}")
        raise internal_server_error(e)

@app.post("/api/reniec/dni-amarillo")
async def generate_dni_amarillo_api(request: Request, dni_data: dict = Body(...), user: dict = Depends(get_current_user)):
    dni = dni_data.get("dni")
    if not dni: raise HTTPException(status_code=400, detail="DNI requerido")
    check_banned_dni(dni)
    client_ip = ip_del_cliente(request)
    
    try:
        user_id = user['id']
        cost = await db.get_cost_for_option('amarillo')
        eligible, user_credits = await db.check_credits_for_option(user_id, cost)
        if not eligible:
            raise HTTPException(402, detail="Créditos insuficientes")

        result = await bot_client.generate_dni_amarillo(dni)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, dni, 'reniec_dni_amarillo')
        return {
            "status": "success",
            "message": "DNI Amarillo Virtual generado correctamente",
            "data": result
        }
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error DNI Amarillo API: {e}")
        raise internal_server_error(e)

@app.get("/api/user/history")
async def get_history(
    user: dict = Depends(get_current_user),
    limit: int = 50,
    page: int = 1,
    paged: bool = False,
    search_type: Optional[str] = None,
    search_types: Optional[str] = None,
    q: Optional[str] = None,
    status: Optional[str] = None,
):
    if not user: raise HTTPException(401, "No autenticado")

    def _saneado(item):
        """El historial del usuario no expone bots, cuentas ni nombres internos."""
        if not isinstance(item, dict):
            return item
        item = {k: v for k, v in item.items()
                if k not in ("provider", "bot_username", "account_label", "account_id")}
        if item.get("error_message"):
            item["error_message"] = bot_privacy.redactar_texto(item["error_message"])
        return item

    if paged:
        limit = max(1, min(int(limit or 20), 100))
        page = max(1, int(page or 1))
        lista_tipos = [t.strip() for t in (search_types or "").split(",") if t.strip()]
        datos = await db.get_user_history_page(
            user['id'], limit=limit, offset=(page - 1) * limit,
            search_type=search_type, q=q, status=status, search_types=lista_tipos or None,
        )
        if isinstance(datos, dict):
            datos["items"] = [_saneado(x) for x in (datos.get("items") or [])]
        return datos
    datos = await db.get_user_history(user['id'], limit=max(1, min(int(limit or 50), 200)),
                                      search_type=search_type)
    return [_saneado(x) for x in (datos or [])]

@app.get("/api/announcements/active")
async def get_announcements():
    """Devuelve el aviso global activo, filtrando los inactivos/expirados."""
    res = await db.get_active_announcements()
    # Log solo si hay anuncios para no spamear la consola
    if res:
        print("API ENDPOINT /api/announcements/active returning:", res)
    return res

# ===================================================================== #
#  User Notifications                                                   #
# ===================================================================== #

@app.get("/api/user/notifications")
async def get_user_notifications(current_user: dict = Depends(get_current_user)):
    """Obtiene las notificaciones no leídas del usuario logueado."""
    if not current_user:
        return []
    user_id = current_user.get("id")
    if not user_id:
        return []
    return await db.get_unread_notifications(user_id)

@app.put("/api/user/notifications/{id}/read")
async def mark_notification_as_read(id: int, current_user: dict = Depends(get_current_user)):
    """Marca una notificación como leída."""
    if not current_user:
        raise HTTPException(401, "No autorizado")
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(401, "No autorizado")
    
    ok = await db.mark_notification_read(id, user_id)
    if not ok:
        raise HTTPException(500, "Error al marcar notificación")
    return {"ok": True}

# --- Search Routes ---

# ─── Credit Costs Endpoints ─────────────────────────────────────────

@app.get("/api/credits/costs")
async def get_credit_costs():
    """Public: returns all option costs for frontend to display and validate."""
    costs = await db.get_credit_costs()
    return {"costs": costs}

class CreditCostUpdate(BaseModel):
    cost: int
    otp: Optional[str] = None

@app.put("/api/admin/credits/costs/{option_id}")
async def set_credit_cost(option_id: str, body: CreditCostUpdate, request: Request,
                          admin: dict = Depends(get_current_admin)):
    """Admin-only: update the credit cost for an option."""
    # Antes los permisos se comprobaban leyendo la cabecera a mano: funcionaba,
    # pero saltaba la dependencia común (baneos, 401 homogéneo) y duplicaba
    # la lógica de autorización en cada ruta.
    if not admin or admin.get('role') != 'admin':
        raise HTTPException(403, "Solo administradores pueden cambiar los costos")
    if body.cost < 0:
        raise HTTPException(400, "El costo no puede ser negativo")
    # Tope: un coste gigante bloquea todas las consultas de pago (el bono
    # diario nunca alcanzaría) y uno 0 hace todas las consultas gratis.
    if body.cost > MAX_CREDIT_GRANT:
        raise HTTPException(400, f"El costo máximo es {MAX_CREDIT_GRANT}")
    # El bono diario también se acota: es la vía por la que un usuario recibe
    # créditos gratis sin compra.
    if option_id == 'daily_reward' and body.cost > MAX_DAILY_REWARD:
        raise HTTPException(400, f"El bono diario no puede superar {MAX_DAILY_REWARD} créditos")
    await _verificar_totp_obligatorio(admin, body.otp, request, "cambio_costo_creditos")
    anterior = None
    try:
        costs = await db.get_credit_costs()
        for c in (costs or []):
            if str(c.get('option_id')) == option_id:
                anterior = c.get('cost')
                break
    except Exception:
        pass
    ok = await db.set_credit_cost(option_id, body.cost)
    if not ok:
        raise HTTPException(404, f"Opción '{option_id}' no encontrada")
    await audit.registrar(
        db, audit.Accion.CONFIG_CAMBIADA, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"clave": "costo_creditos", "option_id": option_id,
                 "anterior": anterior, "nuevo": body.cost,
                 "otp_verificado": True},
    )
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "change": f"Costo de créditos: {option_id}",
        "reason": "Cambio de precio desde el panel",
        "result": f"{anterior} → {body.cost}",
        "detail": f"Realizado por {admin.get('email')}",
    }, event_id=f"credit_cost_{option_id}_{audit.id_peticion(request)}")
    return {"ok": True, "option_id": option_id, "new_cost": body.cost}

class DniRequest(BaseModel):
    dni: str

async def _certificado_antecedentes(
    request: Request,
    dni_data: dict,
    user: dict,
    *,
    opcion: str,
    metodo: str,
    etiqueta_log: str,
    mensaje_error: str,
):
    """
    Lógica común de los tres certificados de antecedentes.

    El bot (@Bitxdatabot) responde con los datos del titular en texto y un PDF
    adjunto. Se devuelven ambos: `data` con los campos y `file_path` con el PDF.
    """
    dni = (dni_data.get("dni") or "").strip()
    if not dni:
        raise HTTPException(status_code=400, detail="DNI requerido")
    if not dni.isdigit() or len(dni) != 8:
        raise HTTPException(status_code=400, detail="El DNI debe tener 8 dígitos")
    check_banned_dni(dni)

    try:
        user_id = user["id"]
        cost = await db.get_cost_for_option(opcion)
        cost = cost if cost is not None else 1
        eligible, user_credits = await db.check_credits_for_option(user_id, cost)
        if not eligible:
            raise HTTPException(
                402,
                detail=f"Créditos insuficientes: necesitas {cost} y tienes {user_credits}.",
            )

        result = await getattr(bot_client, metodo)(dni)

        # `_bitx()` devuelve los campos PLANOS (nombres, apellido_paterno,
        # file_path...), no dentro de una clave "data". Antes se buscaba en
        # result["data"], que no existe, y todo daba 404 aunque el bot
        # respondiera bien.
        sin_datos = not (
            result.get("nombres")
            or result.get("apellido_paterno")
            or result.get("file_path")
        )
        if sin_datos:
            raise SinResultadosError(
                f"No se encontró el certificado para el DNI {dni}. "
                "Verifica que el número esté bien escrito."
            )

        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, dni, etiqueta_log)

        # El PDF se devuelve aparte y los datos limpios en `data`, quitando las
        # claves internas del parser (_root_*, _sections) que el frontend no usa.
        datos = {k: v for k, v in result.items() if not k.startswith("_")}
        return {
            "status": "success",
            "message": "Certificado generado correctamente",
            "file_path": result.get("file_path"),
            "data": datos,
        }
    except HTTPException:
        raise
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error {etiqueta_log} ({mensaje_error}): {e}")
        raise internal_server_error(e)


@app.post("/api/policiales/antpol")
async def generate_antpol_api(
    request: Request,
    dni_data: dict = Body(...),
    user: dict = Depends(get_current_user),
):
    """Certificado de Antecedentes Policiales — /antpol"""
    return await _certificado_antecedentes(
        request, dni_data, user,
        opcion="antecedentes_policiales",
        metodo="generate_ant_policiales",
        etiqueta_log="antecedentes_policiales",
        mensaje_error="Antecedentes Policiales",
    )


@app.post("/api/penales/antpen")
async def generate_antpen_api(
    request: Request,
    dni_data: dict = Body(...),
    user: dict = Depends(get_current_user),
):
    """Certificado de Antecedentes Penales — /antpen"""
    return await _certificado_antecedentes(
        request, dni_data, user,
        opcion="antecedentes_penales",
        metodo="generate_ant_penales",
        etiqueta_log="antecedentes_penales",
        mensaje_error="Antecedentes Penales",
    )


@app.post("/api/judiciales/antjud")
async def generate_antjud_api(
    request: Request,
    dni_data: dict = Body(...),
    user: dict = Depends(get_current_user),
):
    """Certificado de Antecedentes Judiciales — /antjud"""
    return await _certificado_antecedentes(
        request, dni_data, user,
        opcion="antecedentes_judiciales",
        metodo="generate_ant_judiciales",
        etiqueta_log="antecedentes_judiciales",
        mensaje_error="Antecedentes Judiciales",
    )

@app.post("/api/delitos/search")
async def search_delitos_api(request: Request, data: dict = Body(...), user: dict = Depends(get_current_user)):
    target = data.get("target")
    query_type = data.get("type")  # 'dni' | 'placa' | 'antper' | 'medidas'
    if not target or query_type not in ['dni', 'placa', 'antper', 'medidas', 'requisitorias']:
        raise HTTPException(status_code=400, detail="Target (dni/placa) y tipo requeridos")
    client_ip = ip_del_cliente(request)

    # El resto de consultas por DNI pasan el filtro de DNI bloqueados.
    # 'medidas' también, porque es una consulta por documento.
    if query_type in ('dni', 'medidas', 'requisitorias'):
        check_banned_dni(str(target))

    try:
        user_id = user['id']
        cost = await db.get_cost_for_option(query_type)
        cost = cost if cost is not None else 1
        eligible, user_credits = await db.check_credits_for_option(user_id, cost)
        if not eligible:
            raise HTTPException(
                402,
                detail=f"Créditos insuficientes: necesitas {cost} y tienes {user_credits}.",
            )

        # ── Medidas de protección (SIDPOL) ────────────────────────────────
        if query_type == 'medidas':
            dni_limpio = str(target).strip()
            if not dni_limpio.isdigit() or len(dni_limpio) != 8:
                raise HTTPException(400, detail="El DNI debe tener 8 dígitos")

            datos = await bot_client.query_medidas_proteccion(dni_limpio)
            if not datos.get("medidas"):
                raise SinResultadosError(
                    f"No se encontraron medidas de protección para el DNI {dni_limpio}."
                )

            await db.deduct_credits(user_id, cost)
            await api_log_search(request, user_id, dni_limpio, 'delitos_medidas')
            return {
                "status": "success",
                "message": "Medidas de protección consultadas correctamente",
                "data": datos,
            }

        # ── Requisitorias PNP ─────────────────────────────────────────────
        if query_type == 'requisitorias':
            dni_limpio = str(target).strip()
            if not dni_limpio.isdigit() or len(dni_limpio) != 8:
                raise HTTPException(400, detail="El DNI debe tener 8 dígitos")

            datos = await bot_client.query_requisitorias(dni_limpio)
            paths = datos.get("file_paths") or ([datos["file_path"]] if datos.get("file_path") else [])
            if not paths and not datos.get("estado"):
                raise SinResultadosError(
                    f"No se encontraron requisitorias para el DNI {dni_limpio}."
                )

            await db.deduct_credits(user_id, cost)
            await api_log_search(request, user_id, dni_limpio, 'delitos_requisitorias')
            return {
                "status": "success",
                "message": "Requisitorias consultadas correctamente",
                "file_path": datos.get("file_path"),
                "file_paths": paths,
                "data": {k: v for k, v in datos.items() if not k.startswith("_")},
            }

        result = await bot_client.query_delitos(query_type, target)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, target, f'delitos_{query_type}')
        return {
            "status": "success",
            "message": "Denuncias consultadas correctamente",
            "data": result
        }
    except HTTPException:
        raise
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error Delitos API: {e}")
        raise internal_server_error(e)

@app.post("/api/facial/search")
async def search_facial_api(
    request: Request,
    image: UploadFile = File(...),
    user: dict = Depends(get_current_user)
):
    if not user:
        raise HTTPException(status_code=401, detail="No autenticado")
    
    try:
        user_id = user['id']
        cost = await db.get_cost_for_option('busqueda_facial')
        cost = cost if cost is not None else 1
        eligible, user_credits = await db.check_credits_for_option(user_id, cost)
        if not eligible:
            raise HTTPException(402, detail="Créditos insuficientes")

        content, file_extension = await read_limited_image_upload(image, "La imagen")

        if image.content_type not in ["image/jpeg", "image/png"]:
            raise HTTPException(400, detail="El archivo debe ser una imagen JPG o PNG válida")

        # Guardar imagen temporalmente
        import time
        from pathlib import Path
        temp_dir = Path(__file__).parent / "static" / "files"
        temp_dir.mkdir(parents=True, exist_ok=True)
        # Forzar extensión basada en el MIME type para evitar .jfif o cosas raras en Telegram
        import uuid
        temp_path = temp_dir / f"temp_facial_{uuid.uuid4().hex}.{file_extension}"
        
        with open(temp_path, 'wb') as out_file:
            out_file.write(content)

        # Consultar al bot
        result = await bot_client.generate_facial(str(temp_path))
        
        # Eliminar imagen temporal
        try:
            temp_path.unlink(missing_ok=True)
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error deleting temp image: {e}")

        # Descontar créditos
        client_ip = ip_del_cliente(request)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, 'busqueda_facial', 'busqueda_facial')
        
        return {
            "status": "success",
            "message": "Búsqueda facial completada",
            "data": result
        }
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error Búsqueda Facial API: {e}")
        raise internal_server_error(e)

@app.post("/api/reniec/arbol")
@app.post("/api/familiares/pdf")
async def get_familiares_pdf(request: Request, body: DniRequest, Authorization: Optional[str] = Header(None)):
    # DESACTIVADO: "Ver Familiares (PDF + Fotos)" no se va a usar por ahora
    # (decisión del 2026-11-26). BitxData tampoco ofrece ese comando.
    raise HTTPException(
        status_code=503,
        detail="La opción 'Ver Familiares (PDF + Fotos)' está desactivada temporalmente.",
    )


@app.post("/api/familiares/texto")
async def get_familiares_texto(request: Request, body: DniRequest, Authorization: Optional[str] = Header(None)):
    if not Authorization: raise HTTPException(401, "Token requerido")
    token = Authorization.replace("Bearer ", "")
    user = await get_current_user(token)
    if not user: raise HTTPException(401, "Usuario inválido")
    client_ip = ip_del_cliente(request)

    user_id = user['id']
    cost = await db.get_cost_for_option('familiares_texto')
    eligible, user_credits = await db.check_credits_for_option(user_id, cost)
    if not eligible:
        raise HTTPException(402, detail={
            "code": "INSUFFICIENT_CREDITS",
            "required": cost,
            "available": user_credits,
            "message": f"Esta opción cuesta {cost} crédito(s) y tienes {user_credits} disponible(s)."
        })

    dni = body.dni
    if not dni or len(dni) != 8:
        raise HTTPException(400, "DNI inválido")
    check_banned_dni(dni)

    try:
        # /hogar devuelve el reporte SISFOH del hogar (BitxData)
        result = await bot_client.generate_hogar(dni)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, dni, 'familiares_texto')
        return {
            "status": "success",
            "message": "Reporte de hogar generado correctamente",
            "raw_text": result.get("raw_text", ""),
            "data": result,
            "file_path": result.get("file_path"),
        }
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error Familiares Texto API: {e}")
        raise internal_server_error(e)

@app.post("/api/familiares/arbol_visual")
async def get_familiares_arbol_visual(request: Request, body: DniRequest, Authorization: Optional[str] = Header(None)):
    if not Authorization: raise HTTPException(401, "Token requerido")
    token = Authorization.replace("Bearer ", "")
    user = await get_current_user(token)
    if not user: raise HTTPException(401, "Usuario inválido")
    client_ip = ip_del_cliente(request)

    user_id = user['id']
    cost = await db.get_cost_for_option('familiares_arbol_visual')
    cost = cost if cost is not None else 1 # default cost: 1 crédito
    eligible, user_credits = await db.check_credits_for_option(user_id, cost)
    if not eligible:
        raise HTTPException(402, detail={
            "code": "INSUFFICIENT_CREDITS",
            "required": cost,
            "available": user_credits,
            "message": f"Esta opción cuesta {cost} crédito(s) y tienes {user_credits} disponible(s)."
        })

    dni = body.dni
    if not dni or len(dni) != 8:
        raise HTTPException(400, "DNI inválido")
    check_banned_dni(dni)

    try:
        result = await bot_client.query_arbol_visual_pdf(dni)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, dni, 'familiares_arbol_visual')
        return {
            "status": "success",
            "message": "Árbol Visual PDF generado correctamente",
            "file_path": result.get("file_path"),
            "file_paths": result.get("file_paths", []),
            "raw_text": result.get("raw_text", ""),
            "data": result,
        }
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error Familiares Arbol Visual API: {e}")
        raise internal_server_error(e)



# ─── Teléfono Endpoints ──────────────────────────────────────────────────────

@app.post("/api/telefono/numeros-dni")
async def get_numeros_por_dni(request: Request, body: DniRequest, Authorization: Optional[str] = Header(None)):
    if not Authorization: raise HTTPException(401, "Token requerido")
    token = Authorization.replace("Bearer ", "")
    user = await get_current_user(token)
    if not user: raise HTTPException(401, "Usuario inválido")
    client_ip = ip_del_cliente(request)

    user_id = user['id']
    cost = await db.get_cost_for_option('numeros_dni')
    eligible, user_credits = await db.check_credits_for_option(user_id, cost)
    if not eligible:
        raise HTTPException(402, detail={
            "code": "INSUFFICIENT_CREDITS",
            "required": cost,
            "available": user_credits,
            "message": f"Esta opción cuesta {cost} crédito(s) y tienes {user_credits} disponible(s)."
        })

    dni = body.dni
    if not dni or len(dni) != 8:
        raise HTTPException(400, "DNI inválido")
    check_banned_dni(dni)

    try:
        # /fonos devuelve las líneas asociadas a un DNI (BitxData).
        # `numeros` ya viene fusionado con el .txt adjunto (lista completa).
        result = await bot_client.query_fonos(dni)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, dni, 'telefono_numeros_dni')
        numeros = result.get("numeros", [])
        return {
            "status": "success",
            "dni": dni,
            "raw_text": result.get("raw_text", ""),
            "numeros": numeros,
            "total": len(numeros),
            "data": result,
        }
    except SinResultadosError as e:
        raise HTTPException(404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error Telefono Numeros DNI API: {e}")
        err_msg = str(e)
        if "POR FAVOR ESPERA" in err_msg:
            raise HTTPException(429, detail=err_msg)
        raise internal_server_error(e)


class MetadataRequest(BaseModel):
    dni: str

@app.post("/api/metadata")
async def get_metadata_info(request: Request, body: MetadataRequest, Authorization: Optional[str] = Header(None)):
    if not Authorization: raise HTTPException(401, "Token requerido")
    token = Authorization.replace("Bearer ", "")
    user = await get_current_user(token)
    if not user: raise HTTPException(401, "Usuario inválido")
    
    user_id = user['id']
    cost = await db.get_cost_for_option('metadata')
    eligible, user_credits = await db.check_credits_for_option(user_id, cost)
    if not eligible:
        raise HTTPException(402, detail={
            "code": "INSUFFICIENT_CREDITS",
            "required": cost,
            "available": user_credits,
            "message": f"Esta opción cuesta {cost} crédito(s) y tienes {user_credits} disponible(s)."
        })

    dni = body.dni
    if not dni or len(dni) != 8:
        raise HTTPException(400, "DNI inválido")
    check_banned_dni(dni)

    try:
        # /seekerpdf devuelve PDF + datos del consolidado (BitxData)
        result = await bot_client.query_metadata(dni)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, dni, 'metadata')
        return {
            "status": "success",
            "dni": dni,
            "datos": result,
            "pdf_url": result.get("file_path"),
            "file_paths": result.get("file_paths", []),
        }
    except SinResultadosError as e:
        raise HTTPException(404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error Info Global API: {e}")
        err_msg = str(e)
        if "POR FAVOR ESPERA" in err_msg:
            raise HTTPException(429, detail=err_msg)
        raise internal_server_error(e)

class PhoneRequest(BaseModel):
    phone: str

@app.post("/api/telefono/info-linea")
async def get_info_linea(request: Request, body: PhoneRequest, Authorization: Optional[str] = Header(None)):
    if not Authorization: raise HTTPException(401, "Token requerido")
    token = Authorization.replace("Bearer ", "")
    user = await get_current_user(token)
    if not user: raise HTTPException(401, "Usuario inválido")
    client_ip = ip_del_cliente(request)

    user_id = user['id']
    cost = await db.get_cost_for_option('info_linea')
    eligible, user_credits = await db.check_credits_for_option(user_id, cost)
    if not eligible:
        raise HTTPException(402, detail={
            "code": "INSUFFICIENT_CREDITS",
            "required": cost,
            "available": user_credits,
            "message": f"Esta opción cuesta {cost} crédito(s) y tienes {user_credits} disponible(s)."
        })

    phone = body.phone
    if not phone or len(phone) != 9 or not phone.isdigit():
        raise HTTPException(400, "Número de celular inválido (debe tener 9 dígitos)")

    try:
        # /telp devuelve 2 mensajes: TITULAR + REGISTROS OSIPTEL (BitxData)
        result = await bot_client.query_telp(phone)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, phone, 'telefono_info_linea')
        return {
            "status": "success",
            "phone": phone,
            "raw_text": result.get("raw_text", ""),
            "data": result,
        }
    except SinResultadosError as e:
        raise HTTPException(404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error Telefono Info Linea API: {e}")
        err_msg = str(e)
        if "UNKNOWN_RESPONSE" in err_msg:
            raise _http_error(
                502,
                "No pudimos interpretar la respuesta del proveedor. Vuelve a intentarlo en unos segundos.",
                ERR_UNKNOWN_ERROR,
            )
        if "POR FAVOR ESPERA" in err_msg:
            raise HTTPException(429, detail=err_msg)
        raise internal_server_error(e)


@app.post("/api/telefono/verificador-operadora")
async def get_verificador_operadora(request: Request, body: PhoneRequest, Authorization: Optional[str] = Header(None)):
    if not Authorization: raise HTTPException(401, "Token requerido")
    token = Authorization.replace("Bearer ", "")
    user = await get_current_user(token)
    if not user: raise HTTPException(401, "Usuario inválido")
    client_ip = ip_del_cliente(request)

    phone = body.phone
    if not phone or len(phone) != 9 or not phone.isdigit():
        raise HTTPException(400, "Número de celular inválido (debe tener 9 dígitos)")

    try:
        result = await bot_client.query_operadora(phone)
        await api_log_search(request, user["id"], phone, 'telefono_verificador')
        return {
            "status": "success",
            "telefono": result.get("telefono", phone),
            "operador": result.get("operador", ""),
            "empresa":  result.get("empresa", ""),
            "ruc":      result.get("ruc", ""),
            "fecha":    result.get("fecha", ""),
        }
    except BotsNoDisponiblesError as e:
        logger.info("Verificador operadora sin combinación libre: %s", e)
        raise _http_error(
            503,
            "El servicio está ocupado porque los proveedores están atendiendo otras consultas. "
            "No es un error de tus datos; vuelve a intentarlo en unos segundos.",
            ERR_BOT_UNAVAILABLE,
            headers={"Retry-After": str(e.reintentar_en)},
        )
    except SinResultadosError as e:
        raise HTTPException(404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error Verificador Operadora API: {e}")
        err_msg = str(e)
        if "POR FAVOR ESPERA" in err_msg:
            raise HTTPException(429, detail=err_msg)
        raise internal_server_error(e)


def _telp_texto_compatible(result: dict, phone: str) -> str:
    """
    El bot responde /telp con "REPORTE DE LÍNEA" y la flecha ➮. El frontend
    antiguo (bundle actual de Vercel) espera bloques "CONSULTA:" y flechas
    ➣/➺; ambos parsers entienden el formato de abajo.
    """
    titular = str(result.get("titular") or "").strip()
    documento = str(result.get("documento") or "").strip()
    telefono = str(result.get("telefono_ref") or phone).strip()
    if not (titular or documento):
        return str(result.get("raw_text") or "").replace("➮", "➣")
    lineas = [
        f"CONSULTA: {telefono}",
        f"• NÚMERO ➣ {telefono}",
        f"• TITULAR ➣ {titular}",
        f"• DNI ➣ {documento}",
    ]
    for etiqueta, clave in (
        ("OPERADOR", "operador"),
        ("PLAN", "plan"),
        ("PERIODO", "periodo"),
        ("CORREO", "correo"),
    ):
        valor = str(result.get(clave) or "").strip()
        if valor:
            lineas.append(f"• {etiqueta} ➣ {valor}")
    return "\n\n".join(lineas)


@app.post("/api/telefono/titular")
async def get_titular_numero(request: Request, body: PhoneRequest, Authorization: Optional[str] = Header(None)):
    """Consulta el titular de un número usando el bot premium (/telp)."""
    if not Authorization: raise HTTPException(401, "Token requerido")
    token = Authorization.replace("Bearer ", "")
    user = await get_current_user(token)
    if not user: raise HTTPException(401, "Usuario inválido")
    client_ip = ip_del_cliente(request)

    user_id = user['id']
    cost = await db.get_cost_for_option('titular_numero')
    eligible, user_credits = await db.check_credits_for_option(user_id, cost)
    if not eligible:
        raise HTTPException(402, detail={
            "code": "INSUFFICIENT_CREDITS",
            "required": cost,
            "available": user_credits,
            "message": f"Esta opción cuesta {cost} crédito(s) y tienes {user_credits} disponible(s)."
        })

    phone = body.phone
    if not phone or len(phone) != 9 or not phone.isdigit():
        raise HTTPException(400, "Número de celular inválido (debe tener 9 dígitos)")

    try:
        # La card «Consulta Titular del Número» está marcada como PREMIUM.
        # Antes llamaba a query_cel (pool gratuito) y fallaba; /telp del bot
        # premium sí devuelve la línea y su titular.
        result = await bot_client.query_telp(phone)
        await db.deduct_credits(user_id, cost)
        await api_log_search(request, user_id, phone, 'telefono_titular')
        return {
            "status": "success",
            "phone": phone,
            "raw_text": _telp_texto_compatible(result, phone),
        }
    except SinResultadosError as e:
        raise HTTPException(404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error Titular Numero API: {e}")
        err_msg = str(e)
        if "UNKNOWN_RESPONSE" in err_msg:
            raise _http_error(
                502,
                "No pudimos interpretar la respuesta del proveedor. Vuelve a intentarlo en unos segundos.",
                ERR_UNKNOWN_ERROR,
            )
        if "POR FAVOR ESPERA" in err_msg:
            raise HTTPException(429, detail=err_msg)
        raise internal_server_error(e)


def _visibilidad_fotos() -> str:
    """
    Dónde vive la foto del titular. Por defecto, solo en el servidor.

    Antes cada consulta subía la foto del DNI del titular a ImgBB (hosting
    público, sin caducidad ni borrado: `key` + `image` y a correr). ImgBB no
    tiene endpoint oficial de borrado, así que cada foto publicada se queda
    para siempre y es accesible para cualquiera que tenga el enlace, incluso
    si el DNI es de un tercero que nunca dio su consentimiento.

    Valores de `DNI_FOTO_VISIBILIDAD`:
      - `servidor` (por defecto): se sirve la copia efímera del propio
        servidor y no se publica nada en terceros.
      - `imgbb`    : comportamiento histórico, solo si se asume el riesgo.
    """
    return os.getenv("DNI_FOTO_VISIBILIDAD", "servidor").strip().lower()


async def _cachear_foto_permanente(dni: str, ruta: Path) -> None:
    """
    Deja constancia (o publica, según configuración) de la foto del titular.

    Ya no publica la imagen en un servicio de terceros por defecto: la
    consulta entrega la copia efímera de este servidor y la caché guarda la
    ruta local, que es la que el endpoint resuelve en cada petición.
    """
    if _visibilidad_fotos() != "imgbb":
        return
    try:
        url = await image_hosting.subir_imagen(ruta)
        if not url:
            return
        cached = await db.get_dni(dni) or {}
        cached['imagen_url'] = url
        await db.save_dni(dni, cached)
        logger.warning(f"[IMG] Foto de {dni} publicada en ImgBB (DNI_FOTO_VISIBILIDAD=imgbb)")
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"[IMG] No se pudo cachear la foto de {dni}: {e}")


async def _refrescar_foto_dni(dni: str) -> None:
    """
    Recupera la foto de un DNI cacheado y la deja como URL permanente.

    Las imágenes de static/images no sobreviven a los reinicios de Render, pero
    la caché de `personas` conserva los datos de texto. Sin esto, al repetir la
    consulta el usuario recibía la ficha sin foto.
    Se ejecuta en segundo plano: la respuesta se entrega de inmediato con los
    datos cacheados y la foto queda disponible en la siguiente consulta.
    """
    try:
        raw, img_path = await bot_client.query_bot(dni)
        if not img_path:
            return
        ruta = Path(__file__).parent / "static" / img_path
        for _ in range(40):
            if ruta.exists():
                break
            await asyncio.sleep(0.1)
        if not ruta.exists():
            return

        if _visibilidad_fotos() != "imgbb":
            return
        url = await image_hosting.subir_imagen(ruta)
        if url:
            # Se actualiza la caché con la URL permanente.
            cached = await db.get_dni(dni) or {}
            cached['imagen_url'] = url
            await db.save_dni(dni, cached)
            logger.warning(f"[CACHE] Foto de {dni} publicada en ImgBB (DNI_FOTO_VISIBILIDAD=imgbb)")
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"[CACHE] No se pudo refrescar la foto de {dni}: {e}")


@app.get("/api/dni/{dni}")
async def get_dni_data(request: Request, dni: str, type: Optional[str] = "basic", user: Optional[dict] = Depends(get_optional_user), x_turnstile_token: Optional[str] = Header(None)):
    settings = await db.get_all_settings()
    search_type = request.query_params.get('type', 'basic')
    if search_type == 'basic' and not settings.get('option_dni_gratis', {}).get('value', True):
        raise HTTPException(503, 'La búsqueda básica por DNI está deshabilitada temporalmente.')
    if search_type == 'premium' and not settings.get('option_dni_premium', {}).get('value', True):
        raise HTTPException(503, 'La búsqueda premium por DNI está deshabilitada temporalmente.')
    check_banned_dni(dni)
    if len(dni) != 8:
        raise HTTPException(400, "DNI inválido")
    
    if MAINTENANCE_MODE:
        if user and user.get('role') == 'admin':
            pass 
        else:
            raise HTTPException(503, "Las búsquedas están deshabilitadas temporalmente por mantenimiento.")

    # Cuota de búsquedas gratuitas: solo la consulta básica. Se reserva antes
    # de Turnstile y del bot; el middleware la confirma sólo si hay resultado.
    if search_type == 'basic':
        await free_search.exigir_cuota(
            db, user, ip_del_cliente(request), 'dni'
        )
        set_execution_meta(query_payload={"dni": dni, "tipo": "dni_basico"})
    else:
        set_execution_meta(query_payload={"dni": dni, "tipo": "dni_premium"})

    if not user:
        await verify_turnstile(x_turnstile_token)
    
    # PREMIUM SEARCH LOGIC
    if type == 'premium':
        if not user:
            raise HTTPException(401, "Regístrate o inicia sesión para acceder a datos premium.")
        
        # Check eligibility (Credits)
        try:
            user_id = user['id']
            cost = await db.get_cost_for_option('dni_premium', 1)
            eligible, user_credits = await db.check_credits_for_option(user_id, cost)
            
            if not eligible:
                raise HTTPException(402, detail={
                    "code": "INSUFFICIENT_CREDITS",
                    "required": cost,
                    "available": user_credits,
                    "message": f"Esta consulta premium requiere {cost} créditos y tienes {user_credits} disponible(s)."
                })

            # Call Premium Bot (BitxData /dnif)
            data = await bot_client.search_premium_group(dni)
            
            # Deduct credits
            await db.deduct_credits(user_id, cost)
            
            # Log successful search
            await api_log_search(request, user_id, dni, 'dni_premium')
            
            # El frontend (ResultCard) espera los campos en la raíz y también
            # soporta `data`. Devolvemos ambos para no romper ningún componente.
            return {**data, "data": data}
            
        except SinResultadosError as e:
            raise HTTPException(404, detail=str(e))
        except Exception as e:
            err_msg = str(e)
            if "NO_FOUND_404" in err_msg:
                raise HTTPException(404, detail="No se encontraron datos, vuelve a intentar.")
            
            logger.error("Error Premium Search", exc_info=True)
            raise internal_server_error(e)

    # BASIC SEARCH LOGIC
    # Log search for both registered and unregistered users
    user_id_to_log = user['id'] if user else None
    await api_log_search(request, user_id_to_log, dni, 'dni')
    
    try:
        # --- Cache ---
        # La caché de `personas` guarda los datos de texto, pero NO la foto:
        # static/files e images se vacían cada medianoche, así que una entrada
        # antigua devolvía `imagen_url` apuntando a un archivo ya borrado y el
        # usuario veía la ficha sin foto.
        # Estrategia:
        #   1. Si la caché trae imagen y el archivo existe -> se devuelve tal cual.
        #   2. Si la caché no trae imagen (o el archivo ya no está) -> se
        #      devuelven los datos cacheados igual, pero se intenta recuperar la
        #      foto del bot en segundo plano para no perder la respuesta rápida.
        cached = await db.get_dni(dni)
        if cached:
            img_ref = cached.get('imagen_url') or ''
            # Una URL absoluta (ImgBB) es permanente: no hay nada que comprobar.
            if img_ref.startswith('http'):
                # Foto publicada en ImgBB por versiones anteriores.
                if _visibilidad_fotos() != "imgbb":
                    # Ya no debe depender de un tercero: se quita la
                    # referencia y se intenta recuperar la del bot.
                    cached.pop('imagen_url', None)
                    asyncio.create_task(_refrescar_foto_dni(dni))
                return cached
            img_file = Path(__file__).parent / "static" / img_ref.replace('/api/static/', '')
            if not img_ref or not img_file.exists():
                # Falta la foto: se intenta refrescar sin bloquear la respuesta.
                asyncio.create_task(_refrescar_foto_dni(dni))
            return cached

        # Bot Query
        raw, img_path = await bot_client.query_bot(dni)
        parsed = parse_bot_response(raw)
        if not parsed: raise SinResultadosError(f"No se encontraron datos válidos para el DNI {dni}.")

        # --- VALIDACION BASIC SEARCH ---
        # Algunos bots del pool devuelven datos inventados para DNIs que no
        # existen (nombre y fecha aleatorios con el documento a 0). Se detecta
        # aquí, ANTES de sobrescribir `documento` con el DNI consultado, que es
        # lo que ocultaba el problema: la respuesta decía "00000000 - 0".
        doc = str(parsed.get('documento', '')).upper().strip()
        names = str(parsed.get('nombres', '')).upper().strip()
        genero = str(parsed.get('genero', '')).upper().strip()
        sin_documento = doc in ('', '0', 'NONE', 'N/A') or doc.endswith('- 0')
        sin_nombre = names in ('', 'NONE', 'N/A', 'NO REGISTRADO')
        if sin_documento or sin_nombre or genero == 'NO ESPECIFICADO':
             raise HTTPException(
                 404,
                 detail=f"No se encontraron datos para el DNI {dni}. "
                        "Verifica que el número esté bien escrito.",
             )
        # -------------------------------

        if img_path:
            full_img_path = Path(__file__).parent / "static" / img_path
            # Espera corta: la descarga suele haber terminado ya, pero se dan
            # 1.5 s por si el disco va lento. Antes eran 4 s completos en cada
            # consulta, y el usuario los veía como "la web tarda en mostrar".
            for _ in range(15):
                if full_img_path.exists():
                    break
                await asyncio.sleep(0.1)
            if full_img_path.exists():
                # Se responde YA con la ruta local y la subida a ImgBB sigue en
                # segundo plano. Antes se subía antes de responder: añadía hasta
                # 30 s de espera aunque los datos estuvieran listos.
                parsed['imagen_url'] = f"/api/static/images/{os.path.basename(img_path)}"
                asyncio.create_task(
                    _cachear_foto_permanente(dni, full_img_path)
                )

        parsed['documento'] = dni
        # Se cachea también la imagen si es una URL permanente; si quedó como
        # ruta local (ImgBB no configurado), se omite para no guardar una
        # referencia que caducará al reiniciar el servicio.
        para_cache = {k: v for k, v in parsed.items() if k != 'imagen_url'}
        if (parsed.get('imagen_url') or '').startswith('http'):
            para_cache['imagen_url'] = parsed['imagen_url']
        await db.save_dni(dni, para_cache)

        return parsed

    except HTTPException as he: raise he # Re-raise HTTP exceptions
    except BotsNoDisponiblesError as e:
        # Todos los bots en cooldown/ocupados: se informa y se indica cuándo
        # reintentar. No es un error del usuario ni del servidor. El detalle
        # técnico va al log; al usuario nunca le llegan nombres de bots.
        logger.info("DNI gratuito sin combinación libre: %s", e)
        set_execution_meta(error_code="bot_busy", error_message=str(e))
        raise _http_error(
            503,
            "El servicio está ocupado porque los proveedores están atendiendo otras consultas. "
            "No es un error de tus datos; vuelve a intentarlo en unos segundos.",
            ERR_BOT_UNAVAILABLE,
            headers={"Retry-After": str(e.reintentar_en)},
        )
    except SinResultadosError as e:
        raise HTTPException(404, detail=str(e))
    except Exception as e:
        logger.error(f"Error API DNI: {e}")
        err_msg = str(e)
        if isinstance(e, BotResponseError) or any(
            err_msg.strip().upper().startswith(f"{c}:")
            for c in _CODE_HTTP_STATUS
        ):
            set_execution_meta(error_code="bot_error", error_message=err_msg)
            raise internal_server_error(e)
        if "POR FAVOR ESPERA" in err_msg:
            raise HTTPException(
                429,
                detail="El servicio está ocupado. Inténtalo nuevamente en unos momentos.",
            )
        if "No results" in err_msg or "no encontrado" in err_msg.lower():
             raise HTTPException(404, detail="No se encontraron datos.")
        # El fallo viene del bot/parser (no es «sin resultados»): que el
        # historial y la alerta lo distingan de un 404.
        set_execution_meta(error_code="bot_error", error_message=err_msg)
        raise internal_server_error(e)

@app.get("/api/search/name")
async def search_by_name(request: Request, nombres: str, ap_paterno: str = "", ap_materno: str = "", user: Optional[dict] = Depends(get_optional_user), x_turnstile_token: Optional[str] = Header(None)):
    settings = await db.get_all_settings()
    if not settings.get('option_busqueda_nombres', {}).get('value', True):
        raise HTTPException(503, 'La búsqueda por nombres está deshabilitada temporalmente.')
    if MAINTENANCE_MODE:
        if user and user.get('role') == 'admin':
            pass
        else:
            raise HTTPException(503, "Las búsquedas están deshabilitadas temporalmente por mantenimiento.")

    if not user:
        await verify_turnstile(x_turnstile_token)

    if not nombres: raise HTTPException(400, "Nombre requerido")

    # Validación de servidor: el nombre viaja al comando del bot (`/nmdb
    # NOM|AP1|AP2`) y antes se usaba también como nombre de archivo. Un `|`
    # añadía campos al comando y un `../` permitía escribir fuera de
    # static/files. Se exige un nombre "de persona" y se acota la longitud.
    for _parte in (nombres, ap_paterno, ap_materno):
        if _parte and not _RE_NOMBRE_PERSONA.match(" ".join(_parte.split())):
            raise HTTPException(400, detail=(
                "El nombre sólo puede contener letras y espacios. "
                "Ejemplo: JUAN PEREZ GARCIA."
            ))
    if len(nombres) + len(ap_paterno) + len(ap_materno) > 120:
        raise HTTPException(400, detail="El nombre es demasiado largo.")

    # Bloqueo por nombre: ciertas personas no se pueden buscar.
    check_banned_nombre(nombres, ap_paterno, ap_materno)
    
    search_term = f"{nombres} {ap_paterno} {ap_materno}".strip()

    # Cuota de búsquedas gratuitas (misma regla que DNI básico): se reserva
    # antes de Turnstile y de contactar al bot. El middleware la confirma sólo
    # si la búsqueda devuelve resultados y el historial se guarda.
    await free_search.exigir_cuota(
        db, user, ip_del_cliente(request), 'name'
    )
    set_execution_meta(query_payload={
        "nombres": nombres, "ap_paterno": ap_paterno,
        "ap_materno": ap_materno, "tipo": "name",
    })

    # Log search for both registered and unregistered users
    user_id_to_log = user['id'] if user else None
    await api_log_search(request, user_id_to_log, search_term, 'name')

    try:
        data = await bot_client.search_with_sirius(nombres, ap_paterno, ap_materno)
        # Adapt list to dict
        if isinstance(data, list):
            if not data:
                raise _http_error(
                    404,
                    "La búsqueda se completó correctamente, pero no se encontraron coincidencias.",
                    ERR_NO_RESULTS,
                )
            return {"resultados": data, "archivo_url": None}

        if not data.get('resultados'):
            if data.get('error_code') == ERR_NO_RESULTS:
                raise _http_error(
                    404,
                    "La búsqueda se completó correctamente, pero no se encontraron coincidencias.",
                    ERR_NO_RESULTS,
                )
            raise _http_error(
                404,
                "No se encontraron datos asociados a ese nombre.",
                ERR_NO_DATA_FOUND,
            )
        return data


    except BotsNoDisponiblesError as e:
        logger.info("Búsqueda por nombre sin combinación libre: %s", e)
        set_execution_meta(error_code="bot_busy", error_message=str(e))
        raise _http_error(
            503,
            "El servicio está ocupado porque los proveedores están atendiendo otras consultas. "
            "No es un error de tus datos; vuelve a intentarlo en unos segundos.",
            ERR_BOT_UNAVAILABLE,
            headers={"Retry-After": str(e.reintentar_en)},
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error name search: {e}")
        err_msg = str(e)

        # Specific User Validation Errors
        if "INVALID_FORMAT" in err_msg:
             set_execution_meta(error_code="invalid_format", error_message=err_msg)
             raise _http_error(400, (
                 "No pudimos reconocer ese nombre. Escribe el nombre y el apellido, "
                 "solo con letras. Por ejemplo: JUAN PEREZ GARCIA."
             ), ERR_INVALID_INPUT, field="nombres")

        if "INVALID_INPUT" in err_msg:
             # El proveedor rechazó el nombre (frases, signos o formato
             # inválido). Es un dato del usuario, no un error del servidor.
             clean_msg = err_msg.split(":", 1)[1].strip() if ":" in err_msg else ""
             set_execution_meta(error_code="invalid_input", error_message=err_msg)
             raise _http_error(400, clean_msg or (
                 "El proveedor no aceptó ese nombre. Escribe solo nombres y apellidos "
                 "reales, sin frases ni signos. Ejemplo: JUAN PEREZ GARCIA."
             ), ERR_INVALID_INPUT, field="nombres")

        if "NO_FOUND_404" in err_msg:
             clean_msg = err_msg.replace("NO_FOUND_404:", "").strip()
             set_execution_meta(error_code="no_results", error_message=clean_msg or err_msg)
             raise HTTPException(404, detail=clean_msg or "No se encontraron personas con esos nombres.")

        if "BOT_UNAVAILABLE" in err_msg:
            set_execution_meta(error_code="bot_unavailable", error_message=err_msg)
            raise internal_server_error(e)

        if "POR FAVOR ESPERA" in err_msg:
            set_execution_meta(error_code="rate_limited", error_message=err_msg)
            raise HTTPException(429, detail=err_msg)
        set_execution_meta(error_code="bot_error", error_message=err_msg)
        raise internal_server_error(e)


# ===================================================================== #
#  Credit Purchases                                                       #
# ===================================================================== #

# CREDIT_PLANS dict removed in favor of `credit_packages` DB table

# Directory for receipts (served as backend static file)
RECEIPTS_DIR = Path(__file__).parent / "static" / "receipts"
RECEIPTS_DIR.mkdir(parents=True, exist_ok=True)


@app.post("/api/purchases/")
async def create_purchase(
    plan_key: str = Form(...),
    payment_method: str = Form(...),
    receipt: UploadFile = File(...),
    current_user: dict = Depends(get_current_user)
):
    if payment_method not in ('yape',):
        raise HTTPException(400, "Método de pago inválido")

    # Fetch plan from DB
    plan = await db.get_credit_package_by_key(plan_key)
    if not plan or not plan.get('is_active'):
        raise HTTPException(400, "Plan inválido o inactivo")

    # Validación de servidor del paquete: un paquete ilimitado sin días
    # positivos (o con créditos absurdos) no puede entrar como pendiente y
    # luego aprobarse. Sin esto, unlimited_days=0/-30 quedaba registrado y la
    # aprobación convertía al usuario en "Premium permanente".
    if plan.get('is_premium'):
        dias = plan.get('unlimited_days')
        try:
            dias = int(dias) if dias is not None else 0
        except (TypeError, ValueError):
            dias = 0
        if dias <= 0 or dias > MAX_UNLIMITED_DAYS:
            raise HTTPException(400, "El paquete ilimitado no tiene una duración válida. Contacta a soporte.")
    else:
        try:
            creditos_paquete = int(plan.get('credits') or 0)
        except (TypeError, ValueError):
            creditos_paquete = 0
        if creditos_paquete <= 0 or creditos_paquete > MAX_CREDIT_GRANT:
            raise HTTPException(400, "El paquete no tiene una cantidad de créditos válida. Contacta a soporte.")

    # El comprobante se guarda en Postgres, no en disco ni en un host
    # público. Render borra el disco entre despliegues y los recibos
    # quedaban con una URL 404. La descarga pasa por un endpoint con
    # permisos de administrador.
    content, _ = await read_limited_image_upload(receipt, "El comprobante")
    logger.info(f"Comprobante normalizado para compra ({len(content)} bytes)")

    purchase_id = await db.create_credit_purchase(
        user_id=current_user['id'],
        plan_key=plan_key,
        plan_label=plan['name'],
        amount_soles=plan['price_soles'],
        credits_to_assign=plan.get('credits', 0),
        is_premium_plan=plan.get('is_premium', False),
        payment_method=payment_method,
        receipt_url=None,
        unlimited_days=plan.get('unlimited_days', None),
        receipt_data=content,
        receipt_mime='image/jpeg',
    )
    if not purchase_id:
        raise HTTPException(500, "No se pudo registrar la solicitud")

       # Aviso al administrador mediante outbox persistente. El fallo de correo
    # nunca revierte ni bloquea la compra; el worker reintenta con una clave
    # única por compra y destinatario.
    purchase_row = await db.get_purchase_by_id(purchase_id)
    purchase_details = {
        'user_id': current_user.get('id'),
        'user_name': current_user.get('full_name'),
        'user_email': current_user.get('email', 'Desconocido'),
        'plan_label': plan['name'],
        'credits': plan.get('credits', 0),
        'amount_soles': str(plan['price_soles']),
        'payment_method': payment_method,
        'purchase_id': purchase_id,
        'created_at': purchase_row.get('created_at') if purchase_row else None,
        'status_label': 'Pendiente de verificación',
        'transaction_id': f"compra-{purchase_id}",
    }
    for email in await _admin_notification_emails():
        await db.enqueue_email(
            event_key=f"purchase:{purchase_id}:admin:{email}",
            event_type='purchase_admin',
            recipient=email,
            payload=purchase_details,
            purchase_id=purchase_id,
        )
    asyncio.create_task(process_email_outbox(db))

 # Send confirmation email to the user
    user_email = current_user.get('email')
    if user_email:
        asyncio.create_task(send_purchase_received_email(
            to_email=user_email,
            plan_name=plan['name'],
            amount_soles=str(plan['price_soles'])
        ))

    return {"ok": True, "purchase_id": purchase_id, "status": "pending", "message": "Solicitud registrada. El pago se verificará manualmente."}


@app.get("/api/user/unlimited-status")
async def get_unlimited_status(current_user: dict = Depends(get_current_user)):
    """Returns the active unlimited plan status for the current user."""
    status = await db.get_unlimited_status(current_user['id'])
    return status


@app.get("/api/user/unlimited-expired")
async def get_unlimited_expired(current_user: dict = Depends(get_current_user)):
    """
    Aviso de que el paquete ilimitado terminó.

    Devuelve {avisar: bool, vencido_el, dias}. La primera vez que se pide,
    además envía el correo y marca el aviso para no repetirlo. El frontend
    muestra el modal con estos datos.
    """
    aviso = unlimited_expiry.aviso_pendiente(current_user)
    if not aviso:
        return {"avisar": False}

    # Correo: solo una vez por usuario (la columna es la fuente de verdad).
    # Va por SMTP directo primero (funciona en local) y Brevo como respaldo
    # (para Render, donde los puertos SMTP están bloqueados).
    try:
        ok, detalle = await asyncio.to_thread(
            unlimited_expiry.enviar_aviso,
            current_user["email"],
            current_user.get("full_name") or "",
            aviso["vencido_el"],
            current_user.get("credits") or 0,
        )
        if ok:
            logger.info(f"[ILIMITADO] Aviso enviado a {current_user['email']} ({detalle})")
        else:
            logger.warning(f"[ILIMITADO] No se pudo enviar el aviso: {detalle}")
    except Exception as e:
        # Si el correo falla, el modal se muestra igual: no se bloquea al usuario.
        logger.warning(f"[ILIMITADO] Error enviando el aviso: {e}")

    unlimited_expiry.marcar_avisado(current_user["id"])
    return {"avisar": True, **aviso}



@app.get("/api/purchases/mine")
async def get_my_purchases(current_user: dict = Depends(get_current_user)):
    rows = await db.get_user_purchases(current_user['id'])
    # Convert datetime objects to strings for JSON serialization
    result = []
    for r in rows:
        row = dict(r)
        for k, v in row.items():
            if hasattr(v, 'isoformat'):
                row[k] = v.isoformat()
        result.append(row)
    return result


@app.get("/api/admin/purchases")
async def get_all_purchases_admin(
    status_filter: str = None,
    limit: int = 200,
    admin: dict = Depends(get_current_admin)
):
    rows = await db.get_all_purchases(limit=limit, status_filter=status_filter)
    result = []
    for r in rows:
        row = dict(r)
        for k, v in row.items():
            if hasattr(v, 'isoformat'):
                row[k] = v.isoformat()
        result.append(row)
    return result


@app.get("/api/admin/purchases/{purchase_id}")
async def get_purchase_detail(purchase_id: int, admin: dict = Depends(get_current_admin)):
    row = await db.get_purchase_by_id(purchase_id)
    if not row:
        raise HTTPException(404, "Solicitud no encontrada")
    row = dict(row)
    for k, v in row.items():
        if hasattr(v, 'isoformat'):
            row[k] = v.isoformat()
    return row


LEGACY_RECEIPT_HOSTS = {'i.ibb.co', 'firebasestorage.googleapis.com'}
MAX_LEGACY_RECEIPT_BYTES = 8 * 1024 * 1024


def _mime_de_comprobante(data: bytes) -> str | None:
    formato = image_convert.detectar_formato(data)
    return {
        'jpg': 'image/jpeg',
        'jpeg': 'image/jpeg',
        'png': 'image/png',
        'gif': 'image/gif',
        'webp': 'image/webp',
        'avif': 'image/avif',
        'bmp': 'image/bmp',
    }.get(formato or '')


async def _cargar_comprobante_privado(purchase_id: int) -> tuple[bytes, str]:
    """Devuelve el comprobante solo para el endpoint administrativo.

    Los comprobantes nuevos viven en credit_purchase_receipts (BYTEA).
    Los antiguos quedaron en ImgBB o en el disco efímero de Render; se
    migran a Postgres la primera vez que un admin los abre.
    """
    registro = await db.get_purchase_receipt(purchase_id)
    if not registro:
        raise HTTPException(404, "Solicitud no encontrada")

    data = registro.get('image_data')
    if data:
        return bytes(data), registro.get('mime_type') or 'image/jpeg'

    url = (registro.get('receipt_image_url') or '').strip()
    data = None
    if url.startswith('/api/static/receipts/'):
        nombre = Path(urlparse(url).path).name
        destino = (RECEIPTS_DIR / nombre).resolve()
        if (nombre and destino.parent == RECEIPTS_DIR.resolve() and destino.is_file()
            and destino.stat().st_size <= MAX_LEGACY_RECEIPT_BYTES):
            data = destino.read_bytes()
    elif url.startswith('https://'):
        host = (urlparse(url).hostname or '').lower()
        if host in LEGACY_RECEIPT_HOSTS:
            try:
                async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
                    res = await client.get(url)
                    if res.status_code == 200 and 0 < len(res.content) <= MAX_LEGACY_RECEIPT_BYTES:
                        data = res.content
            except Exception as e:
                logger.warning(f"No se pudo recuperar comprobante legado {purchase_id}: {e}")

    if not data or len(data) > MAX_LEGACY_RECEIPT_BYTES:
        raise HTTPException(404, "Comprobante no disponible")
    mime = _mime_de_comprobante(data)
    if not mime:
        raise HTTPException(404, "Comprobante no disponible")

    # Migración perezosa: deja de depender de ImgBB o del disco efímero.
    try:
        await db.save_purchase_receipt(purchase_id, data, mime, clear_legacy_url=True)
    except Exception as e:
        logger.warning(f"No se pudo migrar comprobante {purchase_id}: {e}")
    return data, mime


@app.get("/api/admin/purchases/{purchase_id}/receipt")
async def get_purchase_receipt_image(
    purchase_id: int,
    thumbnail: bool = False,
    admin: dict = Depends(get_current_admin)
):
    """Entrega el comprobante con autenticación de administrador."""
    data, mime = await _cargar_comprobante_privado(purchase_id)
    if thumbnail:
        try:
            data = image_convert.miniatura_jpeg(data)
            mime = 'image/jpeg'
        except Exception as e:
            logger.warning(f"No se pudo generar miniatura de comprobante {purchase_id}: {e}")
    return Response(
        content=data,
        media_type=mime,
        headers={
            'Cache-Control': 'private, no-store',
            'X-Content-Type-Options': 'nosniff',
            'Content-Disposition': f'inline; filename="comprobante-{purchase_id}"',
        },
    )


class PurchaseRejectBody(BaseModel):
    reason: str
    otp: Optional[str] = None


class PurchaseApproveBody(BaseModel):
    otp: Optional[str] = None


@app.put("/api/admin/purchases/{purchase_id}/approve")
async def approve_purchase(purchase_id: int, body: PurchaseApproveBody, request: Request,
                           admin: dict = Depends(get_current_admin)):
    await _verificar_totp_obligatorio(admin, body.otp, request, "compra_aprobada")
    ok, msg, purchase = await db.approve_purchase(
        purchase_id, admin['id'], actor=admin, otp_proposito="compra_aprobada",
        **_ctx_auditoria(request),
    )
    if not ok:
        if "no encontrada" in msg.lower():
            raise HTTPException(404, msg)
        if "ya fue procesada" in msg.lower():
            raise HTTPException(409, "Esta solicitud ya fue aprobada o rechazada. Actualiza la lista.")
        if msg.startswith(("Días ilimitados inválidos", "El paquete", "El saldo del usuario")):
            # Datos del paquete incoherentes: no es un fallo del servidor, es
            # una solicitud que no se puede aprobar tal cual.
            raise HTTPException(422, msg)
        raise HTTPException(500, msg)

    # El aviso de aprobación es informativo: si el proveedor falla, la compra
    # y los créditos ya quedaron confirmados y no se revierten.
    if purchase and purchase.get('email'):
        if purchase.get('amount_soles') == 1 or purchase.get('plan_key') == 'cr_promo_1sol':
            from email_utils import send_promo_purchase_email
            asyncio.create_task(send_promo_purchase_email(
                to_email=purchase['email'],
                amount_soles=purchase.get('amount_soles', 1)
            ))
        else:
            asyncio.create_task(send_purchase_approved_email(
                to_email=purchase['email'],
                plan_name=purchase.get('plan_label', 'Paquete de Créditos'),
                is_premium=bool(purchase.get('is_premium_plan', False) or purchase.get('unlimited_days'))
            ))

    if purchase:
        es_ilimitado = bool(purchase.get('is_premium_plan') or purchase.get('unlimited_days'))
        await alerts.emit(db, "PAYMENT", {
            "user_id": purchase.get('user_id'), "user_email": purchase.get('email'),
            "plan": purchase.get('plan_label'),
            "amount": float(purchase.get('amount_soles') or 0), "currency": "PEN",
            "provider": purchase.get('payment_method') or "yape",
            "reference": f"compra-{purchase_id}",
            "credits_added": int(purchase.get('credits_to_assign') or 0),
            "result": "Pago aprobado y beneficio acreditado",
        }, event_id=f"payment_{purchase_id}")
        await alerts.emit(db, "CREDIT_CHANGE", {
            "user_id": purchase.get('user_id'), "user_email": purchase.get('email'),
            "credits_before": None,
            "credits_delta": int(purchase.get('credits_to_assign') or 0),
            "credits_after": None,
            "reason": f"Compra aprobada: {purchase.get('plan_label')}",
            "result": "Plan ilimitado activado" if es_ilimitado else "Créditos acreditados",
            "detail": f"Compra #{purchase_id}",
        }, event_id=f"purchase_credit_{purchase_id}")

    return {
        "ok": True,
        "message": msg,
        "purchase_id": purchase_id,
        "reviewed_by": admin.get('email'),
    }


@app.put("/api/admin/purchases/{purchase_id}/reject")
async def reject_purchase(purchase_id: int, body: PurchaseRejectBody, request: Request,
                          admin: dict = Depends(get_current_admin)):
    motivo = (body.reason or '').strip()
    if len(motivo) < 3:
        raise HTTPException(422, "Escribe un motivo de rechazo de al menos 3 caracteres.")
    await _verificar_totp_obligatorio(admin, body.otp, request, "compra_rechazada")
    ok, msg, purchase = await db.reject_purchase(
        purchase_id, admin['id'], motivo, actor=admin,
        otp_proposito="compra_rechazada", **_ctx_auditoria(request),
    )
    if not ok:
        if "no encontrada" in msg.lower():
            raise HTTPException(404, msg)
        if "ya fue procesada" in msg.lower():
            raise HTTPException(409, "Esta solicitud ya fue aprobada o rechazada. Actualiza la lista.")
        raise HTTPException(500, msg)

    # Se encola el correo al usuario, sin exponer el comprobante.
    if purchase and purchase.get('email'):
        await db.enqueue_email(
            event_key=f"purchase:{purchase_id}:rejected:user:{purchase['email']}",
            event_type='purchase_rejected',
            recipient=purchase['email'],
            payload={
                'to_email': purchase['email'],
                'plan_label': purchase.get('plan_label', 'Paquete'),
                'amount_soles': str(purchase.get('amount_soles', '0.00')),
                'reason': motivo,
            },
            purchase_id=purchase_id,
        )
        asyncio.create_task(process_email_outbox(db))

    return {
        "ok": True,
        "message": "Solicitud rechazada. El usuario fue notificado.",
        "reviewed_by": admin.get('email'),
    }


@app.put("/api/admin/purchases/{purchase_id}/process")
async def process_purchase(purchase_id: int, request: Request, admin: dict = Depends(get_current_admin)):
    ok = await db.set_purchase_processing(purchase_id, admin['id'])
    if not ok:
        raise HTTPException(500, "Error actualizando solicitud")
    await audit.registrar(
        db, audit.Accion.ADMIN_OPERACION, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"operacion": "compra_en_proceso", "compra_id": purchase_id},
    )
    return {"ok": True}


# ===================================================================== #
#  Credit Packages                                                      #
# ===================================================================== #

@app.get("/api/credit-packages")
async def get_public_credit_packages():
    """Devuelve los paquetes activos para mostrarlos en la tienda."""
    packages = await db.get_credit_packages(public_only=True)
    return packages

@app.get("/api/admin/credit-packages")
async def get_all_credit_packages(admin: dict = Depends(get_current_admin)):
    """Admin: devuelve todos los paquetes, activos o inactivos."""
    packages = await db.get_credit_packages(public_only=False)
    return packages

class CreditPackageUpdateBody(BaseModel):
    name: str
    price_soles: float
    credits: int
    is_premium: bool
    is_active: bool
    unlimited_days: Optional[int] = None
    otp: Optional[str] = None

@app.put("/api/admin/credit-packages/{package_id}")
async def update_credit_package_info(package_id: int, body: CreditPackageUpdateBody, request: Request,
                                     admin: dict = Depends(get_current_admin)):
    """Admin: actualiza la información o estado de un paquete de créditos."""
    # Validación de servidor: los valores llegan del panel, pero el servidor no
    # puede confiar en que el panel los valide. Antes se aceptaba price=0,
    # credits negativos, unlimited_days=0 o importes negativos, y esos valores
    # alimentaban la creación de compras (y su aprobación) sin más filtro.
    if not (body.name or '').strip():
        raise HTTPException(400, "El nombre del paquete es obligatorio")
    if body.price_soles is None or body.price_soles < 0:
        raise HTTPException(400, "El precio no puede ser negativo")
    if body.credits is None or body.credits < 0 or body.credits > MAX_CREDIT_GRANT:
        raise HTTPException(400, f"Los créditos deben estar entre 0 y {MAX_CREDIT_GRANT}")
    if body.is_premium:
        if body.unlimited_days is None or body.unlimited_days <= 0 or body.unlimited_days > MAX_UNLIMITED_DAYS:
            raise HTTPException(400, f"Un paquete ilimitado necesita entre 1 y {MAX_UNLIMITED_DAYS} días")
    elif body.is_active and body.credits <= 0:
        raise HTTPException(400, "Un paquete activo debe acreditar créditos")
    await _verificar_totp_obligatorio(admin, body.otp, request, "cambio_paquete_creditos")
    anterior = None
    try:
        paquetes = await db.get_credit_packages(public_only=False)
        for p in (paquetes or []):
            if int(p.get('id') or 0) == int(package_id):
                anterior = {k: (str(v) if hasattr(v, 'isoformat') else v) for k, v in p.items()}
                break
    except Exception:
        pass
    ok = await db.update_credit_package(
        package_id, 
        body.name, 
        body.price_soles, 
        body.credits, 
        body.is_premium, 
        body.is_active,
        body.unlimited_days
    )

    if not ok:
        raise HTTPException(500, "No se pudo actualizar el paquete o no hubo cambios")
    await audit.registrar(
        db, audit.Accion.CONFIG_CAMBIADA, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"clave": "paquete_creditos", "package_id": package_id,
                 "anterior": anterior,
                 "nuevo": {"name": body.name, "price_soles": body.price_soles,
                           "credits": body.credits, "is_premium": body.is_premium,
                           "is_active": body.is_active, "unlimited_days": body.unlimited_days},
                 "otp_verificado": True},
    )
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "change": f"Paquete de créditos: {body.name}",
        "reason": "Cambio de paquete/precio desde el panel",
        "result": f"S/ {body.price_soles} · {body.credits} créditos",
        "detail": f"Realizado por {admin.get('email')}",
    }, event_id=f"credit_package_{package_id}_{audit.id_peticion(request)}")
    return {"ok": True, "message": "Paquete actualizado correctamente"}


@app.post("/api/vehiculos/record")
async def generate_record_api(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    target = body_data.get("target")
    if not target: raise HTTPException(status_code=400, detail="Placa/DNI requerido")
    check_banned_dni(target)
    client_ip = ip_del_cliente(request)
    
    try:
        user_id = user['id']
        cost = await db.get_cost_for_option('record_vehicular')
        cost = cost if cost is not None else 1

        es_admin = user.get('role') == 'admin'
        es_ilimitado = bool(user.get('is_premium')) or bool(user.get('unlimited_until'))

        if not es_admin and not es_ilimitado:
            if user.get('credits', 0) < cost:
                raise HTTPException(status_code=402, detail="Créditos insuficientes")

        # NOTA: la consulta se cobra solo si el bot devuelve algo. Antes se
        # cobraba antes de consultar y el reembolso llamaba a un método
        # inexistente (refund_credits), así que un fallo dejaba al usuario sin
        # créditos y devolvía 500 en vez de 404.
        res = await bot_client.query_record(target)

        if not es_admin and not es_ilimitado:
            success = await db.deduct_credits(user_id, cost)
            if not success:
                raise HTTPException(status_code=402, detail="Error al descontar créditos")

        await api_log_search(request, user_id, target, 'record_vehicular')
        
        return {"data": res, "file_path": res.get("file_path")}

    except HTTPException:
        raise
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        # Los bots señalan "sin datos" con este prefijo en vez de SinResultadosError.
        if "UNKNOWN_RESPONSE" in str(e) or "No se encontraron datos" in str(e):
            raise HTTPException(status_code=404, detail="No se encontraron datos para la consulta.")
        raise internal_server_error(e)

# ─── Banners Endpoints ────────────────────────────────────────────────────────

# --- Vehiculos por placa -----------------------------------------------------

import re as _re

# Formato de placa peruana: 3 letras + 3 digitos (ABC123) o el formato antiguo
# con guion (C3M-695). Se acepta cualquier combinacion alfanumerica de 5-8
# caracteres con un guion opcional, para no rechazar placas especiales.
_PLACA_RE = _re.compile(r"^[A-Z0-9]{2,4}-?[A-Z0-9]{2,4}$")


def _normalizar_placa(valor: str) -> str:
    """Mayusculas y sin espacios. Conserva el guion si el usuario lo escribio."""
    return (valor or "").strip().upper().replace(" ", "")


async def _consulta_vehiculo(
    request: Request,
    body_data: dict,
    user: dict,
    *,
    opcion: str,
    metodo: str,
    etiqueta_log: str,
):
    """Logica comun de las consultas de vehiculo por placa."""
    placa = _normalizar_placa(body_data.get("target") or body_data.get("placa") or "")
    if not placa:
        raise HTTPException(status_code=400, detail="Placa requerida")
    # /tiveg exige el guion obligatorio (ABC-123). Las demás consultas
    # aceptan la placa sin guion (P2G636), así que solo se normaliza aquí.
    if opcion == "tiveg" and len(placa) == 6 and placa.isalnum():
        placa = _normalizar_placa_guion(placa)
    if not _PLACA_RE.match(placa):
        raise HTTPException(
            status_code=400,
            detail=f"La placa '{placa}' no parece valida. Ejemplo: ABC123 o C3M-695.",
        )

    try:
        user_id = user["id"]
        cost = await db.get_cost_for_option(opcion)
        cost = cost if cost is not None else 1

        es_admin = user.get("role") == "admin"
        es_ilimitado = bool(user.get("is_premium")) or bool(user.get("unlimited_until"))
        if not es_admin and not es_ilimitado:
            if user.get("credits", 0) < cost:
                raise HTTPException(status_code=402, detail="Creditos insuficientes")

        res = await getattr(bot_client, metodo)(placa)

        # Se cobra solo si el bot devolvio algo util. _bitx() entrega los
        # campos planos (placa, partida, sede...), sin clave "data".
        tiene_campos = any(
            k not in ("raw_text", "file_path", "file_paths", "image_paths")
            and not k.startswith("_")
            and v
            for k, v in res.items()
        )
        if not tiene_campos and not res.get("file_path") and not res.get("file_paths"):
            raise SinResultadosError(
                f"No se encontraron datos para la placa {placa}. Verifica el numero."
            )

        if not es_admin and not es_ilimitado:
            await db.deduct_credits(user_id, cost)

        await api_log_search(request, user_id, placa, etiqueta_log)

        paths = res.get("file_paths") or ([res["file_path"]] if res.get("file_path") else [])
        return {
            "status": "success",
            "message": "Consulta realizada correctamente",
            "file_path": res.get("file_path"),
            "file_paths": paths,
            "data": {k: v for k, v in res.items() if not k.startswith("_")},
        }

    except HTTPException:
        raise
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        if "UNKNOWN_RESPONSE" in str(e) or "No se encontraron datos" in str(e):
            raise HTTPException(status_code=404, detail="No se encontraron datos para esa placa.")
        logger.error(f"Error {etiqueta_log}: {e}")
        raise internal_server_error(e)


@app.post("/api/vehiculos/placa")
async def consulta_vehiculo_placa(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Datos registrales del vehiculo (SUNARP) - /implaca"""
    return await _consulta_vehiculo(request, body_data, user,
        opcion="vehiculo_placa", metodo="query_vehiculo_placa", etiqueta_log="vehiculo_placa")


@app.post("/api/vehiculos/soat")
async def consulta_soat(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Certificado SOAT del vehiculo - /soatpdf"""
    return await _consulta_vehiculo(request, body_data, user,
        opcion="soat", metodo="query_soat", etiqueta_log="vehiculo_soat")


@app.post("/api/vehiculos/revitec")
async def consulta_revitec(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Revision tecnica del vehiculo - /revitecpdf"""
    return await _consulta_vehiculo(request, body_data, user,
        opcion="revitec", metodo="query_revitec", etiqueta_log="vehiculo_revitec")


@app.post("/api/vehiculos/tiveg")
async def consulta_tiveg(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """TIVE: tarjeta de identificacion vehicular - /tiveg"""
    return await _consulta_vehiculo(request, body_data, user,
        opcion="tiveg", metodo="query_tiveg", etiqueta_log="vehiculo_tiveg")


# --- Actas (RENIEC) ----------------------------------------------------------

import datetime as _dt

# El bot exige la fecha en DD-MM-AAAA. Se valida aquí para dar un error claro
# en vez de dejar que el bot responda con su plantilla de "formato válido".
_FECHA_ACTA_RE = _re.compile(r"^\d{2}-\d{2}-\d{4}$")


def _validar_dni8(valor: str, campo: str = "DNI") -> str:
    limpio = (valor or "").strip()
    if not limpio.isdigit() or len(limpio) != 8:
        raise HTTPException(400, detail=f"El {campo} debe tener 8 dígitos")
    return limpio


def _validar_fecha_acta(valor: str) -> str:
    limpia = (valor or "").strip()
    if not _FECHA_ACTA_RE.match(limpia):
        raise HTTPException(
            400,
            detail="La fecha debe ir en formato DD-MM-AAAA. Ejemplo: 15-05-2026",
        )
    # Comprobar que la fecha existe de verdad (evita 31-02-2026).
    dia, mes, anio = (int(x) for x in limpia.split("-"))
    try:
        _dt.date(anio, mes, dia)
    except ValueError:
        raise HTTPException(400, detail=f"La fecha {limpia} no existe en el calendario.")
    return limpia


async def _consulta_acta(
    request: Request,
    body_data: dict,
    user: dict,
    *,
    opcion: str,
    etiqueta_log: str,
    enviar,
):
    """
    Lógica común de las actas.

    `enviar` es una corrutina que recibe los argumentos ya validados y llama al
    bot. Se pasa como lambda para no repetir el cobro y el registro.
    """
    try:
        user_id = user["id"]
        cost = await db.get_cost_for_option(opcion)
        cost = cost if cost is not None else 1

        es_admin = user.get("role") == "admin"
        es_ilimitado = bool(user.get("is_premium")) or bool(user.get("unlimited_until"))
        if not es_admin and not es_ilimitado:
            if user.get("credits", 0) < cost:
                raise HTTPException(status_code=402, detail="Créditos insuficientes")

        datos = await enviar()

        paths = datos.get("file_paths") or ([datos["file_path"]] if datos.get("file_path") else [])
        if not paths:
            raise HTTPException(
                status_code=404,
                detail="El bot no devolvió el acta. Verifica los datos e inténtalo de nuevo.",
            )

        if not es_admin and not es_ilimitado:
            await db.deduct_credits(user_id, cost)

        await api_log_search(request, user_id, body_data.get("dni", ""), etiqueta_log)

        return {
            "status": "success",
            "message": "Acta generada correctamente",
            "file_path": datos.get("file_path"),
            "file_paths": paths,
            "data": {k: v for k, v in datos.items() if not k.startswith("_")},
        }

    except HTTPException:
        raise
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error {etiqueta_log}: {e}")
        raise internal_server_error(e)


@app.post("/api/actas/nacimiento")
async def acta_nacimiento(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Acta de nacimiento — /actana <dni>"""
    dni = _validar_dni8(body_data.get("dni") or body_data.get("target"))
    check_banned_dni(dni)
    return await _consulta_acta(
        request, {**body_data, "dni": dni}, user,
        opcion="acta_nacimiento",
        etiqueta_log="acta_nacimiento",
        enviar=lambda: bot_client.query_acta_nacimiento(dni),
    )


@app.post("/api/actas/defuncion")
async def acta_defuncion(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Acta de defunción — /actdef <dni> <DD-MM-AAAA>"""
    dni = _validar_dni8(body_data.get("dni") or body_data.get("target"))
    check_banned_dni(dni)
    fecha = _validar_fecha_acta(body_data.get("fecha"))
    return await _consulta_acta(
        request, {**body_data, "dni": dni}, user,
        opcion="acta_defuncion",
        etiqueta_log="acta_defuncion",
        enviar=lambda: bot_client.query_acta_defuncion(dni, fecha),
    )


@app.post("/api/actas/matrimonio")
async def acta_matrimonio(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Acta de matrimonio — /actmat <dni_ella> <dni_el> <DD-MM-AAAA>"""
    dni_ella = _validar_dni8(
        body_data.get("dni_ella") or body_data.get("dni") or body_data.get("target"),
        "DNI de ella",
    )
    dni_el = _validar_dni8(
        body_data.get("dni_el") or body_data.get("conyuge"),
        "DNI de él",
    )
    if dni_ella == dni_el:
        raise HTTPException(400, detail="Los DNI de los cónyuges no pueden ser iguales.")
    # Se bloquea si CUALQUIERA de los dos documentos está vetado.
    check_banned_dni(dni_ella)
    check_banned_dni(dni_el)
    fecha = _validar_fecha_acta(body_data.get("fecha"))

    return await _consulta_acta(
        request, {**body_data, "dni": dni_ella}, user,
        opcion="acta_matrimonio",
        etiqueta_log="acta_matrimonio",
        enviar=lambda: bot_client.query_acta_matrimonio(dni_ella, dni_el, fecha),
    )


# --- SUNAT (RUC) -------------------------------------------------------------

# RUC peruano: 11 dígitos. Empieza por 10 (persona natural), 15, 17, 20 (empresa).
_RUC_RE = _re.compile(r"^\d{11}$")


def _validar_ruc(valor: str) -> str:
    limpio = _re.sub(r"[\s-]", "", str(valor or ""))
    if not _RUC_RE.match(limpio):
        raise HTTPException(
            400,
            detail="El RUC debe tener 11 dígitos. Ejemplo: 20467534026",
        )
    if limpio[0] not in "12456789":
        raise HTTPException(400, detail="El RUC no empieza con un dígito válido.")
    return limpio


async def _consulta_sunat(
    request: Request,
    body_data: dict,
    user: dict,
    *,
    opcion: str,
    etiqueta_log: str,
    enviar,
    mensaje: str = "Consulta SUNAT realizada correctamente",
):
    """Lógica común de SUNAT y Estudios: cobra solo si hay resultado."""
    try:
        user_id = user["id"]
        cost = await db.get_cost_for_option(opcion)
        cost = cost if cost is not None else 1

        es_admin = user.get("role") == "admin"
        es_ilimitado = bool(user.get("is_premium")) or bool(user.get("unlimited_until"))
        if not es_admin and not es_ilimitado:
            if user.get("credits", 0) < cost:
                raise HTTPException(
                    402,
                    detail=f"Créditos insuficientes: necesitas {cost} y tienes {user.get('credits', 0)}.",
                )

        datos = await enviar()

        paths = datos.get("file_paths") or ([datos["file_path"]] if datos.get("file_path") else [])
        tiene_datos = any(
            k not in ("raw_text", "file_path", "file_paths", "image_paths")
            and not k.startswith("_")
            and v
            for k, v in datos.items()
        )
        if not tiene_datos and not paths:
            raise SinResultadosError(
                "No se encontraron datos en SUNAT para esa consulta."
            )

        if not es_admin and not es_ilimitado:
            await db.deduct_credits(user_id, cost)

        await api_log_search(request, user_id, body_data.get("dni") or body_data.get("ruc") or "", etiqueta_log)

        return {
            "status": "success",
            "message": mensaje,
            "file_path": datos.get("file_path"),
            "file_paths": paths,
            "data": {k: v for k, v in datos.items() if not k.startswith("_")},
        }

    except HTTPException:
        raise
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error {etiqueta_log}: {e}")
        raise internal_server_error(e)


@app.post("/api/sunat/ruc-por-dni")
async def sunat_ruc_por_dni(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """RUC 10 asociado a un DNI — /rucdni"""
    dni = _validar_dni8(body_data.get("dni") or body_data.get("target"))
    check_banned_dni(dni)
    return await _consulta_sunat(
        request, {**body_data, "dni": dni}, user,
        opcion="ruc_por_dni",
        etiqueta_log="sunat_ruc_dni",
        enviar=lambda: bot_client.query_ruc_por_dni(dni),
    )


@app.post("/api/sunat/razon-social")
async def sunat_razon_social(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """
    Busca RUC por nombre de empresa — /rucsocial

    El bot es irregular con esta consulta: con nombres como SAGA FALABELLA o
    INTERBANK devuelve varias empresas, pero con otros responde un error
    interno. Se mantiene publicada porque funciona en la mayoría de casos.
    """
    razon = (body_data.get("razon_social") or body_data.get("target") or "").strip()
    if len(razon) < 3:
        raise HTTPException(400, detail="Escribe al menos 3 letras de la razón social.")
    # Solo letras, números, puntos y espacios: evita comandos inyectados.
    if not _re.match(r"^[A-Za-zÁÉÍÓÚÑáéíóúñ0-9.&\- ]+$", razon):
        raise HTTPException(
            400,
            detail="La razón social solo puede tener letras, números, puntos y guiones.",
        )

    return await _consulta_sunat(
        request, {**body_data, "razon_social": razon}, user,
        opcion="ruc_razon_social",
        etiqueta_log="sunat_razon_social",
        enviar=lambda: bot_client.query_ruc_razon_social(razon),
    )


@app.post("/api/sunat/pdf")
async def sunat_pdf(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Ficha RUC en PDF — /sunatpdf"""
    ruc = _validar_ruc(body_data.get("ruc") or body_data.get("target"))
    return await _consulta_sunat(
        request, {**body_data, "ruc": ruc}, user,
        opcion="sunat_pdf",
        etiqueta_log="sunat_pdf",
        enviar=lambda: bot_client.query_sunat_pdf(ruc),
    )


# --- Propiedades (SUNARP) ----------------------------------------------------

# El bot /tarjpro exige el guion obligatorio (ABC-123). Para /bol admite
# ambos formatos. Se normaliza según el tipo de consulta.
_PLACA_GUION_RE = _re.compile(r"^[A-Z0-9]{3}-[A-Z0-9]{3}$")


def _normalizar_placa_guion(valor: str) -> str:
    """Fuerza el formato con guion: ABC123 → ABC-123."""
    limpio = _re.sub(r"[^A-Z0-9]", "", str(valor or "").upper())
    if len(limpio) == 6:
        return f"{limpio[:3]}-{limpio[3:]}"
    return str(valor or "").strip().upper()


async def _consulta_propiedad(
    request: Request,
    body_data: dict,
    user: dict,
    *,
    opcion: str,
    etiqueta_log: str,
    enviar,
):
    """Lógica común de las consultas SUNARP de propiedades."""
    try:
        user_id = user["id"]
        cost = await db.get_cost_for_option(opcion)
        cost = cost if cost is not None else 1

        es_admin = user.get("role") == "admin"
        es_ilimitado = bool(user.get("is_premium")) or bool(user.get("unlimited_until"))
        if not es_admin and not es_ilimitado:
            if user.get("credits", 0) < cost:
                raise HTTPException(
                    402,
                    detail=f"Créditos insuficientes: necesitas {cost} y tienes {user.get('credits', 0)}.",
                )

        datos = await enviar()

        paths = datos.get("file_paths") or ([datos["file_path"]] if datos.get("file_path") else [])
        # /tarjpro devuelve las imágenes en image_paths, no en file_paths.
        fotos = datos.get("image_paths") or []
        todos = list(paths) + [f for f in fotos if f not in paths]

        tiene_datos = any(
            k not in ("raw_text", "file_path", "file_paths", "image_paths")
            and not k.startswith("_")
            and v
            for k, v in datos.items()
        )
        if not tiene_datos and not todos:
            raise SinResultadosError("No se encontraron datos en SUNARP para esa consulta.")

        if not es_admin and not es_ilimitado:
            await db.deduct_credits(user_id, cost)

        objetivo = body_data.get("placa") or body_data.get("dni") or ""
        await api_log_search(request, user_id, objetivo, etiqueta_log)

        return {
            "status": "success",
            "message": "Consulta realizada correctamente",
            "file_path": todos[0] if todos else datos.get("file_path"),
            "file_paths": todos,
            "data": {k: v for k, v in datos.items() if not k.startswith("_")},
        }

    except HTTPException:
        raise
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error {etiqueta_log}: {e}")
        raise internal_server_error(e)


@app.post("/api/propiedades/boleta")
async def propiedad_boleta(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Boleta informativa SUNARP — /bol (PDF)"""
    placa = _normalizar_placa(str(body_data.get("placa") or body_data.get("target") or ""))
    if not _PLACA_RE.match(placa.replace("-", "")):
        raise HTTPException(400, detail=f"La placa '{placa}' no parece válida. Ejemplo: ABC123")

    return await _consulta_propiedad(
        request, {**body_data, "placa": placa}, user,
        opcion="boleta_informativa",
        etiqueta_log="propiedad_boleta",
        enviar=lambda: bot_client.query_boleta_informativa(placa),
    )


@app.post("/api/propiedades/tarjeta")
async def propiedad_tarjeta(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Tarjeta de propiedad — /tarjpro (frontal y trasera en imagen)"""
    # El bot exige el guion: ABC123 se convierte en ABC-123.
    placa = _normalizar_placa_guion(body_data.get("placa") or body_data.get("target") or "")
    if not _PLACA_GUION_RE.match(placa):
        raise HTTPException(
            400,
            detail=f"La placa '{placa}' no es válida. Debe ser de 6 caracteres. Ejemplo: ABC-123",
        )

    return await _consulta_propiedad(
        request, {**body_data, "placa": placa}, user,
        opcion="tarjeta_propiedad",
        etiqueta_log="propiedad_tarjeta",
        enviar=lambda: bot_client.query_tarjeta_propiedad(placa),
    )


@app.post("/api/propiedades/pdf")
async def propiedad_pdf(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Propiedades registradas de una persona — /propdf (PDF)"""
    dni = _validar_dni8(body_data.get("dni") or body_data.get("target"))
    check_banned_dni(dni)

    return await _consulta_propiedad(
        request, {**body_data, "dni": dni}, user,
        opcion="propiedades_pdf",
        etiqueta_log="propiedades_pdf",
        enviar=lambda: bot_client.query_propiedades_pdf(dni),
    )


# --- Recetas medicas ---------------------------------------------------------

# Cada receta usa un comando con distinto numero de campos separados por "|":
#   /ressalud Nombre|DNI|Edad|Medicamentos
#   /rminsa   Nombre|DNI|Edad|Medicamentos
#   /rlaluz   Nombre|DNI|Edad|Provincia|Diagnostico|Medicamentos
# El bot rechaza el comando si falta algun campo, asi que se validan aqui para
# dar un error claro en vez de la plantilla de "formato valido" del bot.

_RECETA_TEXTO_RE = _re.compile(r"^[^|]{2,80}$")


def _campo_receta(valor: str, nombre: str, *, maximo: int = 80) -> str:
    """Valida un campo de texto de la receta (nombre, medicamentos...)."""
    limpio = " ".join(str(valor or "").split())
    if not limpio:
        raise HTTPException(400, detail=f"Falta el campo: {nombre}.")
    if len(limpio) > maximo:
        raise HTTPException(400, detail=f"El campo {nombre} es demasiado largo (máx. {maximo}).")
    # El pipe es el separador del bot: no puede ir dentro de un campo.
    if "|" in limpio:
        raise HTTPException(400, detail=f"El campo {nombre} no puede contener «|».")
    return limpio


def _campo_edad(valor: str) -> str:
    limpio = str(valor or "").strip()
    if not limpio.isdigit():
        raise HTTPException(400, detail="La edad debe ser un número.")
    edad = int(limpio)
    if edad < 0 or edad > 120:
        raise HTTPException(400, detail="La edad debe estar entre 0 y 120 años.")
    return str(edad)


async def _consulta_receta(
    request: Request,
    user: dict,
    *,
    opcion: str,
    etiqueta_log: str,
    objetivo: str,
    enviar,
    mensaje: str = "Receta generada correctamente",
    sin_dato: str = "El bot no devolvió la receta. Revisa los datos.",
):
    """Cobro y registro comunes de las recetas."""
    try:
        user_id = user["id"]
        cost = await db.get_cost_for_option(opcion)
        cost = cost if cost is not None else 1

        es_admin = user.get("role") == "admin"
        es_ilimitado = bool(user.get("is_premium")) or bool(user.get("unlimited_until"))
        if not es_admin and not es_ilimitado:
            if user.get("credits", 0) < cost:
                raise HTTPException(
                    402,
                    detail=f"Créditos insuficientes: necesitas {cost} y tienes {user.get('credits', 0)}.",
                )

        datos = await enviar()

        paths = datos.get("file_paths") or ([datos["file_path"]] if datos.get("file_path") else [])
        if not paths:
            raise SinResultadosError(sin_dato)

        if not es_admin and not es_ilimitado:
            await db.deduct_credits(user_id, cost)

        await api_log_search(request, user_id, objetivo, etiqueta_log)

        return {
            "status": "success",
            "message": mensaje,
            "file_path": datos.get("file_path"),
            "file_paths": paths,
            "data": {k: v for k, v in datos.items() if not k.startswith("_")},
        }

    except HTTPException:
        raise
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error {etiqueta_log}: {e}")
        raise internal_server_error(e)


@app.post("/api/recetas/essalud")
async def receta_essalud(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Receta EsSalud — /ressalud Nombre|DNI|Edad|Medicamentos"""
    nombre = _campo_receta(body_data.get("nombre"), "nombre del paciente")
    dni = _validar_dni8(body_data.get("dni"))
    check_banned_dni(dni)
    edad = _campo_edad(body_data.get("edad"))
    medicamentos = _campo_receta(body_data.get("medicamentos"), "medicamentos", maximo=200)

    return await _consulta_receta(
        request, user,
        opcion="receta_essalud",
        etiqueta_log="receta_essalud",
        objetivo=dni,
        enviar=lambda: bot_client.query_receta_essalud(nombre, dni, edad, medicamentos),
    )


@app.post("/api/recetas/minsa")
async def receta_minsa(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Receta MINSA — /rminsa Nombre|DNI|Edad|Medicamentos"""
    nombre = _campo_receta(body_data.get("nombre"), "nombre del paciente")
    dni = _validar_dni8(body_data.get("dni"))
    check_banned_dni(dni)
    edad = _campo_edad(body_data.get("edad"))
    medicamentos = _campo_receta(body_data.get("medicamentos"), "medicamentos", maximo=200)

    return await _consulta_receta(
        request, user,
        opcion="receta_minsa",
        etiqueta_log="receta_minsa",
        objetivo=dni,
        enviar=lambda: bot_client.query_receta_minsa(nombre, dni, edad, medicamentos),
    )


@app.post("/api/recetas/laluz")
async def receta_laluz(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Receta La Luz — /rlaluz Nombre|DNI|Edad|Provincia|Diagnóstico|Medicamentos"""
    nombre = _campo_receta(body_data.get("nombre"), "nombre del paciente")
    dni = _validar_dni8(body_data.get("dni"))
    check_banned_dni(dni)
    edad = _campo_edad(body_data.get("edad"))
    provincia = _campo_receta(body_data.get("provincia"), "provincia")
    diagnostico = _campo_receta(body_data.get("diagnostico"), "diagnóstico", maximo=200)
    medicamentos = _campo_receta(body_data.get("medicamentos"), "medicamentos", maximo=200)

    return await _consulta_receta(
        request, user,
        opcion="receta_laluz",
        etiqueta_log="receta_laluz",
        objetivo=dni,
        enviar=lambda: bot_client.query_receta_laluz(
            nombre, dni, edad, provincia, diagnostico, medicamentos,
        ),
    )


# --- Descansos medicos -------------------------------------------------------
# Formatos que acepta el bot (los tres separan los campos con «|»):
#   /dessalud Hospital|Nombre|DNI|Motivo|Inicio|Fin      (fechas DD-MM-AAAA)
#   /dminsa   Hospital|Nombre|DNI|Motivo|Inicio|Fin      (fechas DD-MM-AAAA)
#   /dlaluz   Nombre|DNI|Provincia|Diagnostico|Especialidad|Dias|Fecha|Hora
# Las fechas se validan aquí: si van mal, el bot responde con su plantilla de
# ejemplo en vez del documento.

_FECHA_DMA = _re.compile(r"^\d{2}-\d{2}-\d{4}$")
_FECHA_ISO = _re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _campo_fecha(valor, nombre: str, *, iso: bool = False):
    """Valida una fecha y devuelve (texto para el bot, date)."""
    limpio = str(valor or "").strip()
    try:
        if _FECHA_DMA.match(limpio):
            fecha = _dt.datetime.strptime(limpio, "%d-%m-%Y").date()
        elif _FECHA_ISO.match(limpio):
            fecha = _dt.datetime.strptime(limpio, "%Y-%m-%d").date()
        else:
            raise ValueError
    except ValueError:
        raise HTTPException(
            400,
            detail=f"La fecha {nombre} debe tener el formato DD-MM-AAAA.",
        )
    # El bot espera DD-MM-AAAA salvo en La Luz, que también acepta ISO.
    return (fecha.strftime("%Y-%m-%d") if iso else fecha.strftime("%d-%m-%Y")), fecha


def _campo_hora(valor) -> str:
    limpio = str(valor or "").strip()
    if not _re.match(r"^([01]\d|2[0-3]):[0-5]\d$", limpio):
        raise HTTPException(400, detail="La hora debe tener el formato HH:MM (24 horas).")
    return limpio


def _campo_dias(valor, *, maximo: int = 365) -> str:
    limpio = str(valor or "").strip()
    if not limpio.isdigit():
        raise HTTPException(400, detail="Los días de descanso deben ser un número.")
    dias = int(limpio)
    if dias < 1 or dias > maximo:
        raise HTTPException(400, detail=f"Los días de descanso deben estar entre 1 y {maximo}.")
    return str(dias)


@app.post("/api/descansos/essalud")
async def descanso_essalud(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Descanso EsSalud — /dessalud Hospital|Nombre|DNI|Motivo|Inicio|Fin"""
    hospital = _campo_receta(body_data.get("hospital"), "hospital")
    nombre = _campo_receta(body_data.get("nombre"), "nombre del paciente")
    dni = _validar_dni8(body_data.get("dni"))
    check_banned_dni(dni)
    motivo = _campo_receta(body_data.get("motivo"), "motivo", maximo=120)
    inicio, fecha_inicio = _campo_fecha(body_data.get("inicio"), "de inicio")
    fin, fecha_fin = _campo_fecha(body_data.get("fin"), "de fin")
    if fecha_fin < fecha_inicio:
        raise HTTPException(400, detail="La fecha de fin no puede ser anterior a la de inicio.")

    return await _consulta_receta(
        request, user,
        opcion="descanso_essalud",
        etiqueta_log="descanso_essalud",
        objetivo=dni,
        enviar=lambda: bot_client.query_descanso_essalud(hospital, nombre, dni, motivo, inicio, fin),
        mensaje="Descanso médico EsSalud generado correctamente",
        sin_dato="El bot no devolvió el descanso médico. Revisa los datos.",
    )


@app.post("/api/descansos/minsa")
async def descanso_minsa(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Descanso MINSA — /dminsa Hospital|Nombre|DNI|Motivo|Inicio|Fin"""
    hospital = _campo_receta(body_data.get("hospital"), "hospital")
    nombre = _campo_receta(body_data.get("nombre"), "nombre del paciente")
    dni = _validar_dni8(body_data.get("dni"))
    check_banned_dni(dni)
    motivo = _campo_receta(body_data.get("motivo"), "motivo", maximo=120)
    inicio, fecha_inicio = _campo_fecha(body_data.get("inicio"), "de inicio")
    fin, fecha_fin = _campo_fecha(body_data.get("fin"), "de fin")
    if fecha_fin < fecha_inicio:
        raise HTTPException(400, detail="La fecha de fin no puede ser anterior a la de inicio.")

    return await _consulta_receta(
        request, user,
        opcion="descanso_minsa",
        etiqueta_log="descanso_minsa",
        objetivo=dni,
        enviar=lambda: bot_client.query_descanso_minsa(hospital, nombre, dni, motivo, inicio, fin),
        mensaje="Descanso médico MINSA generado correctamente",
        sin_dato="El bot no devolvió el descanso médico. Revisa los datos.",
    )


@app.post("/api/descansos/laluz")
async def descanso_laluz(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Descanso La Luz — /dlaluz Nombre|DNI|Provincia|Diagnostico|Especialidad|Dias|Fecha|Hora"""
    nombre = _campo_receta(body_data.get("nombre"), "nombre del paciente")
    dni = _validar_dni8(body_data.get("dni"))
    check_banned_dni(dni)
    provincia = _campo_receta(body_data.get("provincia"), "provincia")
    diagnostico = _campo_receta(body_data.get("diagnostico"), "diagnóstico", maximo=200)
    especialidad = _campo_receta(body_data.get("especialidad"), "especialidad")
    dias = _campo_dias(body_data.get("dias"))
    fecha, _ = _campo_fecha(body_data.get("fecha"), "de atención", iso=True)
    hora = _campo_hora(body_data.get("hora"))

    return await _consulta_receta(
        request, user,
        opcion="descanso_laluz",
        etiqueta_log="descanso_laluz",
        objetivo=dni,
        enviar=lambda: bot_client.query_descanso_laluz(
            nombre, dni, provincia, diagnostico, especialidad, dias, fecha, hora,
        ),
        mensaje="Descanso médico La Luz generado correctamente",
        sin_dato="El bot no devolvió el descanso médico. Revisa los datos.",
    )


# --- PAGOS REALES (vouchers) ------------------------------------------------

# El bot devuelve los vouchers como imagen HD (no PDF). Algunos comandos
# responden con un PNG y otros con JPG, así que se aceptan ambos.
_VOUCHER_MONTO_RE = _re.compile(r"^\d{1,4}([.,]\d{1,2})?$")
# Tipos de operación que acepta el bot. Yape y Plin se usan tanto en los
# comandos de billetera como en el campo "tipo" de los bancos.
_VOUCHER_TIPOS = {"YAPE", "PLIN", "SIP", "BIM", "DALE"}


def _voucher_monto(valor) -> str:
    """
    Normaliza el monto a «1234.56».

    El bot espera punto decimal y sin separador de miles. Se acepta coma
    porque en Perú se escribe «20,50», y un monto con coma llegaba tal cual al
    comando y el bot lo rechazaba.
    """
    limpio = str(valor or "").strip().replace(",", ".")
    limpio = limpio.replace("S/", "").replace("s/", "").strip()
    if not _VOUCHER_MONTO_RE.match(limpio):
        raise HTTPException(
            400,
            detail="El monto no es válido. Escribe solo números, por ejemplo: 20.00",
        )
    numero = float(limpio)
    if numero <= 0:
        raise HTTPException(400, detail="El monto debe ser mayor que cero.")
    if numero > 9999:
        raise HTTPException(400, detail="El monto no puede superar los 9999.")
    return f"{numero:.2f}"


def _voucher_numero(valor) -> str:
    """
    Número de celular o código de operación.

    Yape y Plin usan 9 dígitos, pero en BCP/Interbank/Scotiabank el mismo
    campo es el código de la operación (3-15 dígitos), así que no se exige
    longitud de celular.
    """
    limpio = _re.sub(r"[\s-]", "", str(valor or ""))
    if not limpio.isdigit() or not (3 <= len(limpio) <= 15):
        raise HTTPException(
            400,
            detail="El número debe tener entre 3 y 15 dígitos, sin espacios ni guiones.",
        )
    return limpio


def _voucher_tipo(valor) -> str:
    """Tipo de operación (Yape, Plin, Sip, Bim, Dale)."""
    limpio = str(valor or "").strip().upper()
    if limpio not in _VOUCHER_TIPOS:
        raise HTTPException(
            400,
            detail="El tipo de operación no es válido. Elige Yape, Plin, Sip, Bim o Dale.",
        )
    return limpio


def _voucher_opcion(valor) -> str:
    """Opción 1-5 que piden /agora y /sipe."""
    limpio = str(valor or "").strip()
    if not limpio.isdigit() or not (1 <= int(limpio) <= 5):
        raise HTTPException(400, detail="La opción debe ser un número del 1 al 5.")
    return str(int(limpio))


async def _consulta_voucher(
    request: Request,
    user: dict,
    *,
    opcion: str,
    etiqueta_log: str,
    objetivo: str,
    enviar,
):
    """
    Cobro y registro comunes de los vouchers.

    A diferencia de las recetas, aquí el resultado es una IMAGEN: si el bot no
    devuelve ninguna foto no se cobra, porque no hay comprobante que entregar.
    """
    try:
        user_id = user["id"]
        cost = await db.get_cost_for_option(opcion)
        cost = cost if cost is not None else 1

        es_admin = user.get("role") == "admin"
        es_ilimitado = bool(user.get("is_premium")) or bool(user.get("unlimited_until"))
        if not es_admin and not es_ilimitado:
            if user.get("credits", 0) < cost:
                raise HTTPException(
                    402,
                    detail=f"Créditos insuficientes: necesitas {cost} y tienes {user.get('credits', 0)}.",
                )

        datos = await enviar()

        paths = datos.get("image_paths") or []
        if not paths:
            # Algunos comandos devuelven el voucher como documento PDF.
            paths = datos.get("file_paths") or (
                [datos["file_path"]] if datos.get("file_path") else []
            )
        if not paths:
            raise SinResultadosError(
                "El bot no devolvió el voucher. Revisa los datos e inténtalo de nuevo."
            )

        if not es_admin and not es_ilimitado:
            await db.deduct_credits(user_id, cost)

        await api_log_search(request, user_id, objetivo, etiqueta_log)

        return {
            "status": "success",
            "message": "Voucher generado correctamente",
            "file_path": paths[0],
            "file_paths": paths,
            "image_paths": datos.get("image_paths") or [],
            "data": {k: v for k, v in datos.items() if not k.startswith("_")},
        }

    except HTTPException:
        raise
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error {etiqueta_log}: {e}")
        raise internal_server_error(e)


def _voucher_nombre(valor, campo: str = "nombre") -> str:
    """Nombre del titular. Sin pipes: es el separador del comando."""
    return _campo_receta(valor, campo, maximo=80)


@app.post("/api/pagos/yape")
async def voucher_yape(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Voucher Yape — /yape Nombre | Número | Yape|Plin | Monto"""
    nombre = _voucher_nombre(body_data.get("nombre"))
    numero = _voucher_numero(body_data.get("numero"))
    tipo = _voucher_tipo(body_data.get("tipo") or "YAPE")
    monto = _voucher_monto(body_data.get("monto"))

    return await _consulta_voucher(
        request, user,
        opcion="voucher_yape",
        etiqueta_log="voucher_yape",
        objetivo=monto,
        enviar=lambda: bot_client.query_voucher_yape(nombre, numero, tipo, monto),
    )


@app.post("/api/pagos/plin")
async def voucher_plin(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Voucher Plin — /plin Nombre | Número | Yape|Plin | Monto"""
    nombre = _voucher_nombre(body_data.get("nombre"))
    numero = _voucher_numero(body_data.get("numero"))
    tipo = _voucher_tipo(body_data.get("tipo") or "PLIN")
    monto = _voucher_monto(body_data.get("monto"))

    return await _consulta_voucher(
        request, user,
        opcion="voucher_plin",
        etiqueta_log="voucher_plin",
        objetivo=monto,
        enviar=lambda: bot_client.query_voucher_plin(nombre, numero, tipo, monto),
    )


@app.post("/api/pagos/bcp")
async def voucher_bcp(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Voucher BCP — /bcp Monto | Nombres | Apellidos | Número | Tipo"""
    monto = _voucher_monto(body_data.get("monto"))
    nombres = _voucher_nombre(body_data.get("nombres"), "nombres")
    apellidos = _voucher_nombre(body_data.get("apellidos"), "apellidos")
    numero = _voucher_numero(body_data.get("numero"))
    tipo = _voucher_tipo(body_data.get("tipo") or "YAPE")

    return await _consulta_voucher(
        request, user,
        opcion="voucher_bcp",
        etiqueta_log="voucher_bcp",
        objetivo=monto,
        enviar=lambda: bot_client.query_voucher_bcp(monto, nombres, apellidos, numero, tipo),
    )


@app.post("/api/pagos/interbank")
async def voucher_interbank(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Voucher Interbank — /ibk Monto | Nombre completo | Número | Tipo"""
    monto = _voucher_monto(body_data.get("monto"))
    nombre = _voucher_nombre(body_data.get("nombre"))
    numero = _voucher_numero(body_data.get("numero"))
    tipo = _voucher_tipo(body_data.get("tipo") or "YAPE")

    return await _consulta_voucher(
        request, user,
        opcion="voucher_ibk",
        etiqueta_log="voucher_ibk",
        objetivo=monto,
        enviar=lambda: bot_client.query_voucher_ibk(monto, nombre, numero, tipo),
    )


@app.post("/api/pagos/scotiabank")
async def voucher_scotiabank(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Voucher Scotiabank — /sco Monto | Nombre completo | Número | Tipo"""
    monto = _voucher_monto(body_data.get("monto"))
    nombre = _voucher_nombre(body_data.get("nombre"))
    numero = _voucher_numero(body_data.get("numero"))
    tipo = _voucher_tipo(body_data.get("tipo") or "YAPE")

    return await _consulta_voucher(
        request, user,
        opcion="voucher_sco",
        etiqueta_log="voucher_sco",
        objetivo=monto,
        enviar=lambda: bot_client.query_voucher_sco(monto, nombre, numero, tipo),
    )


@app.post("/api/pagos/agora")
async def voucher_agora(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Voucher Ágora — /agora Monto | Nombre | Número | Opción (1-5)"""
    monto = _voucher_monto(body_data.get("monto"))
    nombre = _voucher_nombre(body_data.get("nombre"))
    numero = _voucher_numero(body_data.get("numero"))
    opcion_val = _voucher_opcion(body_data.get("opcion") or 1)

    return await _consulta_voucher(
        request, user,
        opcion="voucher_agora",
        etiqueta_log="voucher_agora",
        objetivo=monto,
        enviar=lambda: bot_client.query_voucher_agora(monto, nombre, numero, opcion_val),
    )


@app.post("/api/pagos/sipe")
async def voucher_sipe(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Voucher Sipe — /sipe Monto | Nombre | Número | Opción (1-5)"""
    monto = _voucher_monto(body_data.get("monto"))
    nombre = _voucher_nombre(body_data.get("nombre"))
    numero = _voucher_numero(body_data.get("numero"))
    opcion_val = _voucher_opcion(body_data.get("opcion") or 1)

    return await _consulta_voucher(
        request, user,
        opcion="voucher_sipe",
        etiqueta_log="voucher_sipe",
        objetivo=monto,
        enviar=lambda: bot_client.query_voucher_sipe(monto, nombre, numero, opcion_val),
    )


# ── Venezuela (SAIME) ────────────────────────────────────────────────────────
#   /nmve NOM1|AP1|AP2  → listado de personas que coinciden con los nombres
#   /ce   007178890     → datos de la cédula + foto, huella y firma
# El bot rechaza el comando si falta un campo, así que se validan aquí para
# dar un error claro en vez de gastar créditos en una consulta inválida.

_VENEZUELA_CEDULA_RE = _re.compile(r"^\d{6,9}$")

# Claves del resultado que no son datos de la persona (rutas de archivos).
_CAMPOS_ARCHIVO_VE = {
    "file_path", "file_paths", "image_paths", "frontal", "reverso",
    "foto_rostro", "firma_imagen", "huella_izquierda", "huella_derecha",
}


def _campo_nombre_ve(valor, nombre_campo: str) -> str:
    """Nombres y apellidos: texto, sin pipes (separador del comando)."""
    limpio = " ".join(str(valor or "").split())
    if not limpio:
        raise HTTPException(400, detail=f"Falta el campo: {nombre_campo}.")
    if len(limpio) > 60:
        raise HTTPException(400, detail=f"El campo {nombre_campo} es demasiado largo (máx. 60).")
    if "|" in limpio:
        raise HTTPException(400, detail=f"El campo {nombre_campo} no puede contener «|».")
    if not _re.search(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", limpio):
        raise HTTPException(400, detail=f"El campo {nombre_campo} debe contener letras.")
    return limpio.upper()


def _cedula_venezolana(valor) -> str:
    """Normaliza la cédula: admite «V-00717890», «V 00717890» o «00717890»."""
    limpio = _re.sub(r"[\s.\-]", "", str(valor or "")).upper()
    if limpio[:1] in ("V", "E"):
        limpio = limpio[1:]
    if not _VENEZUELA_CEDULA_RE.match(limpio):
        raise HTTPException(
            400,
            detail="La cédula venezolana debe tener entre 6 y 9 dígitos (ej: 007178890).",
        )
    return limpio


async def _consulta_venezuela(
    request: Request,
    user: dict,
    *,
    opcion: str,
    etiqueta_log: str,
    objetivo: str,
    enviar,
):
    """
    Cobro y registro comunes de Venezuela.

    /nmve devuelve solo texto, así que un resultado válido es "datos o
    archivos": exigir imágenes haría fallar la búsqueda por nombres.
    """
    try:
        user_id = user["id"]
        cost = await db.get_cost_for_option(opcion)
        cost = cost if cost is not None else 1

        es_admin = user.get("role") == "admin"
        es_ilimitado = bool(user.get("is_premium")) or bool(user.get("unlimited_until"))
        if not es_admin and not es_ilimitado:
            if user.get("credits", 0) < cost:
                raise HTTPException(
                    402,
                    detail=f"Créditos insuficientes: necesitas {cost} y tienes {user.get('credits', 0)}.",
                )

        datos = await enviar()

        paths = datos.get("image_paths") or datos.get("file_paths") or (
            [datos["file_path"]] if datos.get("file_path") else []
        )
        campos = {
            k: v for k, v in datos.items()
            if k not in _CAMPOS_ARCHIVO_VE and not k.startswith("_")
        }
        if not paths and not campos:
            raise SinResultadosError("El bot no devolvió resultados. Revisa los datos.")

        if not es_admin and not es_ilimitado:
            await db.deduct_credits(user_id, cost)

        await api_log_search(request, user_id, objetivo, etiqueta_log)

        return {
            "status": "success",
            "message": "Consulta generada correctamente",
            "file_path": paths[0] if paths else None,
            "file_paths": paths,
            "image_paths": datos.get("image_paths") or [],
            "data": {k: v for k, v in datos.items() if not k.startswith("_")},
        }

    except HTTPException:
        raise
    except SinResultadosError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error {etiqueta_log}: {e}")
        raise internal_server_error(e)


@app.post("/api/venezolanos/nombres")
async def venezolanos_nombres(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Búsqueda por nombres en Venezuela — /nmve NOM1|AP1|AP2"""
    nombres = _campo_nombre_ve(body_data.get("nombres"), "nombres")
    apellido1 = _campo_nombre_ve(body_data.get("apellido1"), "primer apellido")
    apellido2 = _campo_nombre_ve(body_data.get("apellido2"), "segundo apellido")

    return await _consulta_venezuela(
        request, user,
        opcion="nombres_venezuela",
        etiqueta_log="nombres_venezuela",
        objetivo=f"{nombres} {apellido1} {apellido2}",
        enviar=lambda: bot_client.query_venezolanos_nombres(nombres, apellido1, apellido2),
    )


@app.post("/api/venezolanos/cedula")
async def venezolanos_cedula(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Cédula venezolana — /ce Número (foto, huella y firma)"""
    cedula = _cedula_venezolana(body_data.get("cedula"))

    return await _consulta_venezuela(
        request, user,
        opcion="cedula_venezolana",
        etiqueta_log="cedula_venezolana",
        objetivo=cedula,
        enviar=lambda: bot_client.query_cedula_venezolana(cedula),
    )


# --- Estudios (MINEDU / SUNEDU) ---------------------------------------------
# El bot responde con secciones numeradas:
#   [ 🏫 MATRÍCULA #1 ] ... [ 📜 TÍTULO / GRADO #1 ]
# El parser genérico aplana las secciones; aquí se leen del texto crudo para
# conservar cada matrícula / título como una ficha independiente.

_ESTUDIOS_ACCENTS = str.maketrans("ÁÉÍÓÚÜÑáéíóúüñ", "AEIOUUNaeiouun")
_ESTUDIOS_SECCION_RE = _re.compile(r"^\s*\[(?P<nombre>.+?)\]\s*$")
_ESTUDIOS_CAMPO_RE = _re.compile(
    r"^\s*[•·▪◦\-]*\s*(?P<clave>[^➮➾]+?)\s*[➮➾]\s*(?P<valor>.+?)\s*$"
)

_ESTUDIOS_COMUNES = {
    "DNI": "dni",
    "REGISTROS": "registros",
    "TITULAR": "titular",
    "TOTAL REGISTROS": "total_registros",
}
_ESTUDIOS_CAMPOS = {
    "minedu": {
        "COLEGIO": "colegio",
        "NIVEL": "nivel",
        "GRADO": "grado",
        "UBICACION": "ubicacion",
        "UGEL": "ugel",
        "CERTIFICADO": "certificado",
    },
    "sunedu": {
        "UNIVERSIDAD": "universidad",
        "FACULTAD": "facultad",
        "CARRERA": "carrera",
        "GRADO / TITULO": "grado_titulo",
        "ESPECIALIDAD": "especialidad",
        "TIPO OBTENCION": "tipo_obtencion",
        "FECHA DIPLOMA": "fecha_diploma",
        "N DIPLOMA": "n_diploma",
        "RESOLUCION": "resolucion",
    },
}


def _norm_estudios(valor) -> str:
    """Mayúsculas, sin tildes y sin signos: 'N° DIPLOMA' -> 'N DIPLOMA'."""
    txt = str(valor or "").translate(_ESTUDIOS_ACCENTS).upper()
    txt = _re.sub(r"[^A-Z0-9/#]+", " ", txt)
    return _re.sub(r"\s+", " ", txt).strip()


def _limpiar_estudios(valor: str) -> str:
    """Quita emojis (✅/❌) y espacios sobrantes del valor."""
    txt = _re.sub(r"[^\x20-\x7EáéíóúÁÉÍÓÚñÑüÜ°#/]+", "", str(valor or ""))
    return _re.sub(r"\s+", " ", txt).strip(" -|")


def _parse_estudios(raw_text: str, tipo: str) -> dict:
    """Convierte la respuesta de /minedu o /sunedu en fichas estructuradas."""
    datos: dict = {}
    items: list[dict] = []
    campos = {**_ESTUDIOS_COMUNES, **_ESTUDIOS_CAMPOS.get(tipo, {})}
    actual: dict | None = None

    for linea in (raw_text or "").splitlines():
        limpia = linea.replace("**", "").replace("`", "").strip()
        if not limpia:
            continue
        if "#BITX" in limpia.upper() or limpia.upper().startswith(("CUENTA:", "USUARIO:")):
            continue

        seccion = _ESTUDIOS_SECCION_RE.match(limpia)
        if seccion:
            nombre = _norm_estudios(seccion.group("nombre"))
            if nombre.startswith(("MATRICULA", "TITULO", "GRADO")):
                actual = {"numero": len(items) + 1}
                items.append(actual)
            else:
                actual = datos
            continue

        campo = _ESTUDIOS_CAMPO_RE.match(limpia)
        if not campo or actual is None:
            continue
        destino = campos.get(_norm_estudios(campo.group("clave")))
        if not destino:
            continue
        valor_original = campo.group("valor")
        valor = _limpiar_estudios(valor_original)
        if not valor:
            continue
        actual[destino] = valor
        if destino == "certificado":
            normal = _norm_estudios(valor_original)
            actual["disponible"] = "DISPONIBLE" in normal and "NO DISPONIBLE" not in normal

    return {
        "tipo": tipo,
        "titulo": "CERTIFICADOS DE ESTUDIO (MINEDU)" if tipo == "minedu" else "SUNEDU (GRADOS Y TÍTULOS)",
        "consulta": datos,
        "items": items,
        "total": len(items),
    }


@app.post("/api/estudios/minedu")
async def estudios_minedu(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Certificados de estudio MINEDU — /minedu <dni> (texto + PDF)"""
    dni = _validar_dni8(body_data.get("dni") or body_data.get("target"))
    check_banned_dni(dni)

    res = await _consulta_sunat(
        request, {**body_data, "dni": dni}, user,
        opcion="notas_minedu",
        etiqueta_log="estudios_minedu",
        mensaje="Consulta de estudios realizada correctamente",
        enviar=lambda: bot_client.query_notas_minedu(dni),
    )
    res["data"]["estudios"] = _parse_estudios(res["data"].get("raw_text", ""), "minedu")
    return res


@app.post("/api/estudios/sunedu")
async def estudios_sunedu(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Grados y títulos SUNEDU — /sunedu <dni> (solo texto)"""
    dni = _validar_dni8(body_data.get("dni") or body_data.get("target"))
    check_banned_dni(dni)

    res = await _consulta_sunat(
        request, {**body_data, "dni": dni}, user,
        opcion="titulos_sunedu",
        etiqueta_log="estudios_sunedu",
        mensaje="Consulta de estudios realizada correctamente",
        enviar=lambda: bot_client.query_titulos_sunedu(dni),
    )
    res["data"]["estudios"] = _parse_estudios(res["data"].get("raw_text", ""), "sunedu")
    return res


# --- Gastos (consumos SUNAT e historial laboral) -----------------------------

def _adjunto(res: dict, prefijo: str) -> Path | None:
    """Busca entre los archivos de la respuesta el que empieza con `prefijo`."""
    for rel in res.get("file_paths") or []:
        if os.path.basename(str(rel)).startswith(prefijo):
            ruta = static_dir / str(rel)
            if ruta.exists():
                return ruta
    return None


def _texto_pdf(ruta: Path) -> str:
    """Texto del PDF adjunto del bot (el reporte de consumos de SUNAT)."""
    if PdfReader is None:
        logger.warning("pypdf no está instalado: no se puede leer el reporte de consumos")
        return ""
    try:
        return "\n".join((pagina.extract_text() or "") for pagina in PdfReader(str(ruta)).pages)
    except Exception as e:
        logger.error(f"No se pudo leer el PDF {ruta.name}: {e}")
        return ""


@app.post("/api/gastos/compras")
async def gastos_compras(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Consumos SUNAT de una persona — /consu <dni> (reporte en PDF)"""
    dni = _validar_dni8(body_data.get("dni") or body_data.get("target"))
    check_banned_dni(dni)

    res = await _consulta_sunat(
        request, {**body_data, "dni": dni}, user,
        opcion="compras_sunat",
        etiqueta_log="gastos_compras",
        mensaje="Reporte de consumos generado correctamente",
        enviar=lambda: bot_client.query_compras_persona(dni),
    )

    # El bot solo manda el PDF: se extrae el texto y se estructura aquí para
    # que la web pinte el detalle y se pueda generar un PDF propio con marca.
    ruta = _adjunto(res, "Consumos_SUNAT_")
    consumos = parse_consumos_pdf(_texto_pdf(ruta)) if ruta else {
        "titular": {}, "resumen": {}, "emisores": [], "comprobantes": [],
    }
    consumos["disponible"] = bool(ruta)
    res["data"]["compras"] = consumos
    res["data"].pop("raw_text", None)
    return res


@app.post("/api/gastos/historial")
async def gastos_historial(request: Request, body_data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Historial laboral — /trabajos <dni> (resumen en texto + .txt completo)"""
    dni = _validar_dni8(body_data.get("dni") or body_data.get("target"))
    check_banned_dni(dni)

    res = await _consulta_sunat(
        request, {**body_data, "dni": dni}, user,
        opcion="historial_trabajos",
        etiqueta_log="gastos_historial",
        mensaje="Historial laboral generado correctamente",
        enviar=lambda: bot_client.query_historial_trabajos(dni),
    )

    # /trabajos manda el resumen en el mensaje y los 131 registros en un .txt.
    ruta = _adjunto(res, "Historial_Trabajos_")
    historial = {"titular": {}, "resumen": {}, "trabajos": []}
    if ruta:
        try:
            historial = parse_historial_txt(ruta.read_text(encoding="utf-8", errors="replace"))
        except Exception as e:
            logger.error(f"No se pudo leer el historial {ruta.name}: {e}")
    historial["disponible"] = bool(ruta)
    res["data"]["historial"] = historial
    res["data"].pop("raw_text", None)
    return res


@app.get("/api/banners")
async def get_banners():
    banners = await db.get_active_banners()
    return banners


# ═══════════════════════════════════════════════════════════════════════════
# SEGURIDAD ADMINISTRATIVA — rutas
#
# Todas exigen `get_current_admin`, que a su vez exige rol admin en la BD + el
# correo en ADMIN_EMAILS. Las sensibles exigen además ser el propietario.
# ═══════════════════════════════════════════════════════════════════════════

class VerificarOTP(BaseModel):
    codigo: str

class ConfigurarTOTP(BaseModel):
    codigo: str  # primer código que el admin genera en su app (confirma el alta)

class CodigoRecuperacion(BaseModel):
    codigo: str

class RevocarSesion(BaseModel):
    jti: str
    motivo: str = ''

class AutorizarAdmin(BaseModel):
    email: str
    # El propietario debe estar dentro de la lista autorizada (control de
    # `ADMIN_EMAILS`). Esta operación NO puede existir desde el navegador sin
    # una sesión de propietario válida y revocable.
    motivo: str = ''


@app.get("/api/admin/security/status")
async def admin_security_status(request: Request, admin: dict = Depends(get_current_admin)):
    """
    Estado de seguridad que ve el panel: quién soy, qué OTP tengo, qué sesiones
    hay abiertas y cuántos intentos denegados se han registrado.
    """
    fila = await db.obtener_totp(admin.get('id'))
    desde = datetime.now(timezone.utc) - timedelta(hours=24)
    sesiones_abiertas = await db.listar_sesiones(solo_activas=True, limit=100)
    return {
        "propietario": _propietario_actual(admin),
        "email_propietario": admin_auth.correo_propietario() if _propietario_actual(admin) else None,
        "email_actual": admin.get('email'),
        "administradores_autorizados": admin_auth.lista_administradores_autorizados() if _propietario_actual(admin) else None,
        "otp": {
            "configurado": bool(fila and fila.get('activo')),
            "activado_at": (fila or {}).get('activado_at'),
            "codigos_recuperacion_restantes": await db.contar_codigos_recuperacion(admin.get('id')),
            # Elevación temporal tras un código válido (cambio de precios).
            "elevado": bool(_otp_elevado_hasta(admin.get('id'))),
            "elevado_hasta": (
                datetime.fromtimestamp(_otp_elevado_hasta(admin.get('id')), tz=timezone.utc).isoformat()
                if _otp_elevado_hasta(admin.get('id')) else None
            ),
        },
        "sesiones": {
            "activas": len(sesiones_abiertas),
            "propias": [
                s for s in sesiones_abiertas
                if str(s.get('user_id')) == str(admin.get('id'))
            ],
        },
        "alertas": {
            "accesos_denegados_24h": await db.contar_auditoria(audit.Accion.ACCESO_DENEGADO, desde),
            "otp_fallidos_24h": await db.contar_auditoria(audit.Accion.OTP_FALLIDO, desde),
            "logins_fallidos_24h": await db.contar_auditoria(audit.Accion.LOGIN_FALLIDO, desde),
        },
    }


@app.post("/api/admin/security/otp/setup")
async def admin_otp_setup(request: Request, admin: dict = Depends(get_current_admin)):
    """
    Paso 1 del alta del OTP: genera un secreto NUEVO y devuelve el QR.

    El secreto se guarda ya cifrado pero **inactivo**: hasta que el
    administrador demuestre que su app genera códigos válidos, el OTP no
    protege nada y ninguna operación de créditos está permitida. Así nadie
    puede quedarse con un OTP "configurado" que en realidad no funciona.
    """
    existente = await db.obtener_totp(admin.get('id'))
    if existente and existente.get('activo'):
        # Reconfigurar exige reautenticación explícita: se rechaza aquí y el
        # panel pide el código actual antes de permitir el cambio.
        raise HTTPException(
            409,
            "El segundo factor ya está activo. Usa «Reconfigurar» e introduce tu código actual.",
        )

    secreto = totp_seguro.generar_secreto()
    try:
        cifrado = totp_seguro.cifrar_secreto(secreto)
        uri = totp_seguro.url_otpauth(secreto, admin.get('email', 'admin'))
    except totp_seguro.ErrorSeguridad as exc:
        logger.error("[SEGURIDAD] no se pudo preparar el OTP: %s", exc)
        raise HTTPException(503, "El segundo factor no está disponible: falta OTP_ENCRYPTION_KEY en el servidor.")
    try:
        svg = totp_seguro.qr_svg(uri)
    except totp_seguro.ErrorSeguridad as exc:
        logger.error("[SEGURIDAD] no se pudo generar el QR del OTP: %s", exc)
        raise HTTPException(
            503,
            "No se pudo generar el código QR. Revisa que la dependencia «qrcode» "
            "esté instalada en el servidor (requirements.txt).",
        )

    if not await db.guardar_totp(admin.get('id'), cifrado, activo=False):
        raise HTTPException(500, "No se pudo guardar la configuración del OTP.")
    # Secreto nuevo: la elevación anterior deja de valer.
    _retirar_elevacion(admin.get('id'))

    await audit.registrar(
        db, audit.Accion.OTP_CONFIGURADO, audit.Resultado.OK,
        actor=admin, request=request, detalle={"etapa": "secret_generado"},
    )
    # El secreto en claro sólo se devuelve aquí, una vez, al dueño de la sesión.
    return {
        "secret": secreto, "uri": uri, "qr_svg": svg,
        # Útil para comprobar de un vistazo la hora del servidor y que el
        # reloj del teléfono no está desfasado (TOTP depende de la hora UTC).
        "server_time": datetime.now(timezone.utc).isoformat(),
        "period_seconds": totp_seguro.PERIODO_SEGUNDOS,
    }


@app.post("/api/admin/security/otp/activate")
async def admin_otp_activate(body: VerificarOTP, request: Request,
                              admin: dict = Depends(get_current_admin)):
    """Paso 2: confirma con un primer código válido y emite los de recuperación."""
    fila = await db.obtener_totp(admin.get('id'))
    if not fila:
        raise HTTPException(400, "Primero genera el código QR.")
    if fila.get('activo'):
        raise HTTPException(409, "El segundo factor ya está activo.")
    try:
        secreto = totp_seguro.descifrar_secreto(fila['secret_cifrado'])
    except totp_seguro.ErrorSeguridad:
        raise HTTPException(500, "Secreto ilegible. Vuelve a generar el QR.")

    identificador = f"admin:{admin.get('id')}"
    bloqueo_estado = await db.obtener_bloqueo_totp(admin.get('id'))
    if int(bloqueo_estado.get('bloqueado') or 0) > 0:
        raise HTTPException(429, "Demasiados intentos. Espera unos minutos.")
    paso = totp_seguro.verificar_codigo(secreto, body.codigo)
    if paso is None:
        await db.registrar_fallo_totp(admin.get('id'))
        await audit.registrar(
            db, audit.Accion.OTP_FALLIDO, audit.Resultado.FALLIDO,
            actor=admin, request=request, detalle={"etapa": "activacion"},
        )
        raise HTTPException(401, "El código no es válido. Comprueba la hora del dispositivo.")

    # El código de activación tampoco puede reutilizarse para una operación.
    if not await db.marcar_paso_totp(admin.get('id'), paso):
        await _otp_fallido(admin, request, identificador, "activacion")
        raise HTTPException(401, "Ese código ya se utilizó. Espera al siguiente.")

    codigos = totp_seguro.generar_codigos_recuperacion()
    huellas = [totp_seguro.huella_codigo_recuperacion(c) for c in codigos]
    if not await db.guardar_codigos_recuperacion(admin.get('id'), huellas):
        raise HTTPException(500, "No se pudieron guardar los códigos de recuperación.")
    await db.guardar_totp(
        admin.get('id'), fila['secret_cifrado'], activo=True, reset_state=False,
    )

    await db.limpiar_intentos_totp(admin.get('id'))
    await audit.registrar(
        db, audit.Accion.OTP_CONFIGURADO, audit.Resultado.OK,
        actor=admin, request=request, detalle={"etapa": "activado", "codigos": len(codigos)},
    )
    # Se devuelven una sola vez. En la BD sólo queda su huella SHA-256.
    return {"ok": True, "codigos_recuperacion": codigos}


@app.post("/api/admin/security/otp/disable")
async def admin_otp_disable(body: VerificarOTP, request: Request,
                             admin: dict = Depends(get_current_admin)):
    """
    Desactivar el OTP exige el código actual.

    Regla: nadie desactiva el segundo factor con una petición del navegador
    "a secas". Sin un código válido del propio autenticador (o un código de
    recuperación), la petición se rechaza. Esto cierra el escenario "roban un
    JWT, desactivan el OTP y luego regalan créditos".
    """
    fila = await db.obtener_totp(admin.get('id'))
    if not fila or not fila.get('activo'):
        raise HTTPException(400, "El segundo factor no está activo.")
    try:
        secreto = totp_seguro.descifrar_secreto(fila['secret_cifrado'])
    except totp_seguro.ErrorSeguridad:
        raise HTTPException(500, "Secreto ilegible.")

    identificador = f"admin:{admin.get('id')}"
    bloqueo_estado = await db.obtener_bloqueo_totp(admin.get('id'))
    if int(bloqueo_estado.get('bloqueado') or 0) > 0:
        raise HTTPException(429, "Demasiados intentos. Espera unos minutos.")

    paso = totp_seguro.verificar_codigo(secreto, body.codigo, fila.get('ultimo_paso'))
    if paso is None or not await db.marcar_paso_totp(admin.get('id'), paso):
        await _otp_fallido(admin, request, identificador, "desactivacion")
        raise HTTPException(401, "Código incorrecto o ya utilizado.")

    await db.desactivar_totp(admin.get('id'))
    await db.limpiar_intentos_totp(admin.get('id'))
    _retirar_elevacion(admin.get('id'))
    await audit.registrar(
        db, audit.Accion.OTP_DESACTIVADO, audit.Resultado.OK,
        actor=admin, request=request,
    )
    return {"ok": True, "message": "Segundo factor desactivado."}


@app.post("/api/admin/security/otp/recovery")
async def admin_otp_recovery(body: CodigoRecuperacion, request: Request,
                             admin: dict = Depends(get_current_admin)):
    """
    Recuperación si se pierde el teléfono: un código de un solo uso desactiva
    el TOTP para poder volver a configurarlo.

    Cada código queda marcado como usado de forma atómica; no hay forma de
    reutilizarlo ni de adivinarlo (32^10 combinaciones, huella SHA-256).
    """
    huella = totp_seguro.huella_codigo_recuperacion(body.codigo)
    identificador = f"admin:{admin.get('id')}"
    bloqueo_estado = await db.obtener_bloqueo_totp(admin.get('id'))
    if int(bloqueo_estado.get('bloqueado') or 0) > 0:
        raise HTTPException(429, "Demasiados intentos. Espera unos minutos.")

    if not await db.consumir_codigo_recuperacion(admin.get('id'), huella):
        await _otp_fallido(admin, request, identificador, "recuperacion")
        raise HTTPException(401, "Código de recuperación inválido o ya utilizado.")

    await db.desactivar_totp(admin.get('id'))
    await db.limpiar_intentos_totp(admin.get('id'))
    _retirar_elevacion(admin.get('id'))
    await audit.registrar(
        db, audit.Accion.OTP_RECUPERACION_USADA, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"restantes": await db.contar_codigos_recuperacion(admin.get('id'))},
    )
    return {"ok": True, "message": "Segundo factor desactivado. Vuelve a configurarlo de inmediato."}


async def _otp_fallido(admin: dict, request, identificador: str, etapa: str):
    """Anota un fallo de OTP con su bloqueo (evita duplicar el bloque en cada ruta)."""
    fallo = await db.registrar_fallo_totp(admin.get('id'))
    bloqueo = int(fallo.get('bloqueado') or 0)
    await audit.registrar(
        db, audit.Accion.OTP_FALLIDO, audit.Resultado.FALLIDO,
        actor=admin, request=request,
        detalle={"etapa": etapa, "bloqueo_segundos": bloqueo,
                 "intentos_fallidos": fallo.get('intentos', 0)},
    )


@app.get("/api/admin/security/sessions")
async def admin_listar_sesiones(admin: dict = Depends(get_current_admin)):
    """
    Sesiones abiertas. El propietario ve todas; un admin ordinario, las suyas.

    El `jti` SÍ se devuelve: es el identificador con el que se revoca una
    sesión concreta y no permite reutilizarla (el token completo tiene la
    firma). Sin él el botón «Cerrar» de cada fila sería decorativo.
    """
    todas = await db.listar_sesiones(solo_activas=True, limit=200)
    if not _propietario_actual(admin):
        todas = [s for s in todas if str(s.get('user_id')) == str(admin.get('id'))]
    return {"sesiones": todas, "total": len(todas), "propietario": _propietario_actual(admin)}


@app.post("/api/admin/security/sessions/revoke")
async def admin_revocar_sesion(body: RevocarSesion, request: Request,
                               admin: dict = Depends(get_current_admin)):
    """Cierra una sesión concreta (por su `jti`)."""
    if not await sesiones_seguras.revocar_sesion(db, body.jti, admin.get('email') or 'admin',
                                                body.motivo or 'revocacion_manual'):
        raise HTTPException(404, "Sesión no encontrada o ya cerrada.")
    await audit.registrar(
        db, audit.Accion.SESION_REVOCADA, audit.Resultado.OK,
        actor=admin, request=request, detalle={"jti": body.jti[:12] + "…", "motivo": body.motivo},
    )
    return {"ok": True}


@app.post("/api/admin/security/sessions/revoke-all")
async def admin_revocar_todas(request: Request, admin: dict = Depends(get_current_admin)):
    """
    «Cerrar todas las sesiones» del propio administrador.

    Antes el botón sólo borraba el token del navegador: si alguien lo tenía
    copiado, seguía entrando. Ahora se revocan en el servidor TODAS las
    sesiones del usuario, incluida la actual, así que el navegador tendrá que
    volver a autenticarse.
    """
    cerradas = await sesiones_seguras.revocar_sesiones_usuario(
        db, admin.get('id'), admin.get('email') or 'admin', 'cierre_todas_propias'
    )
    # Además de revocar las sesiones anotadas, se corta el tiempo: cualquier
    # token emitido antes de este instante deja de valer, incluso uno copiado
    # que nunca llegó a registrarse en la tabla. Este corte es el ÚNICO que
    # debe fijarse aquí: volver a fijarlo después con `time.time()` "sin
    # margen" rechazaría el token que el usuario reciba al volver a entrar.
    await sesiones_seguras.revocar_tokens_previos(db, admin.get('email') or '', time.time())
    await audit.registrar(
        db, audit.Accion.SESIONES_CERRADAS_TODAS, audit.Resultado.OK,
        actor=admin, request=request, detalle={"sesiones_cerradas": cerradas},
    )
    return {"ok": True, "cerradas": cerradas,
            "message": "Todas tus sesiones se cerraron en el servidor. Vuelve a iniciar sesión."}


@app.post("/api/admin/security/sessions/revoke-user/{user_id}")
async def admin_revocar_sesiones_usuario(user_id: int, request: Request,
                                         admin: dict = Depends(get_current_admin)):
    """Cierra todas las sesiones de un usuario concreto (soporte)."""
    objetivo = await db.get_user_by_id(user_id)
    if not objetivo:
        raise HTTPException(404, "Usuario no encontrado")
    # Un admin ordinario no puede cerrar sesiones del propietario: sería una
    # forma de dejarlo fuera del sistema sin tocar la cuenta.
    if admin_auth.es_propietario(objetivo.get('email')) and not _propietario_actual(admin):
        raise HTTPException(403, "No puedes cerrar las sesiones del propietario.")
    cerradas = await sesiones_seguras.revocar_sesiones_usuario(
        db, user_id, admin.get('email') or 'admin', 'cierre_por_administrador'
    )
    await audit.registrar(
        db, audit.Accion.SESIONES_CERRADAS_TODAS, audit.Resultado.OK,
        actor=admin, objetivo=objetivo, request=request,
        detalle={"sesiones_cerradas": cerradas},
    )
    return {"ok": True, "cerradas": cerradas}


@app.post("/api/admin/security/sessions/invalidate-admin")
async def admin_invalidar_sesiones_administrativas(request: Request,
                                                 admin: dict = Depends(get_current_admin)):
    """
    Botón de pánico (sólo propietario): invalida TODAS las sesiones
    administrativas del sistema de golpe.
    """
    _exigir_propietario(admin)
    cerradas = await sesiones_seguras.invalidar_sesiones_administrativas(
        db, admin.get('email') or 'propietario'
    )
    await audit.registrar(
        db, audit.Accion.SESIONES_ADMIN_INVALIDADAS, audit.Resultado.OK,
        actor=admin, request=request, detalle={"sesiones_cerradas": cerradas},
    )
    return {"ok": True, "cerradas": cerradas}


@app.get("/api/admin/security/audit")
async def admin_leer_auditoria(
    limit: int = 50,
    offset: int = 0,
    page: int = 1,
    accion: Optional[str] = None,
    acciones: Optional[str] = None,
    resultado: Optional[str] = None,
    actor_email: Optional[str] = None,
    objetivo: Optional[str] = None,
    desde: Optional[str] = None,
    hasta: Optional[str] = None,
    admin: dict = Depends(get_current_admin),
):
    """Bitácora administrativa con filtros y paginación real."""
    limit = max(1, min(int(limit or 50), 200))
    page = max(1, int(page or 1))
    offset = max(0, int(offset or 0)) if offset else (page - 1) * limit
    page = (offset // limit) + 1
    lista_acciones = [a.strip() for a in (acciones or "").split(",") if a.strip()]
    if accion:
        lista_acciones.append(accion)
    desde_dt = _fecha_filtro(desde, fin=False)
    hasta_dt = _fecha_filtro(hasta, fin=True)
    filas = await db.get_auditoria(
        limit=limit, offset=offset, accion=accion,
        acciones=lista_acciones or None, actor_email=actor_email,
        resultado=resultado, objetivo=objetivo, desde=desde_dt, hasta=hasta_dt,
    )
    total = await db.contar_auditoria_filtros(
        accion=accion, acciones=lista_acciones or None, actor_email=actor_email,
        resultado=resultado, objetivo=objetivo, desde=desde_dt, hasta=hasta_dt,
    )
    return {
        "eventos": filas, "items": filas, "total": total, "limit": limit,
        "offset": offset, "page": page, "total_pages": max(1, (total + limit - 1) // limit),
    }


@app.get("/api/admin/audit")
async def admin_audit_page(
    limit: int = 50, page: int = 1, accion: Optional[str] = None,
    acciones: Optional[str] = None, resultado: Optional[str] = None,
    actor_email: Optional[str] = None, objetivo: Optional[str] = None,
    desde: Optional[str] = None, hasta: Optional[str] = None,
    admin: dict = Depends(get_current_admin),
):
    """Alias explícito para la nueva pantalla Registro de auditoría."""
    return await admin_leer_auditoria(
        limit=limit, page=page, accion=accion, acciones=acciones,
        resultado=resultado, actor_email=actor_email, objetivo=objetivo,
        desde=desde, hasta=hasta, admin=admin,
    )


@app.get("/api/admin/audit/meta")
async def admin_audit_meta(admin: dict = Depends(get_current_admin)):
    return await db.get_auditoria_meta()


@app.get("/api/admin/security/sessions/history")
async def admin_session_history(
    limit: int = 50, page: int = 1, email: Optional[str] = None,
    desde: Optional[str] = None, hasta: Optional[str] = None,
    solo_admin: bool = True, admin: dict = Depends(get_current_admin),
):
    limit = max(1, min(int(limit or 50), 200))
    page = max(1, int(page or 1))
    desde_dt = _fecha_filtro(desde, fin=False)
    hasta_dt = _fecha_filtro(hasta, fin=True)
    items = await db.listar_sesiones_historial(
        limit=limit, offset=(page - 1) * limit, email=email,
        solo_admin=solo_admin, desde=desde_dt, hasta=hasta_dt,
    )
    total = await db.contar_sesiones_historial(
        email=email, solo_admin=solo_admin, desde=desde_dt, hasta=hasta_dt,
    )
    # Intentos fallidos recientes: viven en la bitácora, no en admin_sessions.
    fallos = await db.get_auditoria(
        limit=20, accion=audit.Accion.LOGIN_FALLIDO,
        desde=desde_dt, hasta=hasta_dt,
    )
    return {
        "items": items, "total": total, "limit": limit, "page": page,
        "total_pages": max(1, (total + limit - 1) // limit),
        "intentos_fallidos": fallos,
    }


# ── Protección mediante DNI de prueba ───────────────────────────────────
class TestDniToggle(BaseModel):
    enabled: bool
    otp: Optional[str] = None
    reason: str = ''


class TestDniAdd(BaseModel):
    dni: str
    descripcion: str = ''


class TestAccountAdd(BaseModel):
    user_id: Optional[int] = None
    email: Optional[str] = None
    motivo: str = ''
    otp: Optional[str] = None


class AbuseConfigUpdate(BaseModel):
    abuse_enabled: Optional[bool] = None
    auto_ban_enabled: Optional[bool] = None
    banned_query_ban_enabled: Optional[bool] = None
    abuse_repeat_threshold: Optional[int] = None
    abuse_repeat_window_minutes: Optional[int] = None
    abuse_pattern_window_minutes: Optional[int] = None
    abuse_pattern_min_distinct: Optional[int] = None
    abuse_alert_cooldown_minutes: Optional[int] = None
    otp: Optional[str] = None


@app.get("/api/admin/test-dni/config")
async def admin_test_dni_config(admin: dict = Depends(get_current_admin)):
    config = await db.get_security_config()
    valores = {k: (v.get('value') if isinstance(v, dict) else v) for k, v in config.items()}
    return {
        "enabled": bool(valores.get('test_dni_protection_enabled', False)),
        "dnis": await db.listar_test_dnis(),
        "accounts": await db.listar_cuentas_prueba(),
        "config": valores,
        "config_meta": {
            k: {"updated_at": v.get('updated_at'), "updated_by": v.get('updated_by')}
            for k, v in config.items() if isinstance(v, dict)
        },
        "entorno_produccion": abuse_detection.es_entorno_produccion(),
        "banned_query_ban_enabled": bool(valores.get('banned_query_ban_enabled', True)),
        "banned_query_ban_activa": bool(
            abuse_detection.es_entorno_produccion()
            and valores.get('banned_query_ban_enabled', True)
        ),
        "auto_ban_activo": bool(abuse_detection.es_entorno_produccion()
                                 and valores.get('auto_ban_enabled', True)
                                 and valores.get('test_dni_protection_enabled', False)),
    }


@app.post("/api/admin/test-dni/protection")
async def admin_test_dni_protection(body: TestDniToggle, request: Request,
                                     admin: dict = Depends(get_current_admin)):
    es_activar = bool(body.enabled)
    # Regla explícita: activar no exige OTP; desactivar SÍ, y si el código no
    # es válido no se ejecuta el cambio.
    if not es_activar:
        await _verificar_totp_obligatorio(admin, body.otp, request, "desactivar_proteccion_dni_prueba")
    motivo = (body.reason or ("Activación de la protección" if es_activar else "Desactivación de la protección")).strip()[:200]
    accion = (audit.Accion.TEST_DNI_PROTECCION_ACTIVADA if es_activar
              else audit.Accion.TEST_DNI_PROTECCION_DESACTIVADA)
    res = await db.set_security_config(
        'test_dni_protection_enabled', bool(es_activar), admin,
        accion=accion, detalle={
            "motivo": motivo, "otp_verificado": not es_activar,
            "otp_proposito": None if es_activar else "desactivar_proteccion_dni_prueba",
        }, **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(500, res.get('error') or "No se pudo cambiar la protección")
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "change": "Protección mediante DNI de prueba",
        "reason": motivo,
        "result": "Activada" if es_activar else "Desactivada",
        "detail": f"Realizado por {admin.get('email')}; OTP: {'verificado' if not es_activar else 'no requerido'}",
    }, event_id=f"test_dni_protection_{audit.id_peticion(request)}")
    return {"ok": True, "enabled": es_activar, "message": "Protección activada" if es_activar else "Protección desactivada"}


@app.post("/api/admin/test-dni/dnis")
async def admin_test_dni_add(body: TestDniAdd, request: Request,
                             admin: dict = Depends(get_current_admin)):
    dni = (body.dni or '').strip()
    if not re.fullmatch(r"\d{8}", dni):
        raise HTTPException(400, "El DNI debe tener exactamente 8 dígitos")
    res = await db.agregar_test_dni(
        dni, (body.descripcion or '').strip()[:255], admin,
        **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(409, res.get('error') or "No se pudo agregar el DNI")
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "change": "DNI de prueba agregado",
        "reason": (body.descripcion or 'Lista de pruebas')[:200],
        "result": "Agregado",
        "detail": f"DNI {audit.enmascarar_dni(dni)} por {admin.get('email')}",
    }, event_id=f"test_dni_add_{audit.id_peticion(request)}")
    return {"ok": True, "message": "DNI de prueba agregado"}


@app.delete("/api/admin/test-dni/dnis/{dni}")
async def admin_test_dni_delete(dni: str, request: Request,
                                 admin: dict = Depends(get_current_admin)):
    if not re.fullmatch(r"\d{8}", (dni or '').strip()):
        raise HTTPException(400, "DNI inválido")
    await _verificar_totp_obligatorio(admin, request.query_params.get('otp'), request, "eliminar_dni_prueba")
    res = await db.eliminar_test_dni(dni.strip(), admin, **_ctx_auditoria(request))
    if not res.get('ok'):
        raise HTTPException(404, res.get('error') or "DNI de prueba no encontrado")
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "change": "DNI de prueba eliminado",
        "reason": "Retirado de la lista de pruebas",
        "result": "Eliminado",
        "detail": f"DNI {audit.enmascarar_dni(dni)} por {admin.get('email')}",
    }, event_id=f"test_dni_delete_{audit.id_peticion(request)}")
    return {"ok": True, "message": "DNI de prueba eliminado"}


@app.get("/api/admin/test-dni/incidents")
async def admin_test_dni_incidents(
    limit: int = 50, page: int = 1, kind: Optional[str] = None,
    severity: Optional[str] = None, user_id: Optional[int] = None,
    desde: Optional[str] = None, hasta: Optional[str] = None,
    admin: dict = Depends(get_current_admin),
):
    limit = max(1, min(int(limit or 50), 200))
    page = max(1, int(page or 1))
    desde_dt = _fecha_filtro(desde, fin=False)
    hasta_dt = _fecha_filtro(hasta, fin=True)
    items = await db.listar_abuse_events(
        limit=limit, offset=(page - 1) * limit, kind=kind, severity=severity,
        user_id=user_id, desde=desde_dt, hasta=hasta_dt,
    )
    total = await db.contar_abuse_events(
        kind=kind, severity=severity, user_id=user_id,
        desde=desde_dt, hasta=hasta_dt,
    )
    return {"items": items, "total": total, "limit": limit, "page": page,
            "total_pages": max(1, (total + limit - 1) // limit)}


@app.post("/api/admin/test-dni/accounts")
async def admin_test_account_add(body: TestAccountAdd, request: Request,
                                 admin: dict = Depends(get_current_admin)):
    await _verificar_totp_obligatorio(admin, body.otp, request, "autorizar_cuenta_prueba")
    objetivo = None
    if body.user_id is not None:
        objetivo = await db.get_user_by_id(int(body.user_id))
    elif body.email:
        objetivo = await db.get_user_by_email(body.email.strip().lower())
    if not objetivo:
        raise HTTPException(404, "Cuenta no encontrada")
    if str(objetivo.get('role')) == 'admin' or admin_auth.es_correo_autorizado(objetivo.get('email')):
        raise HTTPException(400, "La cuenta administradora ya está exenta; no hace falta autorizarla.")
    res = await db.agregar_cuenta_prueba(
        int(objetivo['id']), objetivo.get('email'), (body.motivo or '').strip()[:255],
        admin, **_ctx_auditoria(request),
    )
    if not res.get('ok'):
        raise HTTPException(500, res.get('error') or "No se pudo autorizar la cuenta")
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "user_id": objetivo.get('id'), "user_email": objetivo.get('email'),
        "change": "Cuenta autorizada para pruebas con DNI de prueba",
        "reason": (body.motivo or 'Autorización explícita')[:200],
        "result": "Autorizada",
        "detail": f"Realizado por {admin.get('email')}",
    }, event_id=f"test_account_add_{objetivo.get('id')}_{audit.id_peticion(request)}")
    return {"ok": True, "message": "Cuenta autorizada para pruebas"}


@app.delete("/api/admin/test-dni/accounts/{user_id}")
async def admin_test_account_remove(user_id: int, request: Request,
                                    admin: dict = Depends(get_current_admin)):
    await _verificar_totp_obligatorio(admin, request.query_params.get('otp'), request, "retirar_cuenta_prueba")
    res = await db.eliminar_cuenta_prueba(user_id, admin, **_ctx_auditoria(request))
    if not res.get('ok'):
        raise HTTPException(404, res.get('error') or "La cuenta no estaba autorizada")
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "user_id": user_id, "change": "Autorización de prueba retirada",
        "reason": "Retiro explícito de excepción", "result": "Retirada",
        "detail": f"Realizado por {admin.get('email')}",
    }, event_id=f"test_account_remove_{user_id}_{audit.id_peticion(request)}")
    return {"ok": True, "message": "Autorización retirada"}


@app.put("/api/admin/security/abuse-config")
async def admin_abuse_config(body: AbuseConfigUpdate, request: Request,
                              admin: dict = Depends(get_current_admin)):
    await _verificar_totp_obligatorio(admin, body.otp, request, "cambio_reglas_abuso")
    cambios = {}
    for campo in ("abuse_repeat_threshold", "abuse_repeat_window_minutes",
                  "abuse_pattern_window_minutes", "abuse_pattern_min_distinct",
                  "abuse_alert_cooldown_minutes"):
        valor = getattr(body, campo)
        if valor is not None:
            if valor < 1 or valor > 10000:
                raise HTTPException(400, f"Valor fuera de rango para {campo}")
            cambios[campo] = int(valor)
    for campo in ("abuse_enabled", "auto_ban_enabled", "banned_query_ban_enabled"):
        valor = getattr(body, campo)
        if valor is not None:
            cambios[campo] = bool(valor)
    if body.abuse_repeat_threshold is not None and body.abuse_repeat_threshold < 2:
        raise HTTPException(400, "El umbral de repetición debe ser al menos 2")
    if body.abuse_pattern_min_distinct is not None and body.abuse_pattern_min_distinct < 2:
        raise HTTPException(400, "El mínimo de DNI distintos debe ser al menos 2")
    if not cambios:
        raise HTTPException(400, "No hay cambios que aplicar")
    aplicados = {}
    for key, value in cambios.items():
        res = await db.set_security_config(
            key, value, admin, accion=audit.Accion.CONFIG_CAMBIADA,
            detalle={"motivo": "Ajuste de reglas de detección de abuso",
                     "otp_verificado": True, "otp_proposito": "cambio_reglas_abuso"},
            **_ctx_auditoria(request),
        )
        if not res.get('ok'):
            raise HTTPException(500, res.get('error') or f"No se pudo guardar {key}")
        aplicados[key] = value
    # La lista de consultas de baneados se cachea; si se acaba de activar o
    # desactivar la regla debe aplicarse en la siguiente petición.
    abuse_detection.invalidar_cache_consultas_baneadas()
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "change": "Reglas de detección de abuso",
        "reason": "Umbrales/ventanas actualizados desde el panel",
        "result": "Aplicado", "detail": str(aplicados)[:400],
    }, event_id=f"abuse_config_{audit.id_peticion(request)}")
    return {"ok": True, "aplicados": aplicados}


# ── Alertas WhatsApp: estado, QR y prueba ────────────────────────────────
@app.get("/api/admin/whatsapp/status")
async def admin_whatsapp_status(admin: dict = Depends(get_current_admin)):
    servicio = await alerts.llamar_servicio("GET", "/status")
    outbox = await db.alert_outbox_stats()
    eventos = await db.listar_alert_outbox(limit=15)
    data = servicio.get("data") if servicio.get("ok") else {}
    return {
        "ok": bool(servicio.get("ok")),
        "configured": alerts.configurado(),
        "enabled": alerts.habilitado(),
        "reachable": bool(servicio.get("ok")),
        "service": data or {},
        "error": None if servicio.get("ok") else (servicio.get("error") or f"HTTP {servicio.get('status')}"),
        "outbox": outbox,
        "recent_events": eventos,
    }


@app.get("/api/admin/whatsapp/qr")
async def admin_whatsapp_qr(admin: dict = Depends(get_current_admin)):
    servicio = await alerts.llamar_servicio("GET", "/qr")
    if servicio.get("ok"):
        return servicio.get("data") or {}
    status = int(servicio.get("status") or 503)
    detalle = (servicio.get("data") or {}).get("error") or servicio.get("error") or "QR no disponible"
    raise HTTPException(status_code=status if status in (404, 409, 503) else 503, detail=detalle)


@app.post("/api/admin/whatsapp/test")
async def admin_whatsapp_test(request: Request, admin: dict = Depends(get_current_admin)):
    if not alerts.configurado():
        raise HTTPException(503, "El servicio de alertas WhatsApp no está configurado en el backend.")
    event_id = f"test_message_{uuid.uuid4().hex}"
    out = await alerts.emit(db, "TEST_MESSAGE", {
        "detail": f"Prueba manual solicitada por {admin.get('email')}",
        "result": "Mensaje de prueba encolado; verifica la recepción en WhatsApp",
    }, event_id=event_id)
    await audit.registrar(
        db, audit.Accion.ADMIN_OPERACION, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"operacion": "prueba_alerta_whatsapp", "event_id": event_id,
                 "encolado": bool(out.get("encolado"))},
    )
    return {"ok": bool(out.get("encolado")), "event_id": event_id,
            "message": "Mensaje de prueba encolado. Revisa WhatsApp cuando el servicio esté conectado."}


@app.get("/api/admin/whatsapp/events")
async def admin_whatsapp_events(limit: int = 20, admin: dict = Depends(get_current_admin)):
    return {"items": await db.listar_alert_outbox(limit=max(1, min(int(limit or 20), 100))),
            "outbox": await db.alert_outbox_stats()}


@app.get("/api/admin/security/admins")
async def admin_inventario_administradores(admin: dict = Depends(get_current_admin)):
    """
    Inventario: quién tiene rol admin en la BD y si está autorizado.

    Nadie se borra ni se degrada automáticamente: el endpoint informa y el
    propietario decide. Las cuentas no autorizadas YA no tienen acceso.
    """
    _exigir_propietario(admin)
    lista = await db.get_all_users(limit=1000, filtro="admin")
    admins = [u for u in (lista or []) if str(u.get('role')) == 'admin']
    return {
        "autorizados": admin_auth.lista_administradores_autorizados(),
        "propietario": admin_auth.correo_propietario(),
        "con_rol_admin": admins,
        "no_autorizados": admin_auth.correos_no_autorizados(admins),
    }


@app.post("/api/admin/security/admins/revoke-role/{user_id}")
async def admin_revocar_rol(user_id: int, request: Request,
                            admin: dict = Depends(get_current_admin)):
    """
    Degrada a `user` una cuenta que tenía rol admin (sólo propietario).

    Es el complemento del inventario: quitar el rol deja la cuenta
    inofensiva aunque `ADMIN_EMAILS` cambiara por error en el futuro.
    """
    _exigir_propietario(admin)
    await _verificar_totp_obligatorio(admin, request.query_params.get('otp'), request, "revocacion_rol_admin")
    res = await db.admin_revocar_rol_admin(
        admin, user_id, otp_proposito="revocacion_rol_admin", **_ctx_auditoria(request),
    )
    if not res.get("ok"):
        raise HTTPException(int(res.get("status") or 400), res.get("error") or "No se pudo revocar el rol.")
    await alerts.emit(db, "ADMIN_SECURITY_CHANGE", {
        "user_email": res.get("email"), "change": "Rol administrativo retirado",
        "reason": "Revocación explícita de rol admin", "result": "Aplicado",
        "detail": f"Realizado por {admin.get('email')}",
    }, event_id=f"admin_role_revoke_{user_id}_{audit.id_peticion(request)}")
    return {"ok": True, "message": f"Rol retirado a {res.get('email')}."}


@app.post("/api/admin/security/admins/grant")
async def admin_autorizar_administrador(body: AutorizarAdmin, request: Request,
                                        admin: dict = Depends(get_current_admin)):
    """
    Autoriza a un administrador adicional (SÓLO el propietario).

    Procedimiento explícito y controlado que pedías:
      1. La cuenta debe existir ya (no se crean usuarios desde aquí).
      2. Sólo el propietario, con sesión revocable y validada en servidor.
      3. Se graba en la bitácora quién autoriza a quién y con qué motivo.

    IMPORTANTE: esta ruta no cambia `ADMIN_EMAILS` (vive en Render y no se
    puede escribir desde la aplicación). Da el alta en la BD y deja el evento
    auditado; para que el nuevo administrador EJERZA hay que añadir su correo a
    `ADMIN_EMAILS` en Render y redesplegar. Es deliberado: un panel
    comprometido no puede fabricar administradores nuevos por sí solo.
    """
    _exigir_propietario(admin)
    # Cuenta administrativa única por diseño. Para autorizar otra en el
    # futuro se requiere cambiar explícitamente la lista blanca de la BD y
    # ADMIN_EMAILS; nunca desde una petición del navegador.
    await audit.registrar(
        db, audit.Accion.ACCESO_DENEGADO, audit.Resultado.DENEGADO,
        actor=admin, request=request,
        detalle={"motivo": "cuenta_administrativa_unica",
                 "solicitud": (body.email or "")[:120]},
    )
    raise HTTPException(
        403,
        "La cuenta administradora es única. No se pueden conceder permisos "
        "administrativos desde el panel.",
    )


@app.get("/api/admin/banners")
async def get_admin_banners(admin: dict = Depends(get_current_admin)):
    banners = await db.get_all_banners()
    return banners

@app.post("/api/admin/banners")
async def create_banner(
    request: Request,
    admin: dict = Depends(get_current_admin),
    title: str = Form(""),
    target_url: str = Form(""),
    image_desktop: UploadFile = File(...),
    image_mobile: UploadFile = File(...)
):
    async def subir_a_imgbb(contenido: bytes, nombre: str) -> str | None:
        """Sube un archivo a ImgBB y devuelve la URL, o None si falla."""
        clave = os.getenv("IMGBB_API_KEY")
        if not clave:
            return None
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    "https://api.imgbb.com/1/upload",
                    data={"key": clave,
                          "image": base64.b64encode(contenido).decode("utf-8"),
                          "name": nombre},
                    timeout=30.0,
                )
            if resp.status_code == 200:
                res_data = resp.json()
                if res_data.get("success"):
                    return res_data["data"]["url"]
        except Exception as e:
            logger.error(f"Error subiendo banner a ImgBB: {e}")
        return None

    async def process_image(img_file, etiqueta: str) -> str:
        """
        Normaliza la imagen, la sube y devuelve la URL del AVIF.

        Se genera AVIF porque pesa ~50% menos que JPEG: el banner aparece
        mucho más rápido. Si el entorno no sabe escribir AVIF, se cae a JPEG
        sin romper la subida.
        """
        content, _ = await read_limited_image_upload(
            img_file, f"{etiqueta} del banner",
        )
        principal, respaldo = image_convert.a_avif_y_jpeg(content)

        base = uuid.uuid4().hex
        datos_principal, ext_principal = principal

        url = await subir_a_imgbb(datos_principal, f"banner_{base}.{ext_principal}")
        if url:
            # Si hay respaldo JPEG, se sube también y se devuelve la pareja
            # separada por "|" para que el frontend use <picture>.
            if respaldo:
                datos_resp, ext_resp = respaldo
                url_resp = await subir_a_imgbb(datos_resp, f"banner_{base}.{ext_resp}")
                if url_resp:
                    return f"{url}|{url_resp}"
            return url

        # Sin ImgBB: se guarda en disco (Render es efímero, pero mantiene el
        # comportamiento anterior como último recurso).
        nombre = f"banner_{base}.{ext_principal}"
        with (RECEIPTS_DIR / nombre).open("wb") as fh:
            fh.write(datos_principal)
        relativo = f"/api/static/receipts/{nombre}"
        if respaldo:
            datos_resp, ext_resp = respaldo
            nombre_resp = f"banner_{base}_fallback.{ext_resp}"
            with (RECEIPTS_DIR / nombre_resp).open("wb") as fh:
                fh.write(datos_resp)
            return f"{relativo}|/api/static/receipts/{nombre_resp}"
        return relativo


    desktop_url = await process_image(image_desktop, "Imagen de PC")
    mobile_url = await process_image(image_mobile, "Imagen de celular")
    
    banner = await db.create_banner(
        title=title,
        image_url_desktop=desktop_url,
        image_url_mobile=mobile_url,
        target_url=target_url,
        display_order=0
    )
    if not banner:
        raise HTTPException(500, "Error creando el banner")
    await audit.registrar(
        db, audit.Accion.CONFIG_CAMBIADA, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"clave": "banner_creado", "banner_id": banner.get("id") if isinstance(banner, dict) else None},
    )
    return banner

@app.put("/api/admin/banners/{banner_id}")
async def update_banner(
    banner_id: int,
    request: Request,
    admin: dict = Depends(get_current_admin),
):
    body = await request.json()
    is_active = body.get("is_active")
    display_order = body.get("display_order")
    
    success = await db.update_banner(banner_id, is_active=is_active, display_order=display_order)
    if not success:
        raise HTTPException(500, "Error actualizando el banner")
    await audit.registrar(
        db, audit.Accion.CONFIG_CAMBIADA, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"clave": "banner_editado", "banner_id": banner_id,
                 "is_active": is_active, "display_order": display_order},
    )
    return {"status": "success"}

@app.delete("/api/admin/banners/{banner_id}")
async def delete_banner(
    banner_id: int,
    request: Request,
    admin: dict = Depends(get_current_admin),
):
    success = await db.delete_banner(banner_id)
    if not success:
        raise HTTPException(500, "Error eliminando el banner")
    await audit.registrar(
        db, audit.Accion.CONFIG_CAMBIADA, audit.Resultado.OK,
        actor=admin, request=request,
        detalle={"clave": "banner_eliminado", "banner_id": banner_id},
    )
    return {"status": "success"}

# ─── Campañas de email (envío masivo reanudable) ─────────────────────────────
# El envío corre en el servidor como tarea de fondo, en tandas de 50. Si el
# proceso se reinicia (deploy), email_log marca lo ya enviado y /start continúa
# donde quedó sin repetir a nadie.
import email_campaign  # noqa: E402


@app.post("/api/admin/email/campaign/start")
async def start_email_campaign(request: Request, admin: dict = Depends(get_current_admin)):
    """
    Arranca o reanuda una campaña.

    Cuerpo (todos opcionales):
        { "plantilla": "visual"|"novedades"|"reactivacion",
          "segmento": "todos"|"con_creditos"|"premium"|"sin_creditos",
          "pausa": 1.0, "campana": "nombre_opcional" }
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    return await email_campaign.iniciar(
        plantilla=body.get("plantilla", "visual"),
        segmento=body.get("segmento", "todos"),
        pausa=float(body.get("pausa", 3.0)),
        campaña=body.get("campana") or None,
        emails=body.get("emails") or None,
        asunto=body.get("asunto") or None,
        contenido=body.get("contenido") or None,
    )


@app.get("/api/admin/email/campaign/recipients")
async def email_campaign_recipients(
    segmento: str = "todos",
    limit: int = 200,
    admin: dict = Depends(get_current_admin),
):
    """Destinatarios que recibirían una campaña (para elegirlos en el panel)."""
    try:
        return await email_campaign.listar_destinatarios(segmento=segmento, limite=limit)
    except Exception as exc:  # noqa: BLE001
        logger.error("No se pudieron listar destinatarios: %s", exc)
        raise HTTPException(500, "No se pudieron cargar los destinatarios")


@app.post("/api/admin/email/campaign/test")
async def test_email_campaign(request: Request, admin: dict = Depends(get_current_admin)):
    """Envía un correo de prueba (uno solo) con la plantilla elegida."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    email = (body.get("email") or "").strip()
    if "@" not in email:
        raise HTTPException(400, "Indica un correo válido para la prueba")
    return await email_campaign.probar(
        email=email,
        plantilla=body.get("plantilla", "visual"),
        segmento=body.get("segmento", "todos"),
        asunto=body.get("asunto") or None,
        contenido=body.get("contenido") or None,
    )


@app.get("/api/admin/email/campaign/status")
async def email_campaign_status(admin: dict = Depends(get_current_admin)):
    return email_campaign.estado_actual()


@app.post("/api/admin/email/campaign/preview")
async def preview_email_campaign(request: Request, admin: dict = Depends(get_current_admin)):
    """Vista previa del correo (plantilla o redacción propia) sin enviar nada."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    return email_campaign.previsualizar(
        plantilla=body.get("plantilla", "privacidad"),
        asunto=body.get("asunto") or None,
        contenido=body.get("contenido") or None,
        nombre=body.get("nombre") or "Juan Carlos",
        creditos=int(body.get("creditos") or 3),
        premium=bool(body.get("premium")),
        email=body.get("email") or "demo@infodni.online",
    )


@app.post("/api/admin/email/campaign/stop")
async def stop_email_campaign(admin: dict = Depends(get_current_admin)):
    return await email_campaign.detener()


# ─── API admin de comandos de bots gratuitos ─────────────────────────────────
# El router vive en bot_admin_api.py (factory para no importar `main`). Se
# registra aquí con la misma dependencia get_current_admin del resto del panel.
import bot_admin_api  # noqa: E402

app.include_router(bot_admin_api.create_router(db, get_current_admin))


# ─── Baja de promociones (RFC 8058 + confirmación por navegador) ───────────────
@app.post("/api/promo/unsubscribe")
async def promo_unsubscribe_one_click(request: Request):
    """Baja en un clic: Gmail llama a esta URL (List-Unsubscribe-Post) sin sesión.

    Verifica la firma HMAC del enlace para que nadie pueda dar de baja a terceros.
    Responde 200 aunque la dirección ya estuviera de baja (idempotente).
    """
    from urllib.parse import parse_qs

    try:
        datos = parse_qs((await request.body()).decode("utf-8", errors="replace"))
    except Exception:
        return JSONResponse({"ok": False, "detail": "Solicitud inválida"}, status_code=400)
    email = (datos.get("email") or [""])[0]
    campana = (datos.get("c") or [""])[0]
    token = (datos.get("t") or [""])[0]
    if not email or not email_campaign.verificar_firma_baja(email, campana, token):
        return JSONResponse({"ok": False, "detail": "Enlace inválido"}, status_code=400)
    try:
        await asyncio.to_thread(email_campaign.registrar_baja, email, "baja_un_clic")
    except Exception as exc:  # noqa: BLE001
        logger.error("No se pudo registrar la baja de %s: %s", email[:3] + "***", exc)
        return JSONResponse({"ok": False, "detail": "No se pudo registrar la baja"}, status_code=503)
    return JSONResponse({"ok": True, "detail": "Baja registrada"})


@app.get("/api/promo/unsubscribe")
async def promo_unsubscribe_confirm(email: str = "", c: str = "", t: str = ""):
    """Enlace del pie del correo: confirma la baja con firma HMAC (una sola petición)."""
    from urllib.parse import quote

    if not email or not email_campaign.verificar_firma_baja(email, c, t):
        return HTMLResponse(
            "<!doctype html><meta charset='utf-8'><title>Enlace inválido</title>"
            "<body style='font-family:system-ui;padding:32px'>"
            "<h1>Enlace inválido</h1><p>El enlace de baja no es válido o está incompleto.</p></body>",
            status_code=400,
        )
    try:
        await asyncio.to_thread(email_campaign.registrar_baja, email, "baja_voluntaria")
    except Exception as exc:  # noqa: BLE001
        logger.error("No se pudo registrar la baja: %s", exc)
        return HTMLResponse(
            "<!doctype html><meta charset='utf-8'><title>No se pudo procesar</title>"
            "<body style='font-family:system-ui;padding:32px'>"
            "<h1>No se pudo procesar la baja</h1>"
            "<p>Inténtalo de nuevo en unos minutos.</p></body>",
            status_code=503,
        )
    return HTMLResponse(
        "<!doctype html><meta charset='utf-8'><title>Baja confirmada</title>"
        "<body style='font-family:system-ui;padding:32px'>"
        "<h1>Te diste de baja</h1>"
        "<p>Ya no recibirás promociones de Info DNI en "
        f"{quote(email)}.</p></body>",
        status_code=200,
    )
