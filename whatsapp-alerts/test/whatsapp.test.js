import test from 'node:test';
import assert from 'node:assert/strict';
import { maskPhone } from '../src/auth.js';
import { SenderMismatchError } from '../src/errors.js';
import { WhatsAppManager, phoneDigitsFromJid } from '../src/whatsapp.js';
import {
  TEST_ADMIN_DIGITS,
  TEST_SENDER_DIGITS,
  delay,
  waitFor,
} from './support/test-helpers.js';

const ADMIN_JID = `${TEST_ADMIN_DIGITS}@s.whatsapp.net`;

function createAuthState({ me } = {}) {
  const auth = {
    state: { creds: me ? { me } : {} },
    saved: 0,
    cleared: 0,
    flushed: 0,
    disposed: 0,
    async saveCreds() {
      auth.saved += 1;
    },
    async clear() {
      auth.cleared += 1;
      auth.state = { creds: {} };
    },
    async flush() {
      auth.flushed += 1;
    },
    dispose() {
      auth.disposed += 1;
    },
  };
  return auth;
}

function createFakeSocket({ user } = {}) {
  const listeners = new Map();
  const sent = [];
  const state = { sendError: null, response: undefined };
  const sock = {
    user,
    sent,
    state,
    closed: false,
    ev: {
      on(event, fn) {
        const list = listeners.get(event) ?? [];
        list.push(fn);
        listeners.set(event, list);
      },
      off(event, fn) {
        listeners.set(event, (listeners.get(event) ?? []).filter((item) => item !== fn));
      },
    },
    emit(event, payload) {
      for (const fn of [...(listeners.get(event) ?? [])]) fn(payload);
    },
    listenerCount(event) {
      return (listeners.get(event) ?? []).length;
    },
    async sendMessage(jid, content) {
      sent.push({ jid, content });
      if (state.sendError) throw state.sendError;
      if (state.response !== undefined) return state.response;
      return { key: { id: `MSG-${sent.length}`, remoteJid: jid, fromMe: true } };
    },
    async end() {
      sock.closed = true;
    },
  };
  return sock;
}

function createLogger() {
  const logs = [];
  const record = (level) => (fields, message) => logs.push({ level, fields, message });
  return {
    logs,
    info: record('info'),
    warn: record('warn'),
    error: record('error'),
    debug: record('debug'),
  };
}

/**
 * Boot a manager with an injected auth state + socket and simulate a
 * successful connection open. No network, no Baileys, no timers firing.
 */
async function connectManager({
  socketUserId,
  authMeId,
  adminPhone = TEST_ADMIN_DIGITS,
  senderPhone = TEST_SENDER_DIGITS,
  dryRun = false,
} = {}) {
  const auth = createAuthState({ me: authMeId ? { id: authMeId } : undefined });
  const sock = createFakeSocket({ user: socketUserId ? { id: socketUserId } : undefined });
  const logger = createLogger();
  const manager = new WhatsAppManager({
    adminPhone,
    senderPhone,
    authStateFactory: async () => auth,
    logger,
    dryRun,
    makeSocket: () => sock,
    // Keep reconnect timers far in the future so tests only see scheduling.
    reconnectBaseMs: 60_000,
    reconnectMaxMs: 120_000,
    now: () => Date.parse('2026-12-27T22:08:49-05:00'),
  });
  await manager.start();
  sock.emit('connection.update', { connection: 'open' });
  return { manager, sock, auth, logger };
}

function assertBlocked(error, reason) {
  assert.ok(error instanceof SenderMismatchError, `expected SenderMismatchError, got ${error?.name}`);
  assert.equal(error.reason, reason);
  assert.equal(error.code, `whatsapp_${reason}`);
  return true;
}

test('constructor validates both phones and rejects sender == admin (self-chat)', () => {
  assert.throws(
    () => new WhatsAppManager({ adminPhone: 'bad', senderPhone: TEST_SENDER_DIGITS, dryRun: true }),
    /normalized admin phone/,
  );
  assert.throws(
    () => new WhatsAppManager({ adminPhone: TEST_ADMIN_DIGITS, dryRun: true }),
    /normalized sender phone/,
  );
  assert.throws(
    () => new WhatsAppManager({ adminPhone: TEST_ADMIN_DIGITS, senderPhone: '123', dryRun: true }),
    /normalized sender phone/,
  );
  assert.throws(
    () =>
      new WhatsAppManager({
        adminPhone: TEST_ADMIN_DIGITS,
        senderPhone: TEST_ADMIN_DIGITS,
        dryRun: true,
      }),
    /must differ from adminPhone/,
  );
});

test('phoneDigitsFromJid strips device suffixes and rejects LIDs, groups and broadcasts', () => {
  assert.equal(phoneDigitsFromJid('51928669585:12@s.whatsapp.net'), '51928669585');
  assert.equal(phoneDigitsFromJid('639550180340@s.whatsapp.net'), '639550180340');
  assert.equal(phoneDigitsFromJid('639550180340'), '639550180340');
  assert.equal(phoneDigitsFromJid('51928669585@c.us'), '51928669585');
  assert.equal(phoneDigitsFromJid('123456789012345@lid'), null);
  assert.equal(phoneDigitsFromJid('123456789012345:4@lid'), null);
  assert.equal(phoneDigitsFromJid('120363000000000@g.us'), null);
  assert.equal(phoneDigitsFromJid('12345@broadcast'), null);
  assert.equal(phoneDigitsFromJid('abc@s.whatsapp.net'), null);
  assert.equal(phoneDigitsFromJid(null), null);
  assert.equal(phoneDigitsFromJid(undefined), null);
  assert.equal(phoneDigitsFromJid(''), null);
});

test('dry-run mode never sends and reports no sender block (nothing is really linked)', async () => {
  const manager = new WhatsAppManager({
    adminPhone: TEST_ADMIN_DIGITS,
    senderPhone: TEST_SENDER_DIGITS,
    dryRun: true,
  });
  await manager.start();
  assert.equal(manager.state, 'dry_run');
  assert.equal(manager.isReadyForSending(), true);
  assert.deepEqual(await manager.sendToAdmin('hola'), { skipped: true, reason: 'dry_run' });
  const status = manager.getStatus();
  assert.equal(status.send_blocked_reason, null);
  assert.equal(status.sender_matches, null);
  assert.equal(status.own_phone_masked, null);
  assert.equal(status.expected_sender_masked, maskPhone(TEST_SENDER_DIGITS));
  await manager.stop();
});

test('linked session equal to SENDER_PHONE is ready and sends only to the fixed admin JID', async () => {
  const { manager, sock, logger } = await connectManager({
    socketUserId: `${TEST_SENDER_DIGITS}:4@s.whatsapp.net`,
  });

  assert.equal(manager.connected, true);
  assert.equal(manager.ownPhone, TEST_SENDER_DIGITS);
  assert.equal(manager.isReadyForSending(), true);
  const status = manager.getStatus();
  assert.equal(status.sender_matches, true);
  assert.equal(status.self_send_blocked, false);
  assert.equal(status.sender_is_admin, false);
  assert.equal(status.send_blocked_reason, null);
  assert.equal(status.own_phone_masked, maskPhone(TEST_SENDER_DIGITS));
  assert.equal(status.expected_sender_masked, maskPhone(TEST_SENDER_DIGITS));

  const result = await manager.sendToAdmin('Alerta de prueba');
  assert.deepEqual(result, { skipped: false, messageId: 'MSG-1' });
  assert.equal(sock.sent.length, 1);
  assert.equal(sock.sent[0].jid, ADMIN_JID);
  assert.equal(sock.sent[0].content.text, 'Alerta de prueba');

  // There is no recipient parameter: extra arguments cannot redirect the send.
  assert.equal(manager.sendToAdmin.length, 1);
  await manager.sendToAdmin('Segunda alerta', 'otro@s.whatsapp.net');
  assert.equal(sock.sent[1].jid, ADMIN_JID);

  // Only connection.update and creds.update listeners are ever registered.
  assert.equal(sock.listenerCount('connection.update'), 1);
  assert.equal(sock.listenerCount('creds.update'), 1);
  assert.equal(sock.listenerCount('messages.upsert'), 0);

  // Logs only contain masked phone numbers, never the full digits.
  const logText = JSON.stringify(logger.logs);
  assert.ok(!logText.includes(TEST_ADMIN_DIGITS));
  assert.ok(!logText.includes(TEST_SENDER_DIGITS));

  await manager.stop();
  assert.equal(sock.closed, true);
  assert.equal(manager.connected, false);
  assert.equal(manager.getStatus().own_phone_masked, null);
});

test('auth creds are used to identify the sender when socket.user is not exposed yet', async () => {
  const { manager } = await connectManager({
    authMeId: `${TEST_SENDER_DIGITS}:7@s.whatsapp.net`,
  });
  assert.equal(manager.ownPhone, TEST_SENDER_DIGITS);
  assert.equal(manager.isReadyForSending(), true);
  await manager.stop();
});

test('linked session equal to ADMIN_PHONE is blocked as self-chat and never sends', async () => {
  const { manager, sock, logger } = await connectManager({
    socketUserId: `${TEST_ADMIN_DIGITS}:1@s.whatsapp.net`,
  });

  assert.equal(manager.ownPhone, TEST_ADMIN_DIGITS);
  assert.equal(manager.isReadyForSending(), false);
  const status = manager.getStatus();
  assert.equal(status.self_send_blocked, true);
  assert.equal(status.sender_is_admin, true);
  assert.equal(status.sender_matches, false);
  assert.equal(status.send_blocked_reason, 'sender_is_admin');
  assert.equal(status.own_phone_masked, maskPhone(TEST_ADMIN_DIGITS));

  const error = await manager.sendToAdmin('No debe salir').then(
    () => {
      assert.fail('sendToAdmin must reject when the session is the admin recipient');
    },
    (err) => err,
  );
  assertBlocked(error, 'sender_is_admin');
  assert.ok(!error.message.includes(TEST_ADMIN_DIGITS));
  assert.ok(!error.message.includes(TEST_SENDER_DIGITS));
  assert.equal(sock.sent.length, 0);

  const blockedLog = logger.logs.find((entry) => entry.fields?.event === 'whatsapp_sender_blocked');
  assert.ok(blockedLog, 'expected a whatsapp_sender_blocked warning');
  assert.equal(blockedLog.fields.reason, 'sender_is_admin');
  assert.equal(blockedLog.fields.linked_sender_masked, maskPhone(TEST_ADMIN_DIGITS));
  assert.equal(blockedLog.fields.expected_sender_masked, maskPhone(TEST_SENDER_DIGITS));

  await manager.stop();
});

test('linked session with a different phone than SENDER_PHONE is blocked and never sends', async () => {
  const { manager, sock } = await connectManager({
    socketUserId: '+63 999 000 1111:2@s.whatsapp.net',
  });

  assert.equal(manager.ownPhone, '639990001111');
  assert.equal(manager.isReadyForSending(), false);
  const status = manager.getStatus();
  assert.equal(status.sender_matches, false);
  assert.equal(status.self_send_blocked, false);
  assert.equal(status.send_blocked_reason, 'sender_mismatch');

  const error = await manager.sendToAdmin('No debe salir').then(
    () => {
      assert.fail('sendToAdmin must reject when the session is not the configured sender');
    },
    (err) => err,
  );
  assertBlocked(error, 'sender_mismatch');
  assert.equal(sock.sent.length, 0);
  await manager.stop();
});

test('a connected session whose phone cannot be determined is blocked as sender_unknown', async () => {
  const { manager, sock } = await connectManager({});

  assert.equal(manager.ownPhone, null);
  assert.equal(manager.isReadyForSending(), false);
  const status = manager.getStatus();
  assert.equal(status.send_blocked_reason, 'sender_unknown');
  assert.equal(status.sender_matches, null);
  assert.equal(status.own_phone_masked, null);

  const error = await manager.sendToAdmin('No debe salir').then(
    () => {
      assert.fail('sendToAdmin must reject when the sender cannot be verified');
    },
    (err) => err,
  );
  assertBlocked(error, 'sender_unknown');
  assert.equal(sock.sent.length, 0);
  await manager.stop();
});

test('status never exposes full phone numbers, JIDs or QR data', async () => {
  const { manager } = await connectManager({
    socketUserId: `${TEST_SENDER_DIGITS}@s.whatsapp.net`,
  });
  const text = JSON.stringify(manager.getStatus());
  assert.ok(!text.includes(TEST_ADMIN_DIGITS));
  assert.ok(!text.includes(TEST_SENDER_DIGITS));
  assert.ok(!text.includes('@s.whatsapp.net'));
  assert.ok(!text.includes('qr_data_url'));
  await manager.stop();
});

test('empty messages and unexpected socket failures are rejected without reporting a send', async () => {
  const { manager, sock } = await connectManager({
    socketUserId: `${TEST_SENDER_DIGITS}@s.whatsapp.net`,
  });

  await assert.rejects(() => manager.sendToAdmin('   '), /empty alert message/);
  await assert.rejects(() => manager.sendToAdmin(''), /empty alert message/);
  await assert.rejects(() => manager.sendToAdmin(undefined), /empty alert message/);
  assert.equal(sock.sent.length, 0);

  sock.state.response = { key: {} };
  await assert.rejects(() => manager.sendToAdmin('sin id'), /did not confirm the send/);

  sock.state.response = undefined;
  sock.state.sendError = new Error('socket write failed for +51928669585');
  await assert.rejects(() => manager.sendToAdmin('falla'), /socket write failed/);

  await manager.stop();
});

test('session-invalid disconnect (401) clears stored auth and blocks sending until re-paired', async () => {
  const { manager, sock, auth, logger } = await connectManager({
    socketUserId: `${TEST_SENDER_DIGITS}@s.whatsapp.net`,
  });
  assert.equal(manager.isReadyForSending(), true);

  sock.emit('connection.update', {
    connection: 'close',
    lastDisconnect: { error: { output: { statusCode: 401 }, message: 'logged out' } },
  });

  await waitFor(() => auth.cleared === 1 && manager.state === 'reconnecting', {
    label: 'auth clear + reconnect scheduling',
  });
  assert.equal(manager.connected, false);
  assert.equal(manager.ownPhone, null);
  assert.equal(manager.isReadyForSending(), false);
  const status = manager.getStatus();
  assert.equal(status.send_blocked_reason, 'not_connected');
  assert.equal(status.own_phone_masked, null);
  assert.equal(status.last_disconnect_code, 401);
  assert.equal(manager.state, 'reconnecting');
  assert.ok(!JSON.stringify(logger.logs).includes(TEST_SENDER_DIGITS));

  await assert.rejects(() => manager.sendToAdmin('mientras cae'), /not connected/i);

  await manager.stop();
});

test('transient disconnect keeps the stored session and schedules a reconnect', async () => {
  const { manager, sock, auth } = await connectManager({
    socketUserId: `${TEST_SENDER_DIGITS}@s.whatsapp.net`,
  });

  sock.emit('connection.update', {
    connection: 'close',
    lastDisconnect: { error: { output: { statusCode: 500 }, message: 'connection lost' } },
  });

  await waitFor(() => manager.state === 'reconnecting', { label: 'reconnecting state' });
  await delay(5);
  assert.equal(auth.cleared, 0);
  assert.equal(manager.connected, false);
  assert.equal(manager.ownPhone, null);
  assert.equal(manager.isReadyForSending(), false);
  assert.equal(manager.getStatus().last_disconnect_code, 500);
  assert.equal(manager.sock, null);

  await manager.stop();
  assert.equal(manager.reconnectTimer, null);
});
