/**
 * WhatsApp transport for the alert service (Baileys 7.x, multi-device linked
 * device). This module is send-only:
 *   - no messages.upsert listener, no auto-replies, no read receipts, no
 *     conversations, no groups, no client messaging;
 *   - the ONLY destination is the fixed one-to-one JID built from ADMIN_PHONE;
 *   - markOnlineOnConnect=false and syncFullHistory=false.
 *
 * It owns QR generation (memory only, never logged/persisted), credential
 * saving, and reconnection with capped exponential backoff. Session-invalid
 * disconnects clear the stored auth rows so a fresh QR can be scanned.
 *
 * Reconnect model: makeWASocket's default autoConnect behaviour destroys the
 * socket when the connection closes. We create a fresh socket per attempt,
 * reusing the same auth state for transient disconnects and a fresh auth state
 * after a logout/session reset.
 */
import { EventEmitter } from 'node:events';
import makeWASocket from 'baileys';
import QRCode from 'qrcode';
import { maskPhone } from './auth.js';
import { NotConnectedError, SenderMismatchError } from './errors.js';
import { createBaileysLogger } from './logger.js';
import { sanitizeError } from './sanitize.js';
import { isAuthStateError } from './wa-auth-state.js';

export const DEFAULT_QR_TTL_MS = 60_000;
export const DEFAULT_RECONNECT_BASE_MS = 1000;
export const DEFAULT_RECONNECT_MAX_MS = 60_000;

/** Disconnect codes that mean the stored session is unusable and must be cleared. */
export const AUTH_RESET_CODES = Object.freeze(new Set([401, 403, 411, 419]));
const RESTART_REQUIRED_CODE = 515;
const CONNECTION_REPLACED_CODE = 440;

/**
 * Extract the phone digits from a WhatsApp JID/string. Device suffixes are
 * stripped ("51928669585:12@s.whatsapp.net" -> "51928669585"). LIDs, groups,
 * broadcasts and newsletters are NOT phone numbers and return null.
 * @param {unknown} value
 * @returns {string|null}
 */
export function phoneDigitsFromJid(value) {
  if (value === null || value === undefined) return null;
  const raw = String(value).trim();
  if (!raw) return null;
  const at = raw.indexOf('@');
  let local = raw;
  if (at !== -1) {
    const server = raw.slice(at + 1).toLowerCase();
    if (!['s.whatsapp.net', 'c.us'].includes(server)) return null;
    local = raw.slice(0, at);
  }
  const digits = local.split(':')[0].replace(/\D+/g, '');
  return /^\d{8,15}$/.test(digits) ? digits : null;
}

/**
 * Capped exponential reconnect delay: base, 2*base, 4*base, ...
 * @param {number} attempt 1-based attempt number
 * @param {{baseMs?: number, maxMs?: number}} [options]
 */
export function computeReconnectDelay(
  attempt,
  { baseMs = DEFAULT_RECONNECT_BASE_MS, maxMs = DEFAULT_RECONNECT_MAX_MS } = {},
) {
  const n = Math.max(1, Math.trunc(attempt));
  return Math.min(maxMs, baseMs * 2 ** (n - 1));
}

function defaultQrToDataUrl(qr) {
  return QRCode.toDataURL(qr, {
    errorCorrectionLevel: 'M',
    margin: 2,
    width: 360,
  });
}

export class WhatsAppManager extends EventEmitter {
  /**
   * @param {object} options
   * @param {string} options.adminPhone normalized digits (10-15), including country code
   * @param {string} options.senderPhone expected linked sender digits (10-15); must differ from adminPhone
   * @param {() => Promise<{state: any, saveCreds: Function, clear: Function, dispose?: Function, flush?: Function}>} [options.authStateFactory]
   * @param {any} options.logger
   * @param {boolean} [options.dryRun]
   * @param {(qr: string) => Promise<string>} [options.qrToDataUrl]
   * @param {(config: any) => any} [options.makeSocket]
   * @param {() => number} [options.now]
   */
  constructor({
    adminPhone,
    senderPhone,
    authStateFactory,
    logger,
    dryRun = false,
    qrToDataUrl = defaultQrToDataUrl,
    makeSocket = makeWASocket,
    now = () => Date.now(),
    reconnectBaseMs = DEFAULT_RECONNECT_BASE_MS,
    reconnectMaxMs = DEFAULT_RECONNECT_MAX_MS,
    qrTtlMs = DEFAULT_QR_TTL_MS,
    version,
  } = {}) {
    super();
    if (typeof adminPhone !== 'string' || !/^\d{10,15}$/.test(adminPhone)) {
      throw new TypeError('WhatsAppManager requires a normalized admin phone (10-15 digits)');
    }
    if (typeof senderPhone !== 'string' || !/^\d{10,15}$/.test(senderPhone)) {
      throw new TypeError('WhatsAppManager requires a normalized sender phone (10-15 digits)');
    }
    if (senderPhone === adminPhone) {
      throw new TypeError('senderPhone must differ from adminPhone: the sender must never message its own chat');
    }
    if (!dryRun && typeof authStateFactory !== 'function') {
      throw new TypeError('WhatsAppManager requires authStateFactory unless dryRun is enabled');
    }
    if (typeof makeSocket !== 'function') throw new TypeError('makeSocket must be a function');
    if (typeof qrToDataUrl !== 'function') throw new TypeError('qrToDataUrl must be a function');
    for (const [name, value] of Object.entries({ reconnectBaseMs, reconnectMaxMs, qrTtlMs })) {
      if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) {
        throw new TypeError(`${name} must be a positive number`);
      }
    }
    if (reconnectMaxMs < reconnectBaseMs) throw new TypeError('reconnectMaxMs must be >= reconnectBaseMs');

    this.adminPhone = adminPhone;
    this.adminJid = `${adminPhone}@s.whatsapp.net`;
    this.senderPhone = senderPhone;
    this.senderJid = `${senderPhone}@s.whatsapp.net`;
    this._authStateFactory = authStateFactory;
    this.logger = logger;
    this.dryRun = Boolean(dryRun);
    this._qrToDataUrl = qrToDataUrl;
    this._makeSocket = makeSocket;
    this.now = now;
    this.reconnectBaseMs = reconnectBaseMs;
    this.reconnectMaxMs = reconnectMaxMs;
    this.qrTtlMs = qrTtlMs;
    this.version = version;

    this.state = this.dryRun ? 'dry_run' : 'idle';
    this.connected = false;
    this.ownPhone = null;
    this.lastConnectedAt = null;
    this.lastDisconnect = null;
    this.sock = null;
    this.authState = null;
    this.reconnectTimer = null;

    this._running = false;
    this._stopping = false;
    this._stopPromise = null;
    this._handlers = null;
    this._generation = 0;
    this._reconnectAttempt = 0;
    this._pendingAuthClear = false;
    this._qr = null;
    this._qrSeq = 0;
  }

  _refreshOwnPhone() {
    const candidates = [
      this.sock?.user?.id,
      this.authState?.state?.creds?.me?.id,
      this.authState?.state?.creds?.me?.phoneNumber,
    ];
    for (const candidate of candidates) {
      const digits = phoneDigitsFromJid(candidate);
      if (digits) {
        this.ownPhone = digits;
        return digits;
      }
    }
    return this.ownPhone;
  }

  _selfSendBlocked() {
    return Boolean(this.ownPhone && this.ownPhone === this.adminPhone);
  }

  /** True only when the linked session is verified as SENDER_PHONE. */
  _senderMatches() {
    return Boolean(this.ownPhone && this.ownPhone === this.senderPhone && !this._selfSendBlocked());
  }

  /**
   * Why sending is currently blocked by the sender/session check, or null
   * when the linked session is verified as the configured sender.
   * @returns {'not_connected'|'sender_is_admin'|'sender_unknown'|'sender_mismatch'|null}
   */
  _sendBlockReason() {
    if (this.dryRun) return null;
    if (!this.connected || this.state !== 'open') return 'not_connected';
    if (this._selfSendBlocked()) return 'sender_is_admin';
    if (!this.ownPhone) return 'sender_unknown';
    if (this.ownPhone !== this.senderPhone) return 'sender_mismatch';
    return null;
  }

  // ------------------------------------------------------------------
  // Public API
  // ------------------------------------------------------------------

  /** Start the connection loop. Resolves once the first socket is created. */
  async start() {
    if (this.dryRun) {
      this._running = true;
      this._stopping = false;
      this.state = 'dry_run';
      this.connected = false;
      return;
    }
    if (this._running) return;
    this._running = true;
    this._stopping = false;
    try {
      await this._connect();
    } catch (error) {
      if (isAuthStateError(error)) {
        // Fail loudly at startup: never silently discard an undecryptable
        // session. The caller logs the safe message and exits.
        this._running = false;
        this.state = 'error';
        throw error;
      }
      this.logger?.error(
        { event: 'whatsapp_connect_failed', error: sanitizeError(error) },
        'Could not create the WhatsApp socket; will retry with backoff',
      );
      this._reconnectAttempt += 1;
      this._scheduleReconnect(
        computeReconnectDelay(this._reconnectAttempt, {
          baseMs: this.reconnectBaseMs,
          maxMs: this.reconnectMaxMs,
        }),
        'connect_failed',
      );
    }
  }

  /** Stop reconnecting, close the socket without logging out, flush saved creds. */
  stop() {
    if (this._stopPromise) return this._stopPromise;
    this._stopPromise = this._doStop();
    return this._stopPromise;
  }

  /**
   * True only when it is safe to hand a message to WhatsApp: connected, and
   * the linked session is verified as the configured SENDER_PHONE (and is not
   * the admin recipient, which would be the sender's own chat).
   */
  isReadyForSending() {
    if (this.dryRun) return !this._stopping;
    return (
      this._running &&
      !this._stopping &&
      this.connected &&
      this.state === 'open' &&
      this.sock !== null &&
      typeof this.sock.sendMessage === 'function' &&
      this._sendBlockReason() === null
    );
  }

  /**
   * Send a text alert to the fixed admin recipient. There is no recipient
   * parameter by design. In dry-run mode nothing is sent and the caller marks
   * the row as skipped.
   * @param {string} message
   * @returns {Promise<{skipped: true, reason: 'dry_run'} | {skipped: false, messageId: string}>}
   */
  async sendToAdmin(message) {
    if (this.dryRun) return { skipped: true, reason: 'dry_run' };
    if (typeof message !== 'string' || message.trim().length === 0) {
      throw new Error('Refusing to send an empty alert message');
    }
    const blocked = this._sendBlockReason();
    if (blocked === 'not_connected') throw new NotConnectedError();
    if (blocked) throw new SenderMismatchError(blocked);
    if (!this.isReadyForSending()) throw new NotConnectedError();
    const sock = this.sock;
    if (!sock) throw new NotConnectedError();
    const jid = this.adminJid;
    // Defence in depth: the JID is the fixed one-to-one admin JID, never a
    // group, broadcast, newsletter or any caller-supplied destination.
    if (
      jid !== `${this.adminPhone}@s.whatsapp.net` ||
      !/^\d{10,15}@s\.whatsapp\.net$/.test(jid) ||
      jid.includes('@g.us') ||
      jid.includes('broadcast') ||
      jid.includes('newsletter')
    ) {
      throw new Error('Refusing to send: invalid admin destination');
    }
    // Invariant: never send to the sender's own chat, even if the JIDs were
    // somehow misconfigured. (The constructor already rejects sender==admin.)
    if (jid === this.senderJid) {
      throw new SenderMismatchError('sender_is_admin');
    }
    const sent = await sock.sendMessage(jid, { text: message });
    if (!sent || !sent.key || !sent.key.id) {
      throw new Error('WhatsApp did not confirm the send (no message id returned)');
    }
    return { skipped: false, messageId: String(sent.key.id) };
  }

  /**
   * Safe connection status for /health and /status: no full phone number,
   * JID, QR value or session material is ever returned.
   */
  getStatus() {
    const qrAvailable =
      !this.dryRun &&
      !this.connected &&
      this.state !== 'open' &&
      this._qr !== null &&
      this.now() < this._qr.expiresAt.getTime();
    const blocked = this._sendBlockReason();
    return {
      state: this.state,
      connected: this.connected,
      qr_available: qrAvailable,
      own_phone_masked: this.ownPhone ? maskPhone(this.ownPhone) : null,
      expected_sender_masked: maskPhone(this.senderPhone),
      sender_matches: this.dryRun || !this.ownPhone ? null : this._senderMatches(),
      sender_is_admin: this._selfSendBlocked(),
      self_send_blocked: this._selfSendBlocked(),
      send_blocked_reason: blocked,
      last_connected_at: this.lastConnectedAt ? this.lastConnectedAt.toISOString() : null,
      last_disconnect_code: this.lastDisconnect?.code ?? null,
      reconnect_attempt: this._reconnectAttempt,
    };
  }

  /**
   * Current QR data URL if a non-expired QR is pending. The raw QR payload is
   * never stored or returned.
   * @param {number} [nowMs]
   */
  getQr(nowMs = this.now()) {
    if (this.dryRun) return { available: false, reason: 'dry_run' };
    if (this.connected || this.state === 'open') return { available: false, reason: 'already_connected' };
    const qr = this._qr;
    if (!qr) return { available: false, reason: 'qr_not_available' };
    if (nowMs >= qr.expiresAt.getTime()) {
      this._qr = null;
      return { available: false, reason: 'qr_not_available' };
    }
    return {
      available: true,
      qr_data_url: qr.dataUrl,
      expires_at: qr.expiresAt.toISOString(),
      expires_in_seconds: Math.max(0, Math.ceil((qr.expiresAt.getTime() - nowMs) / 1000)),
    };
  }

  // ------------------------------------------------------------------
  // Internal: connection lifecycle
  // ------------------------------------------------------------------

  _clearReconnectTimer() {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  _clearQr() {
    this._qr = null;
    this._qrSeq += 1;
  }

  async _clearStoredAuth() {
    if (this.authState) {
      const auth = this.authState;
      await auth.clear();
      this.authState = null;
    }
    this.ownPhone = null;
    this._pendingAuthClear = false;
  }

  async _connect() {
    if (!this._running || this._stopping || this.dryRun) return;
    this._clearReconnectTimer();
    this.state = 'connecting';
    this.connected = false;
    this._clearQr();

    if (this._pendingAuthClear) {
      // Retry a previously failed auth clear before creating a new socket.
      if (this.authState) {
        await this.authState.clear();
        this.authState = null;
      }
      this._pendingAuthClear = false;
      if (!this._running || this._stopping) return;
    }

    if (!this.authState) {
      this.authState = await this._authStateFactory();
    }
    // Always re-derive the linked sender from the current auth state; never
    // keep a stale number from a previous pairing/session.
    this.ownPhone = null;
    this._refreshOwnPhone();
    if (!this._running || this._stopping) return;
    if (!this.authState || !this.authState.state) throw new Error('Auth state factory returned no state');

    const gen = ++this._generation;
    const onConnectionUpdate = (update) => {
      this._onConnectionUpdate(gen, update);
    };
    const onCredsUpdate = () => {
      this._onCredsUpdate(gen);
    };

    const socketConfig = {
      auth: this.authState.state,
      logger: createBaileysLogger(this.logger),
      markOnlineOnConnect: false,
      syncFullHistory: false,
      shouldSyncHistoryMessage: () => false,
      connectTimeoutMs: 20_000,
      keepAliveIntervalMs: 30_000,
      defaultQueryTimeoutMs: 60_000,
    };
    if (this.version) socketConfig.version = this.version;

    const sock = this._makeSocket(socketConfig);
    if (!sock || !sock.ev || typeof sock.ev.on !== 'function') {
      throw new Error('Baileys socket did not expose an event emitter');
    }
    // Only these two event names are ever registered. No messages.upsert, no
    // read receipts, no business/chat handlers.
    sock.ev.on('connection.update', onConnectionUpdate);
    sock.ev.on('creds.update', onCredsUpdate);
    this.sock = sock;
    this._handlers = { onConnectionUpdate, onCredsUpdate };
    this.logger?.info({ event: 'whatsapp_connecting' }, 'Opening WhatsApp connection');
  }

  _detachSocket(sock, handlers) {
    if (!sock || !handlers) return;
    try {
      sock.ev.off('connection.update', handlers.onConnectionUpdate);
      sock.ev.off('creds.update', handlers.onCredsUpdate);
    } catch {
      // Best-effort listener cleanup on a dying socket.
    }
  }

  _onCredsUpdate(gen) {
    if (gen !== this._generation || !this._running || this._stopping || this.dryRun) return;
    const auth = this.authState;
    if (!auth?.saveCreds) return;
    Promise.resolve()
      .then(() => auth.saveCreds())
      .catch((error) => {
        this.logger?.error(
          { event: 'whatsapp_creds_save_failed', error: sanitizeError(error) },
          'Could not persist WhatsApp credentials to PostgreSQL',
        );
      });
  }

  _onConnectionUpdate(gen, update) {
    if (gen !== this._generation || !this._running || this._stopping || this.dryRun) return;
    if (!update || typeof update !== 'object') return;

    if (typeof update.qr === 'string' && update.qr.length > 0) {
      void this._handleQr(update.qr, gen);
    }

    if (update.connection === 'open') {
      this.state = 'open';
      this.connected = true;
      this._refreshOwnPhone();
      this._clearQr();
      this.lastConnectedAt = new Date(this.now());
      this.lastDisconnect = null;
      this._reconnectAttempt = 0;
      const blocked = this._sendBlockReason();
      this.logger?.info(
        {
          event: 'whatsapp_connected',
          linked_sender_masked: this.ownPhone ? maskPhone(this.ownPhone) : null,
          sender_matches: this._senderMatches(),
          self_send_blocked: this._selfSendBlocked(),
        },
        blocked === null
          ? 'WhatsApp connection open; alerts can be delivered'
          : 'WhatsApp connection open, but sending is blocked until the configured sender number is linked',
      );
      if (blocked !== null) {
        this.logger?.warn(
          {
            event: 'whatsapp_sender_blocked',
            reason: blocked,
            linked_sender_masked: this.ownPhone ? maskPhone(this.ownPhone) : null,
            expected_sender_masked: maskPhone(this.senderPhone),
          },
          'Linked WhatsApp session is not the configured sender; refusing to send alerts to avoid using the wrong account or the sender self-chat',
        );
      }
      this.emit('open');
      return;
    }

    if (update.connection === 'close') {
      this._onConnectionClose(gen, update);
    }
  }

  _onConnectionClose(gen, update) {
    if (gen !== this._generation) return;
    const sock = this.sock;
    const handlers = this._handlers;
    this.sock = null;
    this._handlers = null;
    this._detachSocket(sock, handlers);
    // Invalidate every callback belonging to the old socket.
    this._generation += 1;

    this.connected = false;
    this.ownPhone = null;
    this._clearQr();
    this.state = 'closed';

    const error = update?.lastDisconnect?.error;
    const statusCode = Number.isInteger(error?.output?.statusCode) ? error.output.statusCode : undefined;
    this.lastDisconnect = { code: statusCode ?? null, at: new Date(this.now()).toISOString() };
    this.logger?.warn(
      {
        event: 'whatsapp_disconnected',
        status_code: statusCode ?? null,
        error: error ? sanitizeError(error) : undefined,
      },
      'WhatsApp connection closed',
    );
    this.emit('close');

    if (!this._running || this._stopping) return;
    void this._handleDisconnect(statusCode).catch((err) => {
      this.logger?.error(
        { event: 'whatsapp_reconnect_error', error: sanitizeError(err) },
        'Failed to schedule WhatsApp reconnect; will retry with backoff',
      );
      if (!this._running || this._stopping) return;
      this._reconnectAttempt += 1;
      this._scheduleReconnect(
        computeReconnectDelay(this._reconnectAttempt, {
          baseMs: this.reconnectBaseMs,
          maxMs: this.reconnectMaxMs,
        }),
        'reconnect_error',
      );
    });
  }

  async _handleDisconnect(statusCode) {
    if (!this._running || this._stopping) return;
    let attempt;
    let delay;
    let reason;

    if (AUTH_RESET_CODES.has(statusCode)) {
      this.logger?.warn(
        { event: 'whatsapp_session_invalid', status_code: statusCode },
        'WhatsApp session logged out or invalid; clearing stored auth and requesting a new QR',
      );
      try {
        await this._clearStoredAuth();
      } catch (error) {
        this._pendingAuthClear = true;
        this.logger?.error(
          { event: 'whatsapp_auth_clear_failed', error: sanitizeError(error) },
          'Could not clear stored WhatsApp auth rows; will retry before the next pairing attempt',
        );
      }
      if (statusCode === 401) {
        // Expected after a real logout: start a clean pairing flow promptly.
        this._reconnectAttempt = 0;
        attempt = 1;
      } else {
        // Forbidden/mismatch codes: clear auth but still back off, so a banned
        // or misconfigured number does not hammer WhatsApp.
        this._reconnectAttempt += 1;
        attempt = this._reconnectAttempt;
      }
      delay = computeReconnectDelay(attempt, { baseMs: this.reconnectBaseMs, maxMs: this.reconnectMaxMs });
      reason = 'auth_reset';
    } else if (statusCode === RESTART_REQUIRED_CODE) {
      // Expected right after pairing; reconnect promptly to finish the login.
      this._reconnectAttempt = 0;
      delay = Math.min(this.reconnectBaseMs, this.reconnectMaxMs);
      reason = 'restart_required';
    } else {
      this._reconnectAttempt += 1;
      delay = computeReconnectDelay(this._reconnectAttempt, {
        baseMs: this.reconnectBaseMs,
        maxMs: this.reconnectMaxMs,
      });
      if (statusCode === CONNECTION_REPLACED_CODE) {
        reason = 'connection_replaced';
        this.logger?.warn(
          { event: 'whatsapp_connection_replaced', status_code: statusCode },
          'Another WhatsApp client opened this session; reconnecting with backoff',
        );
      } else {
        reason = 'disconnected';
      }
    }

    this._scheduleReconnect(delay, reason);
  }

  _scheduleReconnect(delayMs, reason) {
    if (!this._running || this._stopping || this.dryRun) return;
    this._clearReconnectTimer();
    this.state = 'reconnecting';
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      if (!this._running || this._stopping) return;
      this._connect().catch((error) => {
        if (isAuthStateError(error)) {
          this.logger?.error(
            { event: 'whatsapp_auth_state_error', error: sanitizeError(error) },
            'Stored WhatsApp auth state could not be read and was NOT cleared automatically; check SESSION_ENCRYPTION_KEY or clear the wa_alerts_auth_* tables and scan a new QR',
          );
        } else {
          this.logger?.error(
            { event: 'whatsapp_connect_failed', error: sanitizeError(error) },
            'Could not reconnect to WhatsApp; will retry with backoff',
          );
        }
        if (!this._running || this._stopping) return;
        this._reconnectAttempt += 1;
        this._scheduleReconnect(
          computeReconnectDelay(this._reconnectAttempt, {
            baseMs: this.reconnectBaseMs,
            maxMs: this.reconnectMaxMs,
          }),
          'connect_failed',
        );
      });
    }, delayMs);
    this.logger?.info(
      { event: 'whatsapp_reconnect_scheduled', delay_ms: delayMs, reason },
      'Scheduled WhatsApp reconnect',
    );
  }

  async _handleQr(qr, gen) {
    const seq = ++this._qrSeq;
    const generatedAtMs = this.now();
    try {
      const dataUrl = await this._qrToDataUrl(qr);
      if (
        gen !== this._generation ||
        seq !== this._qrSeq ||
        !this._running ||
        this._stopping ||
        this.state === 'open' ||
        this.connected
      ) {
        return;
      }
      if (typeof dataUrl !== 'string' || !dataUrl.startsWith('data:image/')) {
        throw new Error('QR renderer returned an invalid data URL');
      }
      this._qr = {
        dataUrl,
        generatedAt: new Date(generatedAtMs),
        expiresAt: new Date(generatedAtMs + this.qrTtlMs),
      };
      // Only the fact that a QR is ready is logged; never the QR payload/data URL.
      this.logger?.info(
        { event: 'whatsapp_qr_ready', expires_at: this._qr.expiresAt.toISOString() },
        'WhatsApp QR ready; retrieve it through the authenticated /qr endpoint',
      );
      this.emit('qr');
    } catch (error) {
      if (seq === this._qrSeq) this._qr = null;
      this.logger?.error(
        { event: 'whatsapp_qr_render_failed', error: sanitizeError(error) },
        'Could not render the WhatsApp QR as a data URL',
      );
    }
  }

  async _doStop() {
    this._stopping = true;
    this._running = false;
    this._clearReconnectTimer();
    this._generation += 1;
    this._clearQr();

    const sock = this.sock;
    const handlers = this._handlers;
    this.sock = null;
    this._handlers = null;
    this._detachSocket(sock, handlers);
    this.connected = false;
    this.ownPhone = null;
    this.state = 'closed';

    if (this.dryRun) return;
    if (sock) {
      try {
        // end() closes the websocket without calling logout(), preserving the
        // linked-device session in PostgreSQL for the next start.
        await sock.end(undefined);
      } catch (error) {
        this.logger?.warn(
          { event: 'whatsapp_close_error', error: sanitizeError(error) },
          'Error while closing the WhatsApp socket during shutdown',
        );
      }
    }
    const auth = this.authState;
    if (auth) {
      try {
        await auth.flush?.();
      } catch {
        // flush never throws by contract; ignore defensively.
      }
      try {
        auth.dispose?.();
      } catch {
        // best-effort
      }
      this.authState = null;
    }
    this.emit('state');
  }
}
