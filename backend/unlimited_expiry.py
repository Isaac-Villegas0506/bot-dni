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
    """
    Correo avisando de que el paquete ilimitado terminó.

    Se usan tablas y estilos en línea porque Gmail, Outlook y Apple Mail
    ignoran el CSS moderno; todo lo esencial va en el HTML y el diseño no
    depende de hojas externas.
    """
    primer = (nombre or "").strip().split()[0].capitalize() if (nombre or "").strip() else ""
    saludo = f"Hola {primer}," if primer else "Hola,"

    try:
        from datetime import datetime
        dt = datetime.fromisoformat(vencido_el.replace("Z", "+00:00"))
        fecha = dt.strftime("%d/%m/%Y")
        fecha_larga = dt.strftime("%d de %B").replace(
            "January", "enero").replace("February", "febrero").replace(
            "March", "marzo").replace("April", "abril").replace(
            "May", "mayo").replace("June", "junio").replace(
            "July", "julio").replace("August", "agosto").replace(
            "September", "septiembre").replace("October", "octubre").replace(
            "November", "noviembre").replace("December", "diciembre")
    except Exception:
        fecha = fecha_larga = vencido_el[:10]

    tiene_creditos = creditos > 0
    asunto = f"Tu paquete ilimitado terminó el {fecha}"

    # Bloque de saldo: verde si le quedan créditos, gris si no.
    if tiene_creditos:
        color_saldo = "#059669"
        fondo_saldo = "#ecfdf5"
        borde_saldo = "#10b981"
        texto_saldo = f'<strong style="font-size:26px;color:{color_saldo}">{creditos}</strong>'
        etiqueta_saldo = "créditos disponibles"
        nota_saldo = "Úsalos cuando quieras: no caducan."
    else:
        color_saldo = "#64748b"
        fondo_saldo = "#f8fafc"
        borde_saldo = "#cbd5e1"
        texto_saldo = '<strong style="font-size:26px;color:#64748b">0</strong>'
        etiqueta_saldo = "créditos disponibles"
        nota_saldo = "Activando un paquete nuevo vuelves a consultar al instante."

    return asunto, f"""<!DOCTYPE html>
<html lang="es" xmlns="http://www.w3.org/1999/xhtml">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta name="x-apple-disable-message-reformatting">
  <title>Tu paquete ilimitado terminó</title>
</head>
<body style="margin:0;padding:0;background:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;-webkit-font-smoothing:antialiased">
  <!-- Preheader: texto que se ve en la bandeja junto al asunto -->
  <div style="display:none;max-height:0;overflow:hidden;opacity:0">
    Tu paquete de días ilimitados venció el {fecha_larga}. Tus búsquedas siguen en tu historial.
  </div>

  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f1f5f9;padding:32px 16px">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#ffffff;border-radius:16px;overflow:hidden;box-shadow:0 1px 3px rgba(15,23,42,.08)">

          <!-- ── Cabecera ── -->
          <tr>
            <td style="background:#0b1220;padding:32px 28px;text-align:center">
              <p style="margin:0 0 14px;color:#f59e0b;font-size:11px;font-weight:800;letter-spacing:2.5px;text-transform:uppercase">Bot DNI</p>
              <div style="width:56px;height:56px;margin:0 auto 16px;background:rgba(245,158,11,.14);border-radius:16px;line-height:56px;text-align:center">
                <span style="font-size:26px">&#9203;</span>
              </div>
              <h1 style="margin:0;color:#ffffff;font-size:22px;font-weight:800;line-height:1.3;letter-spacing:-0.4px">
                Tu paquete ilimitado<br>llegó a su fin
              </h1>
              <p style="margin:10px 0 0;color:#94a3b8;font-size:13px;line-height:1.5">
                Estuvo activo hasta el {fecha_larga}
              </p>
            </td>
          </tr>

          <!-- ── Saludo ── -->
          <tr>
            <td style="padding:28px 28px 0">
              <p style="margin:0 0 14px;color:#0f172a;font-size:16px;font-weight:700">{saludo}</p>
              <p style="margin:0;color:#475569;font-size:15px;line-height:1.65">
                Durante los días que estuvo activo pudiste consultar sin contar créditos.
                Ese periodo ya terminó y tu cuenta vuelve al funcionamiento normal.
              </p>
            </td>
          </tr>

          <!-- ── Tarjeta de saldo ── -->
          <tr>
            <td style="padding:22px 28px 0">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
                     style="background:{fondo_saldo};border-left:4px solid {borde_saldo};border-radius:8px">
                <tr>
                  <td style="padding:18px 20px">
                    <p style="margin:0;line-height:1.2">{texto_saldo}</p>
                    <p style="margin:4px 0 0;color:#475569;font-size:13px;font-weight:600">{etiqueta_saldo}</p>
                    <p style="margin:10px 0 0;color:#64748b;font-size:12px;line-height:1.5">{nota_saldo}</p>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- ── Qué sigue ── -->
          <tr>
            <td style="padding:26px 28px 0">
              <p style="margin:0 0 14px;color:#0f172a;font-size:14px;font-weight:800">Qué puedes hacer ahora</p>
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
                <tr>
                  <td style="padding:0 0 10px;color:#475569;font-size:14px;line-height:1.6">
                    <span style="color:#10b981;font-weight:800">&#10003;</span>&nbsp;&nbsp;Seguir consultando con tus créditos
                  </td>
                </tr>
                <tr>
                  <td style="padding:0 0 10px;color:#475569;font-size:14px;line-height:1.6">
                    <span style="color:#10b981;font-weight:800">&#10003;</span>&nbsp;&nbsp;Revisar tus búsquedas anteriores en el historial
                  </td>
                </tr>
                <tr>
                  <td style="padding:0;color:#475569;font-size:14px;line-height:1.6">
                    <span style="color:#f59e0b;font-weight:800">&#8594;</span>&nbsp;&nbsp;Reactivar días ilimitados si los necesitas
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- ── Botón ── -->
          <tr>
            <td style="padding:28px 28px 0" align="center">
              <table role="presentation" cellpadding="0" cellspacing="0">
                <tr>
                  <td style="background:#0071e3;border-radius:10px">
                    <a href="https://bot-dni.vercel.app/creditos"
                       style="display:inline-block;padding:14px 32px;color:#ffffff;font-size:15px;font-weight:700;text-decoration:none;border-radius:10px">
                      Ver paquetes disponibles
                    </a>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- ── Nota sobre historial ── -->
          <tr>
            <td style="padding:24px 28px 0">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
                     style="background:#f8fafc;border-radius:8px">
                <tr>
                  <td style="padding:14px 16px">
                    <p style="margin:0;color:#64748b;font-size:12px;line-height:1.6">
                      <strong style="color:#475569">Tranquilo, no perdiste nada.</strong>
                      Todas tus consultas anteriores siguen guardadas y puedes volver a verlas
                      cuando quieras desde tu historial.
                    </p>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- ── Pie ── -->
          <tr>
            <td style="padding:28px">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
                     style="border-top:1px solid #e2e8f0">
                <tr>
                  <td style="padding-top:18px;text-align:center">
                    <p style="margin:0 0 6px;color:#94a3b8;font-size:11px;line-height:1.6">
                      Recibes este correo porque tuviste un paquete de días ilimitados en Bot DNI.
                    </p>
                    <p style="margin:0;color:#cbd5e1;font-size:11px">
                      Bot DNI &middot; Consultas de datos del Perú
                    </p>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""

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
