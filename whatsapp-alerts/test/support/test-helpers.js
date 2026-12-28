/**
 * Shared test helpers: env/config fixtures, fake transports, wait helpers.
 * No real network, WhatsApp or database connections are made by unit tests.
 */
import { loadConfig } from '../../src/config.js';

// Random-looking, distinct test secrets (never used in production).
export const TEST_TOKEN = 'A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v2W3x4';
export const TEST_ENCRYPTION_KEY = 'MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=';
export const TEST_DATABASE_URL = 'postgresql://wa_test:wa_test@127.0.0.1:5432/wa_alerts_test';
export const TEST_ADMIN_PHONE = '+51 999 888 777';
export const TEST_ADMIN_DIGITS = '51999888777';
export const TEST_SENDER_PHONE = '+63 917 555 0101';
export const TEST_SENDER_DIGITS = '639175550101';

export function testEnv(overrides = {}) {
  return {
    NODE_ENV: 'test',
    ADMIN_PHONE: TEST_ADMIN_PHONE,
    SENDER_PHONE: TEST_SENDER_PHONE,
    ALERTS_TOKEN: TEST_TOKEN,
    SESSION_ENCRYPTION_KEY: TEST_ENCRYPTION_KEY,
    DATABASE_URL: TEST_DATABASE_URL,
    ALERTS_ENABLED: 'true',
    WA_DRY_RUN: 'true',
    ...overrides,
  };
}

export function testConfig(overrides = {}) {
  return loadConfig(testEnv(overrides));
}

/**
 * Fake transport for AlertQueue tests. `ready` may be a boolean or a sync
 * predicate; `handler` may throw or return a result.
 */
export function createFakeTransport({ ready = true, handler } = {}) {
  const transport = {
    ready,
    handler,
    sent: [],
    calls: 0,
    isReadyForSending() {
      return typeof transport.ready === 'function' ? Boolean(transport.ready()) : Boolean(transport.ready);
    },
    async sendToAdmin(message, row) {
      transport.calls += 1;
      transport.sent.push({ message, eventId: row?.eventId, at: Date.now() });
      if (transport.handler) return transport.handler(message, row, transport);
      return { skipped: false, messageId: `msg-${transport.calls}` };
    },
  };
  return transport;
}

export async function waitFor(predicate, { timeout = 3000, interval = 5, label = 'condition' } = {}) {
  const started = Date.now();
  for (;;) {
    if (await predicate()) return;
    if (Date.now() - started > timeout) throw new Error(`Timed out waiting for ${label}`);
    await new Promise((resolve) => setTimeout(resolve, interval));
  }
}

export function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
