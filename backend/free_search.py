"""
Límites de búsquedas gratuitas (servidor).

Reglas:
* Visitante anónimo: 2 consultas gratuitas EXITOSAS por IP y día (hora Perú).
  El cupo se renueva a medianoche; los errores, "sin resultados" y bloqueos no
  consumen.
* Usuario registrado: 4 consultas gratuitas exitosas cada 5 horas. El cupo se
  comparte entre la cuenta y la IP desde la que consulta: varias cuentas
  creadas desde la misma IP no multiplican el cupo, y cambiar de IP tampoco
  reinicia el cupo de la cuenta. Los errores no consumen.
* No se acumulan paquetes: al consumir el cupo se fija la espera de 5 horas y,
  al terminar, vuelve a haber 4 (no 8, 12...).
* La reserva es atómica antes de ejecutar la consulta para evitar que dos
  solicitudes simultáneas superen el límite. Solo se confirma cuando la
  consulta entregó resultados y el historial se guardó; si falla, se libera.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from query_context import set_quota_meta

logger = logging.getLogger(__name__)

try:
    LIMA_TZ = ZoneInfo("America/Lima")
except Exception:  # Windows sin tzdata: Perú no tiene horario de verano (UTC-5).
    LIMA_TZ = timezone(timedelta(hours=-5), name="America/Lima")


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float, minimum: float = 0.1) -> float:
    try:
        return max(minimum, float(os.getenv(name, str(default))))
    except (TypeError, ValueError):
        return default


ANON_DAILY_LIMIT = _env_int("FREE_ANON_DAILY_LIMIT", 2)
REGISTERED_LIMIT = _env_int("FREE_REGISTERED_LIMIT", 4)
REGISTERED_WINDOW_HOURS = _env_float("FREE_REGISTERED_WINDOW_HOURS", 5.0)


def habilitado() -> bool:
    return (os.getenv("FREE_SEARCH_LIMITS_ENABLED", "true").strip().lower()
            not in ("0", "false", "no", "off"))


def ip_valida(ip: str | None) -> bool:
    if not ip or ip == "unknown":
        return False
    try:
        addr = ipaddress.ip_address(str(ip).split("%")[0])
        return not addr.is_loopback
    except ValueError:
        return False


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _dia_lima(now: datetime) -> tuple[str, datetime]:
    """Devuelve (YYYY-MM-DD en Lima, próximo medianoche Lima en UTC)."""
    local = now.astimezone(LIMA_TZ)
    day_key = local.strftime("%Y-%m-%d")
    manana = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return day_key, manana.astimezone(timezone.utc)


async def _es_exento(db, user: dict | None, ip: str | None) -> bool:
    """Admin autorizado, cuentas de prueba y entornos locales de desarrollo."""
    if user:
        try:
            from abuse_detection import _exento
            if await _exento(db, user):
                return True
        except Exception:
            pass
        ids = {x.strip() for x in (os.getenv("FREE_QUOTA_EXEMPT_USER_IDS") or "").split(",") if x.strip()}
        mails = {x.strip().lower() for x in (os.getenv("FREE_QUOTA_EXEMPT_EMAILS") or "").split(",") if x.strip()}
        if str(user.get("id")) in ids or (user.get("email") or "").strip().lower() in mails:
            return True
    # En desarrollo local con IP loopback no se bloquea el trabajo del dueño.
    env = (os.getenv("ENVIRONMENT") or "development").strip().lower()
    if env not in ("production", "prod") and ip and str(ip) in ("127.0.0.1", "::1", "testclient"):
        return True
    return False


def build_subjects(user: dict | None, ip: str | None, now: datetime | None = None) -> list[dict]:
    """Construye los sujetos de cuota que deben tener cupo simultáneamente."""
    now = now or _ahora()
    if user:
        subjects = [{
            "subject_type": "user",
            "subject_key": str(int(user["id"])),
            "period_key": "cycle",
            "limit_count": REGISTERED_LIMIT,
            "window_end": None,
            "kind": "registered",
            "window_hours": REGISTERED_WINDOW_HOURS,
        }]
        if ip_valida(ip):
            subjects.append({
                "subject_type": "ipreg",
                "subject_key": str(ip),
                "period_key": "cycle",
                "limit_count": REGISTERED_LIMIT,
                "window_end": None,
                "kind": "registered",
                "window_hours": REGISTERED_WINDOW_HOURS,
            })
        return subjects
    day_key, window_end = _dia_lima(now)
    return [{
        "subject_type": "anon_ip",
        "subject_key": str(ip or "unknown"),
        "period_key": day_key,
        "limit_count": ANON_DAILY_LIMIT,
        "window_end": window_end,
        "kind": "anonymous",
    }]


def _effective_used(row: dict | None, subject: dict, now: datetime) -> int:
    if not row:
        return 0
    used = int(row.get("used") or 0)
    if subject["subject_type"] == "anon_ip":
        end = row.get("window_end")
        if end and end <= now:
            return 0
    else:
        until = row.get("blocked_until")
        if until and until <= now:
            return 0
    return used


async def estado(db, user: dict | None, ip: str | None) -> dict:
    """Estado actual de la cuota sin reservar ni consumir."""
    now = _ahora()
    exempt = await _es_exento(db, user, ip)
    if not habilitado() or exempt:
        return {
            "enabled": habilitado(), "authenticated": bool(user), "exempt": exempt,
            "remaining": REGISTERED_LIMIT if user else ANON_DAILY_LIMIT,
            "limit": REGISTERED_LIMIT if user else ANON_DAILY_LIMIT,
            "used": 0, "next_available_at": None,
            "kind": "registered" if user else "anonymous",
            "message": "Las búsquedas gratuitas no tienen límite para esta cuenta."
            if exempt else "El límite de búsquedas gratuitas está desactivado.",
            "server_time": now.isoformat(),
        }
    subjects = build_subjects(user, ip, now)
    filas = await db.get_free_quota_rows(subjects)
    if filas is None or len(filas) != len(subjects):
        raise RuntimeError("No se pudo leer el cupo gratuito")
    remaining = []
    limits = []
    used_vals = []
    next_candidates = []
    for item in filas:
        subject = item["subject"]
        row = item["row"]
        used = _effective_used(row, subject, now)
        active = 0
        try:
            active = await db.count_active_free_reservations(
                subject["subject_type"], subject["subject_key"], subject["period_key"], now
            )
        except Exception:
            active = 0
        limits.append(subject["limit_count"])
        used_vals.append(used)
        remaining.append(max(0, subject["limit_count"] - used - active))
        if used >= subject["limit_count"]:
            nxt = None
            if row:
                nxt = row.get("window_end") if subject["subject_type"] == "anon_ip" else row.get("blocked_until")
            if nxt is None and subject["subject_type"] != "anon_ip":
                nxt = now + timedelta(hours=REGISTERED_WINDOW_HOURS)
            if nxt:
                next_candidates.append(nxt)
    limit = min(limits) if limits else (REGISTERED_LIMIT if user else ANON_DAILY_LIMIT)
    rem = min(remaining) if remaining else limit
    next_at = max(next_candidates) if next_candidates else None
    kind = "registered" if user else "anonymous"
    if rem <= 0:
        if user:
            message = ("Has agotado tus búsquedas gratuitas. Podrás volver a consultar "
                       f"en {REGISTERED_WINDOW_HOURS:g} horas o comprar un paquete.")
        else:
            message = ("Has agotado tus búsquedas gratuitas de hoy. "
                       "Crea una cuenta gratis para recibir 4 búsquedas adicionales.")
    else:
        message = f"Te quedan {rem} búsqueda{'s' if rem != 1 else ''} gratuita{'s' if rem != 1 else ''}."
    return {
        "enabled": True, "authenticated": bool(user), "exempt": False,
        "remaining": rem, "limit": limit, "used": max(used_vals) if used_vals else 0,
        "next_available_at": next_at.isoformat() if next_at else None,
        "kind": kind, "window_hours": REGISTERED_WINDOW_HOURS if user else None,
        "message": message,
        "server_time": now.isoformat(),
    }


async def reservar(db, user: dict | None, ip: str | None, search_type: str) -> dict:
    """Reserva una búsqueda gratuita. Devuelve el resultado de la reserva."""
    now = _ahora()
    exempt = await _es_exento(db, user, ip)
    if not habilitado():
        set_quota_meta(exempt=True, kind="disabled")
        return {"ok": True, "reserved": False, "exempt": True}
    if exempt:
        set_quota_meta(exempt=True, kind="exempt")
        return {"ok": True, "reserved": False, "exempt": True}
    if user:
        try:
            await db.record_ip_account_link(ip, user.get("id"))
        except Exception:
            pass
    subjects = build_subjects(user, ip, now)
    token = uuid.uuid4()
    res = await db.reserve_free_quota(
        subjects, token=token, user_id=(user or {}).get("id"), ip=ip,
        search_type=search_type, now=now,
    )
    if res.get("ok"):
        set_quota_meta(
            reservation={"token": str(token),
                         "tokens": res.get("tokens") or [str(token)],
                         "subjects": subjects},
            consumed=False, kind=res.get("kind"),
            remaining=res.get("remaining"), limit=res.get("limit"),
        )
    return res


async def finalizar_reserva(db, token: str, consumir: bool) -> dict:
    return await db.finalize_free_quota(
        token, consume=consumir, window_hours=REGISTERED_WINDOW_HOURS,
    )


def detalle_bloqueo(res: dict, user: dict | None) -> dict:
    """Payload uniforme para el 429 que consume el frontend."""
    reason = res.get("reason")
    if reason == "in_flight":
        code = "FREE_SEARCH_BUSY"
        message = "Hay una consulta gratuita en curso. Espera unos segundos y vuelve a intentarlo."
    elif reason == "error":
        code = "FREE_QUOTA_UNAVAILABLE"
        message = "No pudimos verificar tus búsquedas gratuitas. Inténtalo de nuevo en unos segundos."
    else:
        code = "FREE_SEARCH_LIMIT"
        if user:
            message = ("Has agotado tus búsquedas gratuitas. Podrás volver a consultar en "
                       f"{REGISTERED_WINDOW_HOURS:g} horas o comprar un paquete.")
        else:
            message = ("Has agotado tus 2 búsquedas gratuitas de hoy. "
                       "Crea una cuenta gratis para recibir 4 búsquedas adicionales.")
    next_at = res.get("next_available_at")
    return {
        "code": code, "message": message,
        "server_time": _ahora().isoformat(),
        "quota": {
            "remaining": int(res.get("remaining") or 0),
            "limit": int(res.get("limit") or (REGISTERED_LIMIT if user else ANON_DAILY_LIMIT)),
            "next_available_at": next_at.isoformat() if hasattr(next_at, "isoformat") else next_at,
            "kind": "registered" if user else "anonymous",
            "window_hours": REGISTERED_WINDOW_HOURS if user else None,
        },
    }


async def exigir_cuota(db, user: dict | None, ip: str | None, search_type: str) -> bool:
    """Reserva una cuota o lanza 429 con la información para el modal.

    Devuelve True si hay una reserva que el middleware debe finalizar; False si
    la cuenta está exenta o el sistema está desactivado.
    """
    res = await reservar(db, user, ip, search_type)
    if res.get("ok") and not res.get("exempt"):
        return True
    if res.get("ok"):
        return False
    det = detalle_bloqueo(res, user)
    if det["code"] == "FREE_QUOTA_UNAVAILABLE":
        raise HTTPException(status_code=503, detail=det)
    raise HTTPException(status_code=429, detail=det)
