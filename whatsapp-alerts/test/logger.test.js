import test from 'node:test';
import assert from 'node:assert/strict';
import { createBaileysLogger, createLogger } from '../src/logger.js';
import { maskDigitRuns, redactSecretsInText, sanitizeError, sanitizeFreeText, toStoredError } from '../src/sanitize.js';

function captureLogger(level = 'debug') {
  const lines = [];
  const stream = { write: (line) => { lines.push(line); return true; } };
  const logger = createLogger({ level, stream, now: () => new Date('2026-12-26T22:08:49.000Z') });
  return { logger, lines, records: () => lines.map((line) => JSON.parse(line)) };
}

test('logger writes structured JSON and redacts sensitive fields and long digit runs', () => {
  const { logger, records } = captureLogger();
  logger.info(
    {
      event: 'test',
      token: 'super-secret-token',
      authorization: 'Bearer abcdefghijklmnop',
      password: 'hunter2',
      phone: '+51987654321',
      qr: 'data:image/png;base64,QRDATA',
      sessionEncryptionKey: 'raw-key',
      safe: 'Admin +51987654321 / DNI 72123476',
    },
    'Mensaje con Bearer abcdefghijklmnop y token=xyz',
  );
  assert.equal(records().length, 1);
  const text = JSON.stringify(records()[0]);
  assert.ok(!text.includes('super-secret-token'));
  assert.ok(!text.includes('abcdefghijklmnop'));
  assert.ok(!text.includes('hunter2'));
  assert.ok(!text.includes('QRDATA'));
  assert.ok(!text.includes('raw-key'));
  assert.ok(!text.includes('51987654321'));
  assert.ok(!text.includes('72123476'));
  assert.equal(records()[0].token, '[redacted]');
  assert.equal(records()[0].password, '[redacted]');
  assert.equal(records()[0].phone, '[redacted]');
  assert.equal(records()[0].qr, '[redacted]');
  assert.equal(records()[0].sessionEncryptionKey, '[redacted]');
  assert.ok(records()[0].safe.includes('+51*******21'));
  assert.ok(records()[0].safe.includes('72****76'));
  assert.equal(records()[0].level, 'info');
  assert.equal(records()[0].service, 'whatsapp-alerts');
});

test('logger respects level thresholds and supports child bindings', () => {
  const { logger, records } = captureLogger('warn');
  logger.debug({ event: 'd' }, 'debug');
  logger.info({ event: 'i' }, 'info');
  logger.warn({ event: 'w' }, 'warn');
  logger.error({ event: 'e' }, 'error');
  assert.deepEqual(records().map((r) => r.event), ['w', 'e']);
  const child = logger.child({ component: 'x' });
  child.warn({ event: 'child' }, 'from child');
  const last = records().at(-1);
  assert.equal(last.component, 'x');
  assert.equal(last.event, 'child');
});

test('logger handles errors and circular objects without crashing', () => {
  const { logger, records } = captureLogger();
  const circular = { a: 1 };
  circular.self = circular;
  logger.error({ event: 'boom', error: new Error('DB password=supersecret failed'), circular }, 'failed');
  assert.equal(records().length, 1);
  const text = JSON.stringify(records()[0]);
  assert.ok(!text.includes('supersecret'));
  assert.equal(records()[0].error.name, 'Error');
});

test('Baileys logger adapter suppresses info/debug/trace and sanitises warnings and errors', () => {
  const { logger, records } = captureLogger();
  const adapter = createBaileysLogger(logger);
  assert.equal(adapter.level, 'warn');
  assert.equal(adapter.child({ class: 'baileys' }), adapter);
  adapter.trace({}, 'trace');
  adapter.debug({}, 'debug');
  adapter.info({ me: { id: '51999888777@s.whatsapp.net' } }, 'paired with 51999888777');
  assert.equal(records().length, 0);
  adapter.warn({ err: new Error('connection closed for 51999888777') }, 'connection errored');
  adapter.error({ err: { message: 'token=abcd1234 rejected' } }, 'error');
  assert.equal(records().length, 2);
  const text = JSON.stringify(records());
  assert.ok(!text.includes('51999888777'));
  assert.ok(!text.includes('abcd1234'));
  assert.ok(records()[0].msg.includes('connection errored'));
  assert.equal(records()[0].source, 'baileys');
});

test('sanitize helpers redact secrets, mask digit runs and strip control/bidi characters', () => {
  assert.equal(maskDigitRuns('DNI 72123476 y tel 51987654321'), 'DNI 72****76 y tel 51*******21');
  assert.equal(maskDigitRuns('corto 1234567 y 123456789012'), 'corto 1234567 y 12********12');
  assert.equal(
    redactSecretsInText('password=abc123 token: xyz Bearer abc.def.ghi'),
    'password=[redacted] token=[redacted] Bearer [redacted]',
  );
  assert.ok(redactSecretsInText('api_key=ABCDEF123456').includes('api_key=[redacted]'));
  assert.ok(redactSecretsInText('eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop').includes('[redacted-jwt]'));
  assert.ok(redactSecretsInText('OTP 123456').includes('[redacted-otp]'));
  assert.ok(redactSecretsInText('ghp_abcdefghijklmnopqrstuvwxyz0123456789').includes('[redacted]'));

  const dirty = 'Hola\u0000\u0007 mundo\u202E oculto\u200B\n\n  fin  ';
  const clean = sanitizeFreeText(dirty);
  assert.equal(clean, 'Hola mundo oculto fin');
  assert.equal(/\p{C}/u.test(clean), false);
});

test('sanitizeError / toStoredError return compact safe strings', () => {
  const err = Object.assign(new Error('password=secret123 for 51999888777'), { code: 'E_FAIL', statusCode: 500 });
  const safe = sanitizeError(err);
  assert.equal(safe.name, 'Error');
  assert.equal(safe.code, 'E_FAIL');
  assert.equal(safe.statusCode, 500);
  assert.ok(!safe.message.includes('secret123'));
  assert.ok(!safe.message.includes('51999888777'));
  const stored = toStoredError(err);
  assert.ok(stored.length <= 300);
  assert.ok(!stored.includes('secret123'));
  const baileysError = { output: { statusCode: 401 }, message: 'logged out' };
  assert.equal(sanitizeError(baileysError).statusCode, 401);
  assert.deepEqual(sanitizeError(null), { name: 'UnknownError', message: 'Unknown error' });
});
