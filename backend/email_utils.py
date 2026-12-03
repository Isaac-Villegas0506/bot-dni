import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import requests
import asyncio
import logging

from dotenv import load_dotenv
from config.settings import settings
import brevo_client

load_dotenv()

SMTP_SERVER = settings.smtp_host
SMTP_PORT = settings.smtp_port
SMTP_USER = settings.smtp_user
SMTP_PASS = settings.smtp_password
EMAIL_VERIFY_API_KEY = settings.email_verify_api_key

logger = logging.getLogger(__name__)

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
            servidor = smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT, timeout=30)
        else:
            servidor = smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=30)
        with servidor:
            servidor.ehlo()
            if SMTP_PORT != 465:
                servidor.starttls()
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
