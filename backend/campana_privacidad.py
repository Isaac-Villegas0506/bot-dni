"""
Campaña de privacidad del DNI ("¿Qué se puede saber de ti?").

Gancho honesto: no afirma que alguien haya consultado los datos del usuario ni
inventa incidentes. Plantea una pregunta real que el propio usuario puede
responder usando Info DNI y presenta las consultas disponibles.

El módulo sigue el contrato de las demás plantillas de email_campaign:
``construir_correo(nombre, creditos, es_premium)`` devuelve
``(asunto, preheader, html)``. Acepta ``email`` y ``baja_url`` opcionales para
incluir el enlace de baja firmado en el pie.

Uso desde el panel: plantilla "privacidad".
Uso desde el script local: ``enviar_servicios_activos.py``.
"""
from __future__ import annotations

import html
import os

APP_URL = (os.getenv("APP_URL") or "https://www.infodni.online").rstrip("/")
CAMPAIGN = "privacidad_dni_2026_12"

# Paleta de Info DNI: tinta oscura, acento ámbar y superficies claras.
TINTA = "#0B1220"
TINTA_2 = "#111C33"
AMBAR = "#F59E0B"
AMBAR_SUAVE = "#FEF3C7"
VERDE = "#047857"
VERDE_SUAVE = "#ECFDF5"
AZUL = "#2563EB"
GRIS = "#64748B"
BORDE = "#E2E8F0"
FONDO = "#F1F5F9"

# Servicios reales de la web (no se anuncian funciones que no existan).
CONSULTAS = [
    (
        "🪪",
        "Qué datos figuran de ti",
        "Nombres, apellidos, fecha de nacimiento, domicilio y foto de la ficha RENIEC.",
    ),
    (
        "📱",
        "Tus teléfonos y familiares",
        "Líneas asociadas a tu documento, vínculos familiares y reporte del hogar.",
    ),
    (
        "🚗",
        "Tus vehículos y registros",
        "Récord vehicular, datos por placa, SOAT, revisión técnica y propiedades.",
    ),
    (
        "⚖️",
        "Tu historial y trámites",
        "Denuncias, antecedentes, fiscalía, SUNAT, estudios, actas y más.",
    ),
]


def _escapar(valor: str | None) -> str:
    return html.escape((valor or "").strip())


def construir_texto(nombre: str, creditos: int, es_premium: bool, baja_url: str = "") -> str:
    """Versión en texto plano (multipart/alternative) de la misma campaña."""
    limpio = (nombre or "").strip()
    primer = limpio.split()[0].capitalize() if limpio else ""
    saludo = f"Hola, {primer}." if primer else "Hola."
    if es_premium:
        estado = "Tu acceso Premium sigue activo."
    elif creditos > 0:
        estado = (
            f"Tienes {creditos} crédito{'s' if creditos != 1 else ''} disponible"
            f"{'s' if creditos != 1 else ''} en tu cuenta."
        )
    else:
        estado = "Tu cuenta está lista para tu próxima consulta."
    lineas = "\n".join(f"- {titulo}: {detalle}" for _, titulo, detalle in CONSULTAS)
    pie_baja = (
        f"\nSi no quieres recibir más promociones, date de baja aquí: {baja_url}\n"
        if baja_url
        else "\nSi no quieres recibir más promociones, responde con la palabra BAJA.\n"
    )
    return f"""{saludo}

¿Qué se puede saber de ti con solo tu DNI?

Tu documento no es solo un número. Puede estar vinculado a datos de identidad,
teléfonos, familiares, vehículos y registros. Revisar esa información es la
mejor forma de saber qué hay detrás de tu DNI.

{estado}

Esto es lo que puedes revisar en Info DNI:
{lineas}

También puedes consultar datos de terceros, siempre con un fin legítimo y con
su autorización cuando corresponda.

Entra aquí: {APP_URL}

Hazlo con responsabilidad: usa la información solo para fines lícitos.
El equipo de Info DNI
{pie_baja}"""


def _filas_consultas() -> str:
    filas = []
    for icono, titulo, detalle in CONSULTAS:
        filas.append(
            f"""
        <tr><td style="padding:0 0 10px 0;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
                 style="background:#ffffff;border:1px solid {BORDE};border-radius:14px;">
            <tr><td style="padding:14px 16px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
                <tr>
                  <td style="width:34px;vertical-align:top;font-size:21px;line-height:1.2;">{icono}</td>
                  <td style="vertical-align:top;">
                    <div style="font-size:14px;font-weight:800;color:#0f172a;line-height:1.35;">{titulo}</div>
                    <div style="margin-top:4px;font-size:12.5px;line-height:1.55;color:{GRIS};">{detalle}</div>
                  </td>
                </tr>
              </table>
            </td></tr>
          </table>
        </td></tr>"""
        )
    return "".join(filas)


def construir_correo(
    nombre: str,
    creditos: int,
    es_premium: bool,
    email: str = "",
    baja_url: str = "",
) -> tuple[str, str, str]:
    """Devuelve (asunto, preheader, html) personalizados para un destinatario."""
    limpio = (nombre or "").strip()
    primer = limpio.split()[0].capitalize() if limpio else ""
    if primer:
        asunto = f"{primer}, ¿qué se puede saber de ti con solo tu DNI? 👀"
    else:
        asunto = "¿Qué se puede saber de ti con solo tu DNI? 👀"

    preheader = (
        "Revisa qué datos pueden estar asociados a tu documento y descubre "
        "las consultas que tienes disponibles en Info DNI."
    )

    if es_premium:
        estado_titulo = "Tu acceso Premium está activo"
        estado_detalle = "Puedes seguir consultando la información que necesites."
        estado_num = "∞"
        estado_label = "ACCESO PREMIUM"
        estado_color = VERDE
        estado_bg = VERDE_SUAVE
    elif creditos > 0:
        estado_titulo = f"Tienes {creditos} crédito{'s' if creditos != 1 else ''} en tu cuenta"
        estado_detalle = "Úsalos para revisar lo que necesites. Siguen disponibles."
        estado_num = str(creditos)
        estado_label = "CRÉDITOS DISPONIBLES"
        estado_color = AZUL
        estado_bg = "#EFF6FF"
    else:
        estado_titulo = "Tu cuenta está lista"
        estado_detalle = "Entra con el mismo correo de Google, sin registrarte otra vez."
        estado_num = "✓"
        estado_label = "CUENTA ACTIVA"
        estado_color = VERDE
        estado_bg = VERDE_SUAVE

    saludo = f"Hola, {_escapar(primer)}." if primer else "Hola."
    enlace_baja = baja_url or APP_URL
    enlace_baja_visible = _escapar(enlace_baja)
    baja_html = (
        f'<a href="{enlace_baja_visible}" style="color:#64748b;text-decoration:underline;">Darme de baja</a>'
        if baja_url
        else "Responde con la palabra BAJA"
    )

    html_doc = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>Info DNI</title>
</head>
<body style="margin:0;padding:0;background:{FONDO};font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased;">
  <div style="display:none;max-height:0;overflow:hidden;opacity:0;">{preheader}</div>

  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{FONDO};padding:28px 12px;">
    <tr><td align="center">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;border-radius:20px;overflow:hidden;background:#ffffff;">

        <!-- Cabecera de marca -->
        <tr><td style="background:{TINTA};padding:22px 30px;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
            <td style="font-size:15px;font-weight:800;color:#ffffff;letter-spacing:0.4px;">INFO DNI</td>
            <td align="right">
              <span style="display:inline-block;background:{AMBAR};color:{TINTA};font-size:10px;font-weight:800;letter-spacing:0.7px;padding:5px 10px;border-radius:99px;">VERIFICACIÓN PERSONAL</span>
            </td>
          </tr></table>
        </td></tr>

        <!-- Hero con el gancho -->
        <tr><td style="background:{TINTA};padding:10px 30px 34px;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
            <td>
              <div style="font-size:11px;font-weight:800;color:{AMBAR};letter-spacing:1.2px;margin-bottom:12px;">TU DOCUMENTO HABLA DE TI</div>
              <h1 style="margin:0 0 14px;font-size:31px;line-height:1.16;color:#ffffff;font-weight:800;letter-spacing:-0.8px;">
                ¿Qué se puede saber<br>de ti con solo tu DNI?
              </h1>
              <p style="margin:0;font-size:15px;line-height:1.65;color:#cbd5e1;">
                Tu documento no es solo un número. Puede estar vinculado a datos de identidad,
                teléfonos, familiares, vehículos y registros. <strong style="color:#ffffff;">Revisar
                lo que hay detrás de tu DNI</strong> es la mejor forma de estar tranquilo.
              </p>
            </td>
          </tr></table>
        </td></tr>

        <!-- CTA principal -->
        <tr><td style="background:{TINTA};padding:0 30px 32px;" align="center">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
            <tr><td align="center" style="border-radius:12px;background:{AMBAR};">
              <a href="{_escapar(APP_URL)}" style="display:block;padding:17px 28px;font-size:16.5px;font-weight:800;color:{TINTA};text-decoration:none;border-radius:12px;">
                Verificar mi DNI ahora →
              </a>
            </td></tr>
          </table>
          <p style="margin:11px 0 0;font-size:12px;color:#94a3b8;">
            Entra con tu correo de Google. Sin registrarte otra vez.
          </p>
        </td></tr>

        <!-- Saludo + estado de cuenta -->
        <tr><td style="padding:28px 30px 0;">
          <p style="margin:0 0 6px;font-size:15px;line-height:1.65;color:#0f172a;font-weight:700;">{saludo}</p>
          <p style="margin:0;font-size:14px;line-height:1.65;color:#475569;">
            Esto es lo que puedes revisar hoy en <strong style="color:#0f172a;">Info DNI</strong>:
          </p>
        </td></tr>

        <tr><td style="padding:16px 30px 0;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
            {_filas_consultas()}
          </table>
        </td></tr>

        <!-- Tarjeta de saldo / cuenta -->
        <tr><td style="padding:8px 30px 0;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{estado_bg};border:1px solid {estado_color}33;border-radius:14px;">
            <tr><td style="padding:16px 20px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
                <td style="vertical-align:middle;">
                  <div style="font-size:10px;font-weight:800;letter-spacing:1px;color:{estado_color};">{estado_label}</div>
                  <div style="margin-top:5px;font-size:14px;font-weight:800;color:#0f172a;">{estado_titulo}</div>
                  <div style="margin-top:3px;font-size:12.5px;line-height:1.55;color:#475569;">{estado_detalle}</div>
                </td>
                <td align="right" style="width:62px;vertical-align:middle;">
                  <div style="font-size:30px;line-height:1;font-weight:800;color:{estado_color};">{estado_num}</div>
                </td>
              </tr></table>
            </td></tr>
          </table>
        </td></tr>

        <!-- Uso responsable -->
        <tr><td style="padding:20px 30px 0;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#ffffff;border:1px dashed {BORDE};border-radius:14px;">
            <tr><td style="padding:16px 18px;">
              <div style="font-size:13px;font-weight:800;color:#0f172a;margin-bottom:5px;">¿Y los datos de otras personas?</div>
              <p style="margin:0;font-size:13px;line-height:1.6;color:#475569;">
                También puedes consultar información de terceros por DNI. Hazlo siempre
                con un fin legítimo y con su autorización cuando corresponda. En Info DNI
                creemos que la información se usa con responsabilidad.
              </p>
            </td></tr>
          </table>
        </td></tr>

        <!-- Cierre -->
        <tr><td style="padding:24px 30px 26px;" align="center">
          <a href="{_escapar(APP_URL)}" style="display:inline-block;padding:13px 24px;font-size:14px;font-weight:800;color:#ffffff;background:{AZUL};text-decoration:none;border-radius:10px;">
            Entrar a Info DNI
          </a>
          <p style="margin:12px 0 0;font-size:12px;color:#94a3b8;">
            Si el botón no abre, copia este enlace: <span style="color:#64748b;">{_escapar(APP_URL)}</span>
          </p>
        </td></tr>

        <!-- Pie legal y baja -->
        <tr><td style="padding:18px 30px 22px;border-top:1px solid #eef2f7;background:#fafbfc;">
          <p style="margin:0 0 7px;font-size:11.5px;line-height:1.6;color:#94a3b8;">
            Recibes este correo porque tienes una cuenta registrada en Info DNI.
          </p>
          <p style="margin:0 0 7px;font-size:11.5px;line-height:1.6;color:#94a3b8;">
            Usa la información solo para fines lícitos y respeta la privacidad de los demás.
          </p>
          <p style="margin:0;font-size:11.5px;line-height:1.6;color:#94a3b8;">
            ¿No quieres recibir más promociones? {baja_html}.
          </p>
        </td></tr>

      </table>
    </td></tr>
  </table>
</body>
</html>"""

    return asunto, preheader, html_doc
