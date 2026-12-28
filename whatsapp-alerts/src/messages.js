/**
 * Spanish WhatsApp message templates for all 14 alert events.
 *
 * Messages are built ONLY from the event code and the validated, allowlisted
 * payload fields. Nothing in the payload can supply ready-made message text or
 * a destination. Times are rendered in America/Lima (Peru) via
 * Intl.DateTimeFormat. Every free-text value is sanitised again here as a
 * final defence against control characters, secret patterns and long digit
 * runs (full DNIs). Missing optional fields are omitted.
 */
import { EVENT_CODES, EVENT_TITLES, PAYLOAD_FIELDS } from './events.js';
import { isPlainObject, redactSecretsInText, sanitizeFreeText, toSingleLine, truncateText } from './sanitize.js';

export const LIMA_TIME_ZONE = 'America/Lima';
const MAX_MESSAGE_LENGTH = 8000;

const limaDateTimeFormat = new Intl.DateTimeFormat('es-PE', {
  timeZone: LIMA_TIME_ZONE,
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
});

/**
 * Format an instant as "DD/MM/YYYY HH:mm:ss" in Peru time (America/Lima).
 * @param {Date|string|number} date
 * @returns {string}
 */
export function formatPeruDateTime(date) {
  const d = date instanceof Date ? date : new Date(date);
  if (!(d instanceof Date) || Number.isNaN(d.getTime())) {
    throw new TypeError('formatPeruDateTime requires a valid date');
  }
  const parts = {};
  for (const part of limaDateTimeFormat.formatToParts(d)) {
    if (part.type !== 'literal') parts[part.type] = part.value;
  }
  return `${parts.day}/${parts.month}/${parts.year} ${parts.hour}:${parts.minute}:${parts.second}`;
}

const AMOUNT_NUMBER_FORMAT = new Intl.NumberFormat('es-PE', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** @param {number} amount @param {string|undefined} currency */
export function formatAmount(amount, currency) {
  if (typeof amount !== 'number' || !Number.isFinite(amount)) return null;
  if (currency) {
    try {
      return new Intl.NumberFormat('es-PE', {
        style: 'currency',
        currency,
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }).format(amount);
    } catch {
      return `${AMOUNT_NUMBER_FORMAT.format(amount)} ${currency}`;
    }
  }
  return AMOUNT_NUMBER_FORMAT.format(amount);
}

/** Friendly Spanish labels for backend query_status codes. */
const QUERY_STATUS_LABELS = Object.freeze({
  completed: 'Completada',
  no_results: 'Sin resultados',
  failed: 'Fallida',
  blocked: 'Bloqueada',
  pending: 'Pendiente',
  cancelled: 'Cancelada',
  timeout: 'Tiempo agotado',
});

/**
 * Friendly service labels. Real bot usernames (bot_username/provider) are
 * never rendered: the service is derived from the query type instead.
 */
const SERVICE_RULES = Object.freeze([
  { pattern: /^(?:dni|dni_premium)$/, label: 'RENIEC / DNI' },
  { pattern: /^name$/, label: 'Búsqueda por nombre' },
  { pattern: /^(?:fiscalia_|caso_fiscal$)/, label: 'Fiscalía' },
  { pattern: /^(?:reniec_|familiares_|acta_)/, label: 'RENIEC / Registro civil' },
  { pattern: /^metadata$/, label: 'Metadatos' },
  { pattern: /^busqueda_facial$/, label: 'Búsqueda facial' },
  { pattern: /^telefono_/, label: 'Telefonía' },
  { pattern: /^delitos_/, label: 'Denuncias' },
  { pattern: /^(?:policiales_|penales_|judiciales_)/, label: 'Antecedentes' },
  { pattern: /^(?:record_vehicular|vehiculo_)/, label: 'Vehículos' },
  { pattern: /^sunat_/, label: 'SUNAT' },
  { pattern: /^propiedad/, label: 'Propiedades' },
  { pattern: /^receta_/, label: 'Recetas médicas' },
  { pattern: /^descanso_/, label: 'Descansos médicos' },
  { pattern: /^voucher_/, label: 'Vouchers de pago' },
  { pattern: /^(?:nombres_venezuela|cedula_venezolana)$/, label: 'Venezuela' },
  { pattern: /^estudios_/, label: 'Estudios' },
  { pattern: /^gastos_/, label: 'Compras e historial' },
]);

/**
 * Map a backend query type (e.g. "dni_premium", "telefono_titular") to a
 * friendly service label. Unknown types fall back to a generic label and are
 * never echoed raw, so a bot username can never appear here.
 * @param {unknown} queryType
 * @returns {string}
 */
export function friendlyServiceLabel(queryType) {
  const type = String(queryType ?? '').trim().toLowerCase();
  if (!type) return 'Consulta general';
  for (const rule of SERVICE_RULES) {
    if (rule.pattern.test(type)) return rule.label;
  }
  return 'Consulta general';
}

const DEFAULT_LABELS = Object.freeze({
  user_id: 'Usuario',
  user_email: 'Email',
  plan: 'Plan',
  reason: 'Motivo',
  result: 'Resultado',
  detail: 'Detalle',
  change: 'Cambio',
  pattern: 'Patrón',
  pattern_types: 'Tipos de patrón',
  query_type: 'Tipo de consulta',
  operation_id: 'ID de operación',
  service: 'Servicio',
  error_code: 'Código de error',
  ip: 'IP',
  location: 'Ubicación',
  provider: 'Proveedor',
  reference: 'Referencia',
  suspicion: 'Sospecha',
  attempts: 'Intentos',
  occurrences: 'Ocurrencias',
  count: 'Cantidad',
  distinct: 'DNIs distintos',
  threshold: 'Umbral',
  window_minutes: 'Ventana',
  incident_id: 'Incidente',
  duration_ms: 'Duración',
  duration_hours: 'Duración',
  amount: 'Monto',
  currency: 'Moneda',
  credits: 'Créditos',
  credits_before: 'Créditos antes',
  credits_after: 'Créditos después',
  credits_delta: 'Cambio de créditos',
  credits_added: 'Créditos agregados',
  search_term: 'Término de búsqueda',
  dni_masked: 'DNI',
  test_dni_masked: 'DNI de prueba',
  documento_masked: 'Documento',
  query_type_label: 'Tipo de consulta',
  query_status: 'Estado',
  account_label: 'Cuenta',
  free_search_consumed: 'Búsqueda gratuita',
  free_search_remaining: 'Búsquedas gratuitas restantes',
  free_search_limit: 'Límite de búsquedas gratuitas',
});

// Field display order used to append any provided field not explicitly listed
// by the event's template (so reason/result are never dropped).
const FALLBACK_ORDER = [
  'reason', 'result', 'detail', 'user_id', 'user_email', 'dni_masked', 'test_dni_masked', 'documento_masked',
  'search_term', 'query_type', 'plan', 'credits', 'credits_before', 'credits_delta', 'credits_after',
  'credits_added', 'amount', 'currency', 'reference', 'operation_id', 'service', 'error_code',
  'count', 'occurrences', 'distinct', 'threshold', 'window_minutes', 'suspicion', 'incident_id',
  'pattern_types', 'pattern', 'attempts', 'duration_ms', 'duration_hours', 'change', 'ip', 'location',
];

const f = (label, keys) => ({ label, keys: Array.isArray(keys) ? keys : [keys] });
const amountField = () => ({ label: 'Monto', keys: ['amount'], consumes: ['currency'] });

/**
 * Per-event field order. All fields are optional; the first present key in a
 * group is rendered under one label, and lower-priority keys in that group are
 * suppressed. Unlisted fields are appended afterwards via FALLBACK_ORDER.
 */
export const TEMPLATES = Object.freeze({
  NEW_USER: [
    f('Usuario', 'user_id'),
    f('Email', 'user_email'),
    f('Plan', 'plan'),
    f('Créditos', 'credits'),
  ],
  // CONSULTATION is rendered by buildConsultationMessage(): a detailed report
  // with type, searched data, real result fields, status, reason, friendly
  // service label, account, date/time and free-search quota.
  SYSTEM_ERROR: [
    f('Usuario', 'user_id'),
    f('Servicio', 'service'),
    f('Código de error', 'error_code'),
    f('Motivo', 'reason'),
    f('Resultado', 'result'),
    f('Detalle', 'detail'),
    f('ID de operación', 'operation_id'),
  ],
  PAYMENT: [
    f('Usuario', 'user_id'),
    f('Email', 'user_email'),
    f('Plan', 'plan'),
    amountField(),
    f('Proveedor', 'provider'),
    f('Referencia', 'reference'),
    f('Créditos agregados', 'credits_added'),
    f('Resultado', 'result'),
    f('Motivo', 'reason'),
  ],
  SUSPICIOUS_LOGIN: [
    f('Usuario', 'user_id'),
    f('Email', 'user_email'),
    f('IP', 'ip'),
    f('Ubicación', 'location'),
    f('Intentos', 'attempts'),
    f('Motivo', 'reason'),
    f('Resultado', 'result'),
    f('Detalle', 'detail'),
  ],
  CREDIT_CHANGE: [
    f('Usuario', 'user_id'),
    f('Email', 'user_email'),
    f('Créditos antes', 'credits_before'),
    f('Cambio de créditos', 'credits_delta'),
    f('Créditos después', 'credits_after'),
    f('Motivo', 'reason'),
    f('Resultado', 'result'),
    f('Detalle', 'detail'),
  ],
  SERVER_DOWN: [
    f('Servicio', 'service'),
    f('Código de error', 'error_code'),
    f('Motivo', 'reason'),
    f('Resultado', 'result'),
    f('Detalle', 'detail'),
  ],
  ADMIN_LOGIN: [
    f('Administrador', 'user_email'),
    f('Usuario', 'user_id'),
    f('IP', 'ip'),
    f('Ubicación', 'location'),
    f('Resultado', 'result'),
    f('Motivo', 'reason'),
    f('Detalle', 'detail'),
  ],
  REPEATED_DNI: [
    f('Usuario', 'user_id'),
    f('Email', 'user_email'),
    f('DNI', ['dni_masked', 'search_term']),
    f('Cantidad', ['count', 'occurrences']),
    f('Umbral', 'threshold'),
    f('Ventana', 'window_minutes'),
    f('Motivo', 'reason'),
    f('Resultado', 'result'),
    f('Sospecha', 'suspicion'),
    f('Incidente', 'incident_id'),
  ],
  DNI_PATTERN: [
    f('Usuario', 'user_id'),
    f('Email', 'user_email'),
    f('DNI', ['dni_masked', 'search_term']),
    f('Cantidad', ['count', 'occurrences']),
    f('DNIs distintos', 'distinct'),
    f('Ventana', 'window_minutes'),
    f('Tipos de patrón', 'pattern_types'),
    f('Patrón', 'pattern'),
    f('Motivo', 'reason'),
    f('Resultado', 'result'),
    f('Sospecha', 'suspicion'),
    f('Incidente', 'incident_id'),
  ],
  TEST_DNI_USED: [
    f('Usuario', 'user_id'),
    f('Email', 'user_email'),
    f('DNI de prueba', ['test_dni_masked', 'dni_masked', 'search_term']),
    f('Motivo', 'reason'),
    f('Resultado', 'result'),
  ],
  AUTO_BAN: [
    f('Usuario', 'user_id'),
    f('Email', 'user_email'),
    f('DNI', 'dni_masked'),
    f('Consulta', 'search_term'),
    f('Tipo de consulta', 'query_type_label'),
    f('IP', 'ip'),
    f('Duración', 'duration_hours'),
    f('Motivo', 'reason'),
    f('Detalle', 'detail'),
    f('Resultado', 'result'),
  ],
  ADMIN_SECURITY_CHANGE: [
    f('Administrador', 'user_email'),
    f('Cambio', 'change'),
    f('Motivo', 'reason'),
    f('Resultado', 'result'),
    f('Detalle', 'detail'),
    f('IP', 'ip'),
  ],
  GEO_BLOCKED: [
    f('Usuario', 'user_id'),
    f('Email', 'user_email'),
    f('IP', 'ip'),
    f('Ubicación', 'location'),
    f('Motivo', 'reason'),
    f('Resultado', 'result'),
    f('Detalle', 'detail'),
  ],
  TEST_MESSAGE: [
    f('Detalle', 'detail'),
    f('Resultado', 'result'),
  ],
});

const EVENT_NOTES = Object.freeze({
  TEST_MESSAGE: 'Prueba de extremo a extremo del servicio de alertas.',
});

function hasValue(payload, key) {
  if (!Object.prototype.hasOwnProperty.call(payload, key)) return false;
  const value = payload[key];
  if (value === null || value === undefined) return false;
  if (typeof value === 'string' && value.trim() === '') return false;
  return true;
}

function sanitizeEmailForRender(value) {
  const email = toSingleLine(String(value));
  return truncateText(redactSecretsInText(email), 254);
}

const UUID_RE = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;

/** Identifiers such as UUID operation ids are correlation refs, not secrets. */
function sanitizeIdentifierForRender(value, maxLength = 100) {
  const text = toSingleLine(String(value ?? ''));
  if (!text) return '';
  const safe = UUID_RE.test(text) ? text : sanitizeFreeText(text, { maxLength });
  return truncateText(safe, maxLength);
}

/**
 * Render one field value safely. Numeric formatting is applied only to real
 * numbers; everything else is treated as untrusted text and sanitised.
 */
function renderValue(field, value, payload) {
  if (field === 'user_email') return sanitizeEmailForRender(value);
  if (field === 'operation_id' || field === 'reference') {
    return sanitizeIdentifierForRender(value, PAYLOAD_FIELDS[field]?.max ?? 100);
  }
  if (field === 'amount' && typeof value === 'number') {
    return formatAmount(value, typeof payload.currency === 'string' ? payload.currency : undefined);
  }
  if (field === 'credits_delta' && typeof value === 'number') {
    return value > 0 ? `+${value}` : String(value);
  }
  if (field === 'duration_ms' && typeof value === 'number') return `${value} ms`;
  if (field === 'duration_hours' && typeof value === 'number') return `${value} h`;
  if (field === 'window_minutes' && typeof value === 'number') return `${value} min`;
  if (field === 'incident_id' && typeof value === 'number') return `#${value}`;
  if (field === 'threshold' && typeof value === 'number') return String(value);
  if (field === 'count' && typeof value === 'number') return String(value);
  if (field === 'distinct' && typeof value === 'number') return String(value);
  if (field === 'occurrences' && typeof value === 'number') return String(value);
  if (field === 'attempts' && typeof value === 'number') return String(value);
  if (field === 'credits' && typeof value === 'number') return String(value);
  if (field === 'credits_before' && typeof value === 'number') return String(value);
  if (field === 'credits_after' && typeof value === 'number') return String(value);
  if (field === 'credits_added' && typeof value === 'number') {
    return value > 0 ? `+${value}` : String(value);
  }
  const spec = PAYLOAD_FIELDS[field];
  const max = spec?.max ?? 300;
  return sanitizeFreeText(String(value), { maxLength: max });
}

const MAX_RENDERED_RESULT_FIELDS = 20;

function rawQueryStatus(payload) {
  return hasValue(payload, 'query_status') ? String(payload.query_status).trim().toLowerCase() : '';
}

function queryTypeLabel(payload) {
  if (hasValue(payload, 'query_type_label')) {
    const friendly = sanitizeFreeText(String(payload.query_type_label), { maxLength: 80 });
    if (friendly) return friendly;
  }
  if (!hasValue(payload, 'query_type')) return 'No indicada';
  const humanized = sanitizeFreeText(String(payload.query_type), { maxLength: 60 })
    .replace(/_/g, ' ')
    .trim();
  if (!humanized) return 'No indicada';
  return humanized.charAt(0).toUpperCase() + humanized.slice(1);
}

function queryStatusLabel(payload) {
  const raw = rawQueryStatus(payload);
  if (!raw) return 'No indicado';
  if (QUERY_STATUS_LABELS[raw]) return QUERY_STATUS_LABELS[raw];
  const humanized = sanitizeFreeText(raw, { maxLength: 40 }).replace(/_/g, ' ').trim();
  if (!humanized) return 'No indicado';
  return humanized.charAt(0).toUpperCase() + humanized.slice(1);
}

function searchedValueText(payload) {
  for (const key of ['search_term', 'dni_masked', 'test_dni_masked', 'documento_masked']) {
    if (!hasValue(payload, key)) continue;
    const value = sanitizeFreeText(String(payload[key]), { maxLength: 120 });
    if (value) return value;
  }
  return 'No indicado';
}

function accountText(payload) {
  if (hasValue(payload, 'account_label')) {
    const label = sanitizeFreeText(String(payload.account_label), { maxLength: 120 });
    if (label) return label;
  }
  if (typeof payload.account_id === 'number' && Number.isInteger(payload.account_id)) {
    return `Cuenta #${payload.account_id}`;
  }
  return 'No indicada';
}

function consultationResultText(payload) {
  if (hasValue(payload, 'result')) {
    const result = sanitizeFreeText(String(payload.result), { maxLength: 300 });
    if (result) return result;
  }
  const status = rawQueryStatus(payload);
  if (status === 'no_results') return 'El servicio no encontró información para el dato consultado.';
  if (status === 'failed') return 'No se entregaron resultados.';
  return 'Sin resumen de resultado.';
}

function consultationReasonText(payload) {
  if (hasValue(payload, 'reason')) {
    const reason = sanitizeFreeText(String(payload.reason), { maxLength: 360 });
    if (reason) return reason;
  }
  const status = rawQueryStatus(payload);
  if (status === 'completed') return 'No aplica (consulta completada correctamente).';
  if (status === 'no_results') {
    return 'El servicio respondió correctamente, pero no encontró información para el dato consultado.';
  }
  if (status === 'failed') return 'No se pudo completar la consulta.';
  return 'No especificado.';
}

function freeSearchText(payload) {
  const consumedKnown = typeof payload.free_search_consumed === 'boolean';
  const remaining = Number.isInteger(payload.free_search_remaining) ? payload.free_search_remaining : null;
  const limit = Number.isInteger(payload.free_search_limit) ? payload.free_search_limit : null;
  if (!consumedKnown && remaining === null && limit === null) return null;
  let text = consumedKnown
    ? payload.free_search_consumed
      ? 'consumida'
      : 'no consumida'
    : 'sin dato de consumo';
  if (remaining !== null && limit !== null) text += ` · restan ${remaining} de ${limit}`;
  else if (remaining !== null) text += ` · restan ${remaining}`;
  else if (limit !== null) text += ` · límite ${limit}`;
  return text;
}

function consultationResultLines(payload) {
  const items = Array.isArray(payload.result_fields) ? payload.result_fields : [];
  const lines = [];
  let shown = 0;
  for (const item of items) {
    if (!isPlainObject(item)) continue;
    if (typeof item.label !== 'string' || typeof item.value !== 'string') continue;
    const label = sanitizeFreeText(item.label, { maxLength: 60 }) || 'Dato';
    const value = sanitizeFreeText(item.value, { maxLength: 240 });
    if (!value) continue;
    lines.push(`• ${label}: ${value}`);
    shown += 1;
    if (shown >= MAX_RENDERED_RESULT_FIELDS) break;
  }
  if (items.length > shown && shown > 0) {
    lines.push(`… y ${items.length - shown} campo(s) más.`);
  }
  return lines;
}

/**
 * Detailed, friendly report for CONSULTATION alerts. It always shows the
 * query type, searched value, real result (summary + returned fields),
 * status, reason, friendly service label, account and date/time; the real
 * bot username and provider are never rendered.
 */
function buildConsultationMessage({ eventId, title, payload, eventTime }) {
  const peruTime = formatPeruDateTime(eventTime);
  const ref = truncateText(toSingleLine(String(eventId ?? '')), 100);
  const reasonText = consultationReasonText(payload);
  const detailText = hasValue(payload, 'detail')
    ? sanitizeFreeText(String(payload.detail), { maxLength: 300 })
    : '';
  const detailLines = detailText && detailText !== reasonText ? [`Detalle: ${detailText}`] : [];

  const lines = [
    `🛎️ *ALERTA ADMIN — ${title}*`,
    'Código: CONSULTATION',
    `Ref: ${ref}`,
    '',
    `📅 Fecha y hora: ${peruTime} (hora Perú)`,
    '',
    '🔎 *Datos de la consulta*',
    `Tipo de consulta: ${queryTypeLabel(payload)}`,
    `Dato buscado: ${searchedValueText(payload)}`,
    `Estado: ${queryStatusLabel(payload)}`,
    `Resultado: ${consultationResultText(payload)}`,
    `Motivo: ${reasonText}`,
    ...detailLines,
    `Servicio: ${friendlyServiceLabel(payload.query_type)}`,
    `Cuenta: ${accountText(payload)}`,
  ];

  const resultLines = consultationResultLines(payload);
  lines.push('', '📄 *Resultado real (datos devueltos)*');
  if (resultLines.length > 0) lines.push(...resultLines);
  else lines.push('Sin datos devueltos.');

  const requester = [];
  if (hasValue(payload, 'user_id')) {
    requester.push(`Usuario: ${sanitizeFreeText(String(payload.user_id), { maxLength: 64 })}`);
  }
  if (hasValue(payload, 'user_email')) {
    requester.push(`Email: ${sanitizeEmailForRender(payload.user_email)}`);
  }
  if (requester.length > 0) lines.push('', '👤 *Solicitante*', ...requester);

  const metadata = [];
  if (typeof payload.duration_ms === 'number' && Number.isFinite(payload.duration_ms)) {
    metadata.push(`⏱️ Duración: ${payload.duration_ms} ms`);
  }
  const freeSearch = freeSearchText(payload);
  if (freeSearch) metadata.push(`🎟️ Cuota gratuita: ${freeSearch}`);
  if (hasValue(payload, 'operation_id')) {
    metadata.push(`🧾 ID de operación: ${sanitizeIdentifierForRender(payload.operation_id, 100)}`);
  }
  if (hasValue(payload, 'error_code')) {
    metadata.push(`⚠️ Código de error: ${sanitizeFreeText(String(payload.error_code), { maxLength: 64 })}`);
  }
  if (metadata.length > 0) lines.push('', ...metadata);

  return truncateText(lines.join('\n'), MAX_MESSAGE_LENGTH);
}

/**
 * Build the WhatsApp message for a validated alert.
 * @param {{eventId: string, event: string, payload: Record<string, any>, occurredAt?: Date|string|number}} alert
 * @returns {string}
 */
export function formatAlertMessage({ eventId, event, payload, occurredAt } = {}) {
  if (typeof event !== 'string' || !EVENT_CODES.includes(event)) {
    throw new Error('Unsupported alert event');
  }
  if (!isPlainObject(payload)) throw new TypeError('payload must be a plain object');
  const title = EVENT_TITLES[event];
  const eventTime = occurredAt === undefined || occurredAt === null ? new Date() : occurredAt;
  if (event === 'CONSULTATION') {
    return buildConsultationMessage({ eventId, title, payload, eventTime });
  }
  const peruTime = formatPeruDateTime(eventTime);
  // event_id is already constrained to [A-Za-z0-9:_-]{8,100}; keep digits intact
  // so correlation references such as evt_12345678 are not mangled.
  const ref = truncateText(toSingleLine(String(eventId ?? '')), 100);

  const used = new Set();
  const fieldLines = [];
  const addLine = (label, value) => {
    if (value === undefined || value === null) return;
    const text = truncateText(String(value), 500);
    if (!text.trim()) return;
    fieldLines.push(`${label}: ${text}`);
  };

  const items = TEMPLATES[event];
  for (const item of items) {
    for (const key of item.keys) used.add(key);
    for (const key of item.consumes ?? []) used.add(key);
    const key = item.keys.find((k) => hasValue(payload, k));
    if (!key) continue;
    addLine(item.label, renderValue(key, payload[key], payload));
  }

  // Append any other provided safe field so nothing allowed is silently lost
  // (notably reason/result on events whose template did not list them).
  for (const key of FALLBACK_ORDER) {
    if (used.has(key) || !hasValue(payload, key)) continue;
    used.add(key);
    addLine(DEFAULT_LABELS[key] ?? key, renderValue(key, payload[key], payload));
  }

  const lines = [
    `🚨 *ALERTA ADMIN — ${title}*`,
    `Código: ${event}`,
    `Fecha: ${peruTime} (hora Perú)`,
    `Ref: ${ref}`,
  ];
  const body = [];
  const note = EVENT_NOTES[event];
  if (note) body.push(note);
  body.push(...fieldLines);
  if (body.length > 0) lines.push('', ...body);

  return truncateText(lines.join('\n'), MAX_MESSAGE_LENGTH);
}
