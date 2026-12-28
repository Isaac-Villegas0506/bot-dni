"""Catálogo único de consultas y sus precios por defecto.

Cada opción que consume créditos o se muestra en la interfaz debe estar aquí.
El backoffice usa este catálogo para sembrar `credit_costs` y la interfaz lo
replica en `frontend/src/components/admin/priceLabels.js` (misma lista de IDs).

Reglas de precio:
- Las consultas de pago valen 1 crédito por defecto.
- Las consultas gratuitas (DNI básico, búsqueda por nombre y verificador de
  operadora) no consumen créditos: se controlan con la cuota gratuita.
- `daily_reward` no es una consulta: es el bono de créditos diario y conserva
  su valor por defecto histórico (5 créditos). La migración nunca lo toca.
"""
from __future__ import annotations

# (option_id, etiqueta, categoría, icono, coste por defecto, es_gratuita)
CATALOGO = [
    ("daily_reward", "Créditos gratuitos diarios", "Sistema", "card_giftcard", 5, False),

    ("c4_azul", "Ficha C4 Azul", "RENIEC", "article", 1, False),
    ("inscripcion", "Ficha de Inscripción", "RENIEC", "assignment", 1, False),
    ("virtual_azul", "DNI Azul Virtual", "RENIEC", "credit_card", 1, False),
    ("virtual_electronico", "DNI Electrónico Virtual", "RENIEC", "contact_page", 1, False),
    ("amarillo", "DNI Amarillo Virtual", "RENIEC", "credit_card", 1, False),
    ("dni_premium", "RENIEC Premium (C4 + Biometría)", "RENIEC", "verified", 1, False),
    ("dni_gratis", "Búsqueda por DNI (gratuita)", "RENIEC", "badge", 0, True),
    ("busqueda_nombres", "Búsqueda por nombres (gratuita)", "RENIEC", "person_search", 0, True),

    ("familiares_pdf", "Familiares PDF + Fotos (antiguo)", "Familiares", "family_restroom", 1, False),
    ("familiares_arbol_visual", "Ver Familiares (PDF + Fotos)", "Familiares", "account_tree", 1, False),
    ("familiares_texto", "Familiares Texto", "Familiares", "family_restroom", 1, False),

    ("numeros_dni", "Ver Números de un DNI", "Teléfonos", "phone_in_talk", 1, False),
    ("info_linea", "Información Completa de la Línea", "Teléfonos", "sim_card", 1, False),
    ("verificador_op", "Verificador de Operadora (gratuito)", "Teléfonos", "wifi_calling", 0, True),
    ("titular_numero", "Consulta Titular del Número", "Teléfonos", "contact_phone", 1, False),

    ("fiscalia_dni", "Fiscalía por DNI", "Denuncias", "gavel", 1, False),
    ("fiscalia_nombre", "Fiscalía por Nombres", "Denuncias", "gavel", 1, False),
    ("fiscalia_ruc", "Fiscalía por RUC", "Denuncias", "gavel", 1, False),
    ("caso_fiscal", "Información de Caso Fiscal", "Denuncias", "gavel", 1, False),
    ("dni", "Denuncias por DNI", "Denuncias", "badge", 1, False),
    ("antper", "Antecedentes Global", "Denuncias", "gavel", 1, False),
    ("placa", "Denuncias por Placa", "Denuncias", "directions_car", 1, False),
    ("medidas", "Medidas de Protección", "Denuncias", "gavel", 1, False),
    ("requisitorias", "Requisitorias PNP", "Denuncias", "gavel", 1, False),
    ("metadata", "Info Global (Metadata)", "Denuncias", "travel_explore", 1, False),

    ("record_vehicular", "Récord Vehicular", "Vehículos", "directions_car", 1, False),
    ("vehiculo_placa", "Consulta Vehicular por Placa", "Vehículos", "directions_car", 1, False),
    ("soat", "Certificado SOAT", "Vehículos", "health_and_safety", 1, False),
    ("revitec", "Revisión Técnica", "Vehículos", "fact_check", 1, False),
    ("tiveg", "Tarjeta TIVE", "Vehículos", "badge", 1, False),
    ("boleta_informativa", "Boleta Informativa SUNARP", "Vehículos", "description", 1, False),
    ("tarjeta_propiedad", "Tarjeta de Propiedad", "Vehículos", "description", 1, False),
    ("propiedades_pdf", "Propiedades PDF", "Vehículos", "picture_as_pdf", 1, False),

    ("busqueda_facial", "Búsqueda Facial IA", "Facial", "face", 1, False),

    ("antecedentes_policiales", "Certificado de Antecedentes Policiales", "Certificados", "policy", 1, False),
    ("antecedentes_penales", "Certificado de Antecedentes Penales", "Certificados", "gavel", 1, False),
    ("antecedentes_judiciales", "Certificado de Antecedentes Judiciales", "Certificados", "account_balance", 1, False),

    ("acta_nacimiento", "Acta de Nacimiento", "Actas", "article", 1, False),
    ("acta_defuncion", "Acta de Defunción", "Actas", "article", 1, False),
    ("acta_matrimonio", "Acta de Matrimonio", "Actas", "article", 1, False),

    ("ruc_por_dni", "RUC por DNI", "SUNAT", "person_search", 1, False),
    ("ruc_razon_social", "RUC por Razón Social", "SUNAT", "business", 1, False),
    ("sunat_pdf", "Ficha RUC en PDF", "SUNAT", "picture_as_pdf", 1, False),

    ("receta_essalud", "Receta EsSalud", "Recetas", "medical_services", 1, False),
    ("receta_minsa", "Receta MINSA", "Recetas", "medical_services", 1, False),
    ("receta_laluz", "Receta La Luz", "Recetas", "medical_services", 1, False),

    ("voucher_yape", "Voucher Yape HD", "Pagos reales", "payments", 1, False),
    ("voucher_plin", "Voucher Plin HD", "Pagos reales", "payments", 1, False),
    ("voucher_bcp", "Voucher BCP HD", "Pagos reales", "account_balance", 1, False),
    ("voucher_ibk", "Voucher Interbank HD", "Pagos reales", "account_balance", 1, False),
    ("voucher_sco", "Voucher Scotiabank HD", "Pagos reales", "account_balance", 1, False),
    ("voucher_agora", "Voucher Ágora HD", "Pagos reales", "payments", 1, False),
    ("voucher_sipe", "Vouchers Múltiples Sipe", "Pagos reales", "payments", 1, False),

    ("nombres_venezuela", "Búsqueda por Nombres Venezuela", "Venezolanos", "person_search", 1, False),
    ("cedula_venezolana", "Cédula Venezolana", "Venezolanos", "badge", 1, False),

    ("notas_minedu", "Notas MINEDU", "Estudios", "school", 1, False),
    ("titulos_sunedu", "Títulos SUNEDU", "Estudios", "workspace_premium", 1, False),

    ("compras_sunat", "Compras SUNAT", "Gastos", "receipt_long", 1, False),
    ("historial_trabajos", "Historial laboral", "Gastos", "work_history", 1, False),

    ("descanso_essalud", "Descanso EsSalud", "Descansos", "medical_services", 1, False),
    ("descanso_laluz", "Descanso La Luz", "Descansos", "local_hospital", 1, False),
    ("descanso_minsa", "Descanso MINSA", "Descansos", "health_and_safety", 1, False),
]

PRICE_CATALOG: dict[str, dict] = {
    option_id: {
        "label": label,
        "cat": cat,
        "icon": icon,
        "cost": cost,
        "free": free,
    }
    for option_id, label, cat, icon, cost, free in CATALOGO
}

# Opciones que se ofrecen en la interfaz y consumen créditos.
SYSTEM_OPTION_IDS = {"daily_reward"}
PAID_QUERY_IDS = {
    k for k, v in PRICE_CATALOG.items()
    if k not in SYSTEM_OPTION_IDS and not v["free"]
}
FREE_OPTION_IDS = {k for k, v in PRICE_CATALOG.items() if v["free"]}
ALL_OPTION_IDS = set(PRICE_CATALOG)

# Precios heredados de la versión anterior (semillas antiguas de
# `credit_costs` + fallbacks que tenía `main.py`). Solo los usa la migración
# `precios_unificados_v1` para distinguir una tarifa vieja de un precio que el
# admin ya había configurado a mano: si la fila conserva el valor heredado se
# unifica a 1 crédito; si tiene otro valor, se respeta.
LEGACY_COST_DEFAULTS: dict[str, int] = {
    # RENIEC / generador
    "c4_azul": 1,
    "inscripcion": 1,
    "virtual_azul": 1,
    "virtual_electronico": 1,
    "amarillo": 1,
    "dni_premium": 5,
    "familiares_pdf": 3,
    "familiares_arbol_visual": 2,
    "familiares_texto": 1,
    # Teléfonos
    "numeros_dni": 2,
    "info_linea": 2,
    "verificador_op": 0,
    "titular_numero": 2,
    # Denuncias / Fiscalía
    "fiscalia_dni": 2,
    "fiscalia_nombre": 2,
    "fiscalia_ruc": 2,
    "caso_fiscal": 2,
    "dni": 2,
    "antper": 1,
    "placa": 2,
    "medidas": 2,
    "requisitorias": 2,
    "metadata": 1,
    # Vehículos / Propiedades
    "record_vehicular": 2,
    "vehiculo_placa": 2,
    "soat": 2,
    "revitec": 2,
    "tiveg": 2,
    "boleta_informativa": 15,
    "tarjeta_propiedad": 15,
    "propiedades_pdf": 15,
    # Facial
    "busqueda_facial": 5,
    # Certificados
    "antecedentes_policiales": 2,
    "antecedentes_penales": 2,
    "antecedentes_judiciales": 2,
    # Actas / SUNAT
    "acta_nacimiento": 3,
    "acta_defuncion": 3,
    "acta_matrimonio": 3,
    "ruc_por_dni": 10,
    "ruc_razon_social": 10,
    "sunat_pdf": 10,
    # Recetas / Vouchers
    "receta_essalud": 25,
    "receta_minsa": 25,
    "receta_laluz": 25,
    "voucher_yape": 3,
    "voucher_plin": 3,
    "voucher_bcp": 5,
    "voucher_ibk": 5,
    "voucher_sco": 5,
    "voucher_agora": 5,
    "voucher_sipe": 5,
    # Venezolanos / Estudios / Gastos / Descansos
    "nombres_venezuela": 10,
    "cedula_venezolana": 15,
    "notas_minedu": 15,
    "titulos_sunedu": 15,
    "compras_sunat": 25,
    "historial_trabajos": 25,
    "descanso_essalud": 25,
    "descanso_laluz": 25,
    "descanso_minsa": 25,
}

# Alias históricos que pueden llegar desde endpoints antiguos.
ALIASES = {
    "fiscalia_caso": "caso_fiscal",
    "record": "record_vehicular",
    "antecedentes": "antecedentes_policiales",
}


def canonical_option_id(option_id: str | None) -> str:
    value = str(option_id or "").strip()
    return ALIASES.get(value, value)


def default_cost(option_id: str) -> int:
    item = PRICE_CATALOG.get(canonical_option_id(option_id))
    return int(item["cost"]) if item else 1


def catalog_defaults() -> list[tuple[str, int, str]]:
    """(option_id, cost, label) listo para INSERT ... ON CONFLICT DO NOTHING."""
    return [(option_id, int(item["cost"]), item["label"]) for option_id, item in PRICE_CATALOG.items()]
