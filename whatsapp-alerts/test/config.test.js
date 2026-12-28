import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadConfig } from '../src/config.js';
import { ConfigError } from '../src/errors.js';
import {
  TEST_ADMIN_DIGITS,
  TEST_ADMIN_PHONE,
  TEST_ENCRYPTION_KEY,
  TEST_SENDER_DIGITS,
  TEST_SENDER_PHONE,
  TEST_TOKEN,
  testEnv,
} from './support/test-helpers.js';

function configError(env) {
  try {
    loadConfig(env);
  } catch (error) {
    assert.ok(error instanceof ConfigError, `expected ConfigError, got ${error?.name}`);
    return error;
  }
  assert.fail('expected loadConfig to throw');
}

test('loadConfig accepts a complete environment and normalizes safe values', () => {
  const config = loadConfig({
    ...testEnv({ WA_DRY_RUN: 'false', ALERTS_ENABLED: 'false', PORT: '10000', NODE_ENV: 'production' }),
    ADMIN_PHONE: '+51 (999) 888-777',
  });
  assert.equal(config.serviceName, 'whatsapp-alerts');
  assert.equal(config.adminPhone, TEST_ADMIN_DIGITS);
  assert.equal(config.adminJid, `${TEST_ADMIN_DIGITS}@s.whatsapp.net`);
  assert.equal(config.senderPhone, TEST_SENDER_DIGITS);
  assert.equal(config.senderJid, `${TEST_SENDER_DIGITS}@s.whatsapp.net`);
  assert.equal(config.alertsToken, TEST_TOKEN);
  assert.equal(config.sessionEncryptionKey, TEST_ENCRYPTION_KEY);
  assert.equal(config.alertsEnabled, false);
  assert.equal(config.dryRun, false);
  assert.equal(config.port, 10000);
  assert.equal(config.nodeEnv, 'production');
  assert.ok(Object.isFrozen(config));
});

test('loadConfig applies safe defaults for optional variables', () => {
  const env = testEnv();
  delete env.NODE_ENV;
  delete env.ALERTS_ENABLED;
  delete env.WA_DRY_RUN;
  delete env.PORT;
  const config = loadConfig(env);
  assert.equal(config.nodeEnv, 'development');
  assert.equal(config.alertsEnabled, true);
  assert.equal(config.dryRun, false);
  assert.equal(config.port, 10000);
});

test('all required variables missing are reported together, without values', () => {
  const error = configError({});
  for (const name of ['ALERTS_TOKEN', 'SESSION_ENCRYPTION_KEY', 'DATABASE_URL']) {
    assert.match(error.message, new RegExp(`${name} is required`));
  }
  assert.deepEqual(
    error.problems.map((p) => p.split(' ')[0]).sort(),
    ['ALERTS_TOKEN', 'DATABASE_URL', 'SESSION_ENCRYPTION_KEY'],
  );
});

test('the deployment sender and recipient are the safe defaults when env vars are omitted', () => {
  const config = loadConfig(testEnv({ ADMIN_PHONE: undefined, SENDER_PHONE: undefined }));
  assert.equal(config.adminPhone, '51928669585');
  assert.equal(config.senderPhone, '639550180340');
  assert.notEqual(config.adminPhone, config.senderPhone);
});

test('weak/repetitive/placeholder ALERTS_TOKEN values are rejected without echoing them', () => {
  const weak = 'short-token-123';
  const repetitive = 'A'.repeat(64);
  const placeholder = 'REPLACE_WITH_AT_LEAST_32_RANDOM_CHARACTERS_123456';
  const withSpace = `${'A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6'} with space`;
  for (const value of [weak, repetitive, placeholder, withSpace]) {
    const error = configError(testEnv({ ALERTS_TOKEN: value }));
    assert.match(error.message, /ALERTS_TOKEN/);
    assert.ok(!error.message.includes(value), 'error must not echo the token value');
  }
});

test('weak/repetitive/placeholder SESSION_ENCRYPTION_KEY values are rejected', () => {
  for (const value of ['too-short', 'x'.repeat(64), 'REPLACE_WITH_BASE64_OF_32_RANDOM_BYTES_12345678', ` ${TEST_ENCRYPTION_KEY}`]) {
    const error = configError(testEnv({ SESSION_ENCRYPTION_KEY: value }));
    assert.match(error.message, /SESSION_ENCRYPTION_KEY/);
    assert.ok(!error.message.includes(value.trim()));
  }
});

test('ALERTS_TOKEN and SESSION_ENCRYPTION_KEY must be different secrets', () => {
  const shared = TEST_TOKEN; // valid as both a bearer token and a passphrase (>=32 chars, diverse, no whitespace)
  const error = configError(testEnv({ ALERTS_TOKEN: shared, SESSION_ENCRYPTION_KEY: shared }));
  assert.match(error.message, /must be different secrets/);
  assert.ok(!error.message.includes(shared));
});

test('WA_DRY_RUN is rejected in production but allowed in test/development', () => {
  const error = configError(testEnv({ NODE_ENV: 'production', WA_DRY_RUN: 'true' }));
  assert.match(error.message, /WA_DRY_RUN=true is only allowed outside production/);
  assert.equal(loadConfig(testEnv({ NODE_ENV: 'development', WA_DRY_RUN: 'true' })).dryRun, true);
  assert.equal(loadConfig(testEnv({ NODE_ENV: 'production', WA_DRY_RUN: 'false' })).dryRun, false);
});

test('ALERTS_ENABLED and WA_DRY_RUN parse only true/false/1/0', () => {
  assert.equal(loadConfig(testEnv({ ALERTS_ENABLED: 'TRUE' })).alertsEnabled, true);
  assert.equal(loadConfig(testEnv({ ALERTS_ENABLED: '0' })).alertsEnabled, false);
  assert.equal(loadConfig(testEnv({ ALERTS_ENABLED: '1' })).alertsEnabled, true);
  assert.equal(loadConfig(testEnv({ ALERTS_ENABLED: 'false' })).alertsEnabled, false);
  assert.equal(loadConfig(testEnv({ WA_DRY_RUN: '1' })).dryRun, true);
  for (const value of ['yes', 'enabled', '2', 'maybe']) {
    assert.match(configError(testEnv({ ALERTS_ENABLED: value })).message, /ALERTS_ENABLED must be/);
    assert.match(configError(testEnv({ WA_DRY_RUN: value })).message, /WA_DRY_RUN must be/);
  }
});

test('ADMIN_PHONE must be a full international number and is normalized to digits', () => {
  assert.equal(loadConfig(testEnv({ ADMIN_PHONE: '+51 987 654 321' })).adminPhone, '51987654321');
  assert.equal(loadConfig(testEnv({ ADMIN_PHONE: '51987654321' })).adminPhone, '51987654321');
  assert.equal(loadConfig(testEnv({ ADMIN_PHONE: '+1 (555) 123-4567' })).adminPhone, '15551234567');
  for (const value of ['987654321', '12345', '1234567890123456', 'abc', '+51 987 654 321 ext 5', '++51987654321']) {
    const error = configError(testEnv({ ADMIN_PHONE: value }));
    assert.match(error.message, /ADMIN_PHONE/);
    assert.ok(!error.message.includes(value));
  }
});

test('SENDER_PHONE must be a full international number and is normalized to digits', () => {
  assert.equal(loadConfig(testEnv({ SENDER_PHONE: '+63 917 555 0101' })).senderPhone, '639175550101');
  assert.equal(loadConfig(testEnv({ SENDER_PHONE: '639175550101' })).senderPhone, '639175550101');
  for (const value of ['9175550101', '12345', '1234567890123456', 'abc', '+63 917 555 0101 ext 5']) {
    const error = configError(testEnv({ SENDER_PHONE: value }));
    assert.match(error.message, /SENDER_PHONE/);
    assert.ok(!error.message.includes(value));
  }
});

test('SENDER_PHONE and ADMIN_PHONE must be different (no self-chat)', () => {
  const error = configError(testEnv({ SENDER_PHONE: TEST_ADMIN_PHONE }));
  assert.match(error.message, /ADMIN_PHONE and SENDER_PHONE must be different/);
  assert.ok(!error.message.includes(TEST_ADMIN_PHONE));
  assert.ok(!error.message.includes(TEST_ADMIN_DIGITS));
});

test('.env.example pins the required sender +639550180340 and recipient +51928669585', () => {
  const text = readFileSync(new URL('../.env.example', import.meta.url), 'utf8');
  assert.match(text, /^ADMIN_PHONE=\+51928669585$/m);
  assert.match(text, /^SENDER_PHONE=\+639550180340$/m);
  assert.match(text, /https:\/\/wa\.me\/639550180340/);
  const config = loadConfig(
    testEnv({
      ADMIN_PHONE: '+51928669585',
      SENDER_PHONE: '+639550180340',
    }),
  );
  assert.equal(config.adminPhone, '51928669585');
  assert.equal(config.adminJid, '51928669585@s.whatsapp.net');
  assert.equal(config.senderPhone, '639550180340');
  assert.equal(config.senderJid, '639550180340@s.whatsapp.net');
});

test('DATABASE_URL must be a valid postgres URL and is never echoed', () => {
  for (const value of ['mysql://user:supersecret@host/db', 'not a url', 'postgres:///nohost', 'http://user:supersecret@host/db']) {
    const error = configError(testEnv({ DATABASE_URL: value }));
    assert.match(error.message, /DATABASE_URL/);
    assert.ok(!error.message.includes('supersecret'));
    assert.ok(!error.message.includes(value));
  }
  assert.equal(
    loadConfig(testEnv({ DATABASE_URL: 'postgres://u:p@db.example.com:5432/app?sslmode=require' })).databaseUrl,
    'postgres://u:p@db.example.com:5432/app?sslmode=require',
  );
});

test('NODE_ENV and PORT are validated', () => {
  assert.match(configError(testEnv({ NODE_ENV: 'prod' })).message, /NODE_ENV/);
  for (const value of ['-1', '65536', 'abc', '10.5', '1e3']) {
    assert.match(configError(testEnv({ PORT: value })).message, /PORT/);
  }
  assert.equal(loadConfig(testEnv({ PORT: '0' })).port, 0);
  assert.equal(loadConfig(testEnv({ PORT: '8080' })).port, 8080);
  assert.equal(loadConfig(testEnv({ PORT: ' 10000 ' })).port, 10000);
});

test('configuration errors aggregate multiple problems without leaking secret values', () => {
  const env = testEnv({
    ADMIN_PHONE: 'bad-phone',
    ALERTS_TOKEN: 'short',
    SESSION_ENCRYPTION_KEY: 'short-key',
    DATABASE_URL: 'mysql://u:p@h/db',
    NODE_ENV: 'production',
    WA_DRY_RUN: 'true',
  });
  const error = configError(env);
  assert.match(error.message, /ADMIN_PHONE/);
  assert.match(error.message, /ALERTS_TOKEN/);
  assert.match(error.message, /SESSION_ENCRYPTION_KEY/);
  assert.match(error.message, /DATABASE_URL/);
  assert.match(error.message, /WA_DRY_RUN/);
  for (const secret of ['bad-phone', 'short-key', 'mysql://u:p@h/db', 'short']) {
    assert.ok(!error.message.includes(secret), `error must not contain ${secret}`);
  }
});

test('test fixture admin phone is a placeholder, not a real number', () => {
  assert.equal(TEST_ADMIN_PHONE.replace(/\D/g, ''), TEST_ADMIN_DIGITS);
});
