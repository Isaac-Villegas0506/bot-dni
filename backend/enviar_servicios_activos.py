"""
Campaña local de Info DNI: "¿Qué se puede saber de ti con solo tu DNI?".

Sale por Gmail SMTP con la cuenta de promociones configurada en .env
(GMAIL_EMAIL=PromosInfodni@gmail.com + GMAIL_APP_PASSWORD, contraseña de
aplicación de 16 caracteres). Nunca usa la contraseña personal del propietario
ni SMTP_USER como remitente de promociones.

Qué hace distinto a la versión anterior
---------------------------------------
- Plantilla nueva en `campana_privacidad.py` con gancho de privacidad honesto,
  CTA, servicios reales, versión en texto plano y enlace de baja firmado.
- Registra el avance en `email_campaign_run` para que el panel de administración
  muestre los correos saliendo en vivo (aunque el envío sea un proceso local).
- No repite envíos: salta a quien ya tiene `estado='ok'` en esta campaña.
- Respeta bajas/rebotes (`promo_suppression`) y clasifica los errores SMTP:
  rebote permanente -> suprime la dirección; error de credenciales/config ->
  detiene el envío; error transitorio -> lo registra y continúa.
- Tope diario conservador: 400 intentos por defecto, nunca más de 500
  (`EMAIL_DAILY_LIMIT`). La cuota de Gmail para cuenta gratuita es 500
  destinatarios/día; se deja margen de seguridad.
- Pausa por defecto de 6 s entre correos para no hacer ráfagas.

Uso:
    python enviar_servicios_activos.py --preview backend/_preview_privacidad.html
    python enviar_servicios_activos.py --dry-run
    python enviar_servicios_activos.py --solo tu@correo.com
    python enviar_servicios_activos.py --enviar --yes

Opciones:
    --limite N      Envía solo a los primeros N.
    --solo EMAIL    Envía/registra únicamente ese correo (prueba).
    --pausa S       Segundos entre envíos (por defecto 6.0).
    --reanudar      Compatibilidad: ya se salta a quienes recibieron la campaña.
    --yes / -y      Confirma el envío sin preguntar.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# En consolas de Windows (cp1252) imprimir el asunto con emoji lanzaba
# UnicodeEncodeError y detenía el envío. No todos los terminales admiten
# reconfigure(); el fallback deja el comportamiento anterior.
for _flujo in (sys.stdout, sys.stderr):
    try:
        _flujo.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# El enlace de baja de email_campaign toma APP_URL del entorno: se fija antes de
# importarlo para que apunte a la web real de Info DNI.
os.environ.setdefault("APP_URL", "https://www.infodni.online")

from email_utils import (  # noqa: E402
    CLASE_AUTH,
    CLASE_CONFIG,
    CLASE_PERMANENTE,
    EmailMarketingConfigError,
    GmailMarketingTransport,
    clasificar_error_smtp,
    construir_mensaje_marketing,
    gmail_marketing_config,
)
from email_campaign import (  # noqa: E402
    _enlace_baja,
    asegurar_tabla,
    guardar_estado_envio,
    leer_ultimo_estado_envio,
)
from campana_privacidad import (  # noqa: E402
    CAMPAIGN as CAMPAIGN_PLANTILLA,
    construir_correo,
    construir_texto,
)

APP_URL = (os.getenv("APP_URL") or "https://www.infodni.online").rstrip("/")
CAMPAIGN = os.getenv("EMAIL_CAMPAIGN", CAMPAIGN_PLANTILLA)
REMITENTE = gmail_marketing_config()["remitente"]
MAX_GMAIL_DIA = 500
PAUSA_DEFECTO = 6.0
MAX_INTENTOS_DIA_POR_DEFECTO = 400

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_transporte = None


def _limite_diario() -> int:
    try:
        valor = int((os.getenv("EMAIL_DAILY_LIMIT") or MAX_INTENTOS_DIA_POR_DEFECTO))
    except (TypeError, ValueError):
        valor = MAX_INTENTOS_DIA_POR_DEFECTO
    return max(1, min(valor, MAX_GMAIL_DIA))


def conectar():
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL no configurada")
    return psycopg2.connect(url)


def _email_valido(email: str | None) -> bool:
    texto = (email or "").strip()
    return bool(texto and len(texto) <= 320 and _EMAIL_RE.match(texto))


def enviar_correo(email: str, asunto: str, texto: str, html: str, campana: str) -> tuple[bool, str]:
    """Envía por Gmail SMTP con sesión reutilizada y cabeceras de baja."""
    global _transporte
    if _transporte is None:
        _transporte = GmailMarketingTransport()
    msg = construir_mensaje_marketing(
        destinatario=email,
        asunto=asunto,
        html=html,
        texto=texto,
        unsubscribe_url=_enlace_baja(email, campana),
    )
    _transporte.send(msg)
    return True, "smtp"


def obtener_destinatarios(cur, campana: str) -> list[tuple[str, str, int, bool]]:
    """Usuarios activos con correo, sin bajas y sin haber recibido esta campaña."""
    cur.execute("""
        SELECT u.email,
               COALESCE(NULLIF(TRIM(u.full_name), ''), '') AS nombre,
               COALESCE(u.credits, 0) AS creditos,
               COALESCE(u.is_premium, false) AS es_premium
        FROM users u
        WHERE u.email IS NOT NULL
          AND u.email <> ''
          AND u.email LIKE '%%@%%'
          AND COALESCE(u.status, 'active') = 'active'
          AND NOT EXISTS (
              SELECT 1 FROM promo_suppression s WHERE s.email = lower(u.email)
          )
          AND NOT EXISTS (
              SELECT 1 FROM email_log l
              WHERE l.email = u.email AND l.campaign = %s AND l.estado = 'ok'
          )
        ORDER BY u.id
    """, (campana,))
    return cur.fetchall()


def datos_usuario(cur, email: str) -> tuple[str, int, bool]:
    cur.execute(
        "SELECT COALESCE(full_name, ''), COALESCE(credits, 0), COALESCE(is_premium, false) "
        "FROM users WHERE lower(email) = lower(%s) LIMIT 1",
        (email,),
    )
    fila = cur.fetchone()
    return (fila[0] or "", int(fila[1] or 0), bool(fila[2])) if fila else ("", 0, False)


def registrar(email: str, campana: str, estado: str, error: str | None = None, intentos: int = 3) -> bool:
    """Registra el resultado en email_log (idempotente por email+campaña)."""
    for n in range(1, intentos + 1):
        con = None
        try:
            con = conectar()
            with con.cursor() as cur:
                cur.execute("""
                    INSERT INTO email_log (email, campaign, estado, error)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (email, campaign) DO UPDATE
                    SET estado = EXCLUDED.estado, error = EXCLUDED.error, enviado_at = NOW()
                """, (email, campana, estado, (error or None) and error[:500]))
            con.commit()
            return True
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as exc:
            print(f"      BD caída al registrar {email} (intento {n}/{intentos}): {exc}")
            if n < intentos:
                time.sleep(2 * n)
        except Exception as exc:  # noqa: BLE001
            print(f"      error registrando {email}: {exc}")
            return False
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
    return False


def suprimir(email: str, motivo: str) -> None:
    con = None
    try:
        con = conectar()
        with con.cursor() as cur:
            cur.execute("""
                INSERT INTO promo_suppression (email, motivo)
                VALUES (%s, %s)
                ON CONFLICT (email) DO NOTHING
            """, (email.strip().lower(), motivo[:200]))
        con.commit()
    except Exception as exc:  # noqa: BLE001
        print(f"      no se pudo suprimir {email}: {exc}")
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass


def intentos_hoy(cur) -> int:
    """Intentos de hoy (ok y error) para respetar la cuota diaria de Gmail."""
    cur.execute("""
        SELECT COUNT(*) FROM email_log
        WHERE enviado_at::date = CURRENT_DATE AND estado IN ('ok', 'error')
    """)
    return int(cur.fetchone()[0] or 0)


def _actualizar_estado(con, campana: str, **datos) -> None:
    try:
        guardar_estado_envio(con, campana, origen="script", **datos)
    except Exception as exc:  # noqa: BLE001
        print(f"      no se pudo actualizar el panel: {exc}")


async def main() -> None:
    ap = argparse.ArgumentParser(description="Campaña de privacidad del DNI de Info DNI")
    ap.add_argument("--dry-run", action="store_true", help="Simulacro: no envía")
    ap.add_argument("--enviar", action="store_true", help="Envío real a todos")
    ap.add_argument("--solo", metavar="EMAIL", help="Enviar solo a ese correo (prueba)")
    ap.add_argument("--limite", type=int, default=0)
    ap.add_argument("--pausa", type=float, default=PAUSA_DEFECTO)
    ap.add_argument("--reanudar", action="store_true", help="Compatibilidad: ya se salta lo enviado")
    ap.add_argument("--yes", "-y", action="store_true")
    ap.add_argument("--preview", metavar="ARCHIVO", help="Guardar HTML de ejemplo en un archivo")
    ap.add_argument("--campana", help="Identificador de campaña (por defecto el de la plantilla)")
    args = ap.parse_args()

    if not (args.dry_run or args.enviar or args.solo or args.preview):
        print("Indica un modo: --dry-run, --preview archivo.html, --solo EMAIL o --enviar")
        sys.exit(1)

    if args.preview:
        asunto, _pre, html = construir_correo(
            "Juan Carlos", 3, False,
            email="demo@infodni.online",
            baja_url=_enlace_baja("demo@infodni.online", "preview"),
        )
        Path(args.preview).write_text(html, encoding="utf-8")
        print(f"Vista previa guardada en {args.preview}")
        print(f"Asunto de ejemplo: {asunto}")
        if not (args.dry_run or args.enviar or args.solo):
            return

    campana = args.campana or CAMPAIGN
    es_prueba = bool(args.solo)
    if es_prueba:
        campana = f"{campana}_prueba" if not args.campana else campana

    cfg = gmail_marketing_config()
    if not args.dry_run or args.enviar or args.solo:
        if not cfg["configurado"]:
            print("ERROR: falta configuración Gmail de promociones: " + " ".join(cfg["errores"]))
            sys.exit(1)
    print(f"Cuenta SMTP: {cfg['email']}   Campaña: {campana}")

    con = conectar()
    try:
        with con.cursor() as cur:
            asegurar_tabla(con)
            if args.solo:
                correo = args.solo.strip()
                if not _email_valido(correo):
                    print("ERROR: el correo de --solo no es válido")
                    return
                cur.execute(
                    "SELECT 1 FROM promo_suppression WHERE email = lower(%s) LIMIT 1",
                    (correo,),
                )
                if cur.fetchone():
                    print(f"{correo} está dado de baja/suprimido: no se enviará.")
                    return
                nombre, creditos, premium = datos_usuario(cur, correo)
                destinatarios = [(correo, nombre, creditos, premium)]
            else:
                activo = leer_ultimo_estado_envio(con)
                if activo and activo.get("corriendo") and activo.get("campaign") != campana:
                    print(
                        f"ERROR: ya hay un envío en curso ({activo.get('campaign')}) y se "
                        "actualizó hace menos de 3 minutos. Espera a que termine."
                    )
                    return
                destinatarios = obtener_destinatarios(cur, campana)
                if args.limite:
                    destinatarios = destinatarios[: args.limite]

            total = len(destinatarios)
            hoy = intentos_hoy(cur)
            limite = _limite_diario()
            print(f"Destinatarios: {total}   remitente: {REMITENTE}")
            print(f"Intentos hoy: {hoy}/{limite} (tope Gmail: {MAX_GMAIL_DIA})")
            print("-" * 64)

            if args.dry_run:
                for email, nombre, creditos, premium in destinatarios[:20]:
                    etiqueta = "premium" if premium else f"{creditos} créd."
                    print(f"  {email:<42} {nombre[:28]:<28} {etiqueta}")
                if total > 20:
                    print(f"  ... y {total - 20} más")
                print("\nSIMULACRO: no se envió ningún correo.")
                return

            if total == 0:
                print("No hay destinatarios pendientes en esta campaña.")
                return

            if not es_prueba and args.enviar and not args.yes:
                respuesta = input(f"\n¿Enviar a {total} usuarios? Escribe ENVIAR para confirmar: ")
                if respuesta.strip() != "ENVIAR":
                    print("Cancelado.")
                    return

            if not es_prueba:
                _actualizar_estado(
                    con, campana, plantilla="privacidad", segmento="todos",
                    pausa=args.pausa, total=total, enviados=0, fallidos=0,
                    pendientes=total, ultimo=None, terminado=False, motivo_parada=None,
                )

    finally:
        con.close()

    enviados = fallidos = 0
    motivo = None
    ultimo = None
    inicio = datetime.now(timezone.utc).isoformat()

    for i, (email, nombre, creditos, premium) in enumerate(destinatarios, 1):
        con_check = None
        try:
            con_check = conectar()
            with con_check.cursor() as cur:
                hoy = intentos_hoy(cur)
                limite = _limite_diario()
                if hoy >= limite:
                    motivo = (
                        f"Alcanzado el límite diario de seguridad ({limite}/{MAX_GMAIL_DIA}). "
                        "Continúa mañana con el mismo comando: no se repetirá a nadie."
                    )
                    print("\n" + motivo)
                    break
        finally:
            if con_check is not None:
                con_check.close()

        asunto, _pre, html = construir_correo(
            nombre, creditos, premium, email=email,
            baja_url=_enlace_baja(email, campana),
        )
        texto = construir_texto(nombre, creditos, premium, _enlace_baja(email, campana))
        try:
            ok, detalle = await asyncio.to_thread(
                enviar_correo, email, asunto, texto, html, campana,
            )
            if not ok:
                raise RuntimeError(str(detalle))
            registrar(email, campana, "ok")
            enviados += 1
            ultimo = email
            print(f"  [{i}/{total}] OK   {email}  ({detalle})")
        except Exception as exc:  # noqa: BLE001
            clase = clasificar_error_smtp(exc)
            es_permanente = clase["tipo"] == CLASE_PERMANENTE
            if es_permanente:
                suprimir(email, f"rebote_permanente: {clase.get('codigo')}")
            registrar(email, campana, "error", clase["mensaje"])
            fallidos += 1
            ultimo = email
            print(
                f"  [{i}/{total}] FAIL {email} -> {clase['tipo']}"
                f" ({clase.get('codigo')}): {clase['mensaje'][:110]}"
            )
            if clase["tipo"] in (CLASE_AUTH, CLASE_CONFIG):
                motivo = (
                    f"Envío detenido por error de {clase['tipo']}: "
                    f"{clase['mensaje'][:180]}"
                )
                print("\n" + motivo)
                break

        if not es_prueba:
            con_estado = None
            try:
                con_estado = conectar()
                _actualizar_estado(
                    con_estado, campana, plantilla="privacidad", segmento="todos",
                    pausa=args.pausa, total=total, enviados=enviados,
                    fallidos=fallidos, pendientes=max(0, total - enviados - fallidos),
                    ultimo=ultimo, terminado=False, motivo_parada=motivo,
                )
            except Exception:
                pass
            finally:
                if con_estado is not None:
                    con_estado.close()

        if i < total:
            await asyncio.sleep(max(0.0, args.pausa))

    if not es_prueba:
        con_fin = None
        try:
            con_fin = conectar()
            _actualizar_estado(
                con_fin, campana, plantilla="privacidad", segmento="todos",
                pausa=args.pausa, total=total, enviados=enviados,
                fallidos=fallidos, pendientes=max(0, total - enviados - fallidos),
                ultimo=ultimo, terminado=True,
                motivo_parada=motivo or ("No quedan destinatarios pendientes." if not motivo else motivo),
            )
        finally:
            if con_fin is not None:
                con_fin.close()

    global _transporte
    if _transporte is not None:
        try:
            _transporte.close()
        except Exception:
            pass
        _transporte = None

    print("-" * 64)
    print(f"Enviados: {enviados}   Fallidos: {fallidos}   Procesados: {enviados + fallidos}/{total}")
    print(f"Inicio: {inicio}")
    if fallidos:
        print("Revisa los errores en el panel de administración (sección Correos).")
    if motivo:
        print(f"Motivo de parada: {motivo}")


if __name__ == "__main__":
    asyncio.run(main())
