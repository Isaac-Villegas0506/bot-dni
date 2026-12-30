"""
Historial centralizado de consultas + controles previos (geobloqueo/DNI prueba).

Un único middleware registra cada intento de consulta (éxito, sin resultados,
error de proveedor, rechazo, bloqueo) exactamente una vez, con la respuesta
real del servicio y los metadatos de ejecución. Los endpoints sólo aportan
metadatos mediante `query_context.set_query_meta` / `set_execution_meta` /
`set_quota_meta`; el middleware captura el cuerpo JSON de la respuesta, guarda
el historial, finaliza la cuota gratuita y emite la alerta de WhatsApp.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware

import abuse_detection
import alerts
import bot_privacy
import error_incidents
import free_search
import geoip
from history_alerts import build_consultation_payload
from query_context import (
    QUERY_META,
    mark_incident_cancelled,
    set_execution_meta,
    set_incident_error,
)
from query_recovery import es_ruta_recuperable, _uuid_valido
from security import audit

logger = logging.getLogger(__name__)


def set_query_meta(user_id=None, term=None, search_type=None, provider=None) -> bool:
    """Compatibilidad: los endpoints siguen llamando a api_log_search."""
    from query_context import set_query_meta as _set
    return _set(user_id=user_id, term=term, search_type=search_type, provider=provider)


_PATH_TYPES = {
    "/api/fiscalia/search": None,
    "/api/reniec/c4-blue": "reniec_c4_azul",
    "/api/reniec/c4-inscripcion": "reniec_inscripcion",
    "/api/reniec/dnie": "reniec_dni_electronico",
    "/api/reniec/dni-azul": "reniec_dni_azul",
    "/api/reniec/dni-amarillo": "reniec_dni_amarillo",
    "/api/policiales/antpol": "policiales_antpol",
    "/api/penales/antpen": "penales_antpen",
    "/api/judiciales/antjud": "judiciales_antjud",
    "/api/facial/search": "busqueda_facial",
    "/api/reniec/arbol": "familiares_pdf",
    "/api/familiares/pdf": "familiares_pdf",
    "/api/familiares/texto": "familiares_texto",
    "/api/familiares/arbol_visual": "familiares_arbol_visual",
    "/api/telefono/numeros-dni": "telefono_numeros_dni",
    "/api/metadata": "metadata",
    "/api/telefono/info-linea": "telefono_info_linea",
    "/api/telefono/verificador-operadora": "telefono_verificador",
    "/api/telefono/titular": "telefono_titular",
    "/api/search/name": "name",
    "/api/vehiculos/record": "record_vehicular",
    "/api/vehiculos/placa": "vehiculo_placa",
    "/api/vehiculos/soat": "vehiculo_soat",
    "/api/vehiculos/revitec": "vehiculo_revitec",
    "/api/vehiculos/tiveg": "vehiculo_tiveg",
    "/api/actas/nacimiento": "acta_nacimiento",
    "/api/actas/defuncion": "acta_defuncion",
    "/api/actas/matrimonio": "acta_matrimonio",
    "/api/sunat/ruc-por-dni": "sunat_ruc_dni",
    "/api/sunat/razon-social": "sunat_razon_social",
    "/api/sunat/pdf": "sunat_pdf",
    "/api/propiedades/boleta": "propiedad_boleta",
    "/api/propiedades/tarjeta": "propiedad_tarjeta",
    "/api/propiedades/pdf": "propiedades_pdf",
    "/api/recetas/essalud": "receta_essalud",
    "/api/recetas/minsa": "receta_minsa",
    "/api/recetas/laluz": "receta_laluz",
    "/api/descansos/essalud": "descanso_essalud",
    "/api/descansos/minsa": "descanso_minsa",
    "/api/descansos/laluz": "descanso_laluz",
    "/api/pagos/yape": "voucher_yape",
    "/api/pagos/plin": "voucher_plin",
    "/api/pagos/bcp": "voucher_bcp",
    "/api/pagos/interbank": "voucher_ibk",
    "/api/pagos/scotiabank": "voucher_sco",
    "/api/pagos/agora": "voucher_agora",
    "/api/pagos/sipe": "voucher_sipe",
    "/api/venezolanos/nombres": "nombres_venezuela",
    "/api/venezolanos/cedula": "cedula_venezolana",
    "/api/estudios/minedu": "estudios_minedu",
    "/api/estudios/sunedu": "estudios_sunedu",
    "/api/gastos/compras": "gastos_compras",
    "/api/gastos/historial": "gastos_historial",
}

_DNI_ROUTE_PREFIXES = (
    "/api/dni/", "/api/reniec/", "/api/policiales/", "/api/penales/",
    "/api/judiciales/", "/api/familiares/", "/api/metadata",
    "/api/actas/", "/api/recetas/", "/api/descansos/", "/api/estudios/",
    "/api/gastos/",
)


def _tipo_por_ruta(path: str, query: dict, body: dict) -> str:
    path = path.rstrip("/") or "/"
    if path.startswith("/api/dni/"):
        return "dni_premium" if str(query.get("type") or "").lower() == "premium" else "dni"
    if path == "/api/delitos/search":
        qtype = str(body.get("type") or "").lower()
        return {
            "dni": "delitos_dni", "placa": "delitos_placa",
            "antper": "delitos_antper", "medidas": "delitos_medidas",
            "requisitorias": "delitos_requisitorias",
        }.get(qtype, f"delitos_{qtype or 'desconocido'}")
    if path == "/api/fiscalia/search":
        return str(body.get("type") or "fiscalia_desconocido")[:64]
    return _PATH_TYPES.get(path) or "consulta"


def _proveedor_por_ruta(path: str, tipo: str, query: dict) -> str | None:
    if path.startswith("/api/dni/"):
        # El DNI básico usa el pool gratuito: el bot real llega por
        # `set_execution_meta`. No se debe inventar SINGDATA_BOT cuando la
        # consulta ni siquiera llegó a un bot.
        return "InfOrDAtaa1_BoT" if tipo == "dni_premium" else None
    if path.startswith("/api/search/name") or path.startswith("/api/fiscalia/"):
        return None
    if path == "/api/telefono/verificador-operadora":
        return None
    if path.startswith("/api/vehiculos/record"):
        return None
    return "InfOrDAtaa1_BoT"


def _primer_valor(body: dict, claves: tuple[str, ...]) -> str:
    for clave in claves:
        valor = body.get(clave)
        if valor is not None and str(valor).strip():
            return str(valor).strip()
    return ""


def _extraer_termino(path: str, query: dict, body: dict) -> str:
    if path.startswith("/api/dni/"):
        return path.rstrip("/").split("/")[-1]
    if path == "/api/search/name":
        return " ".join(
            x for x in (
                query.get("nombres") or body.get("nombres"),
                query.get("ap_paterno") or body.get("ap_paterno"),
                query.get("ap_materno") or body.get("ap_materno"),
            ) if x
        ).strip()
    if path == "/api/facial/search":
        return "busqueda_facial"
    valor = _primer_valor(body, (
        "dni", "target", "documento", "ruc", "cedula", "placa", "phone",
        "numero", "telefono", "nombres", "razon_social", "objetivo",
        "search_term", "dni_ella", "dni_el",
    ))
    if not valor:
        valor = _primer_valor(dict(query), (
            "dni", "target", "documento", "ruc", "cedula", "placa", "phone",
            "numero", "telefono", "nombres", "razon_social", "objetivo",
        ))
    return valor[:500]


def _es_consulta_dni(path: str, query: dict, body: dict) -> bool:
    path = path.rstrip("/") or "/"
    if path.startswith(_DNI_ROUTE_PREFIXES):
        return True
    if path == "/api/delitos/search":
        return str(body.get("type") or "").lower() in ("dni", "medidas", "requisitorias", "antper")
    if path == "/api/fiscalia/search":
        return str(body.get("type") or "").lower() == "fiscalia_dni"
    if path == "/api/sunat/ruc-por-dni" or path == "/api/propiedades/pdf":
        return True
    if path == "/api/telefono/numeros-dni":
        return True
    return False


async def _leer_body(request: Request) -> dict:
    if "multipart/form-data" in (request.headers.get("content-type") or "").lower():
        return {}
    try:
        bruto = await request.body()
        if not bruto or len(bruto) > 128 * 1024:
            return {}
        datos = json.loads(bruto)
        return datos if isinstance(datos, dict) else {}
    except Exception:
        return {}


def _clasificar(status_code: int):
    if 200 <= status_code < 300:
        return "completed", None, True
    if status_code == 404:
        return "no_results", "no_results", True
    if status_code == 402:
        return "rejected", "insufficient_credits", False
    if status_code in (401, 403):
        return "denied", "forbidden", False
    if status_code == 429:
        return "failed", "rate_limited", False
    if status_code == 503:
        return "failed", "service_unavailable", True
    if status_code >= 500:
        return "failed", "server_error", True
    if status_code == 400:
        return "rejected", "invalid_request", False
    return "failed", f"http_{status_code}", False


def _resultado_vacio(result: Any) -> bool:
    """True sólo si la respuesta es explícitamente 'sin resultados'."""
    if isinstance(result, dict):
        if "resultados" in result and isinstance(result["resultados"], list) and not result["resultados"]:
            return True
        if ("nombres" in result or "apellidos" in result):
            nombres = str(result.get("nombres") or "").strip().upper()
            apellidos = str(result.get("apellidos") or "").strip().upper()
            if nombres in ("", "N/A", "NO REGISTRADO") and apellidos in ("", "N/A", "N/A N/A", "NO REGISTRADO"):
                return True
    if isinstance(result, list) and not result:
        return True
    return False


def _detalle_respuesta(parsed: Any) -> tuple[str | None, str | None]:
    """Extrae (mensaje, código) del cuerpo de error de FastAPI."""
    if not isinstance(parsed, dict):
        return None, None
    detail = parsed.get("detail")
    code = parsed.get("code") or parsed.get("error_code")
    if isinstance(detail, dict):
        code = detail.get("code") or code
        msg = detail.get("message")
        if not msg:
            try:
                msg = json.dumps(detail, ensure_ascii=False)
            except Exception:
                msg = str(detail)
        return str(msg)[:2000], (str(code) if code else None)
    if detail is not None:
        msg = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)
        return str(msg)[:2000], (str(code) if code else None)
    if parsed.get("message"):
        return str(parsed["message"])[:2000], (str(code) if code else None)
    return None, (str(code) if code else None)


def _decodificar_cuerpo(ct: str, raw: bytes) -> tuple[Any, str | None]:
    """Interpreta un cuerpo ya leído. No consume streams."""
    if "json" in ct:
        texto = raw.decode("utf-8", errors="replace")
        try:
            return json.loads(texto), texto[:200_000]
        except Exception:
            return None, texto[:200_000]
    if ct.startswith("text/"):
        return None, raw.decode("utf-8", errors="replace")[:20_000]
    return None, None


def _leer_cuerpo_respuesta(response) -> tuple[Any, str | None]:
    """Compatibilidad para respuestas ya materializadas (p. ej. JSONResponse)."""
    if response is None:
        return None, None
    ct = (response.headers.get("content-type") or "").lower()
    body = getattr(response, "body", None)
    if body is None:
        return None, None
    if isinstance(body, memoryview):
        body = body.tobytes()
    if not isinstance(body, (bytes, bytearray)):
        return None, None
    raw = bytes(body)
    return _decodificar_cuerpo(ct, raw)


async def _materializar_respuesta(response) -> tuple[Any, Any, str | None, Response | None]:
    """Lee el cuerpo real de la respuesta para poder auditarla.

    `BaseHTTPMiddleware` entrega un `_StreamingResponse`: su cuerpo vive en
    `body_iterator`, no en `.body`. Antes se leía `.body` y siempre quedaba
    `None`, así que el historial solo guardaba estados y nunca la respuesta.

    - Respuestas JSON/texto: se leen y se reconstruyen (sin consumir el stream
      que enviará el cliente).
    - Descargas (PDF, etc.): se devuelven intactas, sin leerlas en memoria.

    Devuelve (respuesta_para_el_cliente, json_original, raw_original,
    respuesta_original_si_no_se_leyó). El JSON original se guarda en el
    historial; al cliente se le entrega una copia sin nombres de bots.
    """
    if response is None:
        return None, None, None, None
    ct = (response.headers.get("content-type") or "").lower()
    capturable = ("json" in ct) or ct.startswith("text/")
    iterador = getattr(response, "body_iterator", None)
    if not capturable:
        return response, None, None, response

    if iterador is not None:
        trozos: list[bytes] = []
        try:
            async for trozo in iterador:
                if isinstance(trozo, str):
                    trozo = trozo.encode("utf-8")
                if isinstance(trozo, (bytes, bytearray, memoryview)):
                    trozos.append(bytes(trozo))
        except Exception:
            logger.exception("[HISTORIAL] no se pudo leer el cuerpo de la respuesta")
            return response, None, None, response
        raw = b"".join(trozos)
    else:
        # Respuesta ya materializada (JSONResponse, Response de QueryRecovery).
        body = getattr(response, "body", None)
        if body is None:
            return response, None, None, None
        if isinstance(body, memoryview):
            body = body.tobytes()
        if not isinstance(body, (bytes, bytearray)):
            return response, None, None, response
        raw = bytes(body)

    parsed, texto = _decodificar_cuerpo(ct, raw)
    # Al cliente nunca se le devuelven los nombres reales de los bots.
    if isinstance(parsed, (dict, list)):
        saneado = bot_privacy.redactar_json(parsed)
        if saneado != parsed:
            cuerpo_cliente = json.dumps(saneado, ensure_ascii=False).encode("utf-8")
        else:
            cuerpo_cliente = raw
    elif texto is not None:
        cuerpo_cliente = (bot_privacy.redactar_texto(texto) or "").encode("utf-8")
    else:
        cuerpo_cliente = raw

    cabeceras = {
        k: v for k, v in response.headers.items()
        if k.lower() != "content-length"
    }
    reconstruida = Response(
        content=cuerpo_cliente,
        status_code=response.status_code,
        headers=cabeceras,
    )
    try:
        reconstruida.background = getattr(response, "background", None)
    except Exception:
        pass
    return reconstruida, parsed, texto, None


class QueryHistoryMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, db, resolve_user):
        super().__init__(app)
        self.db = db
        self.resolve_user = resolve_user

    async def _usuario(self, request):
        try:
            return await self.resolve_user(request.headers.get("authorization"))
        except Exception:
            return None

    async def _bloquear(self, request, meta, usuario, status_code: int, duracion: float,
                        *, code: str, message: str) -> JSONResponse:
        meta["blocked_security_code"] = code
        meta["error_detalle"] = message
        await self._registrar(
            request, meta, usuario, status_code, duracion,
            error_detalle=message,
            parsed_json={"detail": message, "code": code.upper()},
            raw_body=json.dumps({"detail": message, "code": code.upper()}, ensure_ascii=False),
        )
        return JSONResponse(status_code=status_code, content={"detail": message, "code": code.upper()})

    async def _registrar(self, request, meta, usuario, status_code, duracion,
                         error_detalle=None, response=None, parsed_json=None, raw_body=None,
                         content_type=None):
        if meta.get("logged"):
            return
        meta["logged"] = True
        estado, error_code, attempted = _clasificar(status_code)
        meta["free_search_consumed"] = bool(meta.get("free_search_consumed", False))

        if parsed_json is None and raw_body is None and response is not None:
            parsed_json, raw_body = _leer_cuerpo_respuesta(response)
        detail_msg, detail_code = _detalle_respuesta(parsed_json) if status_code >= 400 else (None, None)
        if detail_code:
            dc = detail_code.upper()
            if dc.startswith("FREE_SEARCH") or dc.startswith("FREE_QUOTA"):
                estado, error_code, attempted = "blocked", detail_code.lower(), False
            elif dc in ("GEO_BLOCKED", "GEO_PROXY_BLOCKED", "IP_BLOCKED",
                        "TEST_DNI_AUTO_BAN", "BANNED_QUERY_REPEAT",
                        "BANNED_QUERY_REPEAT_IP", "ACCOUNT_BANNED"):
                estado, error_code, attempted = "blocked", detail_code.lower(), False

        if meta.get("blocked_security_code"):
            estado = "blocked"
            error_code = str(meta["blocked_security_code"])
            attempted = False

        # 200 con una respuesta explícitamente vacía -> sin resultados.
        if estado == "completed" and parsed_json is not None and _resultado_vacio(parsed_json):
            estado, error_code, attempted = "no_results", "no_results", True
        if estado == "completed" and parsed_json is not None:
            meta["result"] = parsed_json
        if raw_body:
            meta["response_raw"] = raw_body
        if meta.get("error_detalle") is None:
            meta["error_detalle"] = error_detalle or detail_msg
        elif error_detalle and not meta.get("error_detalle"):
            meta["error_detalle"] = error_detalle
        if error_code and not meta.get("error_code"):
            meta["error_code"] = error_code
        if estado == "failed" and status_code >= 500 and not meta.get("error_code"):
            meta["error_code"] = "server_error"

        query_payload = meta.get("query_payload")
        if not query_payload:
            query_payload = {
                "termino": meta.get("term"),
                "tipo": meta.get("search_type"),
                "ruta": str(request.url.path)[:200],
                "metodo": request.method,
            }

        fila_id = None
        # Reintento corto: un fallo transitorio de conexión no debe hacer
        # desaparecer el intento del historial.
        for intento in range(3):
            fila_id = await self.db.log_search(
                meta.get("user_id"), meta.get("term") or "", meta.get("search_type") or "consulta",
                meta.get("ip"), meta.get("device"), meta.get("browser"), meta.get("os"),
                meta.get("user_agent"), status=estado,
                provider=meta.get("bot_username") or meta.get("provider"),
                operation_id=meta.get("operation_id"),
                error_code=meta.get("error_code") or error_code,
                error_message=meta.get("error_detalle"), duration_ms=int(duracion * 1000),
                attempted=bool(attempted), result=meta.get("result"),
                response_raw=meta.get("response_raw"), query_payload=query_payload,
                bot_username=meta.get("bot_username"),
                account_label=meta.get("account_label"),
                account_id=meta.get("account_id"),
                free_search_consumed=False,
                free_search_kind=meta.get("free_search_kind"),
                free_search_remaining=meta.get("free_search_remaining"),
                free_search_limit=meta.get("free_search_limit"),
                geo_country=meta.get("geo_country"), geo_proxy=meta.get("geo_proxy"),
                geo_hosting=meta.get("geo_hosting"), geo_provider=meta.get("geo_provider"),
                geo_note=meta.get("geo_note"),
            )
            if fila_id:
                break
            if intento < 2:
                await asyncio.sleep(0.05 * (intento + 1))

        # ── Cuota gratuita: sólo se consume si hubo resultado y se guardó el
        # historial. Si no, se libera la reserva; un fallo de historial nunca
        # descuenta la búsqueda gratuita.
        free_info = None
        reserva = meta.get("free_reservation")
        if reserva:
            token = reserva.get("tokens") or reserva.get("token")
            consumir = bool(fila_id) and estado == "completed" and not _resultado_vacio(meta.get("result"))
            try:
                fin = await free_search.finalizar_reserva(self.db, token, consumir)
            except Exception:
                logger.exception("[CUOTA] fallo finalizando la reserva; no se descontará")
                fin = {"ok": False, "consumed": False}
            ok_fin = bool(fin.get("ok"))
            if consumir and not ok_fin:
                logger.error("[CUOTA] no se pudo confirmar la reserva %s: %s", token, fin)
            consumed = bool(consumir and ok_fin and fin.get("consumed"))
            remaining = fin.get("remaining") if ok_fin else meta.get("free_search_remaining")
            if remaining is None:
                remaining = 0 if consumed else meta.get("free_search_remaining")
            limit = meta.get("free_search_limit")
            kind = meta.get("free_search_kind")
            meta["free_search_consumed"] = consumed
            if remaining is not None:
                meta["free_search_remaining"] = int(remaining)
            if fila_id:
                for intento in range(3):
                    try:
                        ok_hist = await self.db.update_search_history_free(
                            fila_id, consumed=consumed, remaining=remaining,
                            limit=limit, kind=kind,
                        )
                        if ok_hist:
                            break
                    except Exception:
                        ok_hist = False
                    if intento < 2:
                        await asyncio.sleep(0.05 * (intento + 1))
                if not ok_hist:
                    logger.warning("[CUOTA] no se pudo actualizar el historial id=%s", fila_id)
            free_info = {"consumed": consumed, "remaining": remaining, "limit": limit}
        elif meta.get("free_search_exempt"):
            meta["free_search_consumed"] = False

        # ── Detección de abuso (repetición/patrones): sólo tras guardar y para
        # consultas con DNI que no fueron bloqueadas por seguridad.
        if fila_id and usuario and meta.get("dni") and attempted and not meta.get("blocked_security_code"):
            try:
                await abuse_detection.evaluar_consulta(
                    self.db, usuario, meta["dni"], meta.get("search_type") or "consulta",
                    estado, operation_id=meta.get("operation_id"),
                )
            except Exception:
                logger.exception("[HISTORIAL] fallo en detección de abuso")

        # Liberar las reservas de crédito de esta petición que no llegaron a
        # cobrarse. Un fallo/rechazo no debe dejar el saldo bloqueado 240 s.
        for item in (meta.get("credit_reservations") or []):
            try:
                uid, rid = item[0], item[1]
                liberar = getattr(self.db, "liberar_reserva", None)
                if callable(liberar):
                    liberar(int(uid), str(rid))
            except Exception:
                logger.exception("[CUOTA] no se pudo liberar la reserva de crédito")

        if not fila_id:
            logger.error(
                "[HISTORIAL] consulta no guardada: user=%s tipo=%s status=%s",
                meta.get("user_id"), meta.get("search_type"), estado,
            )
            # La reserva ya se liberó arriba cuando no hubo fila_id.

        # ── Alertas de WhatsApp: consulta exitosa / sin resultados / fallida.
        consultas_alertas = (os.getenv("ALERT_CONSULTATIONS", "true").strip().lower()
                             not in ("0", "false", "no", "off"))
        if consultas_alertas and estado in ("completed", "no_results", "failed"):
            try:
                payload = build_consultation_payload(
                    meta=meta, user=usuario, estado=estado, status_code=status_code,
                    result=meta.get("result"), error_detalle=meta.get("error_detalle"),
                    duration_ms=int(duracion * 1000), free_info=free_info,
                )
                await alerts.emit(
                    self.db, "CONSULTATION", payload,
                    event_id=f"consult_{meta.get('operation_id')}",
                    occurred_at=meta.get("started_at"),
                )
            except Exception:
                logger.exception("[ALERTAS] no se pudo construir/emitir CONSULTATION")
        if estado == "failed" and status_code >= 500:
            await alerts.emit(self.db, "SYSTEM_ERROR", {
                "user_id": meta.get("user_id"),
                "where": f"consulta/{meta.get('search_type')}",
                "reason": meta.get("error_code") or "server_error",
                "result": f"HTTP {status_code}",
                "operation_id": str(meta.get("operation_id")),
            }, event_id=f"error_{meta.get('operation_id')}")

        await self._registrar_incidente(
            request, meta, usuario, status_code, duracion, estado,
            meta.get("error_code") or error_code, detail_code,
            error_detalle or detail_msg, parsed_json, raw_body, content_type,
        )

    async def _registrar_incidente(self, request, meta, usuario, status_code, duracion,
                                   estado, error_code, detail_code, error_message,
                                   parsed_json, raw_body, content_type):
        """Guarda el incidente detallado solo si la consulta NO fue exitosa."""
        if meta.get("incident_logged") or meta.get("incident_skip"):
            return
        code_u = str(detail_code or error_code or "").upper()
        if code_u in ("QUERY_FAILED", "QUERY_IN_PROGRESS"):
            # Reintento/replay de una operación ya registrada: no duplicar.
            return
        ct = (content_type or "").lower()
        issue = error_incidents.describe_response_issue(
            status_code, parsed_json, raw_body, content_type=ct or None,
        )
        cancelled = bool(meta.get("cancelled"))
        es_exito = (
            200 <= status_code < 300
            and estado == "completed"
            and not _resultado_vacio(meta.get("result"))
            and not issue.get("motivo")
            and not cancelled
            and not meta.get("incident_force")
        )
        meta["incident_logged"] = True
        if es_exito:
            return
        mensaje = error_message or meta.get("error_detalle")
        if not mensaje and issue.get("motivo"):
            mensaje = f"Respuesta inesperada del servidor: {issue.get('motivo')}"
        try:
            record = error_incidents.build_incident(
                meta=meta,
                request=request,
                usuario=usuario,
                status_code=status_code,
                duration_ms=int(duracion * 1000),
                estado=estado,
                error_code=detail_code or error_code,
                error_message=mensaje,
                parsed_json=parsed_json,
                raw_body=raw_body,
                content_type=ct or None,
                cancelled=cancelled,
                stack_trace=(meta.get("incident_error") or {}).get("stack_trace"),
            )
            await error_incidents.save_incident(self.db, record)
            meta["last_incident_id"] = record.get("incident_id")
        except Exception:
            # Un fallo al guardar un incidente nunca debe tumbar la consulta.
            logger.exception("[ERROR_INCIDENTS] no se pudo registrar el incidente")

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not es_ruta_recuperable(path, request.method):
            return await call_next(request)

        request_id = (getattr(getattr(request, "state", None), "request_id", None)
                      or (request.headers.get("x-request-id") or "").strip()[:64]
                      or uuid.uuid4().hex[:16])
        request.state.request_id = request_id
        started_at = datetime.now(timezone.utc).isoformat()
        inicio = time.monotonic()
        usuario = await self._usuario(request)
        body = await _leer_body(request)
        query = dict(request.query_params)
        tipo = _tipo_por_ruta(path, query, body)
        qid = _uuid_valido(request.headers.get("x-query-id")) or str(uuid.uuid4())
        termino = _extraer_termino(path, query, body)
        ip = ip_cliente(request)
        ua_str = request.headers.get("user-agent", "")
        ua = _parse_ua(ua_str)
        meta: dict[str, Any] = {
            "user_id": (usuario or {}).get("id"),
            "term": termino,
            "search_type": tipo,
            "provider": _proveedor_por_ruta(path, tipo, query),
            "operation_id": qid,
            "started_at": started_at,
            "ip": ip,
            "user_agent": ua_str[:1000] if ua_str else None,
            "device": ua.get("device"),
            "browser": ua.get("browser"),
            "os": ua.get("os"),
            "dni": termino if (len(termino) == 8 and termino.isdigit() and _es_consulta_dni(path, query, body)) else None,
            "logged": False,
        }
        token = QUERY_META.set(meta)
        try:
            # 1. Geobloqueo / IP baneada. Se ejecuta antes de tocar cualquier bot.
            try:
                geo = await geoip.comprobar_acceso(self.db, request, usuario, ip, meta)
            except Exception:
                logger.exception("[GEO] error comprobando acceso; se permite la consulta")
                geo = {"bloqueado": False, "geo": {"ok": False}}
            if geo.get("bloqueado"):
                return await self._bloquear(
                    request, meta, usuario, 403, time.monotonic() - inicio,
                    code=str(geo.get("code") or "GEO_BLOCKED").lower(),
                    message=geo.get("message") or "Consulta bloqueada por seguridad.",
                )

            # 2. DNI de prueba. Se aplica también a visitantes anónimos: el
            # requisito es bloquear la IP que intente usar uno de esos DNI,
            # no solo la cuenta registrada.
            if meta.get("dni"):
                bloqueo = await abuse_detection.aplicar_proteccion_test_dni(
                    self.db, usuario, meta["dni"], request, ip=ip
                )
                if bloqueo.get("bloquear"):
                    meta["blocked_security_code"] = "test_dni_auto_ban"
                    meta["error_detalle"] = "Uso de DNI de prueba no autorizado"
                    if usuario and bloqueo.get("auto_ban"):
                        mensaje = ("Has sido baneado: no se permitió la consulta por seguridad. "
                                   "La dirección IP quedó bloqueada y la cuenta fue suspendida.")
                    else:
                        mensaje = ("Has sido baneado: no se permitió la consulta por seguridad. "
                                   "La dirección IP quedó bloqueada.")
                    return await self._bloquear(
                        request, meta, usuario, 403, time.monotonic() - inicio,
                        code="test_dni_auto_ban",
                        message=mensaje,
                    )

            # Una cuenta baneada no debe seguir consultando con el mismo token,
            # aunque el término no esté en la lista de reincidencia. Antes
            # `get_optional_user` la degradaba a visitante anónimo y podía
            # seguir usando los endpoints públicos. Se comprueba DESPUÉS de la
            # protección de DNI de prueba para que esta siga bloqueando la IP
            # aunque la cuenta ya esté baneada.
            if usuario and str(usuario.get("status") or "").strip().lower() == "banned":
                mensaje = ("Has sido baneado: tu cuenta está suspendida. "
                           "Si crees que fue un error, contáctanos por WhatsApp.")
                meta["blocked_security_code"] = "account_banned"
                meta["error_detalle"] = mensaje
                return await self._bloquear(
                    request, meta, usuario, 403, time.monotonic() - inicio,
                    code="account_banned", message=mensaje,
                )

            # 3. Reincidencia de consultas de usuarios baneados. Se comprueba
            # después del DNI de prueba y antes de tocar la cuota o el bot. Un
            # error interno aquí no debe dejar sin servicio al resto de usuarios.
            try:
                reincidencia = await abuse_detection.aplicar_proteccion_consulta_baneada(
                    self.db, usuario, termino, tipo, request, ip=ip
                )
            except Exception:
                logger.exception("[ABUSE] error comprobando consultas de usuarios baneados")
                reincidencia = {"bloquear": False}
            if reincidencia.get("bloquear"):
                code = str(reincidencia.get("code") or "banned_query_repeat").lower()
                if reincidencia.get("auto_ban"):
                    mensaje = ("Has sido baneado: no se permitió la consulta por seguridad. "
                               "La cuenta fue suspendida y la dirección IP quedó bloqueada.")
                elif code == "account_banned":
                    mensaje = "Has sido baneado: tu cuenta está suspendida."
                elif reincidencia.get("ip_bloqueada"):
                    mensaje = ("Has sido baneado: no se permitió la consulta por seguridad. "
                               "La dirección IP quedó bloqueada.")
                else:
                    mensaje = ("Has sido baneado: no se permitió la consulta por seguridad: coincide con "
                               "búsquedas realizadas por cuentas suspendidas.")
                meta["blocked_security_code"] = code
                meta["error_detalle"] = mensaje
                return await self._bloquear(
                    request, meta, usuario, 403, time.monotonic() - inicio,
                    code=code, message=mensaje,
                )

            try:
                response = await call_next(request)
            except asyncio.CancelledError:
                duracion = time.monotonic() - inicio
                try:
                    mark_incident_cancelled(
                        "El cliente canceló o se desconectó antes de recibir la respuesta."
                    )
                    meta["incident_force"] = True
                    if not meta.get("incident_logged"):
                        meta["incident_logged"] = True
                        record = error_incidents.build_incident(
                            meta=meta, request=request, usuario=usuario,
                            status_code=499, duration_ms=int(duracion * 1000),
                            estado="failed", error_code="CANCELLED",
                            error_message="Solicitud cancelada por el cliente.",
                            cancelled=True,
                        )
                        # Ruta de cancelación: escritura síncrona para no
                        # perder el registro si la tarea se interrumpe.
                        error_incidents.append_jsonl(record)
                except Exception:
                    logger.exception("[ERROR_INCIDENTS] no se pudo registrar la cancelación")
                raise
            except Exception as exc:
                duracion = time.monotonic() - inicio
                set_incident_error(stage="endpoint", exception=exc)
                await self._registrar(request, meta, usuario, 500, duracion,
                                      error_detalle=type(exc).__name__)
                raise

            duracion = time.monotonic() - inicio
            content_type = (response.headers.get("content-type") or "") if response is not None else ""
            respuesta_cliente, parsed_json, raw_body, sin_leer = await _materializar_respuesta(response)
            await self._registrar(request, meta, usuario, response.status_code, duracion,
                                  parsed_json=parsed_json, raw_body=raw_body,
                                  content_type=content_type)
            salida = respuesta_cliente if respuesta_cliente is not None else response
            try:
                salida.headers.setdefault("X-Correlation-Id", str(meta.get("operation_id") or qid))
                salida.headers.setdefault("X-Request-Id", request_id)
                if meta.get("last_incident_id"):
                    salida.headers.setdefault("X-Incident-Id", str(meta["last_incident_id"]))
            except Exception:
                pass
            return salida
        finally:
            QUERY_META.reset(token)


def ip_cliente(request: Request) -> str | None:
    try:
        from middleware.rate_limit import ip_del_cliente
        return ip_del_cliente(request)
    except Exception:
        return None


def _parse_ua(ua_string: str) -> dict:
    try:
        from main import parse_user_agent
        return parse_user_agent(ua_string)
    except Exception:
        return {"device": "Desconocido", "browser": "Desconocido", "os": "Desconocido"}
