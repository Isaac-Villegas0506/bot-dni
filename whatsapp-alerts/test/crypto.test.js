import test from 'node:test';
import assert from 'node:assert/strict';
import {
  IV_BYTES,
  KEY_BYTES,
  SecretCryptoError,
  decryptString,
  deriveEncryptionKey,
  encryptString,
  isBase64Encoded32ByteKey,
} from '../src/crypto.js';

const SECRET_B64 = Buffer.from('0123456789abcdef0123456789abcdef', 'utf8').toString('base64');
const OTHER_B64 = Buffer.from('fedcba9876543210fedcba9876543210', 'utf8').toString('base64');
const PASS_PHRASE = 'una frase larga y aleatoria para derivar la clave 2026!';

function tamperPart(envelope, partIndex, replacement = 'A') {
  const parts = envelope.split('.');
  const current = parts[partIndex];
  parts[partIndex] = (current[0] === replacement ? 'B' : replacement) + current.slice(1);
  return parts.join('.');
}

test('deriveEncryptionKey is deterministic, 32 bytes, and accepts 32-byte base64 or passphrases', () => {
  const a = deriveEncryptionKey(SECRET_B64);
  const b = deriveEncryptionKey(SECRET_B64);
  assert.equal(a.length, KEY_BYTES);
  assert.ok(Buffer.isBuffer(a));
  assert.deepEqual(a, b);
  assert.ok(isBase64Encoded32ByteKey(SECRET_B64));

  const fromPassphrase = deriveEncryptionKey(PASS_PHRASE);
  assert.equal(fromPassphrase.length, KEY_BYTES);
  assert.notDeepEqual(a, fromPassphrase);
  // Different secrets always produce different keys.
  assert.notDeepEqual(deriveEncryptionKey(OTHER_B64), a);
  // The output is a derived key, not the raw secret bytes.
  assert.notEqual(a.toString('utf8'), SECRET_B64);
});

test('deriveEncryptionKey rejects short or missing secrets', () => {
  assert.throws(() => deriveEncryptionKey('short'), /at least 32/);
  assert.throws(() => deriveEncryptionKey('x'.repeat(31)), /at least 32/);
  assert.throws(() => deriveEncryptionKey(undefined), /at least 32/);
  assert.throws(() => deriveEncryptionKey(42), /at least 32/);
});

test('AES-256-GCM roundtrip with AAD and UTF-8 plaintext', () => {
  const key = deriveEncryptionKey(SECRET_B64);
  const plaintext = JSON.stringify({ nombre: 'José Ñoño', emoji: '🔐', accented: 'contraseña' });
  const envelope = encryptString(plaintext, key, 'wa_alerts_auth_creds:v1:["default"]');
  assert.match(envelope, /^v1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/);
  assert.equal(envelope.split('.').length, 4);
  const parts = envelope.split('.');
  assert.equal(Buffer.from(parts[1], 'base64url').length, IV_BYTES);
  assert.equal(Buffer.from(parts[2], 'base64url').length, 16);
  assert.ok(!envelope.includes('José'));
  assert.ok(!envelope.includes('contraseña'));
  assert.equal(decryptString(envelope, key, 'wa_alerts_auth_creds:v1:["default"]'), plaintext);
});

test('each encryption uses a random IV, so identical plaintext produces different ciphertexts', () => {
  const key = deriveEncryptionKey(SECRET_B64);
  const one = encryptString('same message', key, 'aad');
  const two = encryptString('same message', key, 'aad');
  assert.notEqual(one, two);
  const [v1, iv1, tag1, ct1] = one.split('.');
  const [v2, iv2, tag2, ct2] = two.split('.');
  assert.equal(v1, v2);
  assert.notEqual(iv1, iv2);
  assert.notEqual(tag1, tag2);
  assert.notEqual(ct1, ct2);
  assert.equal(decryptString(one, key, 'aad'), 'same message');
  assert.equal(decryptString(two, key, 'aad'), 'same message');
});

test('empty plaintext roundtrips', () => {
  const key = deriveEncryptionKey(SECRET_B64);
  const envelope = encryptString('', key, 'empty-aad');
  assert.equal(decryptString(envelope, key, 'empty-aad'), '');
});

test('tampering with ciphertext, tag, IV or version is detected', () => {
  const key = deriveEncryptionKey(SECRET_B64);
  const envelope = encryptString('sensitive session material', key, 'row-aad');
  const variants = [
    tamperPart(envelope, 3), // ciphertext
    tamperPart(envelope, 2), // tag
    tamperPart(envelope, 1), // iv
    envelope.replace(/^v1\./, 'v2.'), // version
    `${envelope}AAAA`, // trailing garbage
    envelope.slice(0, -1), // truncated
  ];
  for (const variant of variants) {
    assert.throws(
      () => decryptString(variant, key, 'row-aad'),
      (error) => error instanceof SecretCryptoError && error.code === 'secret_decryption_failed',
      `variant should fail: ${variant.slice(0, 20)}`,
    );
  }
});

test('wrong key or wrong AAD fails authentication (no plaintext fallback)', () => {
  const key = deriveEncryptionKey(SECRET_B64);
  const wrongKey = deriveEncryptionKey(OTHER_B64);
  const envelope = encryptString('top secret', key, 'wa_alerts_auth_creds:v1:["default"]');
  assert.throws(
    () => decryptString(envelope, wrongKey, 'wa_alerts_auth_creds:v1:["default"]'),
    (error) => error instanceof SecretCryptoError && !error.message.includes('top secret') && !error.message.includes(envelope),
  );
  assert.throws(
    () => decryptString(envelope, key, 'wa_alerts_auth_creds:v1:["other"]'),
    (error) => error instanceof SecretCryptoError,
  );
  // Moving a ciphertext to another row (different AAD) must not authenticate.
  assert.throws(
    () => decryptString(envelope, key, 'wa_alerts_auth_keys:v1:["session","abc"]'),
    (error) => error instanceof SecretCryptoError,
  );
});

test('malformed envelopes and invalid key/AAD arguments are rejected', () => {
  const key = deriveEncryptionKey(SECRET_B64);
  for (const bad of ['', 'v1', 'v1.aaa.bbb', 'v2.a.b.c', 'v1.a.b.c.d', 'not-an-envelope', null, 42, undefined]) {
    assert.throws(() => decryptString(bad, key, 'aad'), SecretCryptoError);
  }
  assert.throws(() => encryptString('x', Buffer.alloc(31), 'aad'), TypeError);
  assert.throws(() => encryptString('x', key, ''), TypeError);
  assert.throws(() => encryptString('x', key, undefined), TypeError);
  assert.throws(() => encryptString(42, key, 'aad'), TypeError);
  assert.throws(() => decryptString('v1.a.b.c', Buffer.alloc(31), 'aad'), TypeError);
  assert.throws(() => decryptString('v1.a.b.c', key, ''), TypeError);
});

test('ciphertext is base64url without padding and envelope parsing is strict', () => {
  const key = deriveEncryptionKey(SECRET_B64);
  const envelope = encryptString('x'.repeat(200), key, 'aad');
  assert.ok(!envelope.includes('='));
  assert.ok(!envelope.includes('+'));
  assert.ok(!envelope.includes('/'));
  assert.equal(decryptString(envelope, key, 'aad'), 'x'.repeat(200));
});
