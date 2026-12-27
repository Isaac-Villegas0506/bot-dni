/**
 * PostgreSQL-backed Baileys auth state, compatible with makeWASocket.
 *
 * Modelled on the installed baileys@7.3.1 `useMultiFileAuthState` and
 * `useSqliteAuthState`:
 *  - creds are loaded with initAuthCreds() on first use and saved with
 *    JSON.stringify(creds, BufferJSON.replacer) on every creds.update;
 *  - signal keys implement get / set / remove; set({ type: { id: null } })
 *    deletes a key (null is Baileys' delete sentinel); list/listIds are
 *    provided for baileys' optional enumeration paths;
 *  - app-state-sync-key values are passed through
 *    proto.Message.AppStateSyncKeyData.fromObject on read, exactly as the
 *    bundled stores do.
 *
 * Every value is encrypted with AES-256-GCM (crypto.js) using AAD bound to
 * the table and row, so a ciphertext cannot be moved between rows. Decrypted
 * material never leaves this module (no logs, no errors with values). A
 * decryption failure throws AuthStateError; it never falls back to plaintext
 * or to a fresh session.
 */
import { BufferJSON, initAuthCreds, proto } from 'baileys';
import { SecretCryptoError, decryptString, encryptString } from './crypto.js';

export const CREDS_ID = 'default';
export const credsAad = (id = CREDS_ID) => `wa_alerts_auth_creds:v1:${JSON.stringify([String(id)])}`;
export const authKeyAad = (category, keyId) =>
  `wa_alerts_auth_keys:v1:${JSON.stringify([String(category), String(keyId)])}`;

export class AuthStateError extends Error {
  /**
   * @param {'decryption_failed'|'corrupt'|'cleared'} code
   * @param {string} message safe message (no ciphertext/decrypted data)
   */
  constructor(code, message) {
    super(message);
    this.name = 'AuthStateError';
    this.code = code;
  }
}

export function isAuthStateError(error) {
  return error instanceof AuthStateError || error?.name === 'AuthStateError';
}

function decryptJson(envelope, encryptionKey, aad, what) {
  let json;
  try {
    json = decryptString(envelope, encryptionKey, aad);
  } catch (error) {
    if (error instanceof SecretCryptoError) {
      throw new AuthStateError(
        'decryption_failed',
        `Stored WhatsApp ${what} could not be decrypted. Check SESSION_ENCRYPTION_KEY (changing it invalidates the saved session) or clear the wa_alerts_auth_* tables and pair again.`,
      );
    }
    throw error;
  }
  try {
    return JSON.parse(json, BufferJSON.reviver);
  } catch {
    throw new AuthStateError('corrupt', `Stored WhatsApp ${what} is corrupt (invalid JSON).`);
  }
}

function looksLikeCreds(value) {
  return (
    value !== null &&
    typeof value === 'object' &&
    !Array.isArray(value) &&
    value.noiseKey &&
    typeof value.noiseKey === 'object' &&
    value.signedIdentityKey &&
    typeof value.signedIdentityKey === 'object' &&
    value.signedPreKey &&
    typeof value.signedPreKey === 'object' &&
    typeof value.registrationId === 'number'
  );
}

/**
 * Create a Baileys-compatible auth state persisted (encrypted) in PostgreSQL.
 *
 * @param {{store: any, encryptionKey: Buffer, credsId?: string}} options
 * @returns {Promise<{state: {creds: any, keys: any}, saveCreds: () => Promise<void>, clear: () => Promise<void>, dispose: () => void, flush: () => Promise<void>}>}
 */
export async function createPostgresAuthState({ store, encryptionKey, credsId = CREDS_ID }) {
  if (!store || typeof store.getAuthCreds !== 'function') {
    throw new TypeError('createPostgresAuthState requires a store with auth methods');
  }
  if (!Buffer.isBuffer(encryptionKey) || encryptionKey.length !== 32) {
    throw new TypeError('createPostgresAuthState requires a 32-byte encryptionKey Buffer');
  }

  let disabled = false;
  let saveChain = Promise.resolve();

  // First run: no credentials row. Discard any orphan signal keys so a fresh
  // pairing cannot inherit stale keys from an interrupted/invalid session.
  const storedCreds = await store.getAuthCreds(credsId);
  let creds;
  if (!storedCreds) {
    await store.clearAuth();
    creds = initAuthCreds();
  } else {
    const parsed = decryptJson(
      storedCreds.encryptedValue,
      encryptionKey,
      credsAad(credsId),
      'credentials',
    );
    if (!looksLikeCreds(parsed)) {
      throw new AuthStateError('corrupt', 'Stored WhatsApp credentials are corrupt or incomplete.');
    }
    creds = parsed;
  }

  const assertActive = () => {
    if (disabled) {
      throw new AuthStateError('cleared', 'WhatsApp auth state has been cleared.');
    }
  };

  function decodeKey(category, row) {
    let value;
    try {
      const json = decryptString(row.encryptedValue, encryptionKey, authKeyAad(category, row.keyId));
      value = JSON.parse(json, BufferJSON.reviver);
    } catch (error) {
      if (error instanceof SecretCryptoError) {
        throw new AuthStateError(
          'decryption_failed',
          `Stored WhatsApp keys could not be decrypted (category ${category}). Check SESSION_ENCRYPTION_KEY or clear the wa_alerts_auth_* tables and pair again.`,
        );
      }
      if (error instanceof SyntaxError || error instanceof AuthStateError) {
        throw new AuthStateError('corrupt', `Stored WhatsApp key data is corrupt (category ${category}).`);
      }
      throw error;
    }
    if (category === 'app-state-sync-key' && value) {
      value = proto.Message.AppStateSyncKeyData.fromObject(value);
    }
    return value;
  }

  const keys = {
    async get(category, ids) {
      assertActive();
      if (!Array.isArray(ids) || ids.length === 0) return {};
      const type = String(category);
      const wanted = [...new Set(ids.map(String))];
      const rows = await store.getAuthKeys(type, wanted);
      const out = {};
      for (const row of rows) {
        out[row.keyId] = decodeKey(type, row);
      }
      return out;
    },

    async set(data) {
      assertActive();
      if (!data || typeof data !== 'object') return;
      const writes = [];
      const deletes = [];
      for (const category of Object.keys(data)) {
        const bucket = data[category];
        if (!bucket || typeof bucket !== 'object') continue;
        const type = String(category);
        for (const keyId of Object.keys(bucket)) {
          const value = bucket[keyId];
          if (value === null || value === undefined) {
            // Baileys' delete sentinel (see SignalDataSet in baileys' Auth types).
            deletes.push({ category: type, keyId: String(keyId) });
            continue;
          }
          const json = JSON.stringify(value, BufferJSON.replacer);
          writes.push({
            category: type,
            keyId: String(keyId),
            encryptedValue: encryptString(json, encryptionKey, authKeyAad(type, keyId)),
          });
        }
      }
      if (writes.length > 0 || deletes.length > 0) {
        await store.applyAuthKeyChanges({ writes, deletes });
      }
    },

    async remove(category, ids) {
      assertActive();
      if (!Array.isArray(ids) || ids.length === 0) return;
      const type = String(category);
      const deletes = [...new Set(ids.map(String))].map((keyId) => ({ category: type, keyId }));
      await store.applyAuthKeyChanges({ writes: [], deletes });
    },

    async *list(category) {
      assertActive();
      const type = String(category);
      const rows = await store.listAuthKeys(type);
      for (const row of rows) {
        yield [row.keyId, decodeKey(type, row)];
      }
    },

    async *listIds(category) {
      assertActive();
      const type = String(category);
      const ids = await store.listAuthKeyIds(type);
      for (const id of ids) yield id;
    },
  };

  /**
   * Persist the current creds object. Calls are serialised in order so an
   * older snapshot can never overwrite a newer one. Errors propagate to the
   * caller (the manager logs a sanitized warning) but do not poison the chain.
   */
  function saveCreds() {
    if (disabled) return Promise.resolve();
    let snapshot;
    try {
      snapshot = JSON.stringify(creds, BufferJSON.replacer);
    } catch (error) {
      return Promise.reject(error);
    }
    const run = async () => {
      if (disabled) return;
      const encrypted = encryptString(snapshot, encryptionKey, credsAad(credsId));
      await store.upsertAuthCreds(credsId, encrypted);
    };
    const result = saveChain.then(run, run);
    saveChain = result.catch(() => {});
    return result;
  }

  /** Disable future writes, wait for queued saves, then delete all auth rows. */
  async function clear() {
    disabled = true;
    await saveChain.catch(() => {});
    await store.clearAuth();
  }

  /** Stop accepting writes without deleting persisted rows (graceful shutdown). */
  function dispose() {
    disabled = true;
  }

  /** Wait for already-queued credential saves. */
  async function flush() {
    await saveChain.catch(() => {});
  }

  return {
    state: { creds, keys },
    saveCreds,
    clear,
    dispose,
    flush,
  };
}
