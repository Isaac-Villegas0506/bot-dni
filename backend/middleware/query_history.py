"""
Historial centralizado de consultas + comprobación previa de DNI de prueba.

Un único middleware registra cada intento de consulta (éxito, sin resultados,
error de proveedor, rechazo por créditos o bloqueo) exactamente una vez.
`query_meta` es un dict mutable en un ContextVar: los endpoints siguen
llamando a `api_log_search(...)` para aportar el término/tipo exactos, pero
ya no escriben filas por su cuenta. El middleware conoce además el estado
HTTP real y puede registrar fallos que antes se perdían.
"""
from __future__ import annotations

import contextvars
import json
import logging
import os
import time
import uuid
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from query_recovery import es_ruta_recuperable, _uuid_valido
from security import audit
import abuse_detection
import alerts

logger = logging.getLogger(__name__)

QUERY_META: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "query_meta", default=None
)


def set_query_meta(user_id=None, term=None, search_type=None, provider=None) -> bool:
    """Los endpoints aportan metadatos; nunca escriben directamente la fila."""
    meta = QUERY_META.get()
    if meta is None:
        return False
    if user_id is not None:
        meta["user_id"] = user_id
    if term is not None:
        meta["term"] = str(term)[:255]
    if search_type:
        meta["search_type"] = str(search_type)[:64]
    if provider:
        meta["provider"] = str(provider)[:80]
    return True


_PATH_TYPES = {
    "/api/fiscalia/search": None,  # se deriva del body.type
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


def _proveedor_por_ruta(path: str, tipo: str, query: dict) -> str:
    if path.startswith("/api/dni/"):
        return "InfOrDAtaa1_BoT" if tipo == "dni_premium" else "SINGDATA_BOT"
    if path.startswith("/api/search/name") or path.startswith("/api/fiscalia/"):
        return "SINGDATA_BOT"
    if path == "/api/telefono/verificador-operadora":
        return "SINGDATA_BOT"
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
    return valor[:255]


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
        return "failed", "service_unavailable", False
    if status_code >= 500:
        return "failed", "server_error", True
    if status_code == 400:
        return "rejected", "invalid_request", False
    return "failed", f"http_{status_code}", False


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

    async def _registrar(self, request, meta, usuario, status_code, duracion, error_detalle=None):
        if meta.get("logged"):
            return
        meta["logged"] = True
        estado, error_code, attempted = _clasificar(status_code)
        if meta.get("blocked_test_dni"):
            estado, error_code, attempted = "blocked", "test_dni_blocked", False
        if error_detalle and estado not in ("completed", "no_results", "rejected", "denied"):
            meta["error_detalle"] = str(error_detalle)[:500]
        fila_id = await self.db.log_search(
            meta.get("user_id"), meta.get("term") or "", meta.get("search_type") or "consulta",
            meta.get("ip"), meta.get("device"), meta.get("browser"), meta.get("os"),
            meta.get("user_agent"), status=estado, provider=meta.get("provider"),
            operation_id=meta.get("operation_id"), error_code=error_code,
            error_message=meta.get("error_detalle"), duration_ms=int(duracion * 1000),
            attempted=attempted,
        )
        # Una repetición idempotente (mismo operation_id) no vuelve a analizar
        # ni a notificar: ya está registrada.
        if not fila_id:
            return
        meta["fila_id"] = fila_id

        if usuario and meta.get("dni") and attempted and not meta.get("blocked_test_dni"):
            try:
                await abuse_detection.evaluar_consulta(
                    self.db, usuario, meta["dni"], meta.get("search_type") or "consulta",
                    estado, operation_id=meta.get("operation_id"),
                )
            except Exception:
                logger.exception("[HISTORIAL] fallo en detección de abuso")

        event_id = f"query_{meta.get('operation_id')}"
        consultas_alertas = (os.getenv("ALERT_CONSULTATIONS", "true").strip().lower()
                             not in ("0", "false", "no", "off"))
        if estado == "completed" and consultas_alertas:
            await alerts.emit(self.db, "CONSULTATION", {
                "user_id": meta.get("user_id"), "user_email": (usuario or {}).get("email"),
                "query_type": meta.get("search_type"), "provider": meta.get("provider"),
                "result": "Consulta completada", "duration_ms": int(duracion * 1000),
                "operation_id": str(meta.get("operation_id")),
            }, event_id=f"consult_{meta.get('operation_id')}")
        elif estado == "failed" and error_code in ("server_error", "service_unavailable"):
            await alerts.emit(self.db, "SYSTEM_ERROR", {
                "user_id": meta.get("user_id"),
                "where": f"consulta/{meta.get('search_type')}",
                "reason": error_code,
                "result": f"HTTP {status_code}",
                "operation_id": str(meta.get("operation_id")),
            }, event_id=f"error_{meta.get('operation_id')}")

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not es_ruta_recuperable(path, request.method):
            return await call_next(request)

        request_id = getattr(getattr(request, "state", None), "request_id", None) or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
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
            "ip": ip,
            "user_agent": ua_str[:1000] if ua_str else None,
            "device": ua.get("device"),
            "browser": ua.get("browser"),
            "os": ua.get("os"),
            "dni": termino if (len(termino) == 8 and termino.isdigit() and _es_consulta_dni(path, query, body)) else None,
            "blocked_test_dni": False,
            "logged": False,
        }
        token = QUERY_META.set(meta)
        try:
            if usuario and meta.get("dni"):
                bloqueo = await abuse_detection.aplicar_proteccion_test_dni(
                    self.db, usuario, meta["dni"], request
                )
                if bloqueo.get("bloquear"):
                    meta["blocked_test_dni"] = True
                    meta["error_detalle"] = "Uso de DNI de prueba no autorizado"
                    duracion = time.monotonic() - inicio
                    await self._registrar(request, meta, usuario, 403, duracion,
                                          error_detalle=meta["error_detalle"])
                    return JSONResponse(status_code=403, content={
                        "detail": "Tu cuenta fue suspendida por usar un DNI de prueba no autorizado.",
                        "code": "TEST_DNI_AUTO_BAN",
                    })

            try:
                response = await call_next(request)
            except Exception as exc:
                duracion = time.monotonic() - inicio
                await self._registrar(request, meta, usuario, 500, duracion,
                                      error_detalle=type(exc).__name__)
                raise

            duracion = time.monotonic() - inicio
            await self._registrar(request, meta, usuario, response.status_code, duracion)
            return response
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
