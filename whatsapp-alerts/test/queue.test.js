import test from 'node:test';
import assert from 'node:assert/strict';
import { NotConnectedError, SenderMismatchError } from '../src/errors.js';
import { AlertQueue, nextFailureOutcome } from '../src/queue.js';
import { MemoryStore } from './support/memory-store.js';
import { createFakeTransport, waitFor } from './support/test-helpers.js';

function createLogger() {
  const logs = [];
  const record = (level) => (fields, message) => logs.push({ level, fields, message });
  return { logs, info: record('info'), warn: record('warn'), error: record('error'), debug: record('debug') };
}

function buildQueue({ store, transport, logger, options = {} }) {
  return new AlertQueue({
    store,
    transport,
    logger,
    // Long poll so the loop does not claim the same row again during the test;
    // stop() wakes it.
    pollIntervalMs: 60_000,
    sendGapMs: 0,
    ...options,
  });
}

test('sender mismatch rolls the claim back: row stays pending without consuming attempts', async () => {
  const store = new MemoryStore();
  const row = store.addPendingNotification({
    eventId: 'consult_defer_0001',
    eventType: 'CONSULTATION',
    message: 'Alerta para el admin',
  });
  const transport = createFakeTransport({
    handler: async () => {
      throw new SenderMismatchError('sender_mismatch');
    },
  });
  const logger = createLogger();
  const queue = buildQueue({ store, transport, logger });

  queue.start();
  await waitFor(() => store.claimCalls >= 1 && row.locked === false, { label: 'deferred claim' });

  assert.equal(transport.calls, 1);
  assert.equal(row.status, 'pending');
  assert.equal(row.attempts, 0);
  assert.equal(row.lastError, null);
  assert.equal(row.locked, false);
  assert.equal(store.notifications.length, 1);

  const deferred = logger.logs.find((entry) => entry.fields?.event === 'alert_send_deferred');
  assert.ok(deferred, 'expected alert_send_deferred log');
  assert.equal(deferred.fields.reason, 'sender_mismatch');
  assert.equal(deferred.fields.event_id, 'consult_defer_0001');

  await queue.stop();
});

test('self-chat block (sender_is_admin) is also deferred, never marked failed or sent', async () => {
  const store = new MemoryStore();
  const row = store.addPendingNotification({ eventId: 'consult_defer_0002' });
  const transport = createFakeTransport({
    handler: async () => {
      throw new SenderMismatchError('sender_is_admin');
    },
  });
  const logger = createLogger();
  const queue = buildQueue({ store, transport, logger });

  queue.start();
  await waitFor(() => store.claimCalls >= 1 && row.locked === false, { label: 'deferred self-chat claim' });

  assert.equal(row.status, 'pending');
  assert.equal(row.attempts, 0);
  assert.equal(row.lastError, null);
  const deferred = logger.logs.find((entry) => entry.fields?.event === 'alert_send_deferred');
  assert.equal(deferred?.fields?.reason, 'sender_is_admin');

  await queue.stop();
});

test('disconnection while sending rolls back without consuming attempts', async () => {
  const store = new MemoryStore();
  const row = store.addPendingNotification({ eventId: 'consult_defer_0003' });
  const transport = createFakeTransport({
    handler: async () => {
      throw new NotConnectedError();
    },
  });
  const logger = createLogger();
  const queue = buildQueue({ store, transport, logger });

  queue.start();
  await waitFor(() => store.claimCalls >= 1 && row.locked === false, { label: 'deferred disconnect claim' });

  assert.equal(row.status, 'pending');
  assert.equal(row.attempts, 0);
  assert.equal(row.lastError, null);
  const deferred = logger.logs.find((entry) => entry.fields?.event === 'alert_send_deferred');
  assert.equal(deferred?.fields?.reason, 'not_connected');

  await queue.stop();
});

test('a successful send marks the row sent with the message handed to WhatsApp', async () => {
  const store = new MemoryStore();
  const row = store.addPendingNotification({
    eventId: 'consult_sent_0001',
    eventType: 'CONSULTATION',
    message: 'Alerta detallada',
  });
  const transport = createFakeTransport({ handler: async () => ({ skipped: false, messageId: 'm-1' }) });
  const logger = createLogger();
  const queue = buildQueue({ store, transport, logger });

  queue.start();
  await waitFor(() => row.status === 'sent', { label: 'row marked sent' });

  assert.equal(row.attempts, 1);
  assert.equal(row.lastError, null);
  assert.equal(transport.sent[0].message, 'Alerta detallada');
  assert.equal(transport.sent[0].eventId, 'consult_sent_0001');
  assert.ok(logger.logs.some((entry) => entry.fields?.event === 'alert_sent'));

  await queue.stop();
});

test('dry-run skipped result marks the row skipped without a WhatsApp send', async () => {
  const store = new MemoryStore();
  const row = store.addPendingNotification({ eventId: 'consult_dry_0001' });
  const transport = createFakeTransport({ handler: async () => ({ skipped: true, reason: 'dry_run' }) });
  const queue = buildQueue({ store, transport, logger: createLogger() });

  queue.start();
  await waitFor(() => row.status === 'skipped', { label: 'row marked skipped' });

  assert.equal(row.lastError, 'dry_run');
  assert.equal(row.attempts, 0);

  await queue.stop();
});

test('a generic send failure consumes an attempt, stores a safe error and retries with backoff', async () => {
  const store = new MemoryStore();
  const row = store.addPendingNotification({ eventId: 'consult_fail_0001' });
  const transport = createFakeTransport({
    handler: async () => {
      throw new Error('socket write failed for 51928669585 token=secret123');
    },
  });
  const logger = createLogger();
  const queue = buildQueue({ store, transport, logger });

  queue.start();
  await waitFor(() => row.attempts === 1 && row.locked === false, { label: 'failure recorded' });

  assert.equal(row.status, 'pending');
  assert.equal(row.attempts, 1);
  assert.ok(row.lastError.includes('temporary') === false);
  assert.ok(row.lastError.includes('socket write failed'));
  assert.ok(!row.lastError.includes('51928669585'), 'stored error must mask the phone');
  assert.ok(!row.lastError.includes('secret123'), 'stored error must not store secrets');
  assert.ok(row.nextAttemptAt.getTime() > Date.now() - 1000);
  const failedLog = logger.logs.find((entry) => entry.fields?.event === 'alert_send_failed');
  assert.equal(failedLog?.fields?.final, false);
  assert.equal(failedLog?.fields?.attempts, 1);

  await queue.stop();
});

test('queue does not claim rows while the transport reports it is not ready', async () => {
  const store = new MemoryStore();
  const row = store.addPendingNotification({ eventId: 'consult_notready_0001' });
  const transport = createFakeTransport({ ready: false });
  const queue = buildQueue({ store, transport, logger: createLogger() });

  queue.start();
  await new Promise((resolve) => setTimeout(resolve, 30));
  assert.equal(store.claimCalls, 0);
  assert.equal(row.status, 'pending');
  assert.equal(row.locked, false);

  await queue.stop();
});

test('nextFailureOutcome marks the row failed once maxAttempts is reached', () => {
  const pending = nextFailureOutcome({ attempts: 0, maxAttempts: 3, baseMs: 1000, now: 100 });
  assert.equal(pending.status, 'pending');
  assert.equal(pending.attempts, 1);
  assert.equal(pending.nextAttemptAt.getTime(), 1100);

  const capped = nextFailureOutcome({ attempts: 10, maxAttempts: 3, baseMs: 1000, maxMs: 5000, now: 100 });
  assert.equal(capped.status, 'failed');
  assert.equal(capped.attempts, 11);
  assert.equal(capped.nextAttemptAt, null);
});
