/**
 * In-memory store used by unit/HTTP tests. It mirrors the PgAlertStore
 * contract used by the service (notifications + auth rows + health) without
 * any network or database. Integration tests against a real PostgreSQL use
 * the real PgAlertStore instead.
 */
function clone(value) {
  return value === undefined ? undefined : JSON.parse(JSON.stringify(value));
}

export class MemoryStore {
  constructor({ now = () => new Date() } = {}) {
    this.now = now;
    this.notifications = [];
    this.byEventId = new Map();
    this.nextId = 1;
    this.authCreds = new Map();
    this.authKeys = new Map();
    this.closed = false;
    this.insertError = null;
    this.claimError = null;
    this.healthError = null;
    this.insertCalls = 0;
    this.claimCalls = 0;
    this.refreshCalls = 0;
    this._health = {
      database: { ok: true, status: 'ok' },
      counts: this._counts(),
      checkedAt: Date.now(),
    };
  }

  _counts() {
    const counts = { pending: 0, sent: 0, failed: 0, skipped: 0, total: this.notifications.length };
    for (const row of this.notifications) counts[row.status] += 1;
    return counts;
  }

  async init() {
    await this.refreshHealth();
  }

  async close() {
    this.closed = true;
  }

  async refreshHealth() {
    this.refreshCalls += 1;
    if (this.healthError) {
      this._health = {
        database: { ok: false, status: 'error' },
        counts: this._health.counts,
        checkedAt: Date.now(),
      };
      return this.getHealthSnapshot();
    }
    this._health = {
      database: { ok: true, status: 'ok' },
      counts: this._counts(),
      checkedAt: Date.now(),
    };
    return this.getHealthSnapshot();
  }

  getHealthSnapshot() {
    return {
      database: { ...this._health.database },
      counts: this._health.counts ? { ...this._health.counts } : null,
      checked_at: new Date(this._health.checkedAt).toISOString(),
    };
  }

  // ---- notifications ----------------------------------------------------

  async insertNotification({ eventId, eventType, payload, message, status, lastError = null, occurredAt }) {
    this.insertCalls += 1;
    if (this.insertError) throw this.insertError;
    if (this.byEventId.has(eventId)) {
      const existing = this.byEventId.get(eventId);
      await this.refreshHealth();
      return { inserted: false, existing: { status: existing.status, lastError: existing.lastError } };
    }
    const now = this.now();
    const row = {
      id: this.nextId++,
      eventId,
      eventType,
      payload: clone(payload ?? {}),
      message,
      status,
      attempts: 0,
      lastError,
      nextAttemptAt: new Date(now),
      occurredAt: new Date(occurredAt ?? now),
      createdAt: new Date(now),
      sentAt: null,
      locked: false,
      tableLockHeld: false,
    };
    this.notifications.push(row);
    this.byEventId.set(eventId, row);
    await this.refreshHealth();
    return { inserted: true };
  }

  addPendingNotification(overrides = {}) {
    const now = this.now();
    const id = this.nextId++;
    const row = {
      id,
      eventId: overrides.eventId ?? `evt_${String(id).padStart(8, '0')}`,
      eventType: overrides.eventType ?? 'TEST_MESSAGE',
      payload: clone(overrides.payload ?? { detail: 'test' }),
      message: overrides.message ?? `Alert number ${id}`,
      status: overrides.status ?? 'pending',
      attempts: overrides.attempts ?? 0,
      lastError: overrides.lastError ?? null,
      nextAttemptAt: new Date(overrides.nextAttemptAt ?? new Date(now.getTime() - 1000)),
      occurredAt: new Date(overrides.occurredAt ?? now),
      createdAt: new Date(now),
      sentAt: null,
      locked: false,
    };
    this.notifications.push(row);
    this.byEventId.set(row.eventId, row);
    this._health.counts = this._counts();
    return row;
  }

  async claimNextDue() {
    this.claimCalls += 1;
    if (this.claimError) throw this.claimError;
    const nowMs = this.now().getTime();
    const row = this.notifications.find(
      (candidate) =>
        candidate.status === 'pending' && !candidate.locked && candidate.nextAttemptAt.getTime() <= nowMs,
    );
    if (!row) return null;
    row.locked = true;
    const snapshot = {
      id: row.id,
      eventId: row.eventId,
      eventType: row.eventType,
      payload: clone(row.payload),
      message: row.message,
      attempts: row.attempts,
      occurredAt: row.occurredAt,
      createdAt: row.createdAt,
    };
    let settled = false;
    const finish = async ({ status, error = null, nextAttemptAt = null }) => {
      if (settled) throw new Error('Queue claim has already been settled');
      settled = true;
      try {
        if (status === 'sent') {
          row.status = 'sent';
          row.attempts += 1;
          row.lastError = null;
          row.sentAt = new Date(this.now());
        } else if (status === 'pending' || status === 'failed') {
          row.status = status;
          row.attempts += 1;
          row.lastError = error;
          if (nextAttemptAt) row.nextAttemptAt = new Date(nextAttemptAt);
        } else if (status === 'skipped') {
          row.status = 'skipped';
          row.lastError = error;
        } else {
          throw new Error(`Unsupported status: ${String(status)}`);
        }
      } finally {
        row.locked = false;
      }
      await this.refreshHealth();
    };
    const rollback = async () => {
      if (settled) return;
      settled = true;
      row.locked = false;
    };
    return { row: snapshot, finish, rollback };
  }

  // ---- auth rows (ciphertext strings only) ------------------------------

  async getAuthCreds(id) {
    const row = this.authCreds.get(id);
    return row ? { id, encryptedValue: row.encryptedValue } : null;
  }

  async upsertAuthCreds(id, encryptedValue) {
    this.authCreds.set(id, { encryptedValue });
  }

  async getAuthKeys(category, ids) {
    const out = [];
    for (const id of ids) {
      const row = this.authKeys.get(`${category}\u0000${id}`);
      if (row) out.push({ keyId: row.keyId, encryptedValue: row.encryptedValue });
    }
    return out;
  }

  async applyAuthKeyChanges({ writes = [], deletes = [] } = {}) {
    for (const write of writes) {
      this.authKeys.set(`${write.category}\u0000${write.keyId}`, {
        category: write.category,
        keyId: write.keyId,
        encryptedValue: write.encryptedValue,
      });
    }
    for (const del of deletes) {
      this.authKeys.delete(`${del.category}\u0000${del.keyId}`);
    }
  }

  async listAuthKeys(category) {
    return [...this.authKeys.values()]
      .filter((row) => row.category === category)
      .map((row) => ({ keyId: row.keyId, encryptedValue: row.encryptedValue }));
  }

  async listAuthKeyIds(category) {
    return [...this.authKeys.values()]
      .filter((row) => row.category === category)
      .map((row) => row.keyId);
  }

  async clearAuth() {
    this.authCreds.clear();
    this.authKeys.clear();
  }
}
