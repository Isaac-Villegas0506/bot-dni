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
import os
import time
from datetime import datetime, timezone

import psycopg2
from dotenv import load_dotenv
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.header import Header

from email_utils import _send_email_sync
import brevo_client

load_dotenv()

APP_URL = os.getenv("APP_URL", "https://bot-dni.vercel.app")
SMTP_USER = os.getenv("SMTP_USER") or ""

BATCH_SIZE = 50          # correos por tanda antes de soltar el proceso
PAUSA_DEFECTO = 1.0      # segundos entre envíos (Brevo no necesita 5 s)

# Límite diario del plan free de Brevo. Se deja margen para no chocar.
LIMITE_BREVO_DIA = 300
MARGEN_SEGURIDAD = 10

# ── Plantillas disponibles ───────────────────────────────────────────────────
# clave -> (etiqueta para el panel, nombre del módulo, id de campaña)
PLANTILLAS = {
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
    con.commit()


# ── Destinatarios ────────────────────────────────────────────────────────────
_FILTROS = {
    "todos": "",
    "con_creditos": "AND u.credits > 0",
    "premium": "AND u.is_premium = TRUE",
    "sin_creditos": "AND u.credits = 0 AND u.is_premium = FALSE",
}


def contar(con, campaña: str, segmento: str = "todos") -> dict:
    filtro = _FILTROS.get(segmento, "")
    with con.cursor() as cur:
        cur.execute(f"""
            SELECT COUNT(*) FROM users u
            WHERE u.email IS NOT NULL AND u.email <> '' AND u.email LIKE '%%@%%'
              AND COALESCE(u.status, 'active') = 'active'
              {filtro}
        """)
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


def _pendientes(con, campaña: str, segmento: str, limite: int) -> list[tuple]:
    filtro = _FILTROS.get(segmento, "")
    with con.cursor() as cur:
        cur.execute(f"""
            SELECT u.email, u.full_name, u.credits, u.is_premium
            FROM users u
            WHERE u.email IS NOT NULL AND u.email <> '' AND u.email LIKE '%%@%%'
              AND COALESCE(u.status, 'active') = 'active'
              {filtro}
              AND NOT EXISTS (
                  SELECT 1 FROM email_log l
                  WHERE l.email = u.email AND l.campaign = %s AND l.estado = 'ok'
              )
            ORDER BY u.created_at DESC
            LIMIT %s
        """, (campaña, limite))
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


def _asunto_html(nombre: str, creditos: int, premium: bool, clave: str) -> tuple[str, str]:
    """Normaliza la salida de las plantillas: 2 o 3 valores."""
    construir = _cargar_plantilla(clave)
    salida = construir(nombre, creditos, premium)
    if len(salida) == 3:
        asunto, _preheader, html = salida
    else:
        asunto, html = salida
    return asunto, html


def construir_msg(email: str, subject: str, html: str) -> MIMEMultipart:
    """MIMEMultipart listo para _send_email_sync (que extrae el HTML)."""
    msg = MIMEMultipart("alternative")
    remitente = SMTP_USER
    msg["From"] = f"Bot DNI <{remitente}>"
    msg["To"] = email
    msg["Subject"] = Header(subject, "utf-8")
    msg.attach(MIMEText(html, "html", "utf-8"))
    return msg


# ── Bucle de envío ───────────────────────────────────────────────────────────
def _correos_enviados_hoy() -> int:
    try:
        con = _conectar()
        with con.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM email_log WHERE estado='ok' AND enviado_at::date = CURRENT_DATE")
            n = cur.fetchone()[0]
        con.close()
        return n
    except Exception:
        return 0


async def _bucle_envio(campaña: str, plantilla: str, segmento: str, pausa: float) -> None:
    global _estado
    con = None
    try:
        con = _conectar()
        asegurar_tabla(con)
        _estado["iniciado"] = datetime.now(timezone.utc).isoformat()
        _estado["terminado"] = False
        _estado["motivo_parada"] = None

        tope = LIMITE_BREVO_DIA - MARGEN_SEGURIDAD
        while _estado["corriendo"]:
            # Cortar si ya se alcanzó el tope diario de Brevo.
            if _correos_enviados_hoy() >= tope:
                _estado["motivo_parada"] = (
                    f"Alcanzado el límite diario ({tope}). Continúa mañana con el mismo botón."
                )
                break

            lote = _pendientes(con, campaña, segmento, BATCH_SIZE)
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
                    asunto, html = _asunto_html(nombre or "", creditos or 0, bool(premium), plantilla)
                    msg = construir_msg(email, asunto, html)
                    await asyncio.to_thread(_send_email_sync, msg)
                    _registrar(con, email, campaña, "ok")
                    _estado["enviados"] += 1
                    _estado["ultimo"] = email
                except Exception as e:
                    _registrar(con, email, campaña, "error", str(e)[:500])
                    _estado["fallidos"] += 1

                await asyncio.sleep(max(0.2, pausa))

            _estado["total"] = contar(con, campaña, segmento)["total"]
    except Exception as e:
        _estado["motivo_parada"] = f"Error: {e}"
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
        _estado["corriendo"] = False
        _estado["terminado"] = True


# ── API pública ──────────────────────────────────────────────────────────────
async def iniciar(
    plantilla: str = "visual",
    segmento: str = "todos",
    pausa: float = PAUSA_DEFECTO,
    campaña: str | None = None,
) -> dict:
    """Arranca (o reanuda) el envío. Idempotente: si ya corre, no duplica."""
    async with _lock:
        if _estado["corriendo"]:
            return {"ok": False, "mensaje": "Ya hay un envío en curso", **_estado}

        if plantilla not in PLANTILLAS:
            return {"ok": False, "mensaje": f"Plantilla desconocida: {plantilla}"}
        if segmento not in SEGMENTOS:
            return {"ok": False, "mensaje": f"Segmento desconocido: {segmento}"}

        campaña = campaña or f"admin_{plantilla}_{datetime.now().strftime('%Y%m')}"

        con = _conectar()
        asegurar_tabla(con)
        progreso = contar(con, campaña, segmento)
        con.close()

        if progreso["pendientes"] == 0:
            return {"ok": False, "mensaje": "No quedan destinatarios pendientes", **progreso}

        # Aviso claro si no hay transporte.
    proveedor = (os.getenv("EMAIL_PROVIDER") or "gmail").strip().lower()
    if proveedor in ("gmail", "smtp") and not (SMTP_USER and (os.getenv("SMTP_PASSWORD") or os.getenv("SMTP_PASS"))):
        return {"ok": False, "mensaje": "Faltan SMTP_USER y SMTP_PASSWORD para enviar con Gmail"}
    if proveedor == "brevo" and not brevo_client.brevo_configurado():
        return {"ok": False, "mensaje": "Falta BREVO_API_KEY para enviar con Brevo"}
    if proveedor not in ("gmail", "smtp", "brevo"):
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
        })
        asyncio.create_task(_bucle_envio(campaña, plantilla, segmento, pausa))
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
        asunto, html = _asunto_html(nombre, creditos, premium, plantilla)
        msg = construir_msg(email, f"[PRUEBA] {asunto}", html)
        await asyncio.to_thread(_send_email_sync, msg)
        return {"ok": True, "mensaje": f"Correo de prueba enviado a {email}"}
    except Exception as e:
        return {"ok": False, "mensaje": f"No se pudo enviar: {e}"}


async def detener() -> dict:
    _estado["corriendo"] = False
    _estado["motivo_parada"] = "Detenido por el administrador."
    return {"ok": True, "mensaje": "Detención solicitada; lo enviado queda registrado", **_estado}


def estado_actual() -> dict:
    """Progreso actual + información del transporte."""
    campaña = f"admin_{_estado.get('plantilla') or 'visual'}_{datetime.now().strftime('%Y%m')}"
    try:
        con = _conectar()
        asegurar_tabla(con)
        progreso = contar(con, campaña, _estado.get("segmento") or "todos")
        con.close()
    except Exception:
        progreso = {"total": 0, "enviados": 0, "fallidos": 0, "pendientes": 0}

    hoy = _correos_enviados_hoy()
    return {
        **_estado,
        **progreso,
        "hoy": hoy,
        "limite_dia": LIMITE_BREVO_DIA,
        "restantes_hoy": max(0, LIMITE_BREVO_DIA - hoy),
        "transporte": "Brevo (API)" if (os.getenv("EMAIL_PROVIDER") or "gmail").strip().lower() == "brevo" else "Gmail (SMTP)",
        "plantillas": {k: v["etiqueta"] for k, v in PLANTILLAS.items()},
        "segmentos": SEGMENTOS,
    }
