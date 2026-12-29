"""
Clasificación estandarizada de errores y filtros por proveedor (bot).

Centraliza los códigos de error para que el backend y el frontend no tengan
que adivinar qué ocurrió analizando texto libre en español.

Reglas clave:
* `NO_DATA_FOUND`, `NO_RESULTS` e `INVALID_INPUT` JAMÁS disparan el circuit
  breaker ni deshabilitan un bot.
* `BOT_NO_RESPONSE`, `BOT_UNAVAILABLE`, `PROVIDER_ERROR` y `SERVER_TIMEOUT`
  sí suman al contador de fallos del bot para activar el enfriamiento temporal.
* Las respuestas desconocidas se clasifican como `UNKNOWN_ERROR` y se registran
  para análisis, NUNCA como `NO_RESULTS`.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

logger = logging.getLogger("bot_classifier")

# ── Códigos estandarizados ──────────────────────────────────────────────────
OK = "OK"
INVALID_INPUT = "INVALID_INPUT"
NO_DATA_FOUND = "NO_DATA_FOUND"
NO_RESULTS = "NO_RESULTS"
SERVER_ERROR = "SERVER_ERROR"
SERVER_TIMEOUT = "SERVER_TIMEOUT"
BOT_NO_RESPONSE = "BOT_NO_RESPONSE"
BOT_UNAVAILABLE = "BOT_UNAVAILABLE"
PROVIDER_ERROR = "PROVIDER_ERROR"
UNKNOWN_ERROR = "UNKNOWN_ERROR"

ALL_ERROR_CODES = {
    INVALID_INPUT,
    NO_DATA_FOUND,
    NO_RESULTS,
    SERVER_ERROR,
    SERVER_TIMEOUT,
    BOT_NO_RESPONSE,
    BOT_UNAVAILABLE,
    PROVIDER_ERROR,
    UNKNOWN_ERROR,
}

# Códigos que SÍ cuentan como fallo del proveedor para el circuit breaker.
BREAKER_FAILURE_CODES = {
    BOT_NO_RESPONSE,
    BOT_UNAVAILABLE,
    PROVIDER_ERROR,
    SERVER_TIMEOUT,
}

# Códigos ante los cuales el usuario puede reintentar la consulta.
RETRYABLE_CODES = {
    SERVER_ERROR,
    SERVER_TIMEOUT,
    BOT_NO_RESPONSE,
    BOT_UNAVAILABLE,
    PROVIDER_ERROR,
}

HTTP_STATUS_BY_CODE = {
    INVALID_INPUT: 400,
    NO_DATA_FOUND: 404,
    NO_RESULTS: 404,
    SERVER_ERROR: 500,
    SERVER_TIMEOUT: 504,
    BOT_NO_RESPONSE: 502,
    BOT_UNAVAILABLE: 503,
    PROVIDER_ERROR: 502,
    UNKNOWN_ERROR: 500,
}


@dataclass(frozen=True)
class BotClassification:
    code: str
    has_valid_data: bool
    should_trip_breaker: bool
    retryable: bool
    reason: str
    bot: str = ""


# ── Reglas por bot (normalizadas sin '@', en minúsculas) ────────────────────
_COMMON_INVALID_INPUT = (
    "formato inválido",
    "formato invalido",
    "formato incorrecto",
    "ejemplo correcto",
    "uso correcto",
    "comando inválido",
    "comando invalido",
    "parámetros incorrectos",
    "parametros incorrectos",
    "ingrese un dni válido",
    "ingrese un dni valido",
    "debe tener 8 dígitos",
    "debe tener 8 digitos",
)

_COMMON_UNAVAILABLE = (
    "en mantenimiento",
    "mantenimiento",
    "temporalmente desactivado",
    "servicio pausado",
    "bot pausado",
    "no disponible temporalmente",
    "fuera de servicio",
    "en actualización",
    "en actualizacion",
    "reintente más tarde",
    "reintente mas tarde",
    "anti-spam",
    "debes esperar",
)

_COMMON_NO_DATA = (
    "dni no encontrado",
    "no existe en la base de datos",
    "no existe o no fue encontrado",
    "no se encontró información",
    "no se encontro informacion",
    "no se halló información biométrica",
    "no se hallo informacion biometrica",
    "no se encontró información biométrica",
    "no se encontro informacion biometrica",
    "no se encontró árbol",
    "no se encontro arbol",
    "no se encontró",
    "no se encontro",
    "no se encontraron datos",
    "no se encontraron datos en la base de datos",
    "registro vacío",
    "registro vacio",
    "\u0280\u1d07\u0262\u026as\u1d1b\u0280\u1d0f \u1d20\u1d00\u1d04\u026a\u1d0f",
)

_COMMON_NO_RESULTS = (
    "sin resultados",
    "no hay resultados",
    "no results",
    "sin coincidencias",
    "no se encontraron coincidencias",
    "0 resultados",
)

_COMMON_PROVIDER_ERROR = (
    "error interno",
    "error en el servidor",
    "error del servidor",
    "error en el reconocimiento facial",
    "fallo en la consulta",
    "error al consultar",
    "error de conexión",
    "error de conexion",
    "timeout",
    "api error",
    "service unavailable",
)

# Filtros específicos por proveedor: permiten adaptar reglas sin mezclar
# comportamiento entre bots distintos.
BOT_SPECIFIC_FILTERS: dict[str, dict[str, tuple[str, ...]]] = {
    "singdata_bot": {
        "no_data": ("no se encontró en reniec", "sin registro en reniec", "persona no encontrada"),
        "unavailable": ("sistema en mantenimiento", "bot saturado"),
        "provider_error": ("error api reniec", "error en consulta"),
    },
    "sitexdata_bot": {
        "no_data": ("sin datos registrados", "documento no encontrado"),
        "unavailable": ("temporalmente fuera", "mantenimiento programado"),
        "provider_error": ("error al procesar", "proveedor no responde"),
    },
    "infordataa1_bot": {
        "no_data": ("no existe registro", "sin información disponible", "sin informacion disponible"),
        "unavailable": ("servicio en pausa", "mantenimiento"),
        "provider_error": ("error de fuente", "error en base"),
    },
    # Proveedor premium actual (BitxData). Los avisos pueden venir en
    # mayúsculas pequeñas Unicode; se comparan normalizados por texto.
    "bitxdatabot": {
        "no_data": (
            "no se encontró", "no se encontro", "sin resultados",
            "no se halló", "no se hallo", "no existe información",
            "no existe informacion",
        ),
        "unavailable": ("mantenimiento", "en pausa", "desactivado temporalmente"),
        "provider_error": ("error interno", "error al procesar", "servicio caído"),
        "invalid_input": ("formato inválido", "formato invalido", "uso correcto", "ejemplo:"),
    },
    "infordataa1_bot": {
        "no_data": ("no existe registro", "sin información disponible", "sin informacion disponible"),
        "unavailable": ("servicio en pausa", "mantenimiento"),
        "provider_error": ("error de fuente", "error en base"),
    },
}


def _norm_bot(bot_name: str | None) -> str:
    return (bot_name or "").strip().lstrip("@").lower()


def _matches_any(text_low: str, terms: tuple[str, ...]) -> str | None:
    for term in terms:
        if term in text_low:
            return term
    return None


def classify_bot_response(
    text: str | None,
    *,
    bot_name: str | None = None,
    has_media: bool = False,
    timed_out: bool = False,
) -> BotClassification:
    """Clasifica la respuesta real de un bot usando sus filtros específicos."""
    bot_norm = _norm_bot(bot_name)

    if timed_out:
        return BotClassification(
            code=BOT_NO_RESPONSE,
            has_valid_data=False,
            should_trip_breaker=True,
            retryable=True,
            reason=f"El bot {bot_name or 'desconocido'} no respondió a tiempo",
            bot=bot_norm,
        )

    raw = (text or "").strip()
    if not raw and not has_media:
        return BotClassification(
            code=BOT_NO_RESPONSE,
            has_valid_data=False,
            should_trip_breaker=True,
            retryable=True,
            reason=f"Respuesta vacía de {bot_name or 'desconocido'}",
            bot=bot_norm,
        )

    if has_media and not raw:
        return BotClassification(
            code=OK,
            has_valid_data=True,
            should_trip_breaker=False,
            retryable=False,
            reason="Archivo multimedia recibido",
            bot=bot_norm,
        )

    low = raw.lower()
    specific = BOT_SPECIFIC_FILTERS.get(bot_norm, {})

    # 1. Entrada inválida (culpa del usuario, nunca penaliza al bot)
    hit = _matches_any(low, _COMMON_INVALID_INPUT + specific.get("invalid_input", ()))
    if hit:
        return BotClassification(
            code=INVALID_INPUT,
            has_valid_data=False,
            should_trip_breaker=False,
            retryable=False,
            reason=f"Formato inválido reportado por proveedor ({hit})",
            bot=bot_norm,
        )

    # 2. Bot pausado / mantenimiento / anti-spam
    hit = _matches_any(low, specific.get("unavailable", ()) + _COMMON_UNAVAILABLE)
    if hit:
        return BotClassification(
            code=BOT_UNAVAILABLE,
            has_valid_data=False,
            should_trip_breaker=True,
            retryable=True,
            reason=f"Bot temporalmente no disponible ({hit})",
            bot=bot_norm,
        )

    # 3. Error explícito del proveedor
    hit = _matches_any(low, specific.get("provider_error", ()) + _COMMON_PROVIDER_ERROR)
    if hit:
        return BotClassification(
            code=PROVIDER_ERROR,
            has_valid_data=False,
            should_trip_breaker=True,
            retryable=True,
            reason=f"Error del proveedor ({hit})",
            bot=bot_norm,
        )

    # 4. Datos no encontrados (respuesta válida, NO penaliza al bot)
    hit = _matches_any(low, specific.get("no_data", ()) + _COMMON_NO_DATA)
    if hit:
        return BotClassification(
            code=NO_DATA_FOUND,
            has_valid_data=False,
            should_trip_breaker=False,
            retryable=False,
            reason=f"Sin datos registrados ({hit})",
            bot=bot_norm,
        )

    # 5. Consulta completada sin resultados / coincidencias (respuesta válida)
    hit = _matches_any(low, specific.get("no_results", ()) + _COMMON_NO_RESULTS)
    if hit:
        return BotClassification(
            code=NO_RESULTS,
            has_valid_data=False,
            should_trip_breaker=False,
            retryable=False,
            reason=f"Consulta sin coincidencias ({hit})",
            bot=bot_norm,
        )

    # 6. Indicadores fuertes de respuesta válida con datos
    if has_media or re.search(
        r"\b(dni|nombres|apellidos|resultado|coincidencia|placa|ruc|titular|nacimiento)\b",
        low,
    ):
        return BotClassification(
            code=OK,
            has_valid_data=True,
            should_trip_breaker=False,
            retryable=False,
            reason="Respuesta con estructura válida",
            bot=bot_norm,
        )

    # 7. Respuesta no reconocida: registrar como UNKNOWN_ERROR, jamás NO_RESULTS
    return BotClassification(
        code=UNKNOWN_ERROR,
        has_valid_data=False,
        should_trip_breaker=False,
        retryable=True,
        reason="Respuesta de bot no reconocida por los filtros",
        bot=bot_norm,
    )


def error_payload(
    code: str,
    detail: str,
    *,
    field: str | None = None,
    retryable: bool | None = None,
) -> dict:
    """Payload JSON consistente para respuestas de error del backend."""
    c = code if code in ALL_ERROR_CODES else UNKNOWN_ERROR
    payload = {
        "error_code": c,
        "detail": str(detail or "").strip() or "Ocurrió un error al procesar la consulta.",
        "retryable": bool(c in RETRYABLE_CODES if retryable is None else retryable),
    }
    if field:
        payload["field"] = str(field)
    return payload


def classify_http_error(
    status_code: int,
    detail: object = "",
    code: str | None = None,
    field: str | None = None,
) -> dict:
    """Clasifica una respuesta HTTP de error en el código estandarizado.

    Se usa en el manejador global de excepciones de FastAPI para que TODOS los
    endpoints devuelvan `error_code` junto a `detail`. Si el endpoint ya puso
    un código explícito se respeta. Si el `detail` es un diccionario con su
    propio `code` (cupo gratuito, créditos) se conserva y se traduce solo
    cuando corresponde a una categoría conocida.
    """
    texto = "" if isinstance(detail, dict) else str(detail or "")
    low = texto.lower()
    if isinstance(detail, dict):
        code_interno = str(detail.get("code") or "").upper()
        if code_interno in ALL_ERROR_CODES:
            code = code_interno
        low = str(detail.get("message") or detail.get("detail") or "").lower()

    if not code:
        # Códigos detectados por el texto (p. ej. prefijos de módulos de bots).
        for candidato in sorted(ALL_ERROR_CODES, key=len, reverse=True):
            if candidato.lower() in low:
                code = candidato
                break

    if not code:
        if status_code in (400, 413, 422):
            code = INVALID_INPUT
        elif status_code == 404:
            if any(t in low for t in ("sin resultado", "sin coincidencia", "no coincid", "0 resultado")):
                code = NO_RESULTS
            else:
                code = NO_DATA_FOUND
        elif status_code == 408 or status_code == 504:
            code = SERVER_TIMEOUT
        elif status_code == 429:
            if any(t in low for t in ("espera", "anti", "ocupad", "busy")):
                code = BOT_UNAVAILABLE
        elif status_code == 503:
            if any(t in low for t in ("mantenimiento", "desactivad", "pausad", "ocupad", "temporal")):
                code = BOT_UNAVAILABLE
            else:
                code = SERVER_ERROR
        elif status_code == 502:
            if any(t in low for t in ("no respond", "sin respuesta", "timeout", "tiempo")):
                code = BOT_NO_RESPONSE
            else:
                code = PROVIDER_ERROR
        elif status_code >= 500:
            if any(t in low for t in ("no respond", "tiempo de espera", "timeout")):
                code = SERVER_TIMEOUT
            elif "proveedor" in low:
                code = PROVIDER_ERROR
            else:
                code = SERVER_ERROR

    if not code:
        return {}
    return error_payload(
        code,
        texto or ("Error al procesar la solicitud." if not isinstance(detail, dict) else "Error al procesar la solicitud."),
        field=field,
    )


def decode_error_tags(exc: Exception) -> tuple[str | None, str]:
    """Extrae (código, mensaje limpio) de una excepción con prefijo de código.

    Los módulos de bots lanzan `BotResponseError(code=...)` o mensajes como
    `"BOT_NO_RESPONSE: ..."`. Devuelve (None, str(exc)) si no hay código.
    """
    code = getattr(exc, "code", None)
    raw = str(exc or "")
    if not code:
        for candidato in ALL_ERROR_CODES:
            for prefijo in (f"{candidato}:", f"{candidato} :"):
                if raw.strip().upper().startswith(prefijo):
                    code = candidato
                    raw = raw.strip()[len(prefijo):].strip()
                    break
            if code:
                break
    if code and code not in ALL_ERROR_CODES:
        code = UNKNOWN_ERROR
    return (code, raw)


def log_bot_event(
    *,
    bot_name: str,
    query_type: str,
    classification: str,
    latency_ms: float = 0.0,
    has_valid_data: bool = False,
    fallback_used: bool = False,
    final_result: str = "",
    response_snippet: str = "",
) -> None:
    """Registra telemetría estructurada de cada prueba/consulta con un bot."""
    snippet = re.sub(r"\s+", " ", str(response_snippet or "")).strip()[:160]
    logger.info(
        "[BOT_FILTER] bot=%s type=%s class=%s latency_ms=%.1f valid=%s fallback=%s result=%s snippet=%r",
        bot_name,
        query_type,
        classification,
        float(latency_ms or 0.0),
        has_valid_data,
        fallback_used,
        final_result,
        snippet,
    )
