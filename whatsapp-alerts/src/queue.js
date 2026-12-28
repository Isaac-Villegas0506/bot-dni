/**
 * Durable alert queue worker.
 *
 * One row is claimed at a time (PostgreSQL FOR UPDATE SKIP LOCKED), sent only
 * while the transport is connected, then marked sent or retried with capped
 * exponential backoff. After maxAttempts failed sends the row is marked failed
 * and never retried automatically. Sends are spaced by sendGapMs.
 *
 * Crash window: if WhatsApp accepts a message but the process dies before the
 * status transaction commits, the row stays pending and may be sent again on
 * restart. That is inherent to an external, non-transactional messenger; the
 * enqueue-time event_id dedupe and the row lock prevent all other duplicates.
 */
import { NotConnectedError, SenderMismatchError } from './errors.js';
import { sanitizeError, toStoredError } from './sanitize.js';

export const DEFAULT_QUEUE_OPTIONS = Object.freeze({
  pollIntervalMs: 1000,
  sendGapMs: 1500,
  retryBaseMs: 5000,
  retryMaxMs: 15 * 60_000,
  maxAttempts: 6,
});

/**
 * Capped exponential backoff for the Nth failed attempt (1-based):
 * base, 2*base, 4*base, ... capped at maxMs.
 * @param {number} attemptsFailed 1 for the first failure
 * @param {{baseMs?: number, maxMs?: number}} [options]
 * @returns {number} delay in milliseconds
 */
export function computeBackoffMs(
  attemptsFailed,
  { baseMs = DEFAULT_QUEUE_OPTIONS.retryBaseMs, maxMs = DEFAULT_QUEUE_OPTIONS.retryMaxMs } = {},
) {
  const n = Math.max(1, Math.trunc(attemptsFailed));
  const raw = baseMs * 2 ** (n - 1);
  return Math.min(maxMs, raw);
}

/**
 * Pure decision for a failed send.
 * @param {{attempts: number, maxAttempts?: number, baseMs?: number, maxMs?: number, now?: number}} input
 *   attempts = attempts already recorded on the row before this failure
 * @returns {{status: 'pending'|'failed', attempts: number, nextAttemptAt: Date|null}}
 */
export function nextFailureOutcome({
  attempts,
  maxAttempts = DEFAULT_QUEUE_OPTIONS.maxAttempts,
  baseMs = DEFAULT_QUEUE_OPTIONS.retryBaseMs,
  maxMs = DEFAULT_QUEUE_OPTIONS.retryMaxMs,
  now = Date.now(),
}) {
  const failedAttempts = Math.max(0, Math.trunc(attempts)) + 1;
  if (failedAttempts >= maxAttempts) {
    return { status: 'failed', attempts: failedAttempts, nextAttemptAt: null };
  }
  return {
    status: 'pending',
    attempts: failedAttempts,
    nextAttemptAt: new Date(now + computeBackoffMs(failedAttempts, { baseMs, maxMs })),
  };
}

export class AlertQueue {
  /**
   * @param {object} options
   * @param {any} options.store PgAlertStore-compatible (claimNextDue)
   * @param {{isReadyForSending: () => boolean, sendToAdmin: (message: string) => Promise<{skipped?: boolean, reason?: string}>}} options.transport
   * @param {any} [options.logger]
   */
  constructor({
    store,
    transport,
    logger,
    pollIntervalMs = DEFAULT_QUEUE_OPTIONS.pollIntervalMs,
    sendGapMs = DEFAULT_QUEUE_OPTIONS.sendGapMs,
    retryBaseMs = DEFAULT_QUEUE_OPTIONS.retryBaseMs,
    retryMaxMs = DEFAULT_QUEUE_OPTIONS.retryMaxMs,
    maxAttempts = DEFAULT_QUEUE_OPTIONS.maxAttempts,
    now = () => Date.now(),
  } = {}) {
    if (!store || typeof store.claimNextDue !== 'function') {
      throw new TypeError('AlertQueue requires a store with claimNextDue()');
    }
    if (
      !transport ||
      typeof transport.isReadyForSending !== 'function' ||
      typeof transport.sendToAdmin !== 'function'
    ) {
      throw new TypeError('AlertQueue requires a transport with isReadyForSending() and sendToAdmin()');
    }
    for (const [name, value] of Object.entries({ pollIntervalMs, sendGapMs, retryBaseMs, retryMaxMs, maxAttempts })) {
      if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) {
        throw new TypeError(`${name} must be a non-negative finite number`);
      }
    }
    if (pollIntervalMs <= 0) throw new TypeError('pollIntervalMs must be positive');
    if (retryBaseMs <= 0) throw new TypeError('retryBaseMs must be positive');
    if (maxAttempts < 1 || !Number.isInteger(maxAttempts)) throw new TypeError('maxAttempts must be a positive integer');

    this.store = store;
    this.transport = transport;
    this.logger = logger;
    this.pollIntervalMs = pollIntervalMs;
    this.sendGapMs = sendGapMs;
    this.retryBaseMs = retryBaseMs;
    this.retryMaxMs = retryMaxMs;
    this.maxAttempts = maxAttempts;
    this.now = now;

    this._running = false;
    this._loopPromise = null;
    this._timer = null;
    this._wake = null;
    this._lastSendAt = null;
    this._lastLoopErrorAt = -Infinity;
    this._lastLoopErrorKey = null;
  }

  get running() {
    return this._running;
  }

  /** Start the background loop (idempotent). */
  start() {
    if (this._running) return;
    this._running = true;
    this._loopPromise = this._run();
  }

  /** Stop claiming new rows and wait for the in-flight one to settle. */
  async stop() {
    this._running = false;
    this._wakeUp();
    if (this._loopPromise) {
      const loop = this._loopPromise;
      this._loopPromise = null;
      await loop;
    }
  }

  /** Wake the idle wait (new alert enqueued or WhatsApp connection opened). */
  wake() {
    if (this._running) this._wakeUp();
  }

  _wakeUp() {
    if (this._timer) {
      clearTimeout(this._timer);
      this._timer = null;
    }
    const resolve = this._wake;
    this._wake = null;
    if (resolve) resolve();
  }

  /** Sleep up to `ms`, returning early on stop()/wake(). */
  _idle(ms) {
    if (!this._running || ms <= 0) return Promise.resolve();
    return new Promise((resolve) => {
      let settled = false;
      const done = () => {
        if (settled) return;
        settled = true;
        if (this._timer) {
          clearTimeout(this._timer);
          this._timer = null;
        }
        if (this._wake === done) this._wake = null;
        resolve();
      };
      this._wake = done;
      this._timer = setTimeout(done, ms);
    });
  }

  _gapRemainingMs() {
    if (this._lastSendAt === null) return 0;
    return Math.max(0, this.sendGapMs - (this.now() - this._lastSendAt));
  }

  _logLoopError(error) {
    const safe = sanitizeError(error);
    const key = `${safe.name}|${safe.code ?? ''}|${safe.message}`;
    const nowMs = this.now();
    // Throttle repeated identical errors (e.g. database outage polled every second).
    if (key === this._lastLoopErrorKey && nowMs - this._lastLoopErrorAt < 15_000) return;
    this._lastLoopErrorKey = key;
    this._lastLoopErrorAt = nowMs;
    this.logger?.error(
      { event: 'queue_loop_error', error: safe },
      'Alert queue error; it will retry on the next poll',
    );
  }

  async _run() {
    while (this._running) {
      let processed = false;
      try {
        if (this.transport.isReadyForSending()) {
          processed = await this.processOne();
        }
      } catch (error) {
        this._logLoopError(error);
      }
      if (!this._running) break;
      if (processed) continue;
      await this._idle(this.pollIntervalMs);
    }
  }

  async _finish(claim, outcome, { sent = false } = {}) {
    try {
      await claim.finish(outcome);
    } catch (error) {
      this.logger?.error(
        {
          event: 'alert_finalize_failed',
          event_id: claim.row.eventId,
          event_type: claim.row.eventType,
          sent,
          error: sanitizeError(error),
        },
        sent
          ? 'Alert was handed to WhatsApp but its status could not be recorded; it may be retried later'
          : 'Could not record the alert send failure; the row stays pending',
      );
      throw error;
    }
  }

  /**
   * Attempt to process at most one due notification.
   * @returns {Promise<boolean>} true when a row was handled (sent, failed or skipped)
   */
  async processOne() {
    if (!this._running || !this.transport.isReadyForSending()) return false;

    // Minimum delay between real sends. A wake-up can end the wait early; the
    // loop then re-enters processOne and waits the remaining gap.
    const gap = this._gapRemainingMs();
    if (gap > 0) {
      await this._idle(gap);
      if (!this._running || !this.transport.isReadyForSending()) return false;
    }

    const claim = await this.store.claimNextDue();
    if (!claim) return false;

    // Shutdown requested or connection dropped after claiming: release the row
    // untouched so it stays pending for a later attempt.
    if (!this._running || !this.transport.isReadyForSending()) {
      await claim.rollback();
      return false;
    }

    let result;
    try {
      result = await this.transport.sendToAdmin(claim.row.message, claim.row);
    } catch (error) {
      const notConnected = error instanceof NotConnectedError || error?.name === 'NotConnectedError';
      const senderMismatch = error instanceof SenderMismatchError || error?.name === 'SenderMismatchError';
      if (notConnected || senderMismatch) {
        await claim.rollback();
        this.logger?.info(
          {
            event: 'alert_send_deferred',
            event_id: claim.row.eventId,
            event_type: claim.row.eventType,
            reason: senderMismatch ? error.reason ?? 'sender_mismatch' : 'not_connected',
          },
          senderMismatch
            ? 'Linked WhatsApp session is not the configured sender; row stays pending until the correct sender is linked'
            : 'WhatsApp disconnected before the alert was sent; row stays pending',
        );
        return false;
      }

      const outcome = nextFailureOutcome({
        attempts: claim.row.attempts,
        maxAttempts: this.maxAttempts,
        baseMs: this.retryBaseMs,
        maxMs: this.retryMaxMs,
        now: this.now(),
      });
      const storedError = toStoredError(error);
      await this._finish(claim, {
        status: outcome.status,
        error: storedError,
        nextAttemptAt: outcome.nextAttemptAt,
      });
      // A failed attempt may still have reached WhatsApp; keep the send gap.
      this._lastSendAt = this.now();
      this.logger?.warn(
        {
          event: 'alert_send_failed',
          event_id: claim.row.eventId,
          event_type: claim.row.eventType,
          attempts: outcome.attempts,
          final: outcome.status === 'failed',
          error: sanitizeError(error),
        },
        outcome.status === 'failed'
          ? 'Alert permanently failed after reaching max attempts'
          : 'Alert send failed; it will be retried with exponential backoff',
      );
      return true;
    }

    if (result && result.skipped) {
      const reason = result.reason === 'dry_run' ? 'dry_run' : 'skipped';
      await this._finish(claim, { status: 'skipped', error: reason });
      this.logger?.info(
        { event: 'alert_skipped', event_id: claim.row.eventId, event_type: claim.row.eventType, reason },
        'Alert marked skipped (dry-run mode); nothing was sent to WhatsApp',
      );
      return true;
    }

    await this._finish(claim, { status: 'sent' }, { sent: true });
    this._lastSendAt = this.now();
    this.logger?.info(
      { event: 'alert_sent', event_id: claim.row.eventId, event_type: claim.row.eventType },
      'Alert handed to WhatsApp for the admin',
    );
    return true;
  }
}
