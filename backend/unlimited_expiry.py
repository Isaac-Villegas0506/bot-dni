"""
Aviso de fin de paquete ilimitado.

Cuando `unlimited_until` ya pasó y el usuario tenía el paquete de días
ilimitados, se le muestra un modal y se le manda un correo. El aviso se manda
UNA sola vez: se marca con la columna `unlimited_expired_notified` en users.

Por qué una columna y no el estado en memoria: Render reinicia el proceso y el
aviso se repetiría en cada recarga de la web.
"""
from __future__ import annotations

import logging
import os

import psycopg2
from dotenv import load_dotenv

logger = logging.getLogger(__name__)
load_dotenv()


def _conectar():
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL no configurada")
    return psycopg2.connect(url)


def asegurar_columna(con=None) -> None:
    """Crea la columna de control si no existe. Idempotente."""
    cerrar = False
    if con is None:
        con = _conectar()
        cerrar = True
    try:
        with con.cursor() as cur:
            cur.execute("""
                ALTER TABLE users
                ADD COLUMN IF NOT EXISTS unlimited_expired_notified BOOLEAN DEFAULT FALSE
            """)
        con.commit()
    finally:
        if cerrar:
            con.close()


def aviso_pendiente(user: dict) -> dict | None:
    """
    ¿Hay que avisar a este usuario de que su ilimitado terminó?

    Devuelve los datos para el modal, o None si no aplica.
    """
    if not user:
        return None
    until = user.get("unlimited_until")
    if not until:
        return None
    # Si ya se le avisó, no se repite.
    if user.get("unlimited_expired_notified"):
        return None

    from datetime import datetime, timezone

    if isinstance(until, str):
        try:
            until = datetime.fromisoformat(until.replace("Z", "+00:00"))
        except ValueError:
            return None
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)

    if until > datetime.now(timezone.utc):
        return None  # aún vigente

    return {
        "vencido_el": until.isoformat(),
        "dias": max(0, (datetime.now(timezone.utc) - until).days),
    }


def marcar_avisado(user_id: int) -> None:
    """Marca el aviso como enviado para que no se repita."""
    try:
        con = _conectar()
        with con.cursor() as cur:
            cur.execute(
                "UPDATE users SET unlimited_expired_notified = TRUE WHERE id = %s",
                (user_id,),
            )
        con.commit()
        con.close()
    except Exception as e:
        logger.warning(f"No se pudo marcar el aviso de {user_id}: {e}")


def construir_correo(nombre: str, vencido_el: str, creditos: int) -> tuple[str, str]:
    """Correo avisando de que el paquete ilimitado terminó."""
    primer = (nombre or "").strip().split()[0].capitalize() if (nombre or "").strip() else ""
    saludo = f"Hola {primer}," if primer else "Hola,"
    try:
        from datetime import datetime
        fecha = datetime.fromisoformat(vencido_el.replace("Z", "+00:00")).strftime("%d/%m/%Y")
    except Exception:
        fecha = vencido_el[:10]

    saldo = (
        f"Te quedan <strong>{creditos} créditos</strong> disponibles."
        if creditos > 0
        else "Ahora mismo no tienes créditos disponibles."
    )

    asunto = f"Tu paquete ilimitado terminó el {fecha}"
    html = f"""<!DOCTYPE html>
<html lang="es">
<body style="margin:0;padding:0;background:#f1f5f9;font-family:Arial,Helvetica,sans-serif">
  <div style="max-width:600px;margin:0 auto;padding:24px">

    <div style="background:#0b1220;border-radius:14px 14px 0 0;padding:28px 24px;text-align:center">
      <p style="margin:0;color:#f59e0b;font-size:12px;font-weight:bold;letter-spacing:2px">BOT DNI</p>
      <h1 style="margin:10px 0 0;color:#ffffff;font-size:22px;line-height:1.3">
        Tu paquete ilimitado terminó
      </h1>
    </div>

    <div style="background:#ffffff;padding:28px 24px;border-radius:0 0 14px 14px">
      <p style="margin:0 0 16px;color:#1e293b;font-size:15px;line-height:1.6">{saludo}</p>

      <p style="margin:0 0 16px;color:#475569;font-size:15px;line-height:1.6">
        Tu paquete de <strong>días ilimitados</strong> estuvo activo hasta el
        <strong>{fecha}</strong> y ya venció.
      </p>

      <div style="background:#f8fafc;border-left:4px solid #f59e0b;border-radius:6px;padding:14px 16px;margin:0 0 20px">
        <p style="margin:0;color:#334155;font-size:14px;line-height:1.5">{saldo}</p>
      </div>

      <p style="margin:0 0 20px;color:#475569;font-size:15px;line-height:1.6">
        Si quieres volver a consultar sin límites, puedes activar un paquete nuevo
        cuando quieras.
      </p>

      <div style="text-align:center;margin:24px 0">
        <a href="https://bot-dni.vercel.app/creditos"
           style="display:inline-block;padding:13px 28px;background:#0071e3;color:#ffffff;
                  text-decoration:none;border-radius:10px;font-weight:bold;font-size:15px">
          Ver paquetes disponibles
        </a>
      </div>

      <p style="margin:20px 0 0;color:#94a3b8;font-size:12px;line-height:1.5">
        Tus búsquedas anteriores siguen guardadas en tu historial.
      </p>
    </div>

    <p style="text-align:center;color:#94a3b8;font-size:11px;margin:16px 0 0">
      Bot DNI · Consultas de datos del Perú
    </p>
  </div>
</body>
</html>"""
    return asunto, html

# ── Envío ────────────────────────────────────────────────────────────────────
def _enviar_smtp_directo(destinatario: str, asunto: str, html: str) -> tuple[bool, str]:
    """
    Envía por SMTP de Gmail, saltándose Brevo.

    Para qué: Brevo bloquea las cuentas nuevas con un 403 hasta que las activa
    a mano, y en local sí se puede usar Gmail. Así los avisos de vencimiento
    salen igual mientras Brevo no esté disponible.
    """
    import smtplib
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    from email.header import Header

    usuario = os.getenv("SMTP_USER")
    clave = os.getenv("SMTP_PASSWORD") or os.getenv("SMTP_PASS")
    if not (usuario and clave):
        return False, "SMTP_USER / SMTP_PASS no configurados"

    servidor = os.getenv("SMTP_HOST") or os.getenv("SMTP_SERVER") or "smtp.gmail.com"
    try:
        puerto = int(os.getenv("SMTP_PORT") or 587)
    except ValueError:
        puerto = 587

    remitente = os.getenv("BREVO_REMITENTE") or usuario
    msg = MIMEMultipart("alternative")
    msg["From"] = f"Bot DNI <{remitente}>"
    msg["To"] = destinatario
    msg["Subject"] = Header(asunto, "utf-8")
    msg.attach(MIMEText(html, "html", "utf-8"))

    try:
        with smtplib.SMTP(servidor, puerto, timeout=25) as server:
            server.starttls()
            server.login(usuario, clave)
            server.send_message(msg)
        return True, "enviado por SMTP"
    except Exception as e:
        return False, f"SMTP: {e}"


def enviar_aviso(destinatario: str, nombre: str, vencido_el: str, creditos: int) -> tuple[bool, str]:
    """
    Envía el aviso de vencimiento.

    Orden: SMTP directo primero (funciona en local aunque Brevo esté bloqueado)
    y Brevo como respaldo para cuando se despliegue en Render, donde los
    puertos SMTP están cerrados.
    """
    asunto, html = construir_correo(nombre, vencido_el, creditos)

    ok, detalle = _enviar_smtp_directo(destinatario, asunto, html)
    if ok:
        return True, detalle
    logger.warning(f"[ILIMITADO] SMTP falló ({detalle}); se intenta Brevo")

    try:
        import brevo_client
        if brevo_client.brevo_configurado():
            ok2, detalle2 = brevo_client.enviar(
                destinatario=destinatario,
                asunto=asunto,
                html=html,
                remitente=os.getenv("BREVO_REMITENTE") or os.getenv("SMTP_USER"),
            )
            if ok2:
                return True, f"Brevo: {detalle2}"
            return False, f"Brevo: {detalle2}"
    except Exception as e:
        return False, f"Brevo: {e}"

    return False, f"sin transporte disponible ({detalle})"
