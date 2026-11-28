"""
Contenido de la campaña "visual": correo con enfoque de casos de uso.

Diseño distinto a las dos campañas anteriores (reactivación y novedades):
esa usaba cabecera azul y una lista de consultas; esta usa cabecera oscura con
acento ámbar, un bloque de "3 pasos", casos de uso reales y una tabla de qué
incluye cada tipo de consulta.

Campaña: campana_visual_2026_11
"""
from __future__ import annotations

APP_URL = "https://bot-dni.vercel.app"
CAMPAIGN = "campana_visual_2026_11"

# Paleta propia, distinta a las campañas anteriores.
TINTA = "#0b1220"        # fondo cabecera
TINTA_2 = "#111c33"      # fondo secciones oscuras
AMBAR = "#f59e0b"        # acento principal
AMBAR_SUAVE = "#fef3c7"
VERDE = "#059669"
VERDE_SUAVE = "#ecfdf5"
GRIS = "#64748b"
BORDE = "#e2e8f0"
FONDO = "#f1f5f9"

# Casos de uso: el gancho del correo (más concreto que "estas son las consultas")
CASOS = [
    ("🔎", "Antes de contratar a alguien",
     "Verifica que el nombre, el DNI y el domicilio coincidan con lo que te dicen."),
    ("📱", "Para recuperar un contacto",
     "Si perdiste el número de una persona, búscalo por su DNI."),
    ("🏠", "Para un trámite familiar",
     "Obtén el árbol genealógico y el reporte del hogar en un solo paso."),
    ("🚗", "Antes de comprar un vehículo",
     "Consulta el récord por placa y confirma que no tenga denuncias."),
]

# Bloque de pasos: hace el correo accionable, no solo informativo.
PASOS = [
    ("1", "Entra con tu Google", "Un clic. Es la misma cuenta que ya usas."),
    ("2", "Escribe el DNI o el nombre", "Sin formularios largos ni registros nuevos."),
    ("3", "Recibe la ficha", "Datos, fotos y documentos listos para descargar."),
]

# Qué entrega cada consulta, agrupado por utilidad.
ENTREGAS = [
    ("Datos de la persona", "Nombres, apellidos, fecha de nacimiento, sexo, estado civil, instrucción y domicilio completo."),
    ("Documento y foto", "Foto del titular, firma y huellas. Fichas C4 y DNI virtual en imagen."),
    ("Contacto", "Todas las líneas telefónicas a su nombre, con operador y periodo."),
    ("Entorno familiar", "Padres, hijos, convivientes y el reporte SISFOH del hogar."),
    ("Historial legal", "Denuncias policiales, antecedentes penales, judiciales y fiscales."),
    ("Vehículos", "Récord vehicular y datos del automotor a partir de la placa."),
]


def _filas_casos() -> str:
    html = []
    for icono, titulo, detalle in CASOS:
        html.append(f"""
        <tr><td style="padding:0 0 12px 0;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
                 style="background:#ffffff;border:1px solid {BORDE};border-radius:14px;">
            <tr><td style="padding:16px 18px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
                <tr>
                  <td style="width:38px;vertical-align:top;font-size:22px;line-height:1.2;">{icono}</td>
                  <td style="vertical-align:top;padding-left:4px;">
                    <div style="font-size:14.5px;font-weight:800;color:#0f172a;line-height:1.35;">{titulo}</div>
                    <div style="margin-top:5px;font-size:13px;line-height:1.6;color:{GRIS};">{detalle}</div>
                  </td>
                </tr>
              </table>
            </td></tr>
          </table>
        </td></tr>""")
    return "".join(html)


def _filas_pasos() -> str:
    html = []
    for num, titulo, detalle in PASOS:
        html.append(f"""
        <tr>
          <td style="width:44px;vertical-align:top;padding:0 0 16px 0;">
            <div style="width:30px;height:30px;border-radius:99px;background:{AMBAR};color:{TINTA};
                        font-size:14px;font-weight:800;text-align:center;line-height:30px;">{num}</div>
          </td>
          <td style="vertical-align:top;padding:0 0 16px 0;">
            <div style="font-size:14px;font-weight:700;color:#ffffff;line-height:1.35;">{titulo}</div>
            <div style="margin-top:3px;font-size:12.5px;line-height:1.55;color:#94a3b8;">{detalle}</div>
          </td>
        </tr>""")
    return "".join(html)


def _filas_entregas() -> str:
    html = []
    for titulo, detalle in ENTREGAS:
        html.append(f"""
        <tr>
          <td style="padding:11px 0;border-bottom:1px solid {BORDE};vertical-align:top;">
            <div style="font-size:13.5px;font-weight:700;color:#0f172a;">{titulo}</div>
            <div style="margin-top:3px;font-size:12.5px;line-height:1.6;color:{GRIS};">{detalle}</div>
          </td>
        </tr>""")
    return "".join(html)


def construir_correo(nombre: str, creditos: int, es_premium: bool) -> tuple[str, str, str]:
    """Devuelve (asunto, preheader, html)."""
    primer = (nombre or "").strip().split()[0].capitalize() if (nombre or "").strip() else ""

    if es_premium:
        asunto = f"{primer}, todo sobre una persona en 30 segundos" if primer \
            else "Todo sobre una persona en 30 segundos"
        preheader = "DNI, teléfonos, familia, denuncias y vehículos. Tu Premium ya está activo."
        gancho = "Tu cuenta Premium está activa. Estas son todas las consultas que ya puedes hacer."
    elif creditos > 0:
        asunto = f"{primer}, te quedan {creditos} crédito{'s' if creditos != 1 else ''}: úsalos así" if primer \
            else f"Te quedan {creditos} crédito{'s' if creditos != 1 else ''}: úsalos así"
        preheader = "Ideas concretas para aprovechar tus créditos antes de que los olvides."
        gancho = f"Tienes {creditos} crédito{'s' if creditos != 1 else ''} disponibles. Aquí van ideas para usarlos."
    else:
        asunto = f"{primer}, ¿qué se puede averiguar con un DNI?" if primer \
            else "¿Qué se puede averiguar con un DNI?"
        preheader = "Más de lo que imaginas: teléfonos, familia, denuncias y vehículos."
        gancho = "Empieza gratis: las dos primeras consultas no cuestan nada."

    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
</head>
<body style="margin:0;padding:0;background:{FONDO};font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased;">
  <div style="display:none;max-height:0;overflow:hidden;opacity:0;">{preheader}</div>

  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{FONDO};padding:28px 12px;">
    <tr><td align="center">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;border-radius:20px;overflow:hidden;box-shadow:0 10px 32px rgba(11,18,32,0.12);">

        <!-- HERO oscuro con acento ámbar -->
        <tr><td style="background:{TINTA};padding:0;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
            <tr><td style="padding:30px 32px 0;">
              <table role="presentation" width="100%"><tr>
                <td style="font-size:13px;font-weight:800;color:#ffffff;letter-spacing:1.6px;">BOT DNI</td>
                <td align="right">
                  <span style="display:inline-block;background:{AMBAR};color:{TINTA};font-size:10px;font-weight:800;
                               letter-spacing:0.8px;padding:5px 10px;border-radius:99px;">
                    CONSULTAS EN LÍNEA
                  </span>
                </td>
              </tr></table>
            </td></tr>
            <tr><td style="padding:22px 32px 0;">
              <h1 style="margin:0;font-size:32px;line-height:1.16;color:#ffffff;font-weight:800;letter-spacing:-1px;">
                Todo sobre una persona<br>
                <span style="color:{AMBAR};">en 30 segundos</span>
              </h1>
            </td></tr>
            <tr><td style="padding:14px 32px 26px;">
              <p style="margin:0;font-size:15px;line-height:1.65;color:#cbd5e1;">{gancho}</p>
            </td></tr>
            <!-- Barra de datos -->
            <tr><td style="padding:0 32px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
                     style="background:{TINTA_2};border-radius:12px;">
                <tr>
                  <td align="center" style="padding:15px 6px;">
                    <div style="font-size:23px;font-weight:800;color:{AMBAR};line-height:1;">10</div>
                    <div style="margin-top:4px;font-size:10px;font-weight:700;color:#94a3b8;letter-spacing:0.6px;">CONSULTAS</div>
                  </td>
                  <td align="center" style="padding:15px 6px;">
                    <div style="font-size:23px;font-weight:800;color:#ffffff;line-height:1;">30s</div>
                    <div style="margin-top:4px;font-size:10px;font-weight:700;color:#94a3b8;letter-spacing:0.6px;">PROMEDIO</div>
                  </td>
                  <td align="center" style="padding:15px 6px;">
                    <div style="font-size:23px;font-weight:800;color:#ffffff;line-height:1;">{creditos}</div>
                    <div style="margin-top:4px;font-size:10px;font-weight:700;color:#94a3b8;letter-spacing:0.6px;">TUS CRÉDITOS</div>
                  </td>
                </tr>
              </table>
            </td></tr>
            <!-- Pasos dentro del hero -->
            <tr><td style="padding:26px 32px 30px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
                {_filas_pasos()}
              </table>
            </td></tr>
          </table>
        </td></tr>

        <!-- CTA inmediato tras el hero -->
        <tr><td style="background:{TINTA};padding:0 32px 30px;" align="center">
          <table role="presentation" cellpadding="0" cellspacing="0" width="100%">
            <tr><td align="center" style="border-radius:12px;background:{AMBAR};">
              <a href="{APP_URL}" style="display:block;padding:17px 28px;font-size:16.5px;font-weight:800;
                                        color:{TINTA};text-decoration:none;border-radius:12px;letter-spacing:-0.2px;">
                Hacer una consulta ahora →
              </a>
            </td></tr>
          </table>
          <p style="margin:11px 0 0;font-size:12px;color:#94a3b8;">
            Con tu correo de Google. Sin registrarte otra vez.
          </p>
        </td></tr>

        <!-- Casos de uso -->
        <tr><td style="background:#ffffff;padding:30px 32px 0;">
          <div style="font-size:11px;font-weight:800;letter-spacing:1.3px;color:{GRIS};margin-bottom:14px;">
            ¿PARA QUÉ TE SIRVE?
          </div>
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
            {_filas_casos()}
          </table>
        </td></tr>

        <!-- Qué incluye -->
        <tr><td style="background:#ffffff;padding:20px 32px 0;">
          <div style="font-size:11px;font-weight:800;letter-spacing:1.3px;color:{GRIS};margin-bottom:6px;">
            QUÉ RECIBES
          </div>
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
            {_filas_entregas()}
          </table>
        </td></tr>

        <!-- Cierre + CTA final -->
        <tr><td style="background:#ffffff;padding:26px 32px 8px;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
                 style="background:{AMBAR_SUAVE};border:1px solid #fde68a;border-radius:14px;">
            <tr><td style="padding:16px 18px;">
              <div style="font-size:13.5px;font-weight:800;color:#92400e;margin-bottom:4px;">
                {"Tu acceso Premium ya está activo" if es_premium else "Cómo empiezas"}
              </div>
              <div style="font-size:12.5px;line-height:1.6;color:#92400e;">
                {"Entra y usa las 10 consultas sin límite de créditos." if es_premium
                  else "Las consultas de RENIEC y teléfonos son gratis. Las premium se pagan con créditos: ganas 1 cada 24 h o los compras con Yape."}
              </div>
            </td></tr>
          </table>
        </td></tr>

        <tr><td style="background:#ffffff;padding:18px 32px 26px;">
          <table role="presentation" cellpadding="0" cellspacing="0" width="100%">
            <tr><td align="center" style="border-radius:12px;background:{TINTA};">
              <a href="{APP_URL}" style="display:block;padding:15px 26px;font-size:15.5px;font-weight:800;
                                        color:#ffffff;text-decoration:none;border-radius:12px;">
                Abrir Bot DNI →
              </a>
            </td></tr>
          </table>
          <p style="margin:16px 0 0;font-size:13.5px;line-height:1.6;color:#475569;">
            ¿Dudas? Responde a este correo y te contestamos.<br>
            <strong style="color:#0f172a;">El equipo de Bot DNI</strong>
          </p>
        </td></tr>

        <!-- Pie -->
        <tr><td style="background:#f8fafc;padding:16px 32px 22px;border-top:1px solid {BORDE};">
          <p style="margin:0 0 5px;font-size:11.5px;line-height:1.6;color:#94a3b8;">
            Recibes este correo porque tienes una cuenta en Bot DNI.
          </p>
          <p style="margin:0;font-size:11.5px;line-height:1.6;color:#94a3b8;">
            ¿No quieres más avisos? Responde con la palabra <strong>BAJA</strong>.
          </p>
        </td></tr>

      </table>
      <p style="margin:16px 0 0;font-size:11px;color:#94a3b8;">
        Si el botón no abre: <a href="{APP_URL}" style="color:{TINTA};word-break:break-all;">{APP_URL}</a>
      </p>
    </td></tr>
  </table>
</body>
</html>"""
    return asunto, preheader, html
