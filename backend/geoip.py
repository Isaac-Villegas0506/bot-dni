"""
Control geográfico de consultas.

* Antes de ejecutar cualquier consulta se comprueba la IP real del visitante.
* País distinto de Perú → se bloquea, se registra la IP en `banned_ips` y se
  audita. Las siguientes peticiones de esa IP se rechazan sin geolocalizar.
* Fallo temporal del proveedor de geolocalización → NO se bloquea; se registra
  el incidente para diagnóstico (`geo_events` + auditoría). El resultado se
  cachea en `ip_geo_cache` para no depender de llamadas repetidas.
* Proveedor principal: ipwho.is (HTTPS). Señales de proxy/hosting: ip-api.com
  (gratuito, HTTP, solo servidor). Si el proveedor informa `proxy`/`hosting`,
  se registra como evidencia; solo se bloquea por esa señal si se activa
  explícitamente `GEO_BLOCK_PROXY=true`.
* No hay excepciones implícitas por rol: ni siquiera una cuenta administradora
  puede consultar desde fuera de Perú. Solo se permite una lista explícita y
  opcional mediante ``GEO_ALLOWED_USER_IDS`` / ``GEO_ALLOWED_EMAILS`` y las
  conexiones locales de desarrollo.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
from datetime import datetime, timedelta, timezone

import httpx

from security import audit

logger = logging.getLogger(__name__)

_PROVIDER_PRINCIPAL = "ipwho.is"
_PROVIDER_PROXY = "ip-api.com"


def _bool_env(name: str, default: bool = False) -> bool:
    raw = (os.getenv(name) or "").strip().lower()
    if raw in ("1", "true", "yes", "si", "sí", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return default


def es_ip_local(ip: str | None) -> bool:
    if not ip:
        return True
    try:
        addr = ipaddress.ip_address(str(ip).split("%")[0])
        return addr.is_loopback or addr.is_private or addr.is_link_local
    except ValueError:
        return True


async def _es_exento(db, user: dict | None) -> bool:
    """Solo exenciones explícitas de entorno; el rol admin no exime."""
    if not user:
        return False
    try:
        ids = {x.strip() for x in (os.getenv("GEO_ALLOWED_USER_IDS") or "").split(",") if x.strip()}
        mails = {x.strip().lower() for x in (os.getenv("GEO_ALLOWED_EMAILS") or "").split(",") if x.strip()}
        if str(user.get("id")) in ids or (user.get("email") or "").strip().lower() in mails:
            return True
    except Exception:
        return False
    return False


async def _consultar_ipwho(ip: str) -> dict | None:
    try:
        async with httpx.AsyncClient(timeout=4.5) as client:
            r = await client.get(
                f"https://ipwho.is/{ip}",
                params={"fields": "success,country_code,country,connection"},
                headers={"User-Agent": "InfoDNI-Geo/1.0"},
            )
        if r.status_code != 200:
            return None
        data = r.json()
        if not data.get("success"):
            return None
        conn = data.get("connection") or {}
        return {
            "country_code": (data.get("country_code") or "").upper() or None,
            "country": data.get("country"),
            "connection_type": conn.get("type"),
            "provider": _PROVIDER_PRINCIPAL,
        }
    except Exception as exc:
        logger.info("[GEO] ipwho.is no respondió para %s: %s", ip, type(exc).__name__)
        return None


async def _consultar_ipapi(ip: str) -> dict | None:
    try:
        async with httpx.AsyncClient(timeout=4.5) as client:
            r = await client.get(
                f"http://ip-api.com/json/{ip}",
                params={"fields": "status,countryCode,country,proxy,hosting,mobile,isp,org"},
                headers={"User-Agent": "InfoDNI-Geo/1.0"},
            )
        if r.status_code != 200:
            return None
        data = r.json()
        if data.get("status") != "success":
            return None
        return {
            "country_code": (data.get("countryCode") or "").upper() or None,
            "country": data.get("country"),
            "is_proxy": bool(data.get("proxy")) if data.get("proxy") is not None else None,
            "is_hosting": bool(data.get("hosting")) if data.get("hosting") is not None else None,
            "provider": _PROVIDER_PROXY,
        }
    except Exception as exc:
        logger.info("[GEO] ip-api.com no respondió para %s: %s", ip, type(exc).__name__)
        return None


async def lookup(db, ip: str) -> dict:
    """Geolocaliza una IP con caché persistente. Nunca lanza."""
    now = datetime.now(timezone.utc)
    if es_ip_local(ip):
        return {
            "ok": True, "local": True, "country_code": "PE", "country": "Perú (red local)",
            "is_proxy": False, "is_hosting": False, "connection_type": "local",
            "provider": "local", "cached": False, "error": None,
        }
    if db is not None:
        try:
            row = await db.get_geo_cache(ip)
            if row and row.get("expires_at") and row["expires_at"] > now:
                return {
                    "ok": bool(row.get("ok")),
                    "country_code": row.get("country_code"),
                    "country": row.get("country"),
                    "is_proxy": row.get("is_proxy"),
                    "is_hosting": row.get("is_hosting"),
                    "connection_type": row.get("connection_type"),
                    "provider": row.get("provider"),
                    "cached": True,
                    "error": row.get("error"),
                }
        except Exception:
            pass
    # Ambos proveedores en paralelo: si el principal tarda o falla, el
    # respaldo no añade una segunda espera completa.
    who, api = await asyncio.gather(_consultar_ipwho(ip), _consultar_ipapi(ip))
    if not who and not api:
        error = "Proveedor de geolocalización no disponible"
        if db is not None:
            await db.save_geo_cache(ip, ok=False, error=error,
                                    expires_at=now + timedelta(minutes=5))
        return {"ok": False, "country_code": None, "country": None,
                "is_proxy": None, "is_hosting": None, "connection_type": None,
                "provider": None, "cached": False, "error": error}
    country_code = (who or {}).get("country_code") or (api or {}).get("country_code")
    country = (who or {}).get("country") or (api or {}).get("country")
    is_proxy = (api or {}).get("is_proxy")
    is_hosting = (api or {}).get("is_hosting")
    conn_type = (who or {}).get("connection_type")
    if is_hosting is None and conn_type:
        is_hosting = str(conn_type).lower() in ("hosting", "datacenter")
    provider = "+".join([p for p in ((who or {}).get("provider"), (api or {}).get("provider")) if p])
    result = {
        "ok": bool(country_code), "country_code": country_code, "country": country,
        "is_proxy": is_proxy, "is_hosting": is_hosting, "connection_type": conn_type,
        "provider": provider, "cached": False, "error": None if country_code else "Sin país",
    }
    if db is not None:
        try:
            await db.save_geo_cache(
                ip, country_code=country_code, country=country,
                is_proxy=is_proxy, is_hosting=is_hosting,
                connection_type=conn_type, provider=provider,
                ok=bool(country_code), error=None if country_code else "Sin país",
                expires_at=now + timedelta(hours=24 if country_code else 0.1),
            )
        except Exception:
            pass
    return result


def _meta_geo(meta: dict, geo: dict) -> None:
    if not meta:
        return
    meta["geo_country"] = geo.get("country_code")
    meta["geo_proxy"] = geo.get("is_proxy")
    meta["geo_hosting"] = geo.get("is_hosting")
    meta["geo_provider"] = geo.get("provider")
    if geo.get("cached"):
        meta["geo_note"] = "cache"
    elif geo.get("local"):
        meta["geo_note"] = "red_local"
    elif not geo.get("ok"):
        meta["geo_note"] = "geolocalizacion_no_disponible"


async def comprobar_acceso(db, request, user: dict | None, ip: str | None, meta: dict) -> dict:
    """Devuelve {bloqueado, code, message, geo} aplicando las reglas de país.

    - IP en banned_ips → bloqueada.
    - País != PE → bloqueada + registrada.
    - Fallo de geolocalización o proxy dudoso → permitida y registrada.
    """
    ua = ""
    try:
        ua = request.headers.get("user-agent", "")[:500] if request is not None else ""
    except Exception:
        ua = ""
    if not ip or ip == "unknown":
        meta["geo_note"] = "ip_desconocida"
        return {"bloqueado": False, "geo": {"ok": False, "country_code": None, "country": None}}

    # 1. Una IP ya bloqueada (por país, DNI de prueba o decisión administrativa)
    # se rechaza siempre, incluso si la comprobación geográfica está apagada o
    # la petición viene de una red local. El bloqueo debe persistir entre
    # solicitudes.
    try:
        if await db.is_ip_banned(ip):
            meta["geo_note"] = "ip_baneada"
            try:
                await db.insert_geo_event(ip=ip, action="blocked_existing_ban", allowed=False,
                                          reason="IP previamente bloqueada", user_id=(user or {}).get("id"),
                                          user_agent=ua)
            except Exception:
                pass
            return {
                "bloqueado": True, "code": "IP_BLOCKED",
                "message": ("Has sido baneado: tu dirección IP está bloqueada para realizar consultas. "
                            "Si crees que fue un error, contáctanos por WhatsApp."),
                "geo": {"ok": True, "country_code": None, "country": None},
            }
    except Exception as exc:
        logger.warning("[GEO] no se pudo comprobar si %s está bloqueada: %s", ip, exc)

    exempt = False
    if not _geo_habilitado():
        meta["geo_note"] = "deshabilitado"
        return {"bloqueado": False, "geo": {"ok": False, "country_code": None, "country": None}}
    try:
        exempt = await _es_exento(db, user)
    except Exception:
        exempt = False
    if exempt:
        meta["geo_note"] = "cuenta_exenta"
        return {"bloqueado": False, "geo": {"ok": True, "country_code": None, "country": None, "exempt": True}}
    if es_ip_local(ip):
        meta["geo_note"] = "red_local"
        return {"bloqueado": False, "geo": {"ok": True, "local": True, "country_code": "PE", "country": "Perú (red local)", "provider": "local"}}

    geo = await lookup(db, ip)
    _meta_geo(meta, geo)
    try:
        await db.insert_geo_event(
            ip=ip, action="lookup" if geo.get("ok") else "lookup_failed",
            allowed=not (geo.get("ok") and geo.get("country_code") and geo.get("country_code") != "PE"),
            reason=(geo.get("country") or geo.get("error") or "")[:300],
            country_code=geo.get("country_code"), country=geo.get("country"),
            user_id=(user or {}).get("id"),
            is_proxy=geo.get("is_proxy"), is_hosting=geo.get("is_hosting"),
            provider=geo.get("provider"), user_agent=ua,
        )
    except Exception:
        pass

    if not geo.get("ok") or not geo.get("country_code"):
        # Fallo del proveedor: no bloquear; dejar rastro para diagnóstico.
        logger.warning("[GEO] no se pudo verificar país de %s: %s", ip, geo.get("error"))
        try:
            await audit.registrar(
                db, audit.Accion.GEO_LOOKUP_FAILED, audit.Resultado.FALLIDO,
                actor={"id": (user or {}).get("id"), "email": (user or {}).get("email")},
                detalle={"ip": ip, "motivo": geo.get("error") or "sin respuesta del proveedor",
                         "proveedor": geo.get("provider")},
                request=request,
            )
        except Exception:
            pass
        return {"bloqueado": False, "geo": geo}

    country_code = (geo.get("country_code") or "").upper()
    if country_code != "PE":
        reason = (f"Acceso bloqueado desde fuera de Perú: "
                  f"{geo.get('country') or 'país desconocido'} ({country_code})")
        ip_persistida = False
        try:
            ip_persistida = bool(await db.ban_ip(ip, reason[:200]))
        except Exception as exc:
            logger.error("[GEO] no se pudo registrar la IP %s en bloqueos: %s", ip, exc)
        if not ip_persistida:
            meta["geo_ban_failed"] = True
            logger.error("[GEO] la IP %s quedó bloqueada en esta petición, pero no se persistió", ip)
        try:
            await db.insert_geo_event(
                ip=ip, action="blocked_country", allowed=False, reason=reason,
                country_code=country_code, country=geo.get("country"),
                user_id=(user or {}).get("id"),
                is_proxy=geo.get("is_proxy"), is_hosting=geo.get("is_hosting"),
                provider=geo.get("provider"), user_agent=ua,
            )
        except Exception:
            pass
        try:
            await audit.registrar(
                db, audit.Accion.GEO_BLOCKED, audit.Resultado.DENEGADO,
                actor={"id": (user or {}).get("id"), "email": (user or {}).get("email")},
                detalle={"ip": ip, "pais": geo.get("country"), "codigo_pais": country_code,
                         "motivo": reason, "ip_registrada_en_bloqueos": ip_persistida,
                         "ip_persistida": ip_persistida,
                         "proveedor": geo.get("provider")},
                request=request,
            )
        except Exception:
            pass
        try:
            import alerts
            await alerts.emit(db, "GEO_BLOCKED", {
                "user_id": (user or {}).get("id"),
                "user_email": (user or {}).get("email"),
                "ip": ip, "location": f"{geo.get('country')} ({country_code})",
                "reason": reason,
                "result": ("Consulta bloqueada; IP registrada en bloqueos" if ip_persistida
                           else "Consulta bloqueada; no se pudo registrar la IP"),
                "detail": "Acceso desde fuera de Perú",
            }, event_id=f"geo_block_{audit.id_peticion(request)}")
        except Exception:
            pass
        return {"bloqueado": True, "code": "GEO_BLOCKED", "message":
                "Por seguridad, las consultas solo están disponibles desde Perú.",
                "geo": geo}

    # Señales de proxy/hosting: se registran; bloqueo opcional por configuración.
    proxy_flag = bool(geo.get("is_proxy") or geo.get("is_hosting"))
    if proxy_flag:
        try:
            await db.insert_geo_event(
                ip=ip, action="flagged_proxy", allowed=not _bool_env("GEO_BLOCK_PROXY", False),
                reason="Proveedor marcó la IP como proxy/hosting/VPN",
                country_code=country_code, country=geo.get("country"),
                user_id=(user or {}).get("id"),
                is_proxy=geo.get("is_proxy"), is_hosting=geo.get("is_hosting"),
                provider=geo.get("provider"), user_agent=ua,
            )
        except Exception:
            pass
        if _bool_env("GEO_BLOCK_PROXY", False):
            reason = "Conexión marcada como proxy/VPN/hosting por el proveedor"
            try:
                await db.ban_ip(ip, reason)
            except Exception:
                pass
            return {"bloqueado": True, "code": "GEO_PROXY_BLOCKED",
                    "message": "No se permiten consultas mediante proxy o VPN.",
                    "geo": geo}
    return {"bloqueado": False, "geo": geo}


def _geo_habilitado() -> bool:
    return (os.getenv("GEO_BLOCK_ENABLED", "true").strip().lower()
            not in ("0", "false", "no", "off"))
