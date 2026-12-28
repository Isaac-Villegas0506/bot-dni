/**
 * Single source of truth for the alert contract: allowed event codes and the
 * strict payload field allowlist. The backend sends structured summary fields
 * only; ready-made message text is never accepted.
 */

export const EVENT_CODES = Object.freeze([
  'NEW_USER',
  'CONSULTATION',
  'SYSTEM_ERROR',
  'PAYMENT',
  'SUSPICIOUS_LOGIN',
  'CREDIT_CHANGE',
  'SERVER_DOWN',
  'ADMIN_LOGIN',
  'REPEATED_DNI',
  'DNI_PATTERN',
  'TEST_DNI_USED',
  'AUTO_BAN',
  'ADMIN_SECURITY_CHANGE',
  'GEO_BLOCKED',
  'TEST_MESSAGE',
]);

/** Spanish event titles (event code is shown alongside the title). */
export const EVENT_TITLES = Object.freeze({
  NEW_USER: 'Nuevo usuario registrado',
  CONSULTATION: 'Consulta realizada',
  SYSTEM_ERROR: 'Error del sistema',
  PAYMENT: 'Pago recibido',
  SUSPICIOUS_LOGIN: 'Inicio de sesión sospechoso',
  CREDIT_CHANGE: 'Cambio de créditos',
  SERVER_DOWN: 'Servidor no disponible',
  ADMIN_LOGIN: 'Inicio de sesión de administrador',
  REPEATED_DNI: 'DNI repetido detectado',
  DNI_PATTERN: 'Patrón de DNI detectado',
  TEST_DNI_USED: 'DNI de prueba utilizado',
  AUTO_BAN: 'Baneo automático aplicado',
  ADMIN_SECURITY_CHANGE: 'Cambio de seguridad de administrador',
  GEO_BLOCKED: 'Acceso bloqueado por ubicación',
  TEST_MESSAGE: 'Mensaje de prueba',
});

/**
 * Payload field specs. Types:
 *  - text: single-line, control chars stripped, secret patterns redacted,
 *          8+ digit runs masked, truncated to `max`
 *  - email: validated email address (not DNI-masked)
 *  - identifier: string or safe integer, redacted + 8+ digit runs masked
 *  - integer / number: JSON number, finite and within [min, max]
 *  - currency: 3-letter ISO code, uppercased
 *  - masked_dni: already-masked DNI string such as "72****76"
 *  - search_term: string or integer; must not contain a full 8+ digit DNI;
 *                 redacted + 8+ digit runs masked before storage
 *  - boolean: JSON true/false (e.g. free_search_consumed)
 *  - result_fields: array of {label, value} objects returned by the query
 *                 service (summary fields only; DNI/phone-like digits masked)
 * All fields are optional. null or empty values are stored as absent.
 */
export const PAYLOAD_FIELDS = Object.freeze({
  user_id: Object.freeze({ type: 'identifier', max: 64 }),
  user_email: Object.freeze({ type: 'email', max: 254 }),
  plan: Object.freeze({ type: 'text', max: 64 }),
  reason: Object.freeze({ type: 'text', max: 400 }),
  result: Object.freeze({ type: 'text', max: 200 }),
  detail: Object.freeze({ type: 'text', max: 400 }),
  change: Object.freeze({ type: 'text', max: 160 }),
  pattern: Object.freeze({ type: 'text', max: 120 }),
  pattern_types: Object.freeze({ type: 'text', max: 200 }),
  query_type: Object.freeze({ type: 'text', max: 60 }),
  // Friendly label built by the backend (e.g. "Consulta por DNI"). Rendered
  // instead of the raw code; bot names are scrubbed at render time.
  query_type_label: Object.freeze({ type: 'text', max: 80 }),
  // completed | no_results | failed (mapped to friendly Spanish in messages.js)
  query_status: Object.freeze({ type: 'text', max: 32 }),
  // Real summary fields returned by the query service, e.g.
  // [{ label: 'DNI', value: '72****76' }]. Never raw_text or file paths.
  result_fields: Object.freeze({ type: 'result_fields', maxItems: 25, labelMax: 80, valueMax: 500 }),
  // Real bot username from the backend. Accepted so the backend contract is
  // not rejected, but NEVER rendered in a WhatsApp message nor used as a
  // fallback: the message shows a friendly service label derived from
  // query_type instead.
  bot_username: Object.freeze({ type: 'text', max: 80 }),
  // Friendly Telegram account label (e.g. "Cuenta 1"), shown as "Cuenta".
  account_label: Object.freeze({ type: 'text', max: 120 }),
  account_id: Object.freeze({ type: 'integer', min: 0, max: 2_147_483_647 }),
  free_search_consumed: Object.freeze({ type: 'boolean' }),
  free_search_remaining: Object.freeze({ type: 'integer', min: 0, max: 1_000_000 }),
  free_search_limit: Object.freeze({ type: 'integer', min: 0, max: 1_000_000 }),
  operation_id: Object.freeze({ type: 'identifier', max: 100 }),
  service: Object.freeze({ type: 'text', max: 64 }),
  error_code: Object.freeze({ type: 'text', max: 64 }),
  ip: Object.freeze({ type: 'text', max: 64 }),
  location: Object.freeze({ type: 'text', max: 100 }),
  provider: Object.freeze({ type: 'text', max: 60 }),
  reference: Object.freeze({ type: 'identifier', max: 100 }),
  suspicion: Object.freeze({ type: 'text', max: 160 }),
  attempts: Object.freeze({ type: 'integer', min: 0, max: 1_000_000 }),
  occurrences: Object.freeze({ type: 'integer', min: 0, max: 1_000_000 }),
  count: Object.freeze({ type: 'integer', min: 0, max: 1_000_000 }),
  distinct: Object.freeze({ type: 'integer', min: 0, max: 1_000_000 }),
  threshold: Object.freeze({ type: 'integer', min: 0, max: 1_000_000 }),
  window_minutes: Object.freeze({ type: 'integer', min: 0, max: 525_600 }),
  incident_id: Object.freeze({ type: 'integer', min: 0, max: Number.MAX_SAFE_INTEGER }),
  duration_ms: Object.freeze({ type: 'integer', min: 0, max: 86_400_000 }),
  duration_hours: Object.freeze({ type: 'number', min: 0, max: 100_000 }),
  amount: Object.freeze({ type: 'number', min: 0, max: 1_000_000_000 }),
  currency: Object.freeze({ type: 'currency' }),
  credits: Object.freeze({ type: 'integer', min: -1_000_000_000, max: 1_000_000_000 }),
  credits_before: Object.freeze({ type: 'integer', min: -1_000_000_000, max: 1_000_000_000 }),
  credits_after: Object.freeze({ type: 'integer', min: -1_000_000_000, max: 1_000_000_000 }),
  credits_delta: Object.freeze({ type: 'integer', min: -1_000_000_000, max: 1_000_000_000 }),
  credits_added: Object.freeze({ type: 'integer', min: 0, max: 1_000_000_000 }),
  search_term: Object.freeze({ type: 'search_term', max: 100 }),
  dni_masked: Object.freeze({ type: 'masked_dni', max: 12 }),
  test_dni_masked: Object.freeze({ type: 'masked_dni', max: 12 }),
  documento_masked: Object.freeze({ type: 'masked_dni', max: 12 }),
});

/**
 * Accepted aliases. Canonical fields take precedence when both are supplied.
 * `where` is an alias of `service` (used by SYSTEM_ERROR from the backend).
 */
export const PAYLOAD_ALIASES = Object.freeze({
  email: 'user_email',
  admin_email: 'user_email',
  where: 'service',
});

/** Masked-DNI keys are allowed by the recursive key scanner; values are still validated. */
export const MASKED_DNI_FIELDS = Object.freeze(['dni_masked', 'test_dni_masked', 'documento_masked']);
