/**
 * Text-sanitising helpers used before anything is stored, logged or sent to
 * WhatsApp. They are a defence-in-depth layer on top of the strict payload
 * schema in notifications.js; the backend must still send summary fields only.
 */

// C0/C1 controls, zero-width characters, bidi overrides/isolates, BOM and
// other invisible format characters. Newlines become spaces (single line).
const INVISIBLE_RE =
  /[\u0000-\u001F\u007F-\u009F\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF]/g;
const SECRET_KV_RE =
  /\b(password|passwd|passphrase|contrasena|contrasenia|clave|token|access[_-]?token|refresh[_-]?token|id[_-]?token|authorization|auth|otp|totp|codigo[_-]?otp|codigo|secret|client[_-]?secret|api[_-]?key|apikey|session(?:[_-]?id)?|cookie|jwt|bearer|pin)\b\s*[:=]\s*("[^"]*"|'[^']*'|[^\s,;]+)/gi;
const BEARER_RE = /\bBearer\s+[A-Za-z0-9._~+/=-]{6,}/gi;
const JWT_RE = /\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b/g;
const OTP_PHRASE_RE =
  /\b(?:otp|c[oó]digo(?:\s+de)?\s+(?:verificaci[oó]n|seguridad)|c[oó]digo\s+otp)\b[\s:#-]*\d{4,10}\b/gi;
const PREFIXED_KEY_RE =
  /\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{10,}\b|\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bxox[baprs]-[A-Za-z0-9-]{10,}\b/g;
const LONG_HEX_RE = /\b[a-fA-F0-9]{32,}\b/g;

export function isPlainObject(value) {
  if (value === null || typeof value !== 'object') return false;
  if (Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

/**
 * NFKC-normalise (full-width digits become ASCII), collapse all whitespace
 * and invisible/control characters into single spaces and trim.
 */
export function toSingleLine(value) {
  return String(value)
    .normalize('NFKC')
    .replace(INVISIBLE_RE, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

/** Truncate by Unicode code points; adds an ellipsis when something is cut. */
export function truncateText(value, maxLength) {
  const text = String(value);
  const points = Array.from(text);
  if (points.length <= maxLength) return text;
  if (maxLength <= 1) return '…';
  return `${points.slice(0, maxLength - 1).join('')}…`;
}

/** Remove obvious credential material from free text. */
export function redactSecretsInText(value) {
  return String(value)
    .replace(SECRET_KV_RE, (_match, key) => `${key}=[redacted]`)
    .replace(BEARER_RE, 'Bearer [redacted]')
    .replace(JWT_RE, '[redacted-jwt]')
    .replace(OTP_PHRASE_RE, '[redacted-otp]')
    .replace(PREFIXED_KEY_RE, '[redacted]')
    .replace(LONG_HEX_RE, '[redacted]');
}

/**
 * Mask any run of 8+ digits as `72****76` (first two + stars + last two).
 * Covers full DNIs, phone numbers and other long numeric identifiers that
 * might sneak through free-text fields. The backend should never send them.
 */
export function maskDigitRuns(value) {
  return String(value).replace(/\d{8,}/g, (run) => {
    if (run.length <= 4) return run;
    return `${run.slice(0, 2)}${'*'.repeat(run.length - 4)}${run.slice(-2)}`;
  });
}

/**
 * Full cleanup for a free-text value that is going to be stored or rendered:
 * single line, secrets redacted, 8+ digit runs masked. Truncation is applied
 * only when maxLength is given (the renderer applies its own limit).
 */
export function sanitizeFreeText(value, { maxLength } = {}) {
  let text = toSingleLine(value);
  text = redactSecretsInText(text);
  text = maskDigitRuns(text);
  text = text.trim();
  if (typeof maxLength === 'number') text = truncateText(text, maxLength);
  return text;
}

/** Remove common separators and return only decimal digits. */
export function digitsOnly(value) {
  return String(value).normalize('NFKC').replace(/\D+/g, '');
}

/**
 * Build a small, safe error description for logs / last_error. Never includes
 * request data, credentials, QR values, phone numbers or stack traces.
 */
export function sanitizeError(error) {
  if (error === null || error === undefined) return { name: 'UnknownError', message: 'Unknown error' };
  if (typeof error === 'string') {
    return { name: 'Error', message: truncateText(sanitizeFreeText(error), 300) };
  }
  if (typeof error !== 'object') {
    return { name: 'Error', message: truncateText(sanitizeFreeText(String(error)), 300) };
  }
  const name =
    typeof error.name === 'string' && error.name
      ? error.name.slice(0, 60)
      : 'Error';
  const rawMessage =
    typeof error.message === 'string' && error.message ? error.message : String(error);
  const out = {
    name,
    message: truncateText(sanitizeFreeText(rawMessage), 300),
  };
  if (typeof error.code === 'string' || typeof error.code === 'number') {
    out.code = String(error.code).slice(0, 60);
  }
  const statusCode =
    error?.output?.statusCode ?? error?.statusCode ?? error?.status;
  if (typeof statusCode === 'number' && Number.isFinite(statusCode)) {
    out.statusCode = statusCode;
  }
  return out;
}

/** Short one-line error text suitable for the queue's last_error column. */
export function toStoredError(error) {
  const safe = sanitizeError(error);
  const text = safe.code
    ? `${safe.name}${safe.code ? ` (${safe.code})` : ''}: ${safe.message}`
    : `${safe.name}: ${safe.message}`;
  return truncateText(maskDigitRuns(redactSecretsInText(text.replace(INVISIBLE_RE, ' '))), 300);
}
