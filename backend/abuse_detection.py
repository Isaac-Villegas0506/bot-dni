"""
Detección de abuso en consultas por DNI.

Reglas de diseño:
* La repetición exacta y los patrones generan EVIDENCIA y ALERTA; nunca un
  baneo automático por una coincidencia.
* El uso de un DNI de la lista de pruebas bloquea SIEMPRE la IP que lo intentó
  (también si es un visitante anónimo) y queda registrado. El baneo automático
  de la cuenta, que es una medida adicional, sigue dependiendo de la
  configuración y del entorno de producción.
* Los DNI nunca se envían completos a WhatsApp ni a auditoría: se enmascaran.
* Las alertas se agrupan por incidente/ventana para no inundar WhatsApp.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone

import alerts
from security import admin_auth, audit

logger = logging.getLogger(__name__)

_RE_DNI = re.compile(r"^[0-9]{8}$")


def es_entorno_produccion() -> bool:
    """Sólo producción explícita puede aplicar el baneo automático."""
    return (os.getenv("ENVIRONMENT") or "development").strip().lower() in ("production", "prod")


def _bool(valor, default=False):
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)):
        return bool(valor)
    if isinstance(valor, str):
        return valor.strip().lower() in ("1", "true", "yes", "si", "sí", "on")
    return default


def _cfg(config: dict, key: str, default):
    try:
        return config.get(key, {}).get("value", default)
    except Exception:
        return default


def _hash_corto(texto: str) -> str:
    return hashlib.sha256(str(texto).encode("utf-8")).hexdigest()[:12]


def _hamming(a: str, b: str) -> int:
    return sum(1 for x, y in zip(a, b) if x != y)


def _es_secuencia_numerica(dni: str) -> bool:
    digitos = [int(c) for c in dni]
    # Se permite el salto cíclico 9→0 (p. ej. 34567890) porque también es una
    # secuencia mecánica de dígitos.
    return all((digitos[i + 1] - digitos[i]) % 10 == 1 for i in range(len(digitos) - 1)) or \
        all((digitos[i] - digitos[i + 1]) % 10 == 1 for i in range(len(digitos) - 1))


def _es_repetitivo(dni: str) -> bool:
    return re.fullmatch(r"(\d{1,4})\1+", dni) is not None


def detectar_patrones(valores: list[str], min_distinct: int = 3) -> list[dict]:
    """Devuelve patrones numéricos detectados en un conjunto de DNI.

    Es una función pura (sin BD ni red) para poder probarla de forma aislada.
    Incluye variaciones de uno/varios dígitos, prefijos comunes, secuencias
    consecutivas o cercanas, patrones repetitivos y secuencias de dígitos.
    """
    unicos = sorted({v for v in valores if _RE_DNI.match(str(v))}, key=lambda x: int(x))
    if len(unicos) < min_distinct:
        return []

    detecciones: list[dict] = []

    def agregar(tipo: str, grupo: list[str], extra: dict | None = None):
        if len(grupo) >= min_distinct:
            item = {
                "tipo": tipo,
                "coincidencias": len(grupo),
                "dnis_enmascarados": [audit.enmascarar_dni(v) for v in grupo[:20]],
            }
            if extra:
                item.update(extra)
            detecciones.append(item)

    # Secuencias consecutivas o números muy cercanos (diferencia <= 2).
    grupo = [unicos[0]]
    for valor in unicos[1:]:
        if int(valor) - int(grupo[-1]) <= 2:
            grupo.append(valor)
        else:
            agregar("secuencia_o_cercanos", grupo)
            grupo = [valor]
    agregar("secuencia_o_cercanos", grupo)

    # Prefijos comunes de 7 y 6 dígitos.
    for prefijo_len, etiqueta, max_span in ((7, "prefijo_comun_7", None), (6, "prefijo_comun_6", 200)):
        grupos: dict[str, list[str]] = {}
        for valor in unicos:
            grupos.setdefault(valor[:prefijo_len], []).append(valor)
        for prefijo, valores in grupos.items():
            if max_span is not None and int(valores[-1]) - int(valores[0]) > max_span:
                continue
            agregar(etiqueta, valores, {"prefijo": prefijo})

    # Variaciones de un único dígito (comodín en cada posición).
    grupos_wild: dict[str, list[str]] = {}
    for valor in unicos:
        for pos in range(8):
            clave = valor[:pos] + "*" + valor[pos + 1:]
            grupos_wild.setdefault(clave, []).append(valor)
    for clave, valores in grupos_wild.items():
        agregar("variacion_un_digito", valores, {"posicion_variada": clave.index("*") + 1})

    # Variaciones de varios dígitos: cluster por prefijo de 4 dígitos y
    # distancia Hamming <= 2 (union-find simple). El prefijo de 4 (en vez de
    # 5) permite detectar cambios en la quinta posición sin perder precisión:
    # siguen exigiendo al menos 3 DNI distintos muy parecidos.
    por_prefijo: dict[str, list[str]] = {}
    for valor in unicos:
        por_prefijo.setdefault(valor[:4], []).append(valor)
    for prefijo, valores in por_prefijo.items():
        if len(valores) < min_distinct:
            continue
        if len(valores) > 100:
            # Un prefijo demasiado poblado no se considera evidencia por sí solo.
            continue
        padre = list(range(len(valores)))

        def find(i):
            while padre[i] != i:
                padre[i] = padre[padre[i]]
                i = padre[i]
            return i

        for i in range(len(valores)):
            for j in range(i + 1, len(valores)):
                if _hamming(valores[i], valores[j]) <= 2:
                    ri, rj = find(i), find(j)
                    if ri != rj:
                        padre[rj] = ri
        clusters: dict[int, list[str]] = {}
        for i, valor in enumerate(valores):
            clusters.setdefault(find(i), []).append(valor)
        for cluster in clusters.values():
            agregar("variacion_varios_digitos", cluster, {"prefijo": prefijo})

    # Secuencias de dígitos y bloques repetitivos en un mismo DNI.
    secuenciales = [v for v in unicos if _es_secuencia_numerica(v)]
    repetitivos = [v for v in unicos if _es_repetitivo(v)]
    if len(secuenciales) >= min_distinct:
        detecciones.append({
            "tipo": "secuencia_numerica", "coincidencias": len(secuenciales),
            "dnis_enmascarados": [audit.enmascarar_dni(v) for v in secuenciales[:20]],
        })
    if len(repetitivos) >= min_distinct:
        detecciones.append({
            "tipo": "patron_repetitivo", "coincidencias": len(repetitivos),
            "dnis_enmascarados": [audit.enmascarar_dni(v) for v in repetitivos[:20]],
        })

    # Deduplicar y quedarse con los grupos más significativos.
    vistos = set()
    salida = []
    for d in sorted(detecciones, key=lambda x: x["coincidencias"], reverse=True):
        clave = (d["tipo"], tuple(d["dnis_enmascarados"]))
        if clave in vistos:
            continue
        vistos.add(clave)
        salida.append(d)
        if len(salida) >= 8:
            break
    return salida


async def _exento(db, user: dict | None) -> bool:
    """Excepciones por identidad de cuenta, nunca por IP."""
    if not user:
        # Un visitante anónimo NO está exento de la protección de DNI de
        # prueba: si usa uno de esos DNI se debe bloquear su IP igualmente.
        return False
    email = (user.get("email") or "").strip().lower()
    if (user.get("role") == "admin" and admin_auth.es_correo_autorizado(email)):
        try:
            if await db.es_admin_autorizado(email):
                return True
        except Exception:
            pass
    ids_env = {x.strip() for x in (os.getenv("TEST_DNI_ALLOWED_USER_IDS") or "").split(",") if x.strip()}
    emails_env = {x.strip().lower() for x in (os.getenv("TEST_DNI_ALLOWED_EMAILS") or "").split(",") if x.strip()}
    if str(user.get("id")) in ids_env or email in emails_env:
        return True
    try:
        cursor = db.conn.cursor()
        cursor.execute(
            "SELECT 1 FROM security_test_accounts "
            "WHERE user_id = %s AND activo = TRUE LIMIT 1",
            (int(user.get("id")),),
        )
        ok = cursor.fetchone() is not None
        cursor.close()
        return ok
    except Exception:
        return False


async def proteccion_test_dni_activa(db) -> bool:
    config = await db.get_security_config()
    return _bool(_cfg(config, "test_dni_protection_enabled", False)) and es_entorno_produccion()


async def aplicar_proteccion_test_dni(db, user: dict | None, dni: str, request=None,
                                     ip: str | None = None) -> dict:
    """Comprueba el DNI de prueba antes de ejecutar la consulta.

    Devuelve {bloquear: bool, ...}. Para cualquier DNI activo de la lista de
    pruebas (salvo cuentas autorizadas de prueba/administrador):
      * bloquea la IP en `banned_ips` y registra el motivo;
      * registra el incidente para el panel de administración;
      * si además la protección de cuenta está activa en producción, banea la
        cuenta mediante la transacción auditada ya existente.

    No contacta con ningún bot ni servicio externo. Un fallo al registrar la
    IP no deja pasar la petición: el middleware igualmente devolverá 403.
    """
    dni = str(dni or "").strip()
    if not _RE_DNI.match(dni):
        return {"bloquear": False}
    # Las cuentas explícitamente autorizadas para probar la lista siguen
    # exentas. No existe excepción por IP.
    if user and await _exento(db, user):
        return {"bloquear": False, "motivo": "cuenta_exenta"}
    if not await db.es_dni_prueba(dni):
        return {"bloquear": False}

    request_id = audit.id_peticion(request)
    ip_request, user_agent = audit.datos_peticion(request)
    ip = ip or ip_request
    bucket = int(time.time() // 86400)
    dni_masked = audit.enmascarar_dni(dni)
    motivo = "Uso de DNI de prueba no autorizado"
    res: dict = {"ok": True}
    auto_ban_aplicado = False

    # Baneo de cuenta: medida adicional existente, solo para usuarios activos
    # cuando la protección está habilitada en producción.
    if (user and (user.get("status") or "active") == "active"
            and await proteccion_test_dni_activa(db)):
        incident_key = f"test_dni:{int(user['id'])}:{_hash_corto(dni)}:{bucket}"
        res = await db.auto_ban_test_dni(
            int(user["id"]), dni, motivo,
            usuario_email=user.get("email"), dni_masked=dni_masked,
            incident_key=incident_key, request_id=request_id,
            ip=ip, user_agent=user_agent,
        )
        auto_ban_aplicado = bool(res.get("ok") and not res.get("ya_baneado"))
        if not res.get("ok"):
            logger.error("[ABUSE] no se pudo aplicar auto-baneo: %s", res)

    # La IP se bloquea siempre, exista o no cuenta y esté o no activado el
    # auto-baneo. Si el incidente de cuenta no se creó, se deja evidencia en
    # abuse_events para que el panel también muestre el intento anónimo.
    incident_id = res.get("incident_id")
    if not incident_id:
        incident_key = (
            f"test_dni:{int(user['id'])}:{_hash_corto(dni)}:{bucket}" if user
            else f"test_dni_ip:{_hash_corto(ip or 'sin_ip')}:{_hash_corto(dni)}:{bucket}"
        )
        try:
            ahora = datetime.now(timezone.utc)
            evento = await db.upsert_abuse_event(
                incident_key=incident_key, kind="test_dni_used", severity="alta",
                user_id=(user or {}).get("id"), user_email=(user or {}).get("email"),
                query_count=1, window_start=ahora, window_end=ahora,
                dni_masked=dni_masked,
                details={"motivo": motivo,
                         "resultado": "IP bloqueada" if ip else "sin IP",
                         "ip": ip, "user_agent": user_agent,
                         "cuenta_autobaneada": False},
                status="auto_baneado" if auto_ban_aplicado else "bloqueado",
            )
            incident_id = evento.get("id")
        except Exception as exc:
            logger.warning("[ABUSE] no se pudo registrar el incidente: %s", exc)

    ip_bloqueada = False
    if ip and ip != "unknown":
        try:
            ip_bloqueada = bool(await db.ban_ip(ip, motivo))
            try:
                await audit.registrar(
                    db, audit.Accion.IP_BANEADA,
                    audit.Resultado.OK if ip_bloqueada else audit.Resultado.FALLIDO,
                    actor={"email": "sistema:auto_ban"},
                    objetivo=({"id": int(user["id"]), "email": user.get("email")}
                              if user else None),
                    detalle={"ip": ip, "motivo": motivo,
                             "dni_masked": dni_masked,
                             "origen": "proteccion_dni_prueba",
                             "persistida": ip_bloqueada},
                    request=request, request_id=request_id,
                )
            except Exception:
                pass
            try:
                await db.insert_geo_event(
                    ip=ip, action="blocked_test_dni_ip", allowed=False,
                    reason=motivo, user_id=(int(user["id"]) if user else None),
                    user_agent=user_agent,
                )
            except Exception:
                pass
        except Exception as exc:
            logger.warning("[ABUSE] no se pudo bloquear la IP %s: %s", ip, exc)

    user_payload = {
        "user_id": int(user["id"]) if user else None,
        "user_email": user.get("email") if user else None,
        "dni_masked": dni_masked, "reason": motivo,
        "result": (
            ("Cuenta baneada automáticamente · " if auto_ban_aplicado
             else "Cuenta no baneada · ")
            + ("IP bloqueada" if ip_bloqueada else "IP no registrada")
        ),
    }
    if incident_key:
        ev_test = f"test_dni_{_hash_corto(incident_key)}"
    else:
        ev_test = f"test_dni_{request_id}"
    out1 = await alerts.emit(db, "TEST_DNI_USED", user_payload, event_id=ev_test)
    if auto_ban_aplicado:
        ev_ban = f"auto_ban_{_hash_corto(incident_key or ev_test)}"
        await alerts.emit(db, "AUTO_BAN", {**user_payload, "result": "Baneo automático ejecutado"}, event_id=ev_ban)
    if out1.get("encolado") and incident_id:
        try:
            await db.marcar_abuse_alertado(incident_id, ev_test)
        except Exception:
            pass
    return {
        "bloquear": True, "dni_masked": dni_masked, "motivo": motivo,
        "auto_ban": auto_ban_aplicado, "ip_bloqueada": ip_bloqueada,
        "incident_id": incident_id, "usuario_anonimo": not bool(user),
    }


async def evaluar_consulta(db, user: dict | None, term: str, search_type: str,
                            status: str, operation_id: str | None = None) -> dict:
    """Analiza repetición y patrones después de registrar una consulta.

    No bloquea ni banea. Crea/actualiza evidencia y encola una alerta por
    incidente/ventana. Los errores se registran sin afectar la respuesta.
    """
    try:
        if not user or not term or not _RE_DNI.match(str(term).strip()):
            return {"evaluado": False}
        if status not in ("completed", "no_results", "failed"):
            return {"evaluado": False}
        config = await db.get_security_config()
        if not _bool(_cfg(config, "abuse_enabled", True)):
            return {"evaluado": False}
        user_id = int(user["id"])
        email = user.get("email")
        dni = str(term).strip()
        cooldown = max(1, int(_cfg(config, "abuse_alert_cooldown_minutes", 30)))
        bucket = int(time.time() // (cooldown * 60))
        ahora = datetime.now(timezone.utc)
        repetido = 0
        patrones = []

        # A. Repetición exacta del mismo DNI.
        threshold = max(2, int(_cfg(config, "abuse_repeat_threshold", 3)))
        repeat_window = max(1, int(_cfg(config, "abuse_repeat_window_minutes", 10)))
        conteo = await db.contar_dni_repetido(user_id, dni, repeat_window)
        if conteo >= threshold:
            repetido = conteo
            severity = "alta" if conteo >= threshold + 2 else "media"
            incident_key = f"repeat:{user_id}:{_hash_corto(dni)}:{bucket}"
            event_id = f"repeat_{_hash_corto(incident_key)}"
            details = {
                "dni_enmascarado": audit.enmascarar_dni(dni),
                "conteo": conteo, "umbral": threshold,
                "ventana_minutos": repeat_window,
                "tipo_consulta": search_type,
                "resultado": "alerta_generada",
            }
            res = await db.upsert_abuse_event(
                incident_key=incident_key, kind="repeated_dni", severity=severity,
                user_id=user_id, user_email=email, query_count=conteo,
                window_start=ahora - timedelta(minutes=repeat_window),
                window_end=ahora, dni_masked=audit.enmascarar_dni(dni),
                details=details, operation_id=operation_id,
            )
            if res.get("id") and not res.get("alertado"):
                out = await alerts.emit(db, "REPEATED_DNI", {
                    "user_id": user_id, "user_email": email,
                    "dni_masked": audit.enmascarar_dni(dni),
                    "count": conteo, "threshold": threshold,
                    "window_minutes": repeat_window,
                    "reason": f"{conteo} consultas al mismo DNI en {repeat_window} minutos",
                    "result": "Alerta registrada; revisar antes de banear",
                    "suspicion": severity, "incident_id": res["id"],
                }, event_id=event_id)
                if out.get("encolado"):
                    await db.marcar_abuse_alertado(res["id"], event_id)

        # B. Variaciones sistemáticas de DNI.
        pattern_window = max(1, int(_cfg(config, "abuse_pattern_window_minutes", 10)))
        min_distinct = max(2, int(_cfg(config, "abuse_pattern_min_distinct", 3)))
        filas = await db.get_dnis_recientes(user_id, pattern_window)
        valores = [r["search_term"] for r in filas if _RE_DNI.match(str(r.get("search_term") or ""))]
        if len(set(valores)) >= min_distinct:
            patrones = detectar_patrones(valores, min_distinct=min_distinct)
        if patrones:
            max_coincidencias = max(p["coincidencias"] for p in patrones)
            severity = "alta" if max_coincidencias >= min_distinct + 2 or len(patrones) >= 2 else "media"
            incident_key = f"pattern:{user_id}:{bucket}"
            event_id = f"pattern_{_hash_corto(incident_key)}"
            details = {
                "patrones": patrones,
                "dnis_distintos": len(set(valores)),
                "ventana_minutos": pattern_window,
                "resultado": "alerta_generada",
            }
            res = await db.upsert_abuse_event(
                incident_key=incident_key, kind="dni_pattern", severity=severity,
                user_id=user_id, user_email=email, query_count=len(valores),
                window_start=min((r["created_at"] for r in filas), default=ahora - timedelta(minutes=pattern_window)),
                window_end=max((r["created_at"] for r in filas), default=ahora),
                dni_masked=None, details=details, operation_id=operation_id,
            )
            if res.get("id") and not res.get("alertado"):
                tipos = ", ".join(sorted({p["tipo"] for p in patrones}))
                out = await alerts.emit(db, "DNI_PATTERN", {
                    "user_id": user_id, "user_email": email,
                    "count": len(valores), "distinct": len(set(valores)),
                    "window_minutes": pattern_window,
                    "pattern_types": tipos,
                    "reason": f"Patrones sospechosos: {tipos}",
                    "result": "Alerta registrada; revisar antes de banear",
                    "suspicion": severity, "incident_id": res["id"],
                }, event_id=event_id)
                if out.get("encolado"):
                    await db.marcar_abuse_alertado(res["id"], event_id)

        return {"evaluado": True, "repetido": repetido, "patrones": len(patrones)}
    except Exception as exc:  # noqa: BLE001
        logger.exception("[ABUSE] error analizando consulta: %s", exc)
        return {"evaluado": False, "error": "fallo_analisis"}
