import os
import re
import smtplib
import socket
import ssl
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.header import Header
from email.utils import formataddr, formatdate, make_msgid
import requests
import asyncio
import logging

from dotenv import load_dotenv
from config.settings import settings
import brevo_client

load_dotenv()

SMTP_SERVER = settings.smtp_host
SMTP_PORT = settings.smtp_port
# ── Correo de marketing (campañas) ────────────────────────────────────────────
# Las promociones salen SIEMPRE de la cuenta configurada en GMAIL_EMAIL. Si no
# está definida se usa la cuenta de promociones del proyecto. Nunca se usa
# SMTP_USER (que puede ser la cuenta personal del propietario) como remitente
# de marketing, ni siquiera como respaldo.
GMAIL_EMAIL_DEFECTO = "PromosInfodni@gmail.com"
# Cuenta que no debe usarse para promociones (sí puede usarse para
# notificaciones transaccionales si el propietario la configura en SMTP_USER).
CUENTA_NO_PROMOCIONES = "isaacvillegas922@gmail.com"

GMAIL_EMAIL = (os.getenv("GMAIL_EMAIL") or GMAIL_EMAIL_DEFECTO).strip()
GMAIL_APP_PASSWORD = (os.getenv("GMAIL_APP_PASSWORD") or "").strip()

# Correo transaccional: conserva SMTP_USER/SMTP_PASSWORD. Si no hay SMTP_USER,
# usa Gmail configurado para que una instalación nueva funcione solo con las
# variables GMAIL_*. El remitente de los mensajes transaccionales se construye
# con SMTP_USER, así que ambos deben apuntar a la misma cuenta.
SMTP_USER = (settings.smtp_user or GMAIL_EMAIL).strip()
SMTP_PASS = (settings.smtp_password or "").strip()
if not SMTP_PASS and SMTP_USER.lower() == GMAIL_EMAIL.lower():
    SMTP_PASS = GMAIL_APP_PASSWORD

EMAIL_VERIFY_API_KEY = settings.email_verify_api_key

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class EmailMarketingConfigError(RuntimeError):
    """Falta configuración para enviar correo de marketing (sin exponer secretos)."""


def normalizar_email(email: str | None) -> str:
    """Minúsculas y sin espacios; es la forma con la que se guardan las bajas."""
    return (email or "").strip().lower()


def es_email_valido(email: str | None) -> bool:
    """Validación deliberadamente conservadora (no sustituye a una verificación)."""
    texto = (email or "").strip()
    if not texto or len(texto) > 320 or "\n" in texto or "\r" in texto:
        return False
    return bool(_EMAIL_RE.fullmatch(texto))


def gmail_marketing_config() -> dict:
    """
    Configuración efectiva del envío de promociones por Gmail SMTP.

    Devuelve también la contraseña para uso interno del transporte; el panel
    solo debe leer los booleanos. No registrar ni serializar esta función.

    Prioridad de la contraseña:
      1. GMAIL_APP_PASSWORD
      2. SMTP_PASSWORD / SMTP_PASS como compatibilidad, SOLO si SMTP_USER está
         vacío o apunta a la misma cuenta que GMAIL_EMAIL. Así nunca se combina
         el remitente de promociones con la contraseña de la cuenta personal.
    """
    email = (os.getenv("GMAIL_EMAIL") or GMAIL_EMAIL_DEFECTO).strip()
    # Google muestra la contraseña de aplicación en grupos de 4 caracteres;
    # si el usuario la pega con espacios, se acepta igual. No se registra.
    password = "".join((os.getenv("GMAIL_APP_PASSWORD") or "").split())
    smtp_user = (os.getenv("SMTP_USER") or "").strip()
    if not password and (not smtp_user or smtp_user.lower() == email.lower()):
        password = "".join((os.getenv("SMTP_PASSWORD") or os.getenv("SMTP_PASS") or "").split())

    # 587 STARTTLS es el valor recomendado; 465 SSL se admite si se configura
    # expresamente. Cualquier otro puerto cae a 587: el marketing no usa 25.
    try:
        puerto = int((os.getenv("GMAIL_SMTP_PORT") or os.getenv("SMTP_PORT") or "587").strip())
    except (TypeError, ValueError):
        puerto = 587
    if puerto not in (465, 587):
        puerto = 587

    errores: list[str] = []
    if not es_email_valido(email):
        errores.append("GMAIL_EMAIL no es una dirección de correo válida.")
    if email.lower() == CUENTA_NO_PROMOCIONES:
        errores.append(
            "La cuenta personal del propietario no puede usarse como remitente de promociones."
        )
    if not password:
        errores.append(
            "Falta GMAIL_APP_PASSWORD (contraseña de aplicación de Gmail de 16 caracteres)."
        )

    from_name = " ".join((os.getenv("GMAIL_FROM_NAME") or "Bot DNI").split()) or "Bot DNI"
    return {
        "configurado": not errores,
        "email": email,
        "password": password,
        "password_configurada": bool(password),
        "host": "smtp.gmail.com",
        "puerto": puerto,
        "modo": "ssl" if puerto == 465 else "starttls",
        "remitente": formataddr((from_name, email)),
        "reply_to": email,
        "errores": errores,
    }


def construir_mensaje_marketing(
    destinatario: str,
    asunto: str,
    html: str | None = None,
    texto: str | None = None,
    unsubscribe_url: str | None = None,
) -> MIMEMultipart:
    """
    Construye el MIME de una campaña con cabeceras de baja (RFC 8058).

    No envía nada: el worker lo entrega a `enviar_marketing_sync`. El remitente
    es siempre la cuenta de marketing configurada, nunca SMTP_USER.
    """
    if not es_email_valido(destinatario):
        raise ValueError("Destinatario inválido")
    if not (asunto or "").strip():
        raise ValueError("El asunto está vacío")
    if not html and not texto:
        raise ValueError("El correo no tiene contenido")

    cfg = gmail_marketing_config()
    # La cuenta personal nunca puede ser remitente de una promoción, ni
    # siquiera construyendo el MIME. La contraseña no es necesaria aquí.
    if cfg["email"].lower() == CUENTA_NO_PROMOCIONES:
        raise EmailMarketingConfigError(
            "La cuenta personal del propietario no puede usarse como remitente de promociones."
        )
    if not es_email_valido(cfg["email"]):
        raise EmailMarketingConfigError("GMAIL_EMAIL no es una dirección de correo válida.")
    if unsubscribe_url:
        if not re.match(r"^https?://[^\s<>\"']+$", str(unsubscribe_url)):
            raise ValueError("El enlace de baja no es una URL válida")
        if "\n" in str(unsubscribe_url) or "\r" in str(unsubscribe_url):
            raise ValueError("El enlace de baja contiene caracteres no permitidos")
    msg = MIMEMultipart("alternative")
    msg["From"] = cfg["remitente"]
    msg["To"] = destinatario
    # Responde a la misma cuenta de promociones (nunca a la personal).
    msg["Reply-To"] = cfg["reply_to"]
    msg["Subject"] = Header(" ".join(str(asunto).split()), "utf-8")
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="gmail.com")
    if unsubscribe_url:
        msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    if texto:
        msg.attach(MIMEText(texto, "plain", "utf-8"))
    if html:
        msg.attach(MIMEText(html, "html", "utf-8"))
    return msg


class GmailMarketingTransport:
    """
    Conexión SMTP reutilizable para el worker local de campañas.

    - STARTTLS en 587 (recomendado) o SSL en 465. Nunca usa el puerto 25.
    - Autentica siempre con GMAIL_EMAIL + GMAIL_APP_PASSWORD (o el fallback
      seguro de gmail_marketing_config); jamás con SMTP_USER si es otra cuenta.
    - Reutiliza la sesión entre envíos; si un envío falla, el worker puede
      cerrarla y se reconecta en el siguiente intento.
    - No registra la contraseña ni el contenido de los mensajes.
    """

    def __init__(self, cfg: dict | None = None, timeout: int = 30):
        self._cfg = cfg or gmail_marketing_config()
        self._timeout = timeout
        self._server = None

    @property
    def configurado(self) -> bool:
        return bool(self._cfg.get("configurado"))

    def connect(self):
        cfg = self._cfg
        if not cfg.get("configurado"):
            raise EmailMarketingConfigError(" ".join(cfg.get("errores") or ["Configuración Gmail incompleta"]))
        if self._server is not None:
            return self._server

        if cfg["modo"] == "ssl":
            server = smtplib.SMTP_SSL(
                cfg["host"], cfg["puerto"], timeout=self._timeout,
                context=ssl.create_default_context(),
            )
        else:
            server = smtplib.SMTP(cfg["host"], cfg["puerto"], timeout=self._timeout)
        try:
            server.ehlo()
            if cfg["modo"] != "ssl":
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
            server.login(cfg["email"], cfg["password"])
        except smtplib.SMTPAuthenticationError:
            logger.error(
                "Gmail rechazó las credenciales de marketing (revisa GMAIL_APP_PASSWORD)"
            )
            self._cerrar_servidor(server)
            raise
        except Exception:
            self._cerrar_servidor(server)
            raise
        self._server = server
        return server

    def send(self, msg):
        """Envía un MIME por la sesión abierta. Deja propagar el error SMTP."""
        server = self.connect()
        try:
            server.send_message(msg)
        except Exception:
            # Tras un error la sesión puede quedar inservible: se cierra para
            # reconectar con seguridad en el siguiente envío.
            self.close()
            raise

    def close(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            self._cerrar_servidor(server)

    @staticmethod
    def _cerrar_servidor(server) -> None:
        try:
            server.quit()
        except Exception:
            try:
                server.close()
            except Exception:
                pass

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def enviar_marketing_sync(msg):
    """
    Envía un mensaje de campaña por Gmail SMTP (STARTTLS 587 o SSL 465).

    Deja propagar las excepciones de smtplib para que el motor las clasifique
    (rebote permanente, fallo transitorio, credenciales, etc.). No registra la
    contraseña ni el destinatario. Para muchos envíos usa
    `GmailMarketingTransport` (reutiliza una sola conexión).
    """
    transport = GmailMarketingTransport()
    try:
        transport.send(msg)
    finally:
        transport.close()


# ── Clasificación de errores SMTP del worker de campañas ─────────────────────
CLASE_PERMANENTE = "permanente"
CLASE_TRANSITORIO = "transitorio"
CLASE_AUTH = "auth"
CLASE_CONFIG = "config"
CLASE_RED = "red"

_CODIGOS_AUTH = {530, 534, 535, 538}


def _texto_seguro_error(exc: Exception) -> str:
    """Mensaje de error sin contraseñas ni secretos, acotado a 500 caracteres."""
    texto = " ".join(str(exc).split())
    try:
        cfg = gmail_marketing_config()
        secretos = {
            cfg.get("password") or "",
            os.getenv("GMAIL_APP_PASSWORD") or "",
            os.getenv("SMTP_PASSWORD") or "",
            os.getenv("SMTP_PASS") or "",
            getattr(settings, "smtp_password", None) or "",
        }
    except Exception:  # noqa: BLE001
        secretos = set()
    for secreto in secretos:
        if secreto and len(secreto) >= 6:
            texto = texto.replace(secreto, "***")
    return texto[:500]


def _codigos_refusados(exc: smtplib.SMTPRecipientsRefused) -> list[int]:
    codigos: list[int] = []
    for valor in (exc.recipients or {}).values():
        try:
            codigos.append(int(valor[0]))
        except Exception:  # noqa: BLE001
            continue
    return codigos


def extraer_retry_after(exc: Exception) -> int | None:
    """
    Busca un Retry-After explícito en la respuesta SMTP (segundos o "try again
    in N minutes/hours"). Devuelve segundos acotados a [30, 7200] o None.
    """
    partes = [str(exc)]
    smtp_error = getattr(exc, "smtp_error", None)
    if isinstance(smtp_error, bytes):
        partes.append(smtp_error.decode("utf-8", errors="replace"))
    elif smtp_error:
        partes.append(str(smtp_error))
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        for valor in (exc.recipients or {}).values():
            try:
                parte = valor[1]
                if isinstance(parte, bytes):
                    parte = parte.decode("utf-8", errors="replace")
                partes.append(str(parte))
            except Exception:  # noqa: BLE001
                continue
    texto = " ".join(partes)
    segundos = None
    match = re.search(r"retry[-\s]?after\s*[:=]?\s*(\d+)", texto, re.I)
    if match:
        segundos = int(match.group(1))
    else:
        match = re.search(
            r"try again (?:in|after)\s+(\d+)\s*(second|seconds|minute|minutes|hour|hours)?",
            texto, re.I,
        )
        if match:
            valor = int(match.group(1))
            unidad = (match.group(2) or "second").lower()
            if unidad.startswith("minute"):
                valor *= 60
            elif unidad.startswith("hour"):
                valor *= 3600
            segundos = valor
    if segundos is None:
        return None
    return max(30, min(7200, segundos))


def clasificar_error_smtp(exc: Exception) -> dict:
    """
    Clasifica un error de envío SMTP para el worker.

    Devuelve {tipo, codigo, mensaje, retry_after}:
      * permanente : 5xx de destinatario/contenido -> fallo permanente + supresión
      * transitorio: 4xx de destinatario -> fallo reintentable (manual)
      * auth       : credenciales (530/534/535/538) -> NO quemar destinatario
      * config     : falta configuración o remitente prohibido -> NO quemar
      * red        : conexión/timeout/servidor temporal (incluye 421) -> NO quemar
    """
    codigo: int | None = None
    mensaje = _texto_seguro_error(exc)
    retry_after = extraer_retry_after(exc)

    if isinstance(exc, EmailMarketingConfigError):
        return {
            "tipo": CLASE_CONFIG, "codigo": None, "mensaje": mensaje,
            "retry_after": None,
        }

    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codigos = _codigos_refusados(exc)
        if any(c in _CODIGOS_AUTH for c in codigos):
            tipo = CLASE_AUTH
        elif any(c == 421 for c in codigos):
            tipo = CLASE_RED
        elif any(500 <= c < 600 for c in codigos):
            tipo = CLASE_PERMANENTE
        elif any(400 <= c < 500 for c in codigos):
            tipo = CLASE_TRANSITORIO
        else:
            tipo = CLASE_PERMANENTE
        codigo = codigos[0] if codigos else None
        if tipo == CLASE_RED and retry_after is None:
            retry_after = 180
        return {"tipo": tipo, "codigo": codigo, "mensaje": mensaje,
                "retry_after": retry_after}

    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return {"tipo": CLASE_AUTH, "codigo": getattr(exc, "smtp_code", 535),
                "mensaje": mensaje, "retry_after": None}

    if isinstance(exc, (
        smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected,
        smtplib.SMTPHeloError, smtplib.SMTPNotSupportedError,
        socket.timeout, TimeoutError, ConnectionError, ssl.SSLError, OSError,
    )):
        return {"tipo": CLASE_RED, "codigo": getattr(exc, "smtp_code", None),
                "mensaje": mensaje, "retry_after": retry_after or 180}

    if isinstance(exc, smtplib.SMTPResponseException):
        codigo = getattr(exc, "smtp_code", None)
        try:
            codigo = int(codigo) if codigo is not None else None
        except (TypeError, ValueError):
            codigo = None
        if codigo in _CODIGOS_AUTH:
            tipo = CLASE_AUTH
        elif codigo == 421:
            tipo = CLASE_RED
        elif codigo is not None and 500 <= codigo < 600:
            tipo = CLASE_PERMANENTE
        elif codigo is not None and 400 <= codigo < 500:
            tipo = CLASE_TRANSITORIO
        else:
            tipo = CLASE_RED
        if tipo == CLASE_RED and retry_after is None:
            retry_after = 180
        return {"tipo": tipo, "codigo": codigo, "mensaje": mensaje,
                "retry_after": retry_after}

    if isinstance(exc, smtplib.SMTPException):
        return {"tipo": CLASE_RED, "codigo": None, "mensaje": mensaje,
                "retry_after": retry_after or 180}

    return {"tipo": CLASE_RED, "codigo": None, "mensaje": mensaje,
            "retry_after": retry_after or 180}

async def is_disposable_email(email: str) -> bool:
    if not EMAIL_VERIFY_API_KEY:
        return False
    try:
        response = await asyncio.to_thread(
            requests.get,
            "https://apps.emaillistverify.com/api/verifyEmail",
            params={"secret": EMAIL_VERIFY_API_KEY, "email": email, "timeout": 15},
            timeout=20,
        )
        result = response.text.strip()
        if result == "ok":
            return False
        logger.warning(f"Email blocked: {email} - Reason: {result}")
        return True
    except Exception as e:
        logger.error(f"Error checking disposable email: {e}")
        return False

async def send_custom_verification_email(to_email: str, link: str):
    subject = "Activa tu cuenta ahora"
    body = f"""
    <html>
    <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6;">
        <div style="max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #eee; border-radius: 10px;">
            <p>Hola,</p>
            <p>Gracias por registrarte en nuestra plataforma.<br>
            Para completar tu registro y activar tu cuenta, necesitamos que verifiques tu dirección de correo electrónico.</p>
            <p>Por favor, haz clic en el siguiente enlace para confirmar tu cuenta:</p>
            <div style="text-align: center; margin: 30px 0;">
                <a href="{link}" style="display: inline-block; padding: 12px 24px; background-color: #2563eb; color: #ffffff; text-decoration: none; border-radius: 5px; font-weight: bold;">👉 Verificar Cuenta</a>
            </div>
            <p style="font-size: 14px; color: #555;">Si el botón no funciona, copia y pega este enlace en tu navegador:<br>
            <a href="{link}" style="color: #2563eb;">{link}</a></p>
            <p>Este paso es importante para garantizar la seguridad de tu cuenta y asegurarnos de que el correo ingresado sea válido.</p>
            <p>Si tú no solicitaste este registro, puedes ignorar este mensaje sin ningún problema.</p>
            <br>
            <p>Saludos cordiales,<br><strong>El equipo de soporte de Bot DNI</strong></p>
        </div>
    </body>
    </html>
    """
    msg = MIMEMultipart()
    msg['From'] = f"El equipo de soporte de Bot DNI <{SMTP_USER}>"
    msg['To'] = to_email
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'html'))
    try:
        await asyncio.to_thread(_send_email_sync, msg)
        logger.info(f"Verification email sent to {to_email}")
        return True
    except Exception as e:
        logger.error(f"Error sending verification email to {to_email}: {e}")
        return False

async def send_promo_purchase_email(to_email: str, amount_soles: int):
    subject = "¡Compra Exitosa! Tu recarga ha sido aprobada 🎉"
    body = f"""
    <html>
    <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6;">
        <div style="max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #eee; border-radius: 10px;">
            <p>¡Felicidades!</p>
            <p>Tu recarga de <strong>S/ {amount_soles}.00</strong> ha sido validada y aprobada exitosamente.</p>
            <p>Tus créditos o beneficios han sido añadidos a tu cuenta de Bot DNI. Ya puedes ingresar al sistema y empezar a realizar tus consultas premium.</p>
            <div style="text-align: center; margin: 30px 0;">
                <a href="https://bot-dni.com/" style="display: inline-block; padding: 12px 24px; background-color: #10b981; color: #ffffff; text-decoration: none; border-radius: 5px; font-weight: bold;">👉 Ingresar a mi Cuenta</a>
            </div>
            <p style="font-size: 14px; color: #555;">Si tienes alguna duda, puedes contactarnos respondiendo a este correo.</p>
            <br>
            <p>Saludos cordiales,<br><strong>El equipo de Bot DNI</strong></p>
        </div>
    </body>
    </html>
    """
    msg = MIMEMultipart()
    msg['From'] = f"Ventas - Bot DNI <{SMTP_USER}>"
    msg['To'] = to_email
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'html'))
    try:
        await asyncio.to_thread(_send_email_sync, msg)
        logger.info(f"Promo purchase email sent to {to_email}")
        return True
    except Exception as e:
        logger.error(f"Error sending promo email to {to_email}: {e}")
        return False

def _proveedor_correo() -> str:
    return (settings.email_provider or "gmail").strip().lower()


def _enviar_brevo_sync(msg):
    """Envía por la API HTTPS de Brevo. Solo se usa si EMAIL_PROVIDER=brevo."""
    asunto = str(msg.get("Subject", ""))
    destinatario = str(msg.get("To", ""))
    html = ""
    if msg.is_multipart():
        for parte in msg.walk():
            if parte.get_content_type() == "text/html":
                html = parte.get_payload(decode=True).decode(
                    parte.get_content_charset() or "utf-8", errors="replace"
                )
                break
    else:
        html = msg.get_payload(decode=True).decode("utf-8", errors="replace")

    ok, detalle = brevo_client.enviar(
        destinatario=destinatario,
        asunto=asunto,
        html=html,
        remitente=msg.get("From"),
    )
    if ok:
        return
    logger.error(f"Brevo rechazó el envío a {destinatario}: {detalle}")
    raise RuntimeError(f"Brevo: {detalle}")


def _enviar_smtp_sync(msg):
    """Envía por Gmail/SMTP con contraseña de aplicación."""
    if not SMTP_USER or not SMTP_PASS:
        raise RuntimeError(
            "Gmail SMTP: faltan SMTP_USER y SMTP_PASSWORD (contraseña de aplicación)."
        )
    try:
        if SMTP_PORT == 465:
            servidor = smtplib.SMTP_SSL(
                SMTP_SERVER, SMTP_PORT, timeout=30,
                context=ssl.create_default_context(),
            )
        else:
            servidor = smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=30)
        with servidor:
            servidor.ehlo()
            if SMTP_PORT != 465:
                servidor.starttls(context=ssl.create_default_context())
                servidor.ehlo()
            servidor.login(SMTP_USER, SMTP_PASS)
            servidor.send_message(msg)
    except smtplib.SMTPAuthenticationError as exc:
        logger.error("Gmail rechazó las credenciales SMTP", exc_info=True)
        raise RuntimeError(
            "Gmail SMTP rechazó las credenciales. Usa una contraseña de aplicación de Gmail."
        ) from exc
    except Exception as exc:
        logger.error("Error enviando por Gmail SMTP", exc_info=True)
        raise RuntimeError(f"Gmail SMTP: {exc}") from exc


def _send_email_sync(msg):
    """Envía con Gmail por defecto. Brevo solo si EMAIL_PROVIDER=brevo."""
    proveedor = _proveedor_correo()
    if proveedor in ("gmail", "smtp"):
        _enviar_smtp_sync(msg)
        return
    if proveedor == "brevo":
        if not brevo_client.brevo_configurado():
            raise RuntimeError("Brevo: falta BREVO_API_KEY")
        _enviar_brevo_sync(msg)
        return
    raise RuntimeError(
        f"EMAIL_PROVIDER inválido: {proveedor}. Usa gmail o brevo."
    )

async def send_purchase_notification_email(admin_email: str, purchase_details: dict):
    subject = "Nueva Solicitud de Compra - Bot DNI"
    body = f"""
    <html>
    <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6;">
        <div style="max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #eee; border-radius: 10px;">
            <h2 style="color: #2563eb;">Nueva Solicitud de Compra</h2>
            <p>Se ha registrado una nueva solicitud de compra en el sistema que requiere revisión.</p>
            <div style="background-color: #f8fafc; padding: 15px; border-radius: 8px; margin: 20px 0; border-left: 4px solid #2563eb;">
                <p style="margin: 0 0 10px 0; font-size: 18px; color: #1e40af;"><strong>Plan Comprado: <span style="background: #dbeafe; padding: 2px 8px; border-radius: 4px;">{purchase_details.get('plan_label', 'N/A')}</span></strong></p>
                <p style="margin: 5px 0;"><strong>Usuario:</strong> {purchase_details.get('user_email', 'Desconocido')}</p>
                <p style="margin: 5px 0;"><strong>Monto:</strong> S/ {purchase_details.get('amount_soles', '0')}</p>
                <p style="margin: 5px 0;"><strong>Método de pago:</strong> <span style="text-transform: uppercase;">{purchase_details.get('payment_method', 'N/A')}</span></p>
                <p style="margin: 5px 0; font-size: 12px; color: #64748b;"><strong>ID de Compra:</strong> {purchase_details.get('purchase_id', 'N/A')}</p>
            </div>
            <p>Por favor, ingresa al Panel de Administrador para validar el comprobante y aprobar o rechazar la solicitud.</p>
            <div style="text-align: center; margin: 30px 0;">
                <a href="https://bot-dni.vercel.app/admin" style="display: inline-block; padding: 12px 24px; background-color: #2563eb; color: #ffffff; text-decoration: none; border-radius: 5px; font-weight: bold;">👉 Ir al Panel Admin</a>
            </div>
            <hr style="border: none; border-top: 1px solid #eee; margin: 20px 0;">
            <p style="font-size: 12px; color: #888; text-align: center;">Este es un mensaje automático del sistema. No respondas a este correo.</p>
        </div>
    </body>
    </html>
    """
    msg = MIMEMultipart()
    msg['From'] = f"Bot DNI Notificaciones <{SMTP_USER}>"
    msg['To'] = admin_email
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'html'))
    try:
        await asyncio.to_thread(_send_email_sync, msg)
        logger.info(f"Purchase notification sent to {admin_email}")
        return True
    except Exception as e:
        logger.error(f"Error sending purchase notification to {admin_email}: {e}")
        return False

import html as _html
import os as _os
from zoneinfo import ZoneInfo


def _formatear_fecha_lima(valor):
    if not valor:
        return "No registrada"
    try:
        if hasattr(valor, "strftime"):
            if getattr(valor, "tzinfo", None) is not None:
                valor = valor.astimezone(ZoneInfo("America/Lima"))
            return valor.strftime("%d/%m/%Y %H:%M")
        texto = str(valor).replace("T", " ")
        return texto[:16]
    except Exception:
        return str(valor)[:40]


def build_purchase_admin_email(details: dict) -> tuple[str, str]:
    """Construye el aviso de una compra pendiente sin exponer el comprobante."""
    subject = "Nueva solicitud de pago pendiente de verificación"
    base = (_os.getenv("APP_URL") or "https://bot-dni.vercel.app").rstrip("/")
    purchase_id = details.get("purchase_id", "")
    panel_url = f"{base}/admin?tab=compras&purchase={purchase_id}"
    esc = lambda value: _html.escape("" if value is None else str(value))

    plan = esc(details.get("plan_label") or "Paquete")
    credits = esc(details.get("credits") if details.get("credits") is not None else 0)
    amount = esc(details.get("amount_soles", "0.00"))
    method = esc((details.get("payment_method") or "No indicado").upper())
    created = esc(_formatear_fecha_lima(details.get("created_at")))
    estado = esc(details.get("status_label") or "Pendiente de verificación")
    user_name = esc(details.get("user_name") or "Sin nombre registrado")
    user_email = esc(details.get("user_email") or "Sin correo")
    user_id = esc(details.get("user_id") or "N/D")
    transaction_id = esc(details.get("transaction_id") or f"compra-{purchase_id}")

    body = f"""<html>
<body style="font-family: Arial, sans-serif; color: #1e293b; line-height: 1.6; background: #f8fafc; padding: 16px;">
  <div style="max-width: 620px; margin: 0 auto; padding: 24px; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px;">
    <h2 style="color: #1d4ed8; margin-top: 0;">Nueva solicitud de pago pendiente de verificación</h2>
    <p>Se registró una compra con comprobante. El pago <strong>no</strong> se considera confirmado
    hasta que un administrador lo verifique manualmente en el panel.</p>
    <table style="width: 100%; border-collapse: collapse; margin: 18px 0;">
      <tr><td style="padding: 7px 0; color: #64748b;">Usuario</td><td style="padding: 7px 0; font-weight: bold;">{user_name}</td></tr>
      <tr><td style="padding: 7px 0; color: #64748b;">Correo</td><td style="padding: 7px 0;">{user_email}</td></tr>
      <tr><td style="padding: 7px 0; color: #64748b;">ID de usuario</td><td style="padding: 7px 0;">{user_id}</td></tr>
      <tr><td style="padding: 7px 0; color: #64748b;">Paquete</td><td style="padding: 7px 0; font-weight: bold;">{plan}</td></tr>
      <tr><td style="padding: 7px 0; color: #64748b;">Créditos</td><td style="padding: 7px 0;">{credits}</td></tr>
      <tr><td style="padding: 7px 0; color: #64748b;">Importe</td><td style="padding: 7px 0;">S/ {amount}</td></tr>
      <tr><td style="padding: 7px 0; color: #64748b;">Método de pago</td><td style="padding: 7px 0;">{method}</td></tr>
      <tr><td style="padding: 7px 0; color: #64748b;">Fecha de solicitud</td><td style="padding: 7px 0;">{created}</td></tr>
      <tr><td style="padding: 7px 0; color: #64748b;">Estado</td><td style="padding: 7px 0; color: #b45309; font-weight: bold;">{estado}</td></tr>
      <tr><td style="padding: 7px 0; color: #64748b;">ID de transacción</td><td style="padding: 7px 0; font-family: monospace;">{transaction_id}</td></tr>
      <tr><td style="padding: 7px 0; color: #64748b;">Compra</td><td style="padding: 7px 0; font-family: monospace;">#{esc(purchase_id)}</td></tr>
    </table>
    <div style="text-align: center; margin: 26px 0;">
      <a href="{esc(panel_url)}" style="display: inline-block; padding: 12px 22px; background: #1d4ed8; color: #ffffff; text-decoration: none; border-radius: 8px; font-weight: bold;">Revisar en el panel</a>
    </div>
    <p style="font-size: 13px; color: #475569;">Por seguridad, el comprobante no se adjunta ni se enlaza públicamente.
    Inicia sesión como administrador para verlo. El enlace abre directamente esta solicitud.</p>
    <p style="font-size: 12px; color: #64748b;">Este aviso se generó automáticamente. Si ya revisaste esta compra, ignora el mensaje.</p>
  </div>
</body>
</html>"""
    return subject, body


async def send_purchase_admin_notification(recipient: str, details: dict) -> tuple[bool, str]:
    """Envía el aviso enriquecido y devuelve el detalle para el outbox."""
    subject, body = build_purchase_admin_email(details)
    msg = MIMEMultipart()
    msg['From'] = f"Bot DNI <{SMTP_USER}>"
    msg['To'] = recipient
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'html'))
    try:
        await asyncio.to_thread(_send_email_sync, msg)
        logger.info("Aviso de compra enviado a %s", recipient)
        return True, "ok"
    except Exception as exc:
        logger.error("No se pudo enviar el aviso de compra a %s: %s", recipient, exc)
        return False, str(exc)


async def send_purchase_rejected_email(to_email: str, plan_name: str, amount_soles: str, reason: str) -> bool:
    subject = "Tu solicitud de compra fue rechazada"
    safe_reason = _html.escape(reason or "No especificado")
    safe_plan = _html.escape(plan_name or "Paquete")
    body = f"""<html>
<body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6;">
  <div style="max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #eee; border-radius: 10px;">
    <h2 style="color: #b91c1c;">Solicitud de compra rechazada</h2>
    <p>Hola,</p>
    <p>Revisamos tu solicitud para <strong>{safe_plan}</strong> por S/ {_html.escape(str(amount_soles))}
    y no pudimos aprobarla.</p>
    <p><strong>Motivo:</strong> {safe_reason}</p>
    <p>La solicitud y el comprobante quedan registrados para revisión de soporte. Si crees que
    es un error, responde a este correo con el número de compra.</p>
    <p>Saludos,<br><strong>El equipo de Bot DNI</strong></p>
  </div>
</body>
</html>"""
    msg = MIMEMultipart()
    msg['From'] = f"Bot DNI <{SMTP_USER}>"
    msg['To'] = to_email
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'html'))
    try:
        await asyncio.to_thread(_send_email_sync, msg)
        logger.info("Correo de rechazo enviado a %s", to_email)
        return True
    except Exception as exc:
        logger.error("No se pudo enviar el rechazo a %s: %s", to_email, exc)
        return False


async def send_purchase_approved_email(to_email: str, plan_name: str, is_premium: bool):
    subject = "¡Compra Aprobada! - Bot DNI"
    body = f"""
    <html>
    <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6;">
        <div style="max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #eee; border-radius: 10px;">
            <h2 style="color: #10b981;">¡Tu compra ha sido aprobada! 🎉</h2>
            <p>Hola,</p>
            <p>Te informamos que tu solicitud de compra para el paquete <strong>{plan_name}</strong> ha sido validada y aprobada exitosamente por un administrador.</p>
            <p>Tus {"días ilimitados de acceso" if is_premium else "créditos"} ya han sido agregados a tu cuenta y están listos para ser utilizados.</p>
            <div style="text-align: center; margin: 30px 0;">
                <a href="https://bot-dni.vercel.app/" style="display: inline-block; padding: 12px 24px; background-color: #10b981; color: #ffffff; text-decoration: none; border-radius: 5px; font-weight: bold;">👉 Ir a Bot DNI</a>
            </div>
            <p>Si tienes alguna duda o inconveniente, no dudes en contactarnos.</p>
            <br>
            <p>Saludos cordiales,<br><strong>El equipo de Bot DNI</strong></p>
        </div>
    </body>
    </html>
    """
    msg = MIMEMultipart()
    msg['From'] = f"Bot DNI <{SMTP_USER}>"
    msg['To'] = to_email
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'html'))
    try:
        await asyncio.to_thread(_send_email_sync, msg)
        logger.info(f"Purchase approved email sent to {to_email}")
        return True
    except Exception as e:
        logger.error(f"Error sending purchase approved email to {to_email}: {e}")
        return False

async def send_purchase_received_email(to_email: str, plan_name: str, amount_soles: str):
    subject = "Solicitud de Compra Recibida - Bot DNI"
    body = f"""
    <html>
    <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6;">
        <div style="max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #eee; border-radius: 10px;">
            <h2 style="color: #2563eb;">Hemos recibido tu solicitud de compra</h2>
            <p>Hola,</p>
            <p>Queremos confirmarte que hemos recibido tu solicitud de compra para el paquete <strong>{plan_name}</strong> por S/ {amount_soles}.</p>
            <p>Actualmente, tu comprobante de pago está siendo revisado por nuestro equipo de administradores. Este proceso suele ser rápido, y te notificaremos por correo electrónico en cuanto tu compra sea aprobada y tus beneficios estén activos.</p>
            <p>Si tienes alguna duda, no dudes en contactarnos.</p>
            <br>
            <p>Saludos cordiales,<br><strong>El equipo de Bot DNI</strong></p>
        </div>
    </body>
    </html>
    """
    msg = MIMEMultipart()
    msg['From'] = f"Bot DNI <{SMTP_USER}>"
    msg['To'] = to_email
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'html'))
    try:
        await asyncio.to_thread(_send_email_sync, msg)
        logger.info(f"Purchase received email sent to {to_email}")
        return True
    except Exception as e:
        logger.error(f"Error sending purchase received email to {to_email}: {e}")
        return False
