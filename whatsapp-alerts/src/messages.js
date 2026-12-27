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
});

// Field display order used to append any provided field not explicitly listed
// by the event's template (so reason/result are never dropped).
const FALLBACK_ORDER = [
  'reason', 'result', 'detail', 'user_id', 'user_email', 'dni_masked', 'test_dni_masked', 'documento_masked',
  'search_term', 'query_type', 'plan', 'credits', 'credits_before', 'credits_delta', 'credits_after',
  'credits_added', 'amount', 'currency', 'provider', 'reference', 'operation_id', 'service', 'error_code',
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
  CONSULTATION: [
    f('Usuario', 'user_id'),
    f('Email', 'user_email'),
    f('Término consultado', ['search_term', 'dni_masked']),
    f('Tipo de consulta', 'query_type'),
    f('Proveedor', 'provider'),
    f('Resultado', 'result'),
    f('Duración', 'duration_ms'),
    f('Créditos restantes', 'credits_after'),
    f('ID de operación', 'operation_id'),
  ],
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
    f('Duración', 'duration_hours'),
    f('Motivo', 'reason'),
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

/**
 * Render one field value safely. Numeric formatting is applied only to real
 * numbers; everything else is treated as untrusted text and sanitised.
 */
function renderValue(field, value, payload) {
  if (field === 'user_email') return sanitizeEmailForRender(value);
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
