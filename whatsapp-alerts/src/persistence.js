/**
 * PostgreSQL persistence for whatsapp-alerts.
 *
 * All objects live in the public schema with the `wa_alerts_` prefix so they
 * can share the existing bot-dni database without touching its tables:
 *   wa_alerts_auth_creds   encrypted Baileys credentials (single row)
 *   wa_alerts_auth_keys    encrypted Baileys signal keys
 *   wa_alerts_notifications dedupe registry + durable send queue
 *
 * SQL is always parameterised. Queue claims use SELECT ... FOR UPDATE SKIP
 * LOCKED inside a transaction that stays open until the send result is
 * recorded, so a row cannot be claimed by two workers at the same time.
 */
import pg from 'pg';
import { sanitizeError } from './sanitize.js';

const { Pool } = pg;

const HEALTH_STALE_MS = 2000;
const UNHEALTHY_LOG_INTERVAL_MS = 15_000;

export const SCHEMA_SQL = Object.freeze([
  `CREATE TABLE IF NOT EXISTS wa_alerts_auth_creds (
     id text PRIMARY KEY,
     encrypted_value text NOT NULL,
     updated_at timestamptz NOT NULL DEFAULT now()
   )`,
  `CREATE TABLE IF NOT EXISTS wa_alerts_auth_keys (
     category text NOT NULL,
     key_id text NOT NULL,
     encrypted_value text NOT NULL,
     updated_at timestamptz NOT NULL DEFAULT now(),
     PRIMARY KEY (category, key_id)
   )`,
  `CREATE TABLE IF NOT EXISTS wa_alerts_notifications (
     id bigserial PRIMARY KEY,
     event_id text NOT NULL UNIQUE,
     event_type text NOT NULL,
     payload jsonb NOT NULL DEFAULT '{}'::jsonb,
     message text NOT NULL,
     status text NOT NULL DEFAULT 'pending',
     attempts integer NOT NULL DEFAULT 0,
     last_error text,
     next_attempt_at timestamptz NOT NULL DEFAULT now(),
     occurred_at timestamptz NOT NULL DEFAULT now(),
     created_at timestamptz NOT NULL DEFAULT now(),
     sent_at timestamptz,
     updated_at timestamptz NOT NULL DEFAULT now(),
     CONSTRAINT wa_alerts_notifications_status_chk CHECK (status IN ('pending', 'sent', 'failed', 'skipped')),
     CONSTRAINT wa_alerts_notifications_attempts_chk CHECK (attempts >= 0)
   )`,
  `CREATE INDEX IF NOT EXISTS wa_alerts_notifications_due_idx
     ON wa_alerts_notifications (next_attempt_at, id) WHERE status = 'pending'`,
  `CREATE INDEX IF NOT EXISTS wa_alerts_notifications_status_idx
     ON wa_alerts_notifications (status)`,
  `CREATE INDEX IF NOT EXISTS wa_alerts_notifications_created_idx
     ON wa_alerts_notifications (created_at)`,
]);

const COUNTS_SQL = `
  SELECT
    count(*) FILTER (WHERE status = 'pending')::int AS pending,
    count(*) FILTER (WHERE status = 'sent')::int AS sent,
    count(*) FILTER (WHERE status = 'failed')::int AS failed,
    count(*) FILTER (WHERE status = 'skipped')::int AS skipped,
    count(*)::int AS total
  FROM wa_alerts_notifications
`;

const INSERT_NOTIFICATION_SQL = `
  INSERT INTO wa_alerts_notifications (event_id, event_type, payload, message, status, last_error, occurred_at)
  VALUES ($1, $2, $3::jsonb, $4, $5, $6, $7)
  ON CONFLICT (event_id) DO NOTHING
  RETURNING id
`;

const CLAIM_SQL = `
  SELECT id, event_id, event_type, payload, message, attempts, occurred_at, created_at
  FROM wa_alerts_notifications
  WHERE status = 'pending' AND next_attempt_at <= now()
  ORDER BY next_attempt_at ASC, id ASC
  LIMIT 1
  FOR UPDATE SKIP LOCKED
`;

function mapNotificationRow(row) {
  return {
    id: row.id,
    eventId: row.event_id,
    eventType: row.event_type,
    payload: row.payload,
    message: row.message,
    attempts: Number(row.attempts ?? 0),
    occurredAt: row.occurred_at,
    createdAt: row.created_at,
  };
}

function emptyCounts() {
  return { pending: 0, sent: 0, failed: 0, skipped: 0, total: 0 };
}

export class PgAlertStore {
  /**
   * @param {{connectionString?: string, logger?: any, pool?: pg.Pool}} options
   */
  constructor({ connectionString, logger, pool } = {}) {
    if (!pool && !connectionString) throw new Error('PgAlertStore requires DATABASE_URL or a pg Pool');
    this.logger = logger;
    this.pool =
      pool ??
      new Pool({
        connectionString,
        max: 5,
        idleTimeoutMillis: 30_000,
        connectionTimeoutMillis: 5_000,
        query_timeout: 5_000,
        application_name: 'whatsapp-alerts',
      });
    this._health = {
      database: { ok: false, status: 'unknown' },
      counts: null,
      checkedAt: 0,
    };
    this._refreshInFlight = null;
    this._unhealthyLoggedAt = 0;
    this._closed = false;
    // node-postgres emits 'error' on idle clients; without a listener it would
    // crash the process during a database outage.
    this.pool.on('error', (error) => {
      this._health = {
        ...this._health,
        database: { ok: false, status: 'error' },
        checkedAt: Date.now(),
      };
      this.logger?.warn(
        { event: 'database_pool_error', error: sanitizeError(error) },
        'PostgreSQL pool error; service will keep retrying',
      );
    });
  }

  /** Create tables/indexes (idempotent, advisory-locked) and prime health. */
  async init() {
    await this.migrate();
    await this.refreshHealth();
  }

  async migrate() {
    const client = await this.pool.connect();
    try {
      await client.query('BEGIN');
      // Serialise concurrent deploys/instances running the DDL.
      await client.query('SELECT pg_advisory_xact_lock($1, $2)', [742011, 1]);
      for (const statement of SCHEMA_SQL) await client.query(statement);
      await client.query('COMMIT');
    } catch (error) {
      try {
        await client.query('ROLLBACK');
      } catch {
        // The original error wins.
      }
      throw error;
    } finally {
      client.release();
    }
  }

  async close() {
    if (this._closed) return;
    this._closed = true;
    await this.pool.end();
  }

  // ---------------------------------------------------------------------
  // Health / queue counts (fast, cached; refreshed after mutations and on a timer)
  // ---------------------------------------------------------------------

  /** Last known health snapshot. Triggers an async refresh when stale. */
  getHealthSnapshot() {
    if (!this._closed && Date.now() - this._health.checkedAt > HEALTH_STALE_MS) {
      void this.refreshHealth();
    }
    return {
      database: { ...this._health.database },
      counts: this._health.counts ? { ...this._health.counts } : null,
      checked_at: this._health.checkedAt ? new Date(this._health.checkedAt).toISOString() : null,
    };
  }

  /**
   * Query queue counts and database reachability. Never throws: failures are
   * recorded in the snapshot and return {database:{ok:false,status:'error'}}.
   */
  async refreshHealth() {
    if (this._closed) return this.getHealthSnapshot();
    if (this._refreshInFlight) return this._refreshInFlight;
    this._refreshInFlight = (async () => {
      try {
        const result = await this.pool.query({
          text: COUNTS_SQL,
          values: [],
          query_timeout: 1500,
        });
        const row = result.rows[0] ?? {};
        this._health = {
          database: { ok: true, status: 'ok' },
          counts: {
            pending: Number(row.pending) || 0,
            sent: Number(row.sent) || 0,
            failed: Number(row.failed) || 0,
            skipped: Number(row.skipped) || 0,
            total: Number(row.total) || 0,
          },
          checkedAt: Date.now(),
        };
      } catch (error) {
        this._health = {
          ...this._health,
          database: { ok: false, status: 'error' },
          checkedAt: Date.now(),
        };
        const now = Date.now();
        if (now - this._unhealthyLoggedAt > UNHEALTHY_LOG_INTERVAL_MS) {
          this._unhealthyLoggedAt = now;
          this.logger?.warn(
            { event: 'database_unhealthy', error: sanitizeError(error) },
            'PostgreSQL health check failed',
          );
        }
      } finally {
        this._refreshInFlight = null;
      }
      return this.getHealthSnapshot();
    })();
    return this._refreshInFlight;
  }

  // ---------------------------------------------------------------------
  // Encrypted Baileys auth state rows (ciphertext only; encryption lives in
  // wa-auth-state.js / crypto.js)
  // ---------------------------------------------------------------------

  async getAuthCreds(id) {
    const result = await this.pool.query(
      'SELECT id, encrypted_value FROM wa_alerts_auth_creds WHERE id = $1',
      [id],
    );
    const row = result.rows[0];
    return row ? { id: row.id, encryptedValue: row.encrypted_value } : null;
  }

  async upsertAuthCreds(id, encryptedValue) {
    await this.pool.query(
      `INSERT INTO wa_alerts_auth_creds (id, encrypted_value)
       VALUES ($1, $2)
       ON CONFLICT (id) DO UPDATE
         SET encrypted_value = EXCLUDED.encrypted_value, updated_at = now()`,
      [id, encryptedValue],
    );
  }

  async getAuthKeys(category, ids) {
    if (!Array.isArray(ids) || ids.length === 0) return [];
    const result = await this.pool.query(
      `SELECT key_id, encrypted_value
       FROM wa_alerts_auth_keys
       WHERE category = $1 AND key_id = ANY($2::text[])`,
      [category, ids],
    );
    return result.rows.map((row) => ({ keyId: row.key_id, encryptedValue: row.encrypted_value }));
  }

  /**
   * Apply a batch of signal-key upserts/deletes atomically in one transaction.
   * @param {{writes?: Array<{category: string, keyId: string, encryptedValue: string}>, deletes?: Array<{category: string, keyId: string}>}} changes
   */
  async applyAuthKeyChanges({ writes = [], deletes = [] } = {}) {
    if (writes.length === 0 && deletes.length === 0) return;
    const client = await this.pool.connect();
    try {
      await client.query('BEGIN');
      for (const write of writes) {
        await client.query(
          `INSERT INTO wa_alerts_auth_keys (category, key_id, encrypted_value)
           VALUES ($1, $2, $3)
           ON CONFLICT (category, key_id) DO UPDATE
             SET encrypted_value = EXCLUDED.encrypted_value, updated_at = now()`,
          [write.category, write.keyId, write.encryptedValue],
        );
      }
      for (const del of deletes) {
        await client.query(
          'DELETE FROM wa_alerts_auth_keys WHERE category = $1 AND key_id = $2',
          [del.category, del.keyId],
        );
      }
      await client.query('COMMIT');
    } catch (error) {
      try {
        await client.query('ROLLBACK');
      } catch {
        // The original error wins.
      }
      throw error;
    } finally {
      client.release();
    }
  }

  async listAuthKeys(category) {
    const result = await this.pool.query(
      'SELECT key_id, encrypted_value FROM wa_alerts_auth_keys WHERE category = $1',
      [category],
    );
    return result.rows.map((row) => ({ keyId: row.key_id, encryptedValue: row.encrypted_value }));
  }

  async listAuthKeyIds(category) {
    const result = await this.pool.query(
      'SELECT key_id FROM wa_alerts_auth_keys WHERE category = $1',
      [category],
    );
    return result.rows.map((row) => row.key_id);
  }

  /** Delete every auth row (used on logout / invalid session or corrupt pairing). */
  async clearAuth() {
    const client = await this.pool.connect();
    try {
      await client.query('BEGIN');
      await client.query('DELETE FROM wa_alerts_auth_keys');
      await client.query('DELETE FROM wa_alerts_auth_creds');
      await client.query('COMMIT');
    } catch (error) {
      try {
        await client.query('ROLLBACK');
      } catch {
        // The original error wins.
      }
      throw error;
    } finally {
      client.release();
    }
  }

  // ---------------------------------------------------------------------
  // Notification queue
  // ---------------------------------------------------------------------

  /**
   * Insert a new alert or detect an existing event_id. Atomic via the unique
   * constraint + ON CONFLICT DO NOTHING, so concurrent duplicates cannot both
   * enqueue a send.
   * @returns {Promise<{inserted: true} | {inserted: false, existing: {status: string, lastError: string|null}}>}
   */
  async insertNotification({ eventId, eventType, payload, message, status, lastError = null, occurredAt }) {
    const inserted = await this.pool.query(INSERT_NOTIFICATION_SQL, [
      eventId,
      eventType,
      JSON.stringify(payload ?? {}),
      message,
      status,
      lastError,
      occurredAt,
    ]);
    if (inserted.rows.length > 0) {
      await this.refreshHealth();
      return { inserted: true };
    }
    const existing = await this.pool.query(
      'SELECT status, last_error FROM wa_alerts_notifications WHERE event_id = $1',
      [eventId],
    );
    await this.refreshHealth();
    const row = existing.rows[0];
    if (!row) throw new Error('Notification conflict could not be resolved');
    return { inserted: false, existing: { status: row.status, lastError: row.last_error ?? null } };
  }

  /**
   * Lock and return the next due pending notification. The returned claim
   * holds a dedicated client and an open transaction; the caller MUST call
   * finish() or rollback() exactly once.
   *
   * @returns {Promise<null | {row: object, finish: (result: {status: 'sent'|'pending'|'failed'|'skipped', error?: string|null, nextAttemptAt?: Date|null}) => Promise<void>, rollback: () => Promise<void>}>}
   */
  async claimNextDue() {
    const client = await this.pool.connect();
    let settled = false;
    let released = false;
    const release = () => {
      if (!released) {
        released = true;
        client.release();
      }
    };
    try {
      await client.query('BEGIN');
      const { rows } = await client.query(CLAIM_SQL);
      if (rows.length === 0) {
        await client.query('ROLLBACK');
        release();
        return null;
      }
      const row = mapNotificationRow(rows[0]);

      const finish = async ({ status, error = null, nextAttemptAt = null }) => {
        if (settled) throw new Error('Queue claim has already been settled');
        settled = true;
        try {
          if (status === 'sent') {
            await client.query(
              `UPDATE wa_alerts_notifications
               SET status = 'sent', attempts = attempts + 1, last_error = NULL,
                   sent_at = now(), updated_at = now()
               WHERE id = $1`,
              [row.id],
            );
          } else if (status === 'pending' || status === 'failed') {
            await client.query(
              `UPDATE wa_alerts_notifications
               SET status = $2, attempts = attempts + 1, last_error = $3,
                   next_attempt_at = COALESCE($4, next_attempt_at), updated_at = now()
               WHERE id = $1`,
              [row.id, status, error, nextAttemptAt],
            );
          } else if (status === 'skipped') {
            await client.query(
              `UPDATE wa_alerts_notifications
               SET status = 'skipped', last_error = $2, updated_at = now()
               WHERE id = $1`,
              [row.id, error],
            );
          } else {
            throw new Error(`Unsupported queue finish status: ${String(status)}`);
          }
          await client.query('COMMIT');
        } catch (updateError) {
          try {
            await client.query('ROLLBACK');
          } catch {
            // The original error wins.
          }
          throw updateError;
        } finally {
          release();
        }
        // Best-effort count refresh; never throws.
        await this.refreshHealth();
      };

      const rollback = async () => {
        if (settled) return;
        settled = true;
        try {
          await client.query('ROLLBACK');
        } catch {
          // Ignore rollback failures on a broken connection.
        } finally {
          release();
        }
      };

      return { row, finish, rollback };
    } catch (error) {
      if (!settled) {
        try {
          await client.query('ROLLBACK');
        } catch {
          // The original error wins.
        }
      }
      release();
      throw error;
    }
  }
}

export { emptyCounts };
