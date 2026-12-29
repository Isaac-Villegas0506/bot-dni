"""
Envío masivo de correos desde el servidor, con control desde el panel admin.

Diseño
------
El trabajo avanza en tandas cortas dentro de una tarea de fondo. Si Render
reinicia el proceso (deploy, suspensión del plan free), `email_log` marca lo ya
enviado y la siguiente llamada a `iniciar()` continúa donde quedó, sin repetir
a nadie.

Transporte
----------
`_send_email_sync` usa Gmail por defecto (SMTP con contraseña de aplicación).
El tope diario de 300 se conserva para no agotar la cuota de Gmail.
acercarse al límite para no provocar un rechazo en cascada.

Plantillas
----------
Cada plantilla es un módulo con `construir_correo(nombre, creditos, premium)`
que devuelve (asunto, preheader, html) o (asunto, html).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import time
from datetime import datetime, timezone
from urllib.parse import quote

import psycopg2
from dotenv import load_dotenv
from email.mime.multipart import MIMEMultipart

from email_utils import (
    CLASE_AUTH,
    CLASE_CONFIG,
    CLASE_PERMANENTE,
    GmailMarketingTransport,
    _send_email_sync,
    construir_mensaje_marketing,
    clasificar_error_smtp,
    gmail_marketing_config,
)
import brevo_client

load_dotenv()

APP_URL = os.getenv("APP_URL", "https://www.infodni.online")
SMTP_USER = os.getenv("SMTP_USER") or ""

BATCH_SIZE = 20          # correos por tanda antes de soltar el proceso
PAUSA_DEFECTO = 2.0      # segundos entre envíos del lote

# Cuota real de Google para una cuenta de Gmail gratuita con MailApp:
#   · 100 destinatarios/día (developers.google.com/apps-script/guides/services/quotas)
#   · 50 destinatarios por mensaje  · 6 min de ejecución por llamada
# Se deja margen para no chocar con el tope. Si el envío va por SMTP directo
# (desarrollo local) el límite de Gmail es 500/día; se usa 90 igualmente para que
# el tope no dependa del camino.
LIMITE_APPS_SCRIPT_DIA = 100
MARGEN_SEGURIDAD = 10
LIMITE_DIA = LIMITE_APPS_SCRIPT_DIA - MARGEN_SEGURIDAD      # 90 correos/día
LIMITE_GMAIL_SMTP_DIA = 400   # Gmail gratuito: 500/día, con margen de seguridad


def _limite_diario_activo() -> int:
    """Tope real según el transporte: 90 en Apps Script, 400 en Gmail SMTP."""
    try:
        import email_service_client
        if email_service_client.disponible():
            return LIMITE_DIA
    except Exception:
        pass
    try:
        valor = int(os.getenv("EMAIL_DAILY_LIMIT") or LIMITE_GMAIL_SMTP_DIA)
    except (TypeError, ValueError):
        valor = LIMITE_GMAIL_SMTP_DIA
    return max(1, min(valor, 500))

# Compatibilidad con el nombre anterior usado por estado_actual/paneles.
LIMITE_BREVO_DIA = LIMITE_DIA

_TOKEN_BAJA_RE = "hmac-sha256"

# ── Plantillas disponibles ───────────────────────────────────────────────────
# clave -> (etiqueta para el panel, nombre del módulo, id de campaña)
PLANTILLAS = {
    "privacidad": {
        "etiqueta": "Privacidad del DNI (gancho)",
        "modulo": "campana_privacidad",
    },
    "visual": {
        "etiqueta": "Consultas y novedades",
        "modulo": "campana_contenido",
    },
    "novedades": {
        "etiqueta": "Novedades de consultas",
        "modulo": "enviar_novedades",
    },
    "reactivacion": {
        "etiqueta": "Reactivación (volvimos)",
        "modulo": "enviar_reactivacion",
    },
}

# Segmentos de destinatarios
SEGMENTOS = {
    "todos": "Todos los usuarios con correo",
    "con_creditos": "Solo con créditos disponibles",
    "premium": "Solo Premium",
    "sin_creditos": "Solo sin créditos (para reactivar)",
}

# Estado en memoria del proceso actual.
_estado = {
    "corriendo": False,
    "enviados": 0,
    "fallidos": 0,
    "total": 0,
    "ultimo": None,
    "iniciado": None,
    "terminado": False,
    "plantilla": None,
    "segmento": None,
    "pausa": PAUSA_DEFECTO,
    "motivo_parada": None,
}
_lock = asyncio.Lock()

# Tope de correos de PRUEBA por hora (no consumen la cuota diaria de campaña).
_MAX_PRUEBAS_POR_HORA = 10
_pruebas_envio: list[float] = []


# ── Conexión ─────────────────────────────────────────────────────────────────
def _conectar():
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL no configurada")
    return psycopg2.connect(url)


def asegurar_tabla(con) -> None:
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS email_log (
                id SERIAL PRIMARY KEY,
                email TEXT NOT NULL,
                campaign TEXT NOT NULL,
                estado TEXT NOT NULL,
                error TEXT,
                enviado_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE INDEX IF NOT EXISTS idx_email_log_campaign
            ON email_log (campaign, estado)
        """)
        cur.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_email_log_unico
            ON email_log (email, campaign)
        """)
        # Supresión: bajas voluntarias y rebotes permanentes. Una dirección en
        # esta tabla no vuelve a recibir promociones (protege la reputación).
        cur.execute("""
            CREATE TABLE IF NOT EXISTS promo_suppression (
                email TEXT PRIMARY KEY,
                motivo TEXT NOT NULL,
                creado_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        # Estado del envío compartido entre el panel (otro proceso) y el
        # script local `enviar_servicios_activos.py`: así el panel muestra el
        # progreso en vivo aunque el envío lo haga el script.
        cur.execute("""
            CREATE TABLE IF NOT EXISTS email_campaign_run (
                campaign VARCHAR(120) PRIMARY KEY,
                plantilla VARCHAR(60),
                segmento VARCHAR(40),
                pausa DOUBLE PRECISION,
                total INTEGER NOT NULL DEFAULT 0,
                enviados INTEGER NOT NULL DEFAULT 0,
                fallidos INTEGER NOT NULL DEFAULT 0,
                pendientes INTEGER NOT NULL DEFAULT 0,
                ultimo TEXT,
                iniciado TIMESTAMPTZ DEFAULT NOW(),
                terminado BOOLEAN NOT NULL DEFAULT FALSE,
                motivo_parada TEXT,
                origen VARCHAR(20) DEFAULT 'panel',
                actualizado TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        cur.execute(
            "ALTER TABLE email_campaign_run ADD COLUMN IF NOT EXISTS origen VARCHAR(20) DEFAULT 'panel'"
        )
    con.commit()


def _suprimir(con, email: str, motivo: str) -> None:
    with con.cursor() as cur:
        cur.execute(
            """
            INSERT INTO promo_suppression (email, motivo)
            VALUES (%s, %s)
            ON CONFLICT (email) DO NOTHING
            """,
            (email.strip().lower(), motivo[:200]),
        )
    con.commit()


def _suprimido(con, email: str) -> bool:
    with con.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM promo_suppression WHERE email = lower(%s) LIMIT 1",
            (email.strip(),),
        )
        return cur.fetchone() is not None


# ── Destinatarios ────────────────────────────────────────────────────────────
_FILTROS = {
    "todos": "",
    "con_creditos": "AND u.credits > 0",
    "premium": "AND u.is_premium = TRUE",
    "sin_creditos": "AND u.credits = 0 AND u.is_premium = FALSE",
}


def _filtro_emails(emails) -> tuple[str, list[str]]:
    """Cláusula SQL parametrizada para destinatarios explícitos.

    Devuelve ``(fragmento_sql, parametros)``. Si no se pasó lista se usa el
    segmento (fragmento vacío). Las direcciones viajan como parámetro ``%s``
    (``= ANY(%s)``), nunca interpoladas en el texto de la consulta.
    """
    if not emails:
        return "", []
    limpios = []
    for e in emails:
        texto = str(e or "").strip().lower()
        if "@" in texto and len(texto) <= 320 and not any(c.isspace() for c in texto):
            limpios.append(texto)
    if not limpios:
        return "AND FALSE", []
    return "AND lower(u.email) = ANY(%s)", [list(dict.fromkeys(limpios))]


def contar(con, campaña: str, segmento: str = "todos", emails=None) -> dict:
    filtro = _FILTROS.get(segmento, "")
    fragmento_email, params_email = _filtro_emails(emails)
    with con.cursor() as cur:
        cur.execute(f"""
            SELECT COUNT(*) FROM users u
            WHERE u.email IS NOT NULL AND u.email <> '' AND u.email LIKE '%%@%%'
              AND COALESCE(u.status, 'active') = 'active'
              {filtro}
              {fragmento_email}
              AND NOT EXISTS (
                  SELECT 1 FROM promo_suppression s WHERE s.email = lower(u.email)
              )
        """, tuple(params_email))
        total = cur.fetchone()[0]
        cur.execute("""
            SELECT COUNT(*) FROM email_log WHERE campaign = %s AND estado = 'ok'
        """, (campaña,))
        enviados = cur.fetchone()[0]
        cur.execute("""
            SELECT COUNT(*) FROM email_log WHERE campaign = %s AND estado = 'error'
        """, (campaña,))
        fallidos = cur.fetchone()[0]
    return {
        "total": total,
        "enviados": enviados,
        "fallidos": fallidos,
        "pendientes": max(0, total - enviados),
    }


def _pendientes(con, campaña: str, segmento: str, limite: int, emails=None) -> list[tuple]:
    filtro = _FILTROS.get(segmento, "")
    fragmento_email, params_email = _filtro_emails(emails)
    with con.cursor() as cur:
        cur.execute(f"""
            SELECT u.email, u.full_name, u.credits, u.is_premium
            FROM users u
            WHERE u.email IS NOT NULL AND u.email <> '' AND u.email LIKE '%%@%%'
              AND COALESCE(u.status, 'active') = 'active'
              {filtro}
              {fragmento_email}
              AND NOT EXISTS (
                  SELECT 1 FROM email_log l
                  WHERE l.email = u.email AND l.campaign = %s AND l.estado = 'ok'
              )
              AND NOT EXISTS (
                  SELECT 1 FROM promo_suppression s
                  WHERE s.email = lower(u.email)
              )
            ORDER BY u.created_at DESC
            LIMIT %s
        """, (campaña, *params_email, limite))
        return cur.fetchall()


def _registrar(con, email: str, campaña: str, estado: str, error: str | None = None) -> None:
    with con.cursor() as cur:
        cur.execute("""
            INSERT INTO email_log (email, campaign, estado, error)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (email, campaign) DO UPDATE
            SET estado = EXCLUDED.estado, error = EXCLUDED.error, enviado_at = NOW()
        """, (email, campaña, estado, error))
    con.commit()


def guardar_estado_envio(con, campana: str, **datos) -> bool:
    """Guarda el avance de una campaña para que el panel lo vea en vivo.

    Lo usan tanto el bucle del panel como el script local. `actualizado` cambia
    en cada llamada; el panel considera activo un envío si no está terminado y
    se actualizó en los últimos minutos (así un proceso caído no queda
    "enviando" para siempre).
    """
    campos = {
        "plantilla": datos.get("plantilla"),
        "segmento": datos.get("segmento") or "todos",
        "pausa": datos.get("pausa"),
        "total": int(datos.get("total") or 0),
        "enviados": int(datos.get("enviados") or 0),
        "fallidos": int(datos.get("fallidos") or 0),
        "pendientes": int(datos.get("pendientes") or 0),
        "ultimo": datos.get("ultimo"),
        "terminado": bool(datos.get("terminado")),
        "motivo_parada": datos.get("motivo_parada"),
        "origen": datos.get("origen") or "panel",
    }
    try:
        with con.cursor() as cur:
            cur.execute("""
                INSERT INTO email_campaign_run
                    (campaign, plantilla, segmento, pausa, total, enviados,
                     fallidos, pendientes, ultimo, iniciado, terminado,
                     motivo_parada, origen, actualizado)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), %s, %s, %s, NOW())
                ON CONFLICT (campaign) DO UPDATE SET
                    plantilla = COALESCE(EXCLUDED.plantilla, email_campaign_run.plantilla),
                    segmento = EXCLUDED.segmento,
                    pausa = COALESCE(EXCLUDED.pausa, email_campaign_run.pausa),
                    total = EXCLUDED.total,
                    enviados = EXCLUDED.enviados,
                    fallidos = EXCLUDED.fallidos,
                    pendientes = EXCLUDED.pendientes,
                    ultimo = EXCLUDED.ultimo,
                    terminado = EXCLUDED.terminado,
                    motivo_parada = EXCLUDED.motivo_parada,
                    origen = COALESCE(EXCLUDED.origen, email_campaign_run.origen),
                    actualizado = NOW()
            """, (
                campana, campos["plantilla"], campos["segmento"], campos["pausa"],
                campos["total"], campos["enviados"], campos["fallidos"],
                campos["pendientes"], campos["ultimo"], campos["terminado"],
                (campos["motivo_parada"] or "")[:500] or None, campos["origen"],
            ))
        con.commit()
        return True
    except Exception as exc:  # noqa: BLE001
        try:
            con.rollback()
        except Exception:
            pass
        print(f"[CORREO] No se pudo guardar el estado de la campaña: {exc}")
        return False


def leer_ultimo_estado_envio(con) -> dict | None:
    """Última fila de `email_campaign_run` serializada, o None."""
    try:
        with con.cursor() as cur:
            cur.execute("""
                SELECT campaign, plantilla, segmento, pausa, total, enviados,
                       fallidos, pendientes, ultimo, iniciado, terminado,
                       motivo_parada, origen, actualizado
                FROM email_campaign_run
                ORDER BY actualizado DESC
                LIMIT 1
            """)
            fila = cur.fetchone()
        if not fila:
            return None
        from datetime import datetime as _dt, timezone as _tz
        actualizado = fila[13]
        corriendo = bool(fila[10]) is False
        if corriendo and actualizado is not None:
            try:
                ahora = _dt.now(_tz.utc)
                if getattr(actualizado, "tzinfo", None) is None:
                    actualizado = actualizado.replace(tzinfo=_tz.utc)
                corriendo = (ahora - actualizado).total_seconds() <= 180
            except Exception:
                corriendo = False
        return {
            "campaign": fila[0],
            "plantilla": fila[1],
            "segmento": fila[2],
            "pausa": fila[3],
            "total": int(fila[4] or 0),
            "enviados": int(fila[5] or 0),
            "fallidos": int(fila[6] or 0),
            "pendientes": int(fila[7] or 0),
            "ultimo": fila[8],
            "iniciado": fila[9].isoformat() if hasattr(fila[9], "isoformat") else (fila[9] or None),
            "terminado": bool(fila[10]),
            "motivo_parada": fila[11],
            "origen": fila[12] or "panel",
            "actualizado": actualizado.isoformat() if hasattr(actualizado, "isoformat") else (actualizado or None),
            "corriendo": corriendo,
        }
    except Exception:
        return None


def _envio_externo_activo(con) -> dict | None:
    """Devuelve la campaña activa (de cualquier proceso) o None."""
    run = leer_ultimo_estado_envio(con)
    if run and run.get("corriendo") and not run.get("terminado"):
        return run
    return None


def _secreto_baja() -> bytes:
    """Secreto para firmar el enlace de baja (nunca se expone al navegador ni en logs).

    Prioridad: UNSUBSCRIBE_SECRET → SECRET_KEY → JWT_SECRET_KEY. Si ninguno está
    configurado se usa una clave derivada para que la baja local siga funcionando;
    en producción hay que definir UNSUBSCRIBE_SECRET propio.
    """
    base = (
        os.getenv("UNSUBSCRIBE_SECRET")
        or os.getenv("SECRET_KEY")
        or os.getenv("JWT_SECRET_KEY")
        or "infodni-promo-baja-local"
    )
    return hashlib.sha256(base.encode("utf-8")).digest()


def firma_baja(email: str, campana: str) -> str:
    """Firma HMAC-SHA256 corta usada en el enlace de baja (verificable por el backend)."""
    return hmac.new(
        _secreto_baja(), f"{email.strip().lower()}|{campana}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]


def verificar_firma_baja(email: str, campana: str, token: str) -> bool:
    """Comparación en tiempo constante de la firma."""
    return hmac.compare_digest(firma_baja(email, campana), str(token or ""))


def registrar_baja(email: str, motivo: str = "baja_voluntaria") -> bool:
    """Registra la dirección en promo_suppression (baja o rebote permanente)."""
    if "@" not in (email or ""):
        return False
    con = _conectar()
    try:
        asegurar_tabla(con)
        _suprimir(con, email, motivo)
        return True
    finally:
        try:
            con.close()
        except Exception:
            pass


# ── Plantillas ───────────────────────────────────────────────────────────────
def _cargar_plantilla(clave: str):
    """Importa el módulo de la plantilla y devuelve su construir_correo."""
    import importlib

    datos = PLANTILLAS.get(clave)
    if not datos:
        raise ValueError(f"Plantilla desconocida: {clave}")
    modulo = importlib.import_module(datos["modulo"])
    if not hasattr(modulo, "construir_correo"):
        raise ValueError(f"{datos['modulo']} no expone construir_correo")
    return modulo.construir_correo


def _asunto_html(
    nombre: str, creditos: int, premium: bool, clave: str,
    email: str = "", campana: str = "",
) -> tuple[str, str]:
    """Normaliza la salida de las plantillas: 2 o 3 valores.

    Las plantillas nuevas aceptan ``email`` y ``baja_url`` para incluir en el
    pie el enlace de baja firmado; las antiguas (3 argumentos) siguen
    funcionando sin cambios.
    """
    construir = _cargar_plantilla(clave)
    baja_url = _enlace_baja(email, campana or clave) if email else ""
    try:
        salida = construir(
            nombre, creditos, premium, email=email, baja_url=baja_url,
        )
    except TypeError:
        # Plantillas heredadas: construir_correo(nombre, creditos, premium).
        salida = construir(nombre, creditos, premium)
    if len(salida) == 3:
        asunto, _preheader, html = salida
    else:
        asunto, html = salida
    return asunto, html


# Variables que el HTML propio del panel puede usar. Se sustituyen POR
# DESTINATARIO antes de enviar. Los valores del usuario se escapan para HTML.
_VARS_HTML = ("nombre", "primer_nombre", "email", "creditos", "premium",
              "premium_texto", "app_url", "baja_url", "anio")


def _vars_correo(nombre: str = "", email: str = "", creditos: int = 0,
                 premium: bool = False, baja_url: str = "") -> dict[str, str]:
    """Valores escapados para las variables que el admin escriba en su HTML."""
    import html as _html
    limpio = (nombre or "").strip()
    primer = limpio.split()[0].capitalize() if limpio else ""
    return {
        "nombre": _html.escape(limpio or "amigo"),
        "primer_nombre": _html.escape(primer or "hola"),
        "email": _html.escape((email or "").strip()),
        "creditos": str(int(creditos or 0)),
        "premium": "true" if premium else "false",
        "premium_texto": "Premium" if premium else "Gratis",
        "app_url": _html.escape(APP_URL.rstrip("/")),
        "baja_url": _html.escape(baja_url or ""),
        "anio": str(datetime.now().year),
    }


def _aplicar_vars(texto: str, valores: dict[str, str]) -> str:
    """Sustituye ``{nombre}``, ``{creditos}``... Solo toca los tokens conocidos.

    No usa ``str.format``: el HTML lleva llaves de CSS (``.x{color:red}``) que
    harían fallar el formateo. Se reemplazan únicamente los nombres de
    ``_VARS_HTML`` y se dejan intactas todas las demás llaves.
    """
    import re as _re
    salida = str(texto or "")
    for clave in _VARS_HTML:
        patron = _re.compile(r"\{" + clave + r"\}")
        salida = patron.sub(lambda m, v=valores.get(clave, ""): v, salida)
    return salida


def _correo_personalizado(nombre: str, asunto: str, html: str, email: str = "",
                          creditos: int = 0, premium: bool = False,
                          baja_url: str = "") -> tuple[str, str]:
    """Redacción propia del admin con variables por destinatario.

    Sustituye las variables de ``_VARS_HTML`` en el asunto y en el HTML; si no
    aparecen, se usa el texto tal cual. Devuelve ``(asunto, html)``.
    """
    valores = _vars_correo(nombre, email, creditos, premium, baja_url)
    return _aplicar_vars(asunto, valores), _aplicar_vars(html, valores)


def _enlace_baja(email: str, campana: str) -> str:
    """Enlace de baja con token HMAC: el buzón decide y la baja es verificable."""
    token = firma_baja(email, campana)
    return f"{APP_URL.rstrip('/')}/api/promo/unsubscribe?email={quote(email)}&c={quote(campana)}&t={token}"


def construir_msg(email: str, subject: str, html: str, campana: str = "") -> MIMEMultipart:
    """MIMEMultipart de promoción con el remitente de marketing y cabecera de baja.

    Reutiliza ``construir_mensaje_marketing`` de email_utils: el remitente es
    siempre GMAIL_EMAIL (PromosInfodni@gmail.com), nunca SMTP_USER, y añade
    List-Unsubscribe / List-Unsubscribe-Post (RFC 8058) para la baja.
    """
    return construir_mensaje_marketing(
        destinatario=email,
        asunto=subject,
        html=html,
        unsubscribe_url=_enlace_baja(email, campana or "promo"),
    )


class _FalloEnvio(RuntimeError):
    """Fallo de envío ya clasificado por el servicio local (para reusar el trato)."""

    def __init__(self, clase: dict):
        super().__init__(clase.get("mensaje") or "Fallo de envío")
        self.clase = clase


# ── Bucle de envío ───────────────────────────────────────────────────────────
def _proveedor_activo() -> str:
    """'gmail' (por defecto) o 'brevo' si el dueño lo pide con EMAIL_PROVIDER."""
    return (os.getenv("EMAIL_PROVIDER") or "gmail").strip().lower()


def _enviar_uno(transporte, msg, destinatario: str = "", asunto: str = "",
                html: str = "", unsubscribe_url: str | None = None) -> dict | None:
    """Envía un MIME por la sesión Gmail abierta, por Brevo o por la web app.

    Si ``EMAIL_SERVICE_URL`` está configurado (la web app de Apps Script con
    MailApp), el correo se delega por HTTP firmado. En ese caso se devuelve la
    respuesta del servicio para clasificar el error.
    """
    import email_service_client

    if email_service_client.disponible():
        return email_service_client.enviar(
            destinatario, asunto, html, unsubscribe_url
        )
    if _proveedor_activo() == "brevo":
        _send_email_sync(msg)
        return None
    transporte.send(msg)
    return None


def _correos_enviados_hoy() -> int:
    try:
        con = _conectar()
        with con.cursor() as cur:
            cur.execute("""
                SELECT COUNT(*) FROM email_log
                WHERE estado IN ('ok', 'error') AND enviado_at::date = CURRENT_DATE
            """)
            n = cur.fetchone()[0]
        con.close()
        return n
    except Exception:
        return 0


async def _bucle_envio(
    campaña: str,
    plantilla: str,
    segmento: str,
    pausa: float,
    emails: list[str] | None = None,
    asunto_clave: str = "",
    html_clave: str = "",
) -> None:
    global _estado
    con = None
    transporte = None
    try:
        con = _conectar()
        asegurar_tabla(con)
        _estado["iniciado"] = datetime.now(timezone.utc).isoformat()
        _estado["terminado"] = False
        _estado["motivo_parada"] = None
        guardar_estado_envio(
            con, campaña, plantilla=plantilla, segmento=segmento, pausa=pausa,
            total=_estado.get("total", 0), enviados=0, fallidos=0,
            pendientes=_estado.get("total", 0), ultimo=None, terminado=False,
            origen="panel",
        )

        import email_service_client

        proveedor = _proveedor_activo()
        if proveedor == "brevo" or email_service_client.disponible():
            # Brevo (HTTPS) o servicio local de envío (Render gratuito no puede
            # abrir SMTP): no hace falta sesión SMTP en este proceso.
            transporte = None
        else:
            # Sesión SMTP reutilizable de Gmail con la cuenta de promociones y su
            # contraseña de aplicación (nunca SMTP_USER si es otra cuenta).
            transporte = GmailMarketingTransport()

        tope = _limite_diario_activo()
        while _estado["corriendo"]:
            # Cortar si ya se alcanzó el tope diario de Gmail.
            if _correos_enviados_hoy() >= tope:
                _estado["motivo_parada"] = (
                    f"Alcanzado el límite diario ({tope}). Continúa mañana con el mismo botón."
                )
                break

            lote = _pendientes(con, campaña, segmento, BATCH_SIZE, emails)
            if not lote:
                _estado["motivo_parada"] = "No quedan destinatarios pendientes."
                break

            for email, nombre, creditos, premium in lote:
                if not _estado["corriendo"]:
                    _estado["motivo_parada"] = "Detenido por el administrador."
                    break
                if _correos_enviados_hoy() >= tope:
                    _estado["motivo_parada"] = f"Alcanzado el límite diario ({tope})."
                    _estado["corriendo"] = False
                    break

                try:
                    if asunto_clave or html_clave:
                        asunto, html = _correo_personalizado(
                            nombre or "", asunto_clave, html_clave,
                            email=email, creditos=creditos or 0,
                            premium=bool(premium),
                            baja_url=_enlace_baja(email, campaña),
                        )
                    else:
                        asunto, html = _asunto_html(
                            nombre or "", creditos or 0, bool(premium), plantilla,
                            email=email, campana=campaña,
                        )
                    msg = construir_msg(email, asunto, html, campaña)
                    respuesta = await asyncio.to_thread(
                        _enviar_uno, transporte, msg, email, asunto, html,
                        _enlace_baja(email, campaña),
                    )
                    if isinstance(respuesta, dict) and not respuesta.get("ok"):
                        raise _FalloEnvio({
                            "tipo": respuesta.get("clase") or CLASE_TRANSITORIO,
                            "codigo": respuesta.get("codigo"),
                            "mensaje": (
                                respuesta.get("mensaje") or "El servicio de envío rechazó el correo"
                            ),
                            "retry_after": respuesta.get("retry_after"),
                        })
                    _registrar(con, email, campaña, "ok")
                    _estado["enviados"] += 1
                    _estado["ultimo"] = email
                except Exception as e:
                    clase = e.clase if isinstance(e, _FalloEnvio) else clasificar_error_smtp(e)
                    # Rebote permanente (5xx de destinatario): se suprime la
                    # dirección para no volver a escribirle ni dañar la reputación.
                    if clase["tipo"] == CLASE_PERMANENTE:
                        try:
                            _suprimir(con, email, f"rebote_permanente: {clase['codigo']}")
                            _estado["suprimidos"] = _estado.get("suprimidos", 0) + 1
                        except Exception:
                            pass
                    _registrar(con, email, campaña, "error", clase["mensaje"][:500])
                    _estado["fallidos"] += 1
                    # Credenciales/reputación: detener la campaña en vez de
                    # seguir generando rechazos en cascada.
                    if clase["tipo"] in (CLASE_AUTH, CLASE_CONFIG):
                        _estado["motivo_parada"] = (
                            f"Envío detenido ({clase['tipo']}): {clase['mensaje'][:160]}"
                        )
                        _estado["corriendo"] = False
                        break

                await asyncio.sleep(max(0.2, pausa))
                guardar_estado_envio(
                    con, campaña, plantilla=plantilla, segmento=segmento,
                    pausa=pausa, total=_estado.get("total", 0),
                    enviados=_estado.get("enviados", 0),
                    fallidos=_estado.get("fallidos", 0),
                    pendientes=max(0, _estado.get("total", 0) - _estado.get("enviados", 0)),
                    ultimo=_estado.get("ultimo"),
                    terminado=False,
                    motivo_parada=_estado.get("motivo_parada"),
                    origen="panel",
                )

            _estado["total"] = contar(con, campaña, segmento, emails)["total"]
    except Exception as e:
        _estado["motivo_parada"] = f"Error: {e}"
    finally:
        if con is not None:
            try:
                guardar_estado_envio(
                    con, campaña, plantilla=plantilla, segmento=segmento,
                    pausa=pausa, total=_estado.get("total", 0),
                    enviados=_estado.get("enviados", 0),
                    fallidos=_estado.get("fallidos", 0),
                    pendientes=max(0, _estado.get("total", 0) - _estado.get("enviados", 0)),
                    ultimo=_estado.get("ultimo"),
                    terminado=True,
                    motivo_parada=_estado.get("motivo_parada"),
                    origen="panel",
                )
            except Exception:
                pass
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
        _estado["corriendo"] = False
        _estado["terminado"] = True


async def listar_destinatarios(
    segmento: str = "todos", limite: int = 200
) -> dict:
    """Lista los usuarios registrados que recibirían la campaña (para el panel).

    Excluye ya enviados en la campaña en curso, bajas y direcciones suprimidas.
    Devuelve ``{"ok", "total", "usuarios": [{email, nombre, creditos, premium}]}``.
    """
    if segmento not in SEGMENTOS:
        return {"ok": False, "mensaje": f"Segmento desconocido: {segmento}", "usuarios": []}
    try:
        limite = max(1, min(int(limite), 500))
    except (TypeError, ValueError):
        limite = 200

    filtro = _FILTROS.get(segmento, "")
    con = _conectar()
    try:
        asegurar_tabla(con)
        with con.cursor() as cur:
            cur.execute(f"""
                SELECT u.email, u.full_name, u.credits, u.is_premium
                FROM users u
                WHERE u.email IS NOT NULL AND u.email <> '' AND u.email LIKE '%%@%%'
                  AND COALESCE(u.status, 'active') = 'active'
                  {filtro}
                  AND NOT EXISTS (
                      SELECT 1 FROM promo_suppression s WHERE s.email = lower(u.email)
                  )
                ORDER BY u.created_at DESC
                LIMIT %s
            """, (limite,))
            filas = cur.fetchall() or []
            cur.execute(f"""
                SELECT COUNT(*) FROM users u
                WHERE u.email IS NOT NULL AND u.email <> '' AND u.email LIKE '%%@%%'
                  AND COALESCE(u.status, 'active') = 'active'
                  {filtro}
                  AND NOT EXISTS (
                      SELECT 1 FROM promo_suppression s WHERE s.email = lower(u.email)
                  )
            """)
            total = int(cur.fetchone()[0] or 0)
    except Exception as exc:  # noqa: BLE001
        logger = __import__("logging").getLogger(__name__)
        logger.error("Error listando destinatarios: %s", exc)
        return {"ok": False, "mensaje": "No se pudieron cargar los destinatarios", "usuarios": []}
    finally:
        try:
            con.close()
        except Exception:
            pass

    return {
        "ok": True,
        "total": total,
        "usuarios": [
            {
                "email": f[0],
                "nombre": f[1] or "",
                "creditos": int(f[2] or 0),
                "premium": bool(f[3]),
            }
            for f in filas
        ],
    }


# ── API pública ──────────────────────────────────────────────────────────────
async def iniciar(
    plantilla: str = "visual",
    segmento: str = "todos",
    pausa: float = PAUSA_DEFECTO,
    campaña: str | None = None,
    emails: list[str] | None = None,
    asunto: str | None = None,
    contenido: str | None = None,
) -> dict:
    """Arranca (o reanuda) el envío. Idempotente: si ya corre, no duplica.

    ``emails``: destinatarios concretos (lista de direcciones). Si se omite se
    usa el ``segmento``. ``asunto``/``contenido``: redacción propia; si se omiten
    se usa la plantilla elegida.
    """
    async with _lock:
        if _estado["corriendo"]:
            return {"ok": False, "mensaje": "Ya hay un envío en curso", **_estado}

        if plantilla not in PLANTILLAS:
            return {"ok": False, "mensaje": f"Plantilla desconocida: {plantilla}"}
        if segmento not in SEGMENTOS:
            return {"ok": False, "mensaje": f"Segmento desconocido: {segmento}"}

        # Con servicio local configurado no se exige configuración Gmail local:
        # el envío lo hace ese proceso, que es el dueño de las credenciales.
        import email_service_client
        proveedor = _proveedor_activo()

        if email_service_client.disponible():
            pass
        elif proveedor in ("gmail", "smtp"):
            cfg = gmail_marketing_config()
            if not cfg["configurado"]:
                return {
                    "ok": False,
                    "mensaje": " ; ".join(cfg["errores"])
                    or "Configuración de Gmail incompleta",
                }
        elif proveedor == "brevo":
            if not brevo_client.brevo_configurado():
                return {"ok": False, "mensaje": "Falta BREVO_API_KEY para enviar con Brevo"}
        else:
            return {"ok": False, "mensaje": f"EMAIL_PROVIDER inválido: {proveedor}"}

        asunto_clave = " ".join(str(asunto or "").split())[:200]
        html_clave = str(contenido or "").strip()[:20000]
        if bool(asunto_clave) != bool(html_clave):
            return {
                "ok": False,
                "mensaje": "Para una redacción propia indica asunto y contenido.",
            }
        if html_clave and "<" not in html_clave:
            html_clave = html_clave.replace("&", "&amp;").replace("<", "&lt;")
            html_clave = "<p>" + html_clave.replace("\n", "<br>") + "</p>"

        lista_emails = None
        if emails is not None:
            fragmento, params = _filtro_emails(emails)
            if fragmento == "AND FALSE":
                return {"ok": False, "mensaje": "No hay destinatarios válidos en la lista."}
            lista_emails = list(params[0]) if params else []
            if not lista_emails:
                return {"ok": False, "mensaje": "No hay destinatarios válidos en la lista."}

        if not campaña:
            # Nombre único por envío: así dos campañas con la misma plantilla no
            # se mezclan en `email_log` ni se saltan destinatarios ya enviados.
            etiqueta = "personal" if (html_clave or lista_emails) else plantilla
            campaña = f"admin_{etiqueta}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

        con = _conectar()
        asegurar_tabla(con)
        activo = _envio_externo_activo(con)
        if activo and activo.get("campaign") != campaña:
            con.close()
            return {
                "ok": False,
                "mensaje": (
                    f"Ya hay un envío en curso ({activo.get('campaign')}). "
                    "Espera a que termine o detenlo antes de iniciar otro."
                ),
                **activo,
            }
        progreso = contar(con, campaña, segmento, lista_emails)
        con.close()

        if progreso["pendientes"] == 0:
            return {"ok": False, "mensaje": "No quedan destinatarios pendientes", **progreso}

        # Aviso claro si no hay transporte. Las promociones salen SIEMPRE con
        # Gmail + contraseña de aplicación (GMAIL_EMAIL / GMAIL_APP_PASSWORD);
        # nunca con SMTP_USER si es otra cuenta. Brevo solo si se pide aquí.
        proveedor = (os.getenv("EMAIL_PROVIDER") or "gmail").strip().lower()
        if proveedor in ("gmail", "smtp"):
            cfg = gmail_marketing_config()
            if not cfg["configurado"]:
                return {
                    "ok": False,
                    "mensaje": " ; ".join(cfg["errores"])
                    or "Configuración de Gmail incompleta",
                }
        elif proveedor == "brevo":
            if not brevo_client.brevo_configurado():
                return {"ok": False, "mensaje": "Falta BREVO_API_KEY para enviar con Brevo"}
        else:
            return {"ok": False, "mensaje": f"EMAIL_PROVIDER inválido: {proveedor}"}

        _estado.update({
            "corriendo": True,
            "terminado": False,
            "enviados": 0,
            "fallidos": 0,
            "total": progreso["total"],
            "ultimo": None,
            "plantilla": plantilla,
            "segmento": segmento,
            "pausa": pausa,
            "motivo_parada": None,
            "campaña": campaña,
            "personalizado": bool(html_clave),
            "destinatarios_lista": len(lista_emails or []),
        })
        asyncio.create_task(_bucle_envio(
            campaña, plantilla, segmento, pausa,
            emails=lista_emails, asunto_clave=asunto_clave, html_clave=html_clave,
        ))
        return {
            "ok": True,
            "mensaje": f"Envío iniciado: {progreso['pendientes']} pendientes",
            "campaña": campaña,
            **progreso,
        }


async def probar(
    email: str,
    plantilla: str = "visual",
    segmento: str = "todos",
    asunto: str | None = None,
    contenido: str | None = None,
) -> dict:
    """Envía un solo correo de prueba con datos reales del usuario si existe.

    El envío de prueba no consume la cuota de la campaña ni deduplica, así que
    se limita por hora para que una cuenta admin (o un token robado) no pueda
    usarlo como lanzadera de spam/phishing ilimitado desde el dominio.
    """
    if plantilla not in PLANTILLAS:
        return {"ok": False, "mensaje": f"Plantilla desconocida: {plantilla}"}

    ahora = time.time()
    previos = [t for t in _pruebas_envio if ahora - t < 3600]
    if len(previos) >= _MAX_PRUEBAS_POR_HORA:
        return {
            "ok": False,
            "mensaje": (
                f"Límite de {_MAX_PRUEBAS_POR_HORA} correos de prueba por hora "
                "alcanzado. Inténtalo más tarde."
            ),
        }
    previos.append(ahora)
    _pruebas_envio[:] = previos

    nombre, creditos, premium = "", 0, False
    try:
        con = _conectar()
        with con.cursor() as cur:
            cur.execute(
                "SELECT full_name, credits, is_premium FROM users WHERE email = %s",
                (email,),
            )
            fila = cur.fetchone()
        con.close()
        if fila:
            nombre, creditos, premium = fila[0] or "", fila[1] or 0, bool(fila[2])
    except Exception:
        pass

    try:
        import email_service_client

        asunto_clave = " ".join(str(asunto or "").split())[:200]
        html_clave = str(contenido or "").strip()[:20000]
        if bool(asunto_clave) != bool(html_clave):
            return {"ok": False, "mensaje": "Para una prueba con HTML propio indica asunto y HTML."}
        if asunto_clave or html_clave:
            asunto, html = _correo_personalizado(
                nombre or "", asunto_clave, html_clave, email=email,
                creditos=creditos or 0, premium=bool(premium),
                baja_url=_enlace_baja(email, "prueba"),
            )
        else:
            asunto, html = _asunto_html(
                nombre, creditos, premium, plantilla,
                email=email, campana="prueba",
            )
        asunto = f"[PRUEBA] {asunto}"
        if email_service_client.disponible():
            # Mismo camino que las campañas: web app de Apps Script + MailApp.
            respuesta = await asyncio.to_thread(
                email_service_client.enviar, email, asunto, html,
                _enlace_baja(email, "prueba"),
            )
            if isinstance(respuesta, dict) and not respuesta.get("ok"):
                return {
                    "ok": False,
                    "mensaje": respuesta.get("mensaje") or "El servicio rechazó la prueba.",
                }
        else:
            msg = construir_msg(email, asunto, html, "prueba")
            if _proveedor_activo() == "brevo":
                await asyncio.to_thread(_send_email_sync, msg)
            else:
                transporte = GmailMarketingTransport()
                try:
                    await asyncio.to_thread(transporte.send, msg)
                finally:
                    transporte.close()
        return {"ok": True, "mensaje": f"Correo de prueba enviado a {email}"}
    except Exception as e:
        return {"ok": False, "mensaje": f"No se pudo enviar: {e}"}


async def detener() -> dict:
    _estado["corriendo"] = False
    _estado["motivo_parada"] = "Detenido por el administrador."
    return {"ok": True, "mensaje": "Detención solicitada; lo enviado queda registrado", **_estado}


def previsualizar(
    plantilla: str = "privacidad",
    asunto: str | None = None,
    contenido: str | None = None,
    nombre: str = "Juan Carlos",
    creditos: int = 3,
    premium: bool = False,
    email: str = "demo@infodni.online",
) -> dict:
    """Vista previa del correo con datos de ejemplo, sin enviar ni tocar la BD."""
    if plantilla not in PLANTILLAS:
        return {"ok": False, "mensaje": f"Plantilla desconocida: {plantilla}"}
    asunto_clave = " ".join(str(asunto or "").split())[:200]
    html_clave = str(contenido or "").strip()[:20000]
    if bool(asunto_clave) != bool(html_clave):
        return {"ok": False, "mensaje": "Para una redacción propia indica asunto y contenido."}
    try:
        if asunto_clave:
            if "<" not in html_clave:
                html_clave = html_clave.replace("&", "&amp;").replace("<", "&lt;")
                html_clave = "<p>" + html_clave.replace("\n", "<br>") + "</p>"
            asunto_final, html = _correo_personalizado(
                nombre, asunto_clave, html_clave, email=email,
                creditos=creditos, premium=premium,
                baja_url=_enlace_baja(email, "preview"),
            )
        else:
            asunto_final, html = _asunto_html(
                nombre, creditos, premium, plantilla,
                email=email, campana="preview",
            )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "mensaje": f"No se pudo generar la vista previa: {exc}"}
    return {"ok": True, "asunto": asunto_final, "html": html}


def estado_actual() -> dict:
    """Progreso en vivo (panel o script local) + transporte + errores/bajas."""
    run = None
    errores: list[dict] = []
    recientes: list[dict] = []
    supresiones: list[dict] = []
    suprimidos = 0
    campania_actual = _estado.get("campaña")
    progreso = {
        "total": int(_estado.get("total") or 0),
        "enviados": int(_estado.get("enviados") or 0),
        "fallidos": int(_estado.get("fallidos") or 0),
        "pendientes": max(0, int(_estado.get("total") or 0) - int(_estado.get("enviados") or 0)),
    }
    try:
        con = _conectar()
        asegurar_tabla(con)
        run = leer_ultimo_estado_envio(con)
        if run and run.get("campaign"):
            campania_actual = run["campaign"]
            progreso = {
                "total": int(run.get("total") or 0),
                "enviados": int(run.get("enviados") or 0),
                "fallidos": int(run.get("fallidos") or 0),
                "pendientes": int(run.get("pendientes") or 0),
            }
        elif campania_actual:
            progreso = contar(con, campania_actual, _estado.get("segmento") or "todos")

        with con.cursor() as cur:
            # Últimos errores registrados (para diagnosticar sin abrir la BD).
            cur.execute("""
                SELECT email, campaign, error, enviado_at
                FROM email_log
                WHERE estado = 'error' AND error IS NOT NULL AND error <> ''
                ORDER BY enviado_at DESC
                LIMIT 20
            """)
            filas = cur.fetchall() or []
            errores = [
                {
                    "email": f[0],
                    "campana": f[1],
                    "error": (f[2] or "")[:300],
                    "fecha": f[3].isoformat() if hasattr(f[3], "isoformat") else str(f[3] or ""),
                }
                for f in filas
            ]

            # Actividad reciente de la campaña en curso para que el panel
            # muestre los correos saliendo en vivo.
            if campania_actual:
                cur.execute("""
                    SELECT email, campaign, estado, error, enviado_at
                    FROM email_log
                    WHERE campaign = %s
                    ORDER BY enviado_at DESC
                    LIMIT 18
                """, (campania_actual,))
            else:
                cur.execute("""
                    SELECT email, campaign, estado, error, enviado_at
                    FROM email_log
                    ORDER BY enviado_at DESC
                    LIMIT 18
                """)
            recientes = [
                {
                    "email": f[0],
                    "campaign": f[1],
                    "estado": f[2],
                    "error": (f[3] or "")[:300],
                    "fecha": f[4].isoformat() if hasattr(f[4], "isoformat") else str(f[4] or ""),
                }
                for f in (cur.fetchall() or [])
            ]

            cur.execute("SELECT COUNT(*) FROM promo_suppression")
            suprimidos = int(cur.fetchone()[0] or 0)
            cur.execute("""
                SELECT email, motivo, creado_at
                FROM promo_suppression
                ORDER BY creado_at DESC
                LIMIT 15
            """)
            supresiones = [
                {
                    "email": f[0],
                    "motivo": (f[1] or "")[:200],
                    "fecha": f[2].isoformat() if hasattr(f[2], "isoformat") else str(f[2] or ""),
                }
                for f in (cur.fetchall() or [])
            ]
        con.close()
    except Exception:
        pass

    import email_service_client

    if email_service_client.disponible():
        servicio = email_service_client.estado()
        cfg_gmail = {
            "configurado": bool(servicio.get("ok") and servicio.get("disponible")),
            "email": servicio.get("remitente") or "PromosInfodni@gmail.com",
            "errores": [] if servicio.get("ok") else [servicio.get("mensaje") or
                                                       "Servicio de promociones sin responder"],
        }
        transporte_nombre = "Google Apps Script (MailApp)"
    else:
        servicio = None
        cfg_gmail = gmail_marketing_config()
        transporte_nombre = (
            "Brevo (API)" if _proveedor_activo() == "brevo" else "Gmail (SMTP)"
        )

    hoy = _correos_enviados_hoy()
    limite_activo = _limite_diario_activo()
    # El estado en memoria manda si es el que está ejecutando; si no, el que
    # dejó el script local en `email_campaign_run`.
    corriendo = bool(_estado.get("corriendo")) or bool(run and run.get("corriendo"))
    terminado = bool((run or {}).get("terminado")) and not _estado.get("corriendo")
    return {
        **_estado,
        **(run or {}),
        **progreso,
        "campaña": campania_actual,
        "campania_actual": campania_actual,
        "corriendo": corriendo,
        "terminado": terminado,
        "ultimo": (run or {}).get("ultimo") or _estado.get("ultimo"),
        "motivo_parada": (run or {}).get("motivo_parada") or _estado.get("motivo_parada"),
        "iniciado": (run or {}).get("iniciado") or _estado.get("iniciado"),
        "actualizado_at": (run or {}).get("actualizado"),
        "run": run,
        "hoy": hoy,
        "limite_dia": limite_activo,
        "restantes_hoy": max(0, limite_activo - hoy),
        "transporte": transporte_nombre,
        "remitente": cfg_gmail.get("email"),
        "gmail_configurado": bool(cfg_gmail.get("configurado")),
        "servicio_local": servicio,
        "usa_servicio_local": servicio is not None,
        "errores": errores,
        "recientes": recientes,
        "supresiones": supresiones,
        "suprimidos": suprimidos,
        "plantillas": {k: v["etiqueta"] for k, v in PLANTILLAS.items()},
        "segmentos": SEGMENTOS,
    }
