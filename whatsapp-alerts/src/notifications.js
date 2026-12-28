/**
 * Strict validation / normalisation for POST /notify and the application
 * service that records each alert exactly once (deduplicated by event_id).
 *
 * The service never accepts recipient/destination data, secrets, OTPs,
 * passwords or full DNIs. Unknown events and unknown fields are rejected.
 */
import { HttpError, ServiceUnavailableError } from './errors.js';
import {
  EVENT_CODES,
  EVENT_TITLES,
  MASKED_DNI_FIELDS,
  PAYLOAD_ALIASES,
  PAYLOAD_FIELDS,
} from './events.js';
import {
  digitsOnly,
  isPlainObject,
  maskGroupedDnis,
  maskGroupedPhones,
  maskDigitRuns,
  redactBotNames,
  redactSecretsInText,
  sanitizeFreeText,
  toSingleLine,
  truncateText,
} from './sanitize.js';
import { formatAlertMessage } from './messages.js';

export const MAX_BODY_BYTES = 16 * 1024;
export const MAX_PAYLOAD_BYTES = 8 * 1024;
export const EVENT_ID_RE = /^[A-Za-z0-9:_-]{8,100}$/;
export const ISO_8601_RE =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})$/;
const UUID_RE = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;
const TOP_LEVEL_KEYS = new Set(['event_id', 'event', 'payload', 'occurred_at']);
const REQUIRED_TOP_LEVEL = ['event_id', 'event', 'payload'];
const MAX_SCAN_DEPTH = 12;
const MAX_SCAN_NODES = 2000;

const MASKED_DNI_NORMALIZED = new Set(MASKED_DNI_FIELDS.map(normalizeKey));
const PROTOTYPE_KEYS = new Set(['__proto__', 'constructor', 'prototype', 'proto']);
const DESTINATION_EXACT = new Set([
  'to', 'recipient', 'recipients', 'recipientphone', 'recipientnumber', 'phone', 'phonenumber',
  'telefono', 'telefonos', 'numero', 'numerotelefono', 'number', 'whatsapp', 'waphone', 'wanumber',
  'jid', 'remotejid', 'tojid', 'sendto', 'sendsto', 'deliverto', 'destination', 'destino',
  'destinatario', 'adminphone', 'adminjid', 'adminwhatsapp', 'alertphone', 'notifyto', 'notifyphone',
  'target', 'chatid', 'chatjid', 'chat', 'contact', 'contacto', 'celular', 'movil', 'mobile', 'msisdn',
]);
const DESTINATION_SUBSTRINGS = [
  'phone', 'telefono', 'whatsapp', 'recipient', 'destination', 'destino', 'msisdn', 'jid', 'numero',
];
const SENSITIVE_EXACT = new Set([
  'password', 'passwd', 'pass', 'pwd', 'passphrase', 'contrasena', 'contrasenia', 'clave', 'token',
  'accesstoken', 'refreshtoken', 'idtoken', 'authtoken', 'apitoken', 'csrftoken', 'xsrftoken',
  'authorization', 'auth', 'oauth', 'bearer', 'jwt', 'secret', 'clientsecret', 'secretkey', 'apikey',
  'accesskey', 'privatekey', 'otp', 'totp', 'otpcode', 'otpsecret', 'codigoopt', 'codigootp', 'codigo',
  'code', 'pin', 'pincode', 'atmpin', 'cvv', 'cvc', 'cookie', 'cookies', 'session', 'sessionid',
  'sessionkey', 'credential', 'credentials', 'seed', 'mnemonic', 'recoverycode', 'backupcode',
  'passwordhash', 'hashedpassword', 'salt', 'signature', 'llave', 'llaves', 'claveapi', 'claveprivada',
  'clavesesion',
]);
const SENSITIVE_SUBSTRINGS = [
  'password', 'passwd', 'passphrase', 'contrasena', 'contrasenia', 'secret', 'token', 'apikey',
  'accesskey', 'privatekey', 'authorization', 'cookie', 'session', 'credential', 'otp', 'jwt', 'bearer',
  'recoverycode', 'backupcode',
];
const DNI_SUBSTRINGS = ['dni', 'documento', 'document', 'pasaporte', 'passport'];

/** Lowercase, strip diacritics and separators: "Access-Token" -> "accesstoken". */
function normalizeKey(key) {
  return String(key)
    .normalize('NFKD')
    .toLowerCase()
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]/g, '');
}

function safeKeyForPath(key) {
  const safe = truncateText(toSingleLine(key), 40);
  return safe || '<field>';
}

function hasFullDniValue(value) {
  if (typeof value === 'number') {
    return Number.isInteger(value) && value >= 10_000_000 && value <= 99_999_999;
  }
  if (typeof value !== 'string') return false;
  // Remove separators commonly used to format a DNI ("72 123 456", "72123456").
  const compact = toSingleLine(value).replace(/[\s.-]/g, '');
  return /\d{8,}/.test(compact);
}

/** Recursively reject destination, sensitive, prototype-pollution and full-DNI keys. */
export function assertSafePayloadTree(payload) {
  const stack = [{ value: payload, path: 'payload', depth: 0 }];
  let visited = 0;
  while (stack.length > 0) {
    const { value, path, depth } = stack.pop();
    if (++visited > MAX_SCAN_NODES || depth > MAX_SCAN_DEPTH) {
      throw new HttpError(400, 'invalid_payload', 'Payload is nested too deeply or is too complex.');
    }
    if (Array.isArray(value)) {
      for (let i = value.length - 1; i >= 0; i--) {
        stack.push({ value: value[i], path: `${path}[${i}]`, depth: depth + 1 });
      }
      continue;
    }
    if (!isPlainObject(value)) continue;
    for (const key of Object.keys(value)) {
      const norm = normalizeKey(key);
      const childPath = `${path}.${safeKeyForPath(key)}`;
      if (PROTOTYPE_KEYS.has(key) || PROTOTYPE_KEYS.has(norm)) {
        throw new HttpError(400, 'forbidden_payload_field', 'Payload contains a forbidden field.', [childPath]);
      }
      const isMaskedDniKey = MASKED_DNI_NORMALIZED.has(norm);
      if (DESTINATION_EXACT.has(norm) || DESTINATION_SUBSTRINGS.some((part) => norm.includes(part))) {
        throw new HttpError(
          400,
          'forbidden_payload_field',
          'Payload must not contain recipient or destination fields.',
          [childPath],
        );
      }
      if (
        SENSITIVE_EXACT.has(norm) ||
        (norm.endsWith('auth') && norm !== 'author') ||
        SENSITIVE_SUBSTRINGS.some((part) => norm.includes(part))
      ) {
        throw new HttpError(400, 'forbidden_payload_field', 'Payload contains a forbidden field.', [childPath]);
      }
      if (!isMaskedDniKey && DNI_SUBSTRINGS.some((part) => norm.includes(part))) {
        throw new HttpError(
          400,
          'forbidden_dni_field',
          'Payload must not contain full DNI fields; use masked DNI fields only.',
          [childPath],
        );
      }
      const child = value[key];
      if (norm === 'searchterm' && hasFullDniValue(child)) {
        throw new HttpError(
          400,
          'unmasked_dni',
          'search_term must not contain a full DNI; send a masked value such as 72****76.',
          [childPath],
        );
      }
      if (child !== null && typeof child === 'object') {
        stack.push({ value: child, path: childPath, depth: depth + 1 });
      }
    }
  }
}

function fieldError(code, message, rawKey) {
  return new HttpError(400, code, message, [`payload.${safeKeyForPath(rawKey)}`]);
}

function cleanText(raw, spec, rawKey) {
  const cleaned = toSingleLine(raw);
  if (Array.from(cleaned).length > spec.max) {
    throw fieldError('invalid_payload_field', `Field exceeds the maximum length of ${spec.max} characters.`, rawKey);
  }
  // Redact secrets first so masking/truncation applies to the safe result.
  let out = redactSecretsInText(cleaned);
  out = redactBotNames(out);
  out = maskGroupedPhones(out);
  out = maskDigitRuns(out);
  out = maskGroupedDnis(out).trim();
  out = truncateText(out, spec.max).trim();
  return out || undefined;
}

function normalizeField(canonical, spec, raw, rawKey) {
  if (raw === null || raw === undefined) return undefined;
  switch (spec.type) {
    case 'text': {
      if (typeof raw !== 'string') {
        throw fieldError('invalid_payload_field', 'Field must be a string.', rawKey);
      }
      return cleanText(raw, spec, rawKey);
    }
    case 'email': {
      if (typeof raw !== 'string') {
        throw fieldError('invalid_payload_field', 'Field must be a string.', rawKey);
      }
      const email = toSingleLine(raw);
      if (!email) return undefined;
      if (Array.from(email).length > spec.max) {
        throw fieldError('invalid_payload_field', `Field exceeds the maximum length of ${spec.max} characters.`, rawKey);
      }
      if (!/^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$/.test(email)) {
        throw fieldError('invalid_payload_field', 'Field must be a valid email address.', rawKey);
      }
      return email;
    }
    case 'identifier': {
      let text;
      if (typeof raw === 'string') text = raw;
      else if (typeof raw === 'number' && Number.isSafeInteger(raw)) text = String(raw);
      else throw fieldError('invalid_payload_field', 'Field must be a string or safe integer.', rawKey);
      const cleaned = toSingleLine(text);
      if (!cleaned) return undefined;
      if (Array.from(cleaned).length > spec.max) {
        throw fieldError('invalid_payload_field', `Field exceeds the maximum length of ${spec.max} characters.`, rawKey);
      }
      let out = redactSecretsInText(cleaned).trim();
      // Preserve UUID-shaped identifiers; otherwise mask 8+ digit runs.
      if (!UUID_RE.test(out)) out = maskDigitRuns(out);
      out = truncateText(out, spec.max).trim();
      return out || undefined;
    }
    case 'search_term': {
      let text;
      if (typeof raw === 'string') text = raw;
      else if (typeof raw === 'number' && Number.isSafeInteger(raw)) text = String(raw);
      else throw fieldError('invalid_payload_field', 'Field must be a string or safe integer.', rawKey);
      const cleaned = toSingleLine(text);
      if (!cleaned) return undefined;
      if (Array.from(cleaned).length > spec.max) {
        throw fieldError('invalid_payload_field', `Field exceeds the maximum length of ${spec.max} characters.`, rawKey);
      }
      if (hasFullDniValue(cleaned)) {
        throw fieldError(
          'unmasked_dni',
          'search_term must not contain a full DNI; send a masked value such as 72****76.',
          rawKey,
        );
      }
      let out = redactSecretsInText(cleaned);
      out = maskDigitRuns(out).trim();
      out = truncateText(out, spec.max).trim();
      return out || undefined;
    }
    case 'masked_dni': {
      if (typeof raw !== 'string') {
        throw fieldError('unmasked_dni', 'Masked DNI fields must be strings like 72****76.', rawKey);
      }
      // Accept x/X as mask characters and normalise them to '*'.
      const value = toSingleLine(raw).replace(/[xX]/g, '*');
      if (!value) return undefined;
      if (
        value.length > spec.max ||
        !/^(?=.*\d)(?=.*\*)[0-9*]+$/.test(value) ||
        digitsOnly(value).length === 8 && !value.includes('*')
      ) {
        throw fieldError(
          'unmasked_dni',
          'DNI fields must be masked (e.g. 72****76); full DNIs are not accepted. Send null or omit the field if unknown.',
          rawKey,
        );
      }
      return value;
    }
    case 'integer': {
      if (typeof raw !== 'number' || !Number.isInteger(raw)) {
        throw fieldError('invalid_payload_field', 'Field must be an integer.', rawKey);
      }
      if (raw < spec.min || raw > spec.max) {
        throw fieldError('invalid_payload_field', `Field must be between ${spec.min} and ${spec.max}.`, rawKey);
      }
      return raw;
    }
    case 'number': {
      if (typeof raw !== 'number' || !Number.isFinite(raw)) {
        throw fieldError('invalid_payload_field', 'Field must be a finite number.', rawKey);
      }
      if (raw < spec.min || raw > spec.max) {
        throw fieldError('invalid_payload_field', `Field must be between ${spec.min} and ${spec.max}.`, rawKey);
      }
      return raw;
    }
    case 'currency': {
      if (typeof raw !== 'string') {
        throw fieldError('invalid_payload_field', 'Field must be a 3-letter currency code.', rawKey);
      }
      const code = toSingleLine(raw).toUpperCase();
      if (!code) return undefined;
      if (!/^[A-Z]{3}$/.test(code)) {
        throw fieldError('invalid_payload_field', 'Field must be a 3-letter currency code (e.g. PEN).', rawKey);
      }
      return code;
    }
    case 'boolean': {
      if (typeof raw !== 'boolean') {
        throw fieldError('invalid_payload_field', 'Field must be a boolean.', rawKey);
      }
      return raw;
    }
    case 'result_fields': {
      if (!Array.isArray(raw)) {
        throw fieldError('invalid_payload_field', 'Field must be an array of {label, value} objects.', rawKey);
      }
      if (raw.length > spec.maxItems) {
        throw fieldError(
          'invalid_payload_field',
          `Field must contain at most ${spec.maxItems} result fields.`,
          rawKey,
        );
      }
      const out = [];
      for (let i = 0; i < raw.length; i++) {
        const item = raw[i];
        const itemKey = `${rawKey}[${i}]`;
        if (!isPlainObject(item)) {
          throw fieldError('invalid_payload_field', 'Each result field must be a {label, value} object.', itemKey);
        }
        const keys = Object.keys(item);
        if (
          keys.length !== 2 ||
          !keys.includes('label') ||
          !keys.includes('value') ||
          typeof item.label !== 'string' ||
          typeof item.value !== 'string'
        ) {
          throw fieldError(
            'invalid_payload_field',
            'Each result field must contain only string "label" and "value" properties.',
            itemKey,
          );
        }
        const label = cleanText(item.label, { max: spec.labelMax }, `${itemKey}.label`);
        const value = cleanText(item.value, { max: spec.valueMax }, `${itemKey}.value`);
        if (label && value) out.push({ label, value });
      }
      return out.length > 0 ? out : undefined;
    }
    default:
      throw new Error(`Unsupported payload field type for ${canonical}`);
  }
}

function parseOccurredAt(value) {
  if (value === null || value === undefined) return undefined;
  if (typeof value !== 'string' || !ISO_8601_RE.test(value)) {
    throw new HttpError(
      400,
      'invalid_request',
      'occurred_at must be an ISO-8601 timestamp with timezone, e.g. 2026-12-26T22:08:49-05:00.',
      ['body.occurred_at'],
    );
  }
  const ms = Date.parse(value);
  const year = Number(value.slice(0, 4));
  if (!Number.isFinite(ms) || year < 2000 || year > 2100) {
    throw new HttpError(400, 'invalid_request', 'occurred_at is not a valid timestamp.', ['body.occurred_at']);
  }
  return new Date(ms);
}

/**
 * Validate and normalise a /notify request body.
 * @param {unknown} body parsed JSON
 * @param {{maxPayloadBytes?: number}} [options]
 * @returns {{eventId: string, event: string, payload: Record<string, any>, occurredAt?: Date}}
 */
export function validateNotifyRequest(body, { maxPayloadBytes = MAX_PAYLOAD_BYTES } = {}) {
  if (!isPlainObject(body)) {
    throw new HttpError(400, 'invalid_request', 'Request body must be a JSON object.');
  }
  for (const key of Object.keys(body)) {
    if (PROTOTYPE_KEYS.has(key) || PROTOTYPE_KEYS.has(normalizeKey(key))) {
      throw new HttpError(400, 'invalid_request', 'Request contains a forbidden field.', [`body.${safeKeyForPath(key)}`]);
    }
  }
  const unknownTop = Object.keys(body).filter((key) => !TOP_LEVEL_KEYS.has(key));
  if (unknownTop.length > 0) {
    throw new HttpError(
      400,
      'invalid_request',
      'Unknown top-level field(s) are not allowed.',
      unknownTop.map((key) => `body.${safeKeyForPath(key)}`),
    );
  }
  const missing = REQUIRED_TOP_LEVEL.filter((key) => !Object.prototype.hasOwnProperty.call(body, key));
  if (missing.length > 0) {
    throw new HttpError(400, 'invalid_request', 'Missing required field(s).', missing.map((key) => `body.${key}`));
  }

  if (typeof body.event_id !== 'string' || !EVENT_ID_RE.test(body.event_id)) {
    throw new HttpError(400, 'invalid_request', 'event_id must be a UUID or 8-100 characters of [A-Za-z0-9:_-].', [
      'body.event_id',
    ]);
  }
  if (typeof body.event !== 'string' || !EVENT_CODES.includes(body.event)) {
    throw new HttpError(400, 'invalid_event', 'event is not an allowed alert type.', ['body.event']);
  }
  if (!isPlainObject(body.payload)) {
    throw new HttpError(400, 'invalid_payload', 'payload must be a plain JSON object (not an array or null).', [
      'payload',
    ]);
  }

  let payloadBytes;
  try {
    payloadBytes = Buffer.byteLength(JSON.stringify(body.payload), 'utf8');
  } catch {
    throw new HttpError(400, 'invalid_payload', 'payload is not serialisable as JSON.');
  }
  if (payloadBytes > maxPayloadBytes) {
    throw new HttpError(413, 'payload_too_large', `payload must not exceed ${maxPayloadBytes} bytes.`);
  }

  // Recursive scan runs before the allowlist so nested attempts at setting a
  // destination/sensitive/full-DNI key are explicitly rejected.
  assertSafePayloadTree(body.payload);

  // Group raw fields by canonical name, canonical key first then aliases.
  const groups = new Map();
  for (const [rawKey, rawValue] of Object.entries(body.payload)) {
    const isAlias = Object.prototype.hasOwnProperty.call(PAYLOAD_ALIASES, rawKey);
    const canonical = isAlias ? PAYLOAD_ALIASES[rawKey] : rawKey;
    if (!Object.prototype.hasOwnProperty.call(PAYLOAD_FIELDS, canonical)) {
      throw new HttpError(400, 'invalid_payload', 'Payload field is not allowed.', [
        `payload.${safeKeyForPath(rawKey)}`,
      ]);
    }
    let group = groups.get(canonical);
    if (!group) {
      group = { candidates: [] };
      groups.set(canonical, group);
    }
    group.candidates.push({ rawKey, rawValue, isCanonical: !isAlias });
  }

  const payload = {};
  for (const [canonical, group] of groups) {
    const spec = PAYLOAD_FIELDS[canonical];
    // Canonical field first; aliases in declaration order. The first present
    // (non-null, non-empty after normalisation) value wins.
    group.candidates.sort((a, b) => Number(b.isCanonical) - Number(a.isCanonical));
    for (const candidate of group.candidates) {
      const value = normalizeField(canonical, spec, candidate.rawValue, candidate.rawKey);
      if (value !== undefined) {
        payload[canonical] = value;
        break;
      }
    }
  }

  const occurredAt = parseOccurredAt(body.occurred_at);
  return { eventId: body.event_id, event: body.event, payload, occurredAt };
}

/**
 * Records validated alerts in PostgreSQL (deduplicated by event_id). Actual
 * delivery is handled asynchronously by AlertQueue.
 */
export class NotificationService {
  /**
   * @param {{store: any, alertsEnabled: boolean, now?: () => Date, maxPayloadBytes?: number}} options
   */
  constructor({ store, alertsEnabled, now = () => new Date(), maxPayloadBytes = MAX_PAYLOAD_BYTES }) {
    if (!store) throw new Error('NotificationService requires a store');
    this.store = store;
    this.alertsEnabled = Boolean(alertsEnabled);
    this.now = now;
    this.maxPayloadBytes = maxPayloadBytes;
  }

  /**
   * @param {unknown} body parsed JSON body
   * @returns {Promise<{httpStatus: number, body: object}>}
   */
  async submit(body) {
    const validated = validateNotifyRequest(body, { maxPayloadBytes: this.maxPayloadBytes });
    const occurredAt = validated.occurredAt ?? this.now();
    let message;
    try {
      message = formatAlertMessage({
        eventId: validated.eventId,
        event: validated.event,
        payload: validated.payload,
        occurredAt,
      });
    } catch {
      throw new HttpError(500, 'message_format_failed', 'Could not format the alert message.');
    }

    const status = this.alertsEnabled ? 'pending' : 'skipped';
    const lastError = this.alertsEnabled ? null : 'alerts_disabled';

    let result;
    try {
      result = await this.store.insertNotification({
        eventId: validated.eventId,
        eventType: validated.event,
        payload: validated.payload,
        message,
        status,
        lastError,
        occurredAt,
      });
    } catch (error) {
      throw new ServiceUnavailableError('Database unavailable; the alert was not recorded.', { cause: error });
    }

    if (!result || !result.inserted) {
      const existing = result?.existing ?? {};
      return {
        httpStatus: 200,
        body: {
          ok: true,
          event_id: validated.eventId,
          deduplicated: true,
          status: existing.status ?? null,
          disabled: !this.alertsEnabled || existing.lastError === 'alerts_disabled',
        },
      };
    }

    return {
      httpStatus: 202,
      body: {
        ok: true,
        event_id: validated.eventId,
        deduplicated: false,
        status,
        disabled: !this.alertsEnabled,
      },
    };
  }
}

export { EVENT_CODES, EVENT_TITLES, sanitizeFreeText };
