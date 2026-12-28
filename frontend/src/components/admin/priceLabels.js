/**
 * Catálogo único de opciones de consulta para el panel y el tarifario.
 *
 * Debe coincidir con `backend/price_catalog.py` (mismos IDs y categorías).
 * Las consultas marcadas `free` no consumen créditos: usan la cuota gratuita.
 */
export const PRICE_LABELS = {
    daily_reward: { label: 'Créditos gratuitos diarios', cat: 'Sistema', icon: 'card_giftcard' },

    c4_azul: { label: 'Ficha C4 Azul', cat: 'RENIEC', icon: 'article' },
    inscripcion: { label: 'Ficha de Inscripción', cat: 'RENIEC', icon: 'assignment' },
    virtual_azul: { label: 'DNI Azul Virtual', cat: 'RENIEC', icon: 'credit_card' },
    virtual_electronico: { label: 'DNI Electrónico Virtual', cat: 'RENIEC', icon: 'contact_page' },
    amarillo: { label: 'DNI Amarillo Virtual', cat: 'RENIEC', icon: 'credit_card' },
    dni_premium: { label: 'RENIEC Premium (C4 + Biometría)', cat: 'RENIEC', icon: 'verified' },
    dni_gratis: { label: 'Búsqueda por DNI (gratuita)', cat: 'RENIEC', icon: 'badge', free: true },
    busqueda_nombres: { label: 'Búsqueda por nombres (gratuita)', cat: 'RENIEC', icon: 'person_search', free: true },

    familiares_pdf: { label: 'Familiares PDF + Fotos (antiguo)', cat: 'Familiares', icon: 'family_restroom' },
    familiares_arbol_visual: { label: 'Ver Familiares (PDF + Fotos)', cat: 'Familiares', icon: 'account_tree' },
    familiares_texto: { label: 'Familiares Texto', cat: 'Familiares', icon: 'family_restroom' },

    numeros_dni: { label: 'Ver Números de un DNI', cat: 'Teléfonos', icon: 'phone_in_talk' },
    info_linea: { label: 'Información Completa de la Línea', cat: 'Teléfonos', icon: 'sim_card' },
    verificador_op: { label: 'Verificador de Operadora (gratuito)', cat: 'Teléfonos', icon: 'wifi_calling', free: true },
    titular_numero: { label: 'Consulta Titular del Número', cat: 'Teléfonos', icon: 'contact_phone' },

    fiscalia_dni: { label: 'Fiscalía por DNI', cat: 'Denuncias', icon: 'gavel' },
    fiscalia_nombre: { label: 'Fiscalía por Nombres', cat: 'Denuncias', icon: 'gavel' },
    fiscalia_ruc: { label: 'Fiscalía por RUC', cat: 'Denuncias', icon: 'gavel' },
    caso_fiscal: { label: 'Información de Caso Fiscal', cat: 'Denuncias', icon: 'gavel' },
    dni: { label: 'Denuncias por DNI', cat: 'Denuncias', icon: 'badge' },
    antper: { label: 'Antecedentes Global', cat: 'Denuncias', icon: 'gavel' },
    placa: { label: 'Denuncias por Placa', cat: 'Denuncias', icon: 'directions_car' },
    medidas: { label: 'Medidas de Protección', cat: 'Denuncias', icon: 'gavel' },
    requisitorias: { label: 'Requisitorias PNP', cat: 'Denuncias', icon: 'gavel' },
    metadata: { label: 'Info Global (Metadata)', cat: 'Denuncias', icon: 'travel_explore' },

    record_vehicular: { label: 'Récord Vehicular', cat: 'Vehículos', icon: 'directions_car' },
    vehiculo_placa: { label: 'Consulta Vehicular por Placa', cat: 'Vehículos', icon: 'directions_car' },
    soat: { label: 'Certificado SOAT', cat: 'Vehículos', icon: 'health_and_safety' },
    revitec: { label: 'Revisión Técnica', cat: 'Vehículos', icon: 'fact_check' },
    tiveg: { label: 'Tarjeta TIVE', cat: 'Vehículos', icon: 'badge' },
    boleta_informativa: { label: 'Boleta Informativa SUNARP', cat: 'Vehículos', icon: 'description' },
    tarjeta_propiedad: { label: 'Tarjeta de Propiedad', cat: 'Vehículos', icon: 'description' },
    propiedades_pdf: { label: 'Propiedades PDF', cat: 'Vehículos', icon: 'picture_as_pdf' },

    busqueda_facial: { label: 'Búsqueda Facial IA', cat: 'Facial', icon: 'face' },

    antecedentes_policiales: { label: 'Certificado de Antecedentes Policiales', cat: 'Certificados', icon: 'policy' },
    antecedentes_penales: { label: 'Certificado de Antecedentes Penales', cat: 'Certificados', icon: 'gavel' },
    antecedentes_judiciales: { label: 'Certificado de Antecedentes Judiciales', cat: 'Certificados', icon: 'account_balance' },

    acta_nacimiento: { label: 'Acta de Nacimiento', cat: 'Actas', icon: 'article' },
    acta_defuncion: { label: 'Acta de Defunción', cat: 'Actas', icon: 'article' },
    acta_matrimonio: { label: 'Acta de Matrimonio', cat: 'Actas', icon: 'article' },

    ruc_por_dni: { label: 'RUC por DNI', cat: 'SUNAT', icon: 'person_search' },
    ruc_razon_social: { label: 'RUC por Razón Social', cat: 'SUNAT', icon: 'business' },
    sunat_pdf: { label: 'Ficha RUC en PDF', cat: 'SUNAT', icon: 'picture_as_pdf' },

    receta_essalud: { label: 'Receta EsSalud', cat: 'Recetas', icon: 'medical_services' },
    receta_minsa: { label: 'Receta MINSA', cat: 'Recetas', icon: 'medical_services' },
    receta_laluz: { label: 'Receta La Luz', cat: 'Recetas', icon: 'medical_services' },

    voucher_yape: { label: 'Voucher Yape HD', cat: 'Pagos reales', icon: 'payments' },
    voucher_plin: { label: 'Voucher Plin HD', cat: 'Pagos reales', icon: 'payments' },
    voucher_bcp: { label: 'Voucher BCP HD', cat: 'Pagos reales', icon: 'account_balance' },
    voucher_ibk: { label: 'Voucher Interbank HD', cat: 'Pagos reales', icon: 'account_balance' },
    voucher_sco: { label: 'Voucher Scotiabank HD', cat: 'Pagos reales', icon: 'account_balance' },
    voucher_agora: { label: 'Voucher Ágora HD', cat: 'Pagos reales', icon: 'payments' },
    voucher_sipe: { label: 'Vouchers Múltiples Sipe', cat: 'Pagos reales', icon: 'payments' },

    nombres_venezuela: { label: 'Búsqueda por Nombres Venezuela', cat: 'Venezolanos', icon: 'person_search' },
    cedula_venezolana: { label: 'Cédula Venezolana', cat: 'Venezolanos', icon: 'badge' },

    notas_minedu: { label: 'Notas MINEDU', cat: 'Estudios', icon: 'school' },
    titulos_sunedu: { label: 'Títulos SUNEDU', cat: 'Estudios', icon: 'workspace_premium' },

    compras_sunat: { label: 'Compras SUNAT', cat: 'Gastos', icon: 'receipt_long' },
    historial_trabajos: { label: 'Historial laboral', cat: 'Gastos', icon: 'work_history' },

    descanso_essalud: { label: 'Descanso EsSalud', cat: 'Descansos', icon: 'medical_services' },
    descanso_laluz: { label: 'Descanso La Luz', cat: 'Descansos', icon: 'local_hospital' },
    descanso_minsa: { label: 'Descanso MINSA', cat: 'Descansos', icon: 'health_and_safety' },
};

export const PRICE_CATEGORIES = [
    'Sistema', 'RENIEC', 'Familiares', 'Teléfonos', 'Denuncias', 'Vehículos',
    'Facial', 'Certificados', 'Actas', 'SUNAT', 'Recetas', 'Pagos reales',
    'Venezolanos', 'Estudios', 'Gastos', 'Descansos',
];
