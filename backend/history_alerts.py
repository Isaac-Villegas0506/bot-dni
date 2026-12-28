"""Construcción del resumen seguro de una consulta para WhatsApp.

El historial administrativo conserva la respuesta completa; la alerta de
WhatsApp sólo lleva un resumen de campos realmente devueltos, con DNI,
teléfonos, RUC y correos parcialmente enmascarados. Nunca se inventan campos
ni se incluyen `raw_text`, rutas de archivos, tokens o credenciales.
"""
from __future__ import annotations

import json
import re
from typing import Any

import bot_privacy
from security.audit import enmascarar_dni

_RE_NUMERO_LARGO = re.compile(r"(?<!\d)(\d{8,})(?!\d)")

QUERY_TYPE_LABELS = {
    "dni": "Consulta por DNI",
    "dni_premium": "Consulta por DNI (premium)",
    "name": "Búsqueda por nombre",
    "fiscalia_dni": "Fiscalía por DNI",
    "fiscalia_nombre": "Fiscalía por nombre",
    "fiscalia_ruc": "Fiscalía por RUC",
    "caso_fiscal": "Caso fiscal",
    "reniec_c4_azul": "Ficha C4 Azul",
    "reniec_inscripcion": "Ficha de inscripción",
    "reniec_dni_electronico": "DNI electrónico",
    "reniec_dni_azul": "DNI azul virtual",
    "reniec_dni_amarillo": "DNI amarillo virtual",
    "familiares_texto": "Familiares (texto)",
    "familiares_pdf": "Familiares (PDF)",
    "familiares_arbol_visual": "Árbol familiar",
    "telefono_numeros_dni": "Teléfonos por DNI",
    "telefono_info_linea": "Información de línea",
    "telefono_verificador": "Verificación de operadora",
    "telefono_titular": "Titular de número",
    "metadata": "Metadatos / Info Global",
    "busqueda_facial": "Búsqueda facial",
    "delitos_dni": "Denuncias por DNI",
    "delitos_placa": "Denuncias por placa",
    "delitos_medidas": "Medidas de protección",
    "delitos_requisitorias": "Requisitorias",
    "delitos_antper": "Antecedentes personales",
    "policiales_antpol": "Antecedentes policiales",
    "penales_antpen": "Antecedentes penales",
    "judiciales_antjud": "Antecedentes judiciales",
    "record_vehicular": "Récord vehicular",
    "vehiculo_placa": "Consulta vehicular por placa",
    "vehiculo_soat": "SOAT",
    "vehiculo_revitec": "Revisión técnica",
    "vehiculo_tiveg": "TIVE",
    "acta_nacimiento": "Acta de nacimiento",
    "acta_defuncion": "Acta de defunción",
    "acta_matrimonio": "Acta de matrimonio",
    "sunat_ruc_dni": "RUC por DNI",
    "sunat_razon_social": "Razón social",
    "sunat_pdf": "Constancia SUNAT",
    "propiedad_boleta": "Boleta informativa",
    "propiedad_tarjeta": "Tarjeta de propiedad",
    "propiedades_pdf": "Propiedades",
    "receta_essalud": "Receta EsSalud",
    "receta_minsa": "Receta MINSA",
    "receta_laluz": "Receta La Luz",
    "descanso_essalud": "Descanso médico EsSalud",
    "descanso_minsa": "Descanso médico MINSA",
    "descanso_laluz": "Descanso médico La Luz",
    "voucher_yape": "Voucher Yape",
    "voucher_plin": "Voucher Plin",
    "voucher_bcp": "Voucher BCP",
    "voucher_ibk": "Voucher Interbank",
    "voucher_sco": "Voucher Scotiabank",
    "voucher_agora": "Voucher Ágora",
    "voucher_sipe": "Voucher SIPE",
    "nombres_venezuela": "Búsqueda de nombres (Venezuela)",
    "cedula_venezolana": "Cédula venezolana",
    "estudios_minedu": "Estudios MINEDU",
    "estudios_sunedu": "Títulos SUNEDU",
    "gastos_compras": "Compras SUNAT",
    "gastos_historial": "Historial laboral",
}

_LABELS = {
    "documento": "DNI",
    "dni": "DNI",
    "nombres": "Nombres",
    "apellidos": "Apellidos",
    "apellido_paterno": "Apellido paterno",
    "apellido_materno": "Apellido materno",
    "nombre_completo": "Nombre completo",
    "genero": "Sexo",
    "sexo": "Sexo",
    "fecha_nacimiento": "Fecha de nacimiento",
    "edad": "Edad",
    "estado_civil": "Estado civil",
    "estatura": "Estatura",
    "fecha_inscripcion": "Fecha de inscripción",
    "fecha_emision": "Fecha de emisión",
    "fecha_caducidad": "Fecha de caducidad",
    "restricciones": "Restricciones",
    "padre": "Padre",
    "dni_padre": "DNI del padre",
    "madre": "Madre",
    "dni_madre": "DNI de la madre",
    "departamento": "Departamento",
    "provincia": "Provincia",
    "distrito": "Distrito",
    "direccion": "Dirección",
    "ubigeo": "Ubigeo",
    "titular": "Titular",
    "operador": "Operadora",
    "empresa": "Empresa",
    "ruc": "RUC",
    "placa": "Placa",
    "telefono": "Teléfono",
    "numero": "Número",
    "celular": "Celular",
    "correo": "Correo",
    "email": "Correo",
    "resultado": "Resultado",
    "estado": "Estado",
    "mensaje": "Mensaje",
    "total": "Total",
    "total_count": "Cantidad de coincidencias",
}

_EXCLUDE_KEYS = {
    "raw_text", "raw", "imagen_url", "image_url", "file_path", "file_paths",
    "archivo_url", "download_url", "url", "avatar_url", "password",
    "password_hash", "token", "access_token", "refresh_token", "otp",
    "secret", "session_string", "api_hash", "api_key", "status",
    "success", "message", "code", "error", "timestamp", "created_at",
    "_root", "_sections",
}

_DNI_KEYS = {"documento", "dni", "dni_padre", "dni_madre", "numero_documento"}
_PHONE_KEYS = {"telefono", "numero", "celular", "phone"}
_RUC_KEYS = {"ruc"}
_EMAIL_KEYS = {"correo", "email"}


def query_type_label(search_type: str | None) -> str:
    t = (search_type or "").strip()
    return QUERY_TYPE_LABELS.get(t) or t.replace("_", " ").capitalize() or "Consulta"


def _mask_digits(valor: str, visible_inicio: int = 2, visible_fin: int = 2) -> str:
    digitos = re.sub(r"\D", "", valor or "")
    if len(digitos) < 5:
        return "***"
    if len(digitos) == 8:
        return enmascarar_dni(digitos)
    return f"{digitos[:visible_inicio]}****{digitos[-visible_fin:]}"


def _mask_text(valor: str) -> str:
    """Enmascara cualquier secuencia de 8 o más dígitos dentro de un texto."""
    texto = _RE_NUMERO_LARGO.sub(lambda m: _mask_digits(m.group(1)), str(valor))
    # Las notificaciones tampoco deben identificar al bot real que atendió
    # la consulta. El historial administrativo conserva ese dato por separado.
    return bot_privacy.redactar_texto(texto) or ""


def _mask_email(valor: str) -> str:
    correo = str(valor or "").strip()
    if "@" not in correo:
        return _mask_text(correo)
    local, _, dominio = correo.partition("@")
    visible = local[:2] if len(local) > 2 else local[:1]
    return f"{visible}***@{dominio}"


def mask_search_value(term: str | None, search_type: str | None = None) -> str:
    """Valor buscado listo para WhatsApp (DNI/RUC/teléfono enmascarados)."""
    valor = str(term or "").strip()
    if not valor:
        return "No indicado"
    digits = re.sub(r"\D", "", valor)
    solo_numerico = bool(digits) and re.fullmatch(r"[+\d\s().\-/]+", valor) is not None
    if search_type in ("dni", "dni_premium"):
        return enmascarar_dni(digits)
    # DNI de 8 dígitos y cualquier número largo (RUC de 11, cuentas, etc.):
    # el contrato de WhatsApp rechaza `search_term` si queda un tramo de 8+
    # dígitos sin enmascarar, así que no se debe depender del tipo de consulta.
    if solo_numerico and len(digits) >= 8:
        return _mask_digits(digits)
    if (search_type in ("telefono_titular", "telefono_info_linea",
                        "telefono_verificador", "telefono_numeros_dni")
            and len(digits) >= 9):
        return _mask_digits(digits)
    return _mask_text(valor)[:120]


def _formatear_valor(clave: str, valor: Any) -> str | None:
    if valor is None:
        return None
    if isinstance(valor, bool):
        return "Sí" if valor else "No"
    if isinstance(valor, (int, float)):
        return str(valor)
    if isinstance(valor, list):
        if not valor:
            return None
        if all(isinstance(x, (str, int, float)) for x in valor):
            return ", ".join(str(x) for x in valor[:12])
        return f"{len(valor)} elemento(s)"
    if isinstance(valor, dict):
        # Diccionarios pequeños (p. ej. ubigeo) se muestran como pares.
        pares = []
        for k, v in list(valor.items())[:8]:
            if v is None or isinstance(v, (dict, list)):
                continue
            pares.append(f"{k}: {_formatear_valor(k, v)}")
        return "; ".join(pares)[:280] if pares else None
    texto = str(valor).strip()
    if not texto:
        return None
    k = (clave or "").lower()
    if k in _DNI_KEYS:
        digits = re.sub(r"\D", "", texto)
        if len(digits) == 8:
            return enmascarar_dni(digits)
    if k in _PHONE_KEYS:
        return _mask_digits(texto)
    if k in _RUC_KEYS:
        return _mask_digits(texto, 2, 2)
    if k in _EMAIL_KEYS:
        return _mask_email(texto)
    texto = _mask_text(texto)
    return texto[:280]


def _label_de(clave: str) -> str:
    k = (clave or "").lower()
    if k in _LABELS:
        return _LABELS[k]
    return k.replace("_", " ").strip().capitalize() or "Campo"


def _campos_de_dict(datos: dict, limite: int = 20) -> list[dict]:
    salida: list[dict] = []
    for clave, valor in datos.items():
        if str(clave).lower() in _EXCLUDE_KEYS or str(clave).startswith("_"):
            continue
        texto = _formatear_valor(str(clave), valor)
        if texto is None:
            continue
        salida.append({"label": _label_de(str(clave))[:60], "value": texto[:280]})
        if len(salida) >= limite:
            break
    return salida


def build_result_fields(result: Any, limite: int = 22) -> list[dict]:
    """Extrae de la respuesta real los campos que se mostrarán en WhatsApp."""
    if result is None:
        return []
    if isinstance(result, dict):
        # Envoltorios habituales {status, message, data:{...}}
        datos = result.get("data") if isinstance(result.get("data"), dict) else None
        # Búsqueda por nombre
        resultados = result.get("resultados")
        if isinstance(resultados, list):
            total = result.get("total_count")
            campos = [{
                "label": "Coincidencias",
                "value": f"{int(total) if isinstance(total, (int, float)) else len(resultados)}",
            }] if resultados else []
            mostrados = 0
            for i, item in enumerate(resultados[:10], 1):
                if not isinstance(item, dict):
                    continue
                doc = item.get("documento") or item.get("dni") or ""
                doc_mask = enmascarar_dni(re.sub(r"\D", "", str(doc))) if len(re.sub(r"\D", "", str(doc))) == 8 else _mask_text(str(doc))
                nombre = item.get("nombre_completo") or " ".join(
                    x for x in (item.get("nombres"), item.get("apellidos")) if x
                ).strip()
                edad = item.get("edad")
                valor = " · ".join(x for x in (doc_mask, nombre, f"{edad} años" if edad else "") if x)
                if valor:
                    campos.append({"label": f"Resultado {i}", "value": valor[:280]})
                    mostrados += 1
                if len(campos) >= limite:
                    break
            if isinstance(total, (int, float)) and total > mostrados:
                campos.append({"label": "Nota", "value": f"Se muestran {mostrados} de {int(total)} coincidencias."})
            return campos[:limite]
        if datos is not None:
            # Conserva campos de nivel superior útiles (p. ej. titular) y el data.
            campos = _campos_de_dict(result, limite=4)
            campos.extend(_campos_de_dict(datos, limite=limite - len(campos)))
            return campos[:limite]
        # Listas dentro de un dict (compras, trabajos, etc.)
        campos = _campos_de_dict(result, limite=limite)
        return campos[:limite]
    if isinstance(result, list):
        campos = [{"label": "Registros devueltos", "value": str(len(result))}]
        for i, item in enumerate(result[:8], 1):
            if isinstance(item, dict):
                texto = "; ".join(
                    f"{_label_de(k)}: {_formatear_valor(k, v)}"
                    for k, v in list(item.items())[:5]
                    if str(k).lower() not in _EXCLUDE_KEYS and _formatear_valor(k, v)
                )
            else:
                texto = str(item)
            if texto:
                campos.append({"label": f"Registro {i}", "value": _mask_text(texto)[:280]})
        return campos[:limite]
    return [{"label": "Resultado", "value": _mask_text(str(result))[:280]}]


def _resumen_resultado(result: Any, estado: str) -> str:
    if estado == "no_results":
        return "El servicio respondió correctamente, pero no encontró información para el dato consultado."
    if estado == "failed":
        return "No se entregaron resultados."
    if isinstance(result, dict):
        if isinstance(result.get("resultados"), list):
            n = result.get("total_count")
            if not isinstance(n, (int, float)):
                n = len(result["resultados"])
            return f"Se encontraron {int(n)} coincidencia(s)." if n else "No se encontraron coincidencias."
        datos = result.get("data") if isinstance(result.get("data"), dict) else result
        if isinstance(datos, dict) and (datos.get("nombres") or datos.get("apellidos")):
            return "Se obtuvieron datos del titular."
        if isinstance(datos, dict) and any(k not in _EXCLUDE_KEYS for k in datos):
            return "El servicio devolvió información."
    if isinstance(result, list):
        return f"El servicio devolvió {len(result)} registro(s)."
    return "El servicio devolvió información."


def _motivo_por_defecto(error_code: str | None, estado: str) -> str:
    if estado == "no_results":
        return "El servicio respondió correctamente, pero no encontró información para el dato consultado."
    code = (error_code or "").lower()
    return {
        "insufficient_credits": "No hay créditos suficientes para realizar la consulta.",
        "server_error": "El servidor no respondió correctamente.",
        "service_unavailable": "El servicio de consulta no está disponible temporalmente.",
        "rate_limited": "Se alcanzó el límite temporal de solicitudes.",
        "bot_timeout": "El bot de consulta no respondió a tiempo.",
        "bot_error": "El servicio de consulta no pudo completar la operación.",
        "bot_busy": "El servicio de consulta está temporalmente ocupado.",
        "connection_error": "Error de conexión con el servicio de consulta.",
        "no_results": "El servicio no encontró información para el dato consultado.",
        "forbidden": "La consulta no está permitida para esta cuenta.",
    }.get(code, "No se pudo completar la consulta.")


def build_consultation_payload(*, meta: dict, user: dict | None, estado: str,
                               status_code: int, result: Any, error_detalle: str | None,
                               duration_ms: int, free_info: dict | None = None) -> dict:
    """Payload estructurado para la plantilla CONSULTATION del microservicio."""
    search_type = meta.get("search_type") or "consulta"
    term = meta.get("term") or ""
    error_code = meta.get("error_code") or ""
    reason = ""
    if estado == "failed":
        reason = (error_detalle or "").strip()
        if not reason:
            reason = _motivo_por_defecto(error_code, estado)
        reason = _mask_text(reason)[:360]
        # Algunos endpoints devuelven el error como JSON dentro de detail.
        if reason.startswith("{") and len(reason) < 400:
            try:
                obj = json.loads(reason)
                if isinstance(obj, dict):
                    reason = str(obj.get("message") or obj.get("detail") or reason)[:360]
            except Exception:
                pass
    elif estado == "no_results":
        reason = "El servicio respondió correctamente, pero no encontró información para el dato consultado."

    payload: dict[str, Any] = {
        "user_id": (user or {}).get("id") or meta.get("user_id"),
        # El correo se envía ya parcialmente oculto a la notificación.
        "user_email": _mask_email((user or {}).get("email") or ""),
        "query_type": search_type,
        "query_type_label": query_type_label(search_type),
        "search_term": mask_search_value(term, search_type),
        "query_status": estado,
        "result": _resumen_resultado(result, estado),
        "result_fields": build_result_fields(result),
        "account_label": meta.get("account_label"),
        "duration_ms": int(duration_ms),
        "operation_id": str(meta.get("operation_id") or ""),
    }
    if meta.get("account_id") is not None:
        payload["account_id"] = meta.get("account_id")
    if reason:
        payload["reason"] = reason
    if error_detalle and estado == "failed":
        payload["detail"] = _mask_text(error_detalle)[:360]
    if status_code >= 400 and estado == "failed":
        payload["error_code"] = error_code or f"http_{status_code}"
    if free_info:
        payload["free_search_consumed"] = bool(free_info.get("consumed"))
        if free_info.get("remaining") is not None:
            payload["free_search_remaining"] = int(free_info["remaining"])
        if free_info.get("limit") is not None:
            payload["free_search_limit"] = int(free_info["limit"])
    return {k: v for k, v in payload.items() if v is not None and v != ""}
