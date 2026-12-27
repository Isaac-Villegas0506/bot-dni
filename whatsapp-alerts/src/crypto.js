/**
 * Authenticated encryption for WhatsApp session material stored in PostgreSQL.
 *
 * - AES-256-GCM, random 12-byte IV per value, 16-byte authentication tag.
 * - The encryption key is derived from SESSION_ENCRYPTION_KEY with
 *   HKDF-SHA-256 (domain-separated salt + info). A 32-byte base64 secret is
 *   used as raw IKM; any other >=32-char secret is used as UTF-8 IKM.
 * - Versioned envelope: "v1.<iv>.<tag>.<ciphertext>" (base64url).
 * - Callers pass an AAD string binding the ciphertext to its table/row. A
 *   value copied to another row (or any tampering) fails authentication.
 * - Decryption never falls back to plaintext and never includes ciphertext or
 *   key material in errors.
 */
import { createCipheriv, createDecipheriv, hkdfSync, randomBytes } from 'node:crypto';
import { HttpError } from './errors.js';

export const ENVELOPE_VERSION = 'v1';
export const IV_BYTES = 12;
export const TAG_BYTES = 16;
export const KEY_BYTES = 32;

const HKDF_SALT = Buffer.from('whatsapp-alerts/session-encryption/salt/v1', 'utf8');
const HKDF_INFO = Buffer.from('whatsapp-alerts/session-encryption/aes-256-gcm/v1', 'utf8');
const BASE64_32_RE = /^[A-Za-z0-9+/]{43}=$/;
const ENVELOPE_RE = /^v1\.([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]*)$/;

export class SecretCryptoError extends Error {
  constructor(message = 'Encrypted value could not be authenticated or decrypted.') {
    super(message);
    this.name = 'SecretCryptoError';
    this.code = 'secret_decryption_failed';
  }
}

/**
 * Derive the 32-byte AES key from SESSION_ENCRYPTION_KEY. Deterministic.
 * @param {string} secret
 * @returns {Buffer} 32-byte key
 */
export function deriveEncryptionKey(secret) {
  if (typeof secret !== 'string' || secret.length < 32) {
    throw new HttpError(500, 'invalid_encryption_key', 'SESSION_ENCRYPTION_KEY must be at least 32 characters.');
  }
  let ikm;
  let base64Key = false;
  if (BASE64_32_RE.test(secret)) {
    const decoded = Buffer.from(secret, 'base64');
    if (decoded.length === KEY_BYTES && decoded.toString('base64') === secret) {
      ikm = decoded;
      base64Key = true;
    }
  }
  if (!ikm) ikm = Buffer.from(secret, 'utf8');
  // HKDF always runs, including for a 32-byte base64 key, so the stored key is
  // domain-separated from any other use of the same secret.
  const derived = Buffer.from(hkdfSync('sha256', ikm, HKDF_SALT, HKDF_INFO, KEY_BYTES));
  if (derived.length !== KEY_BYTES) {
    throw new Error('HKDF produced an unexpected key length');
  }
  return derived;
}

/** True when the string is canonical base64 of exactly 32 bytes. */
export function isBase64Encoded32ByteKey(secret) {
  if (typeof secret !== 'string' || !BASE64_32_RE.test(secret)) return false;
  const decoded = Buffer.from(secret, 'base64');
  return decoded.length === KEY_BYTES && decoded.toString('base64') === secret;
}

function assertKey(key) {
  if (!Buffer.isBuffer(key) || key.length !== KEY_BYTES) {
    throw new TypeError('Encryption key must be a 32-byte Buffer');
  }
}

function assertAad(aad) {
  if (typeof aad !== 'string' || aad.length === 0) {
    throw new TypeError('AAD must be a non-empty string');
  }
}

/**
 * Encrypt a UTF-8 string. Returns a versioned, self-contained envelope.
 * @param {string} plaintext
 * @param {Buffer} key 32-byte key from deriveEncryptionKey()
 * @param {string} aad associated data bound to the row identity
 * @returns {string}
 */
export function encryptString(plaintext, key, aad) {
  if (typeof plaintext !== 'string') throw new TypeError('plaintext must be a string');
  assertKey(key);
  assertAad(aad);
  const iv = randomBytes(IV_BYTES);
  const cipher = createCipheriv('aes-256-gcm', key, iv, { authTagLength: TAG_BYTES });
  cipher.setAAD(Buffer.from(aad, 'utf8'));
  const ciphertext = Buffer.concat([cipher.update(plaintext, 'utf8'), cipher.final()]);
  const tag = cipher.getAuthTag();
  return `${ENVELOPE_VERSION}.${iv.toString('base64url')}.${tag.toString('base64url')}.${ciphertext.toString('base64url')}`;
}

/**
 * Decrypt and authenticate an envelope. Throws SecretCryptoError on any
 * malformed/tampered/wrong-key/wrong-AAD input. Never returns plaintext on
 * authentication failure and never includes the envelope in the error.
 * @param {string} envelope
 * @param {Buffer} key 32-byte key from deriveEncryptionKey()
 * @param {string} aad must match the AAD used for encryption
 * @returns {string}
 */
export function decryptString(envelope, key, aad) {
  assertKey(key);
  assertAad(aad);
  if (typeof envelope !== 'string') throw new SecretCryptoError('Encrypted value is malformed.');
  const match = ENVELOPE_RE.exec(envelope);
  if (!match) throw new SecretCryptoError('Encrypted value is malformed.');
  const iv = Buffer.from(match[1], 'base64url');
  const tag = Buffer.from(match[2], 'base64url');
  const ciphertext = Buffer.from(match[3], 'base64url');
  if (iv.length !== IV_BYTES || tag.length !== TAG_BYTES) {
    throw new SecretCryptoError('Encrypted value is malformed.');
  }
  try {
    const decipher = createDecipheriv('aes-256-gcm', key, iv, { authTagLength: TAG_BYTES });
    decipher.setAAD(Buffer.from(aad, 'utf8'));
    decipher.setAuthTag(tag);
    const plaintext = Buffer.concat([decipher.update(ciphertext), decipher.final()]);
    return plaintext.toString('utf8');
  } catch {
    // Deliberately generic: do not reveal whether the tag, key or AAD failed.
    throw new SecretCryptoError('Encrypted value could not be authenticated or decrypted.');
  }
}
