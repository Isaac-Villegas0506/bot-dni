/**
 * HTTP API (built-in node:http, no framework, no CORS).
 *
 *   GET  /health   public, lightweight readiness snapshot (HTTP 200 while alive)
 *   GET  /status   Bearer: health + masked admin phone + safe config flags
 *   GET  /qr       Bearer: current WhatsApp QR as a PNG data URL (memory only)
 *   POST /notify   Bearer: strict schema, deduplicated, queued alert ingestion
 *
 * Tokens, QR values, full phone numbers, database URLs and decrypted session
 * material are never included in responses or logs.
 */
import { randomUUID } from 'node:crypto';
import { maskPhone, verifyBearerToken } from './auth.js';
import { HttpError, ServiceUnavailableError } from './errors.js';
import {
  MAX_BODY_BYTES,
  MAX_PAYLOAD_BYTES,
  NotificationService,
} from './notifications.js';
import { DEFAULT_QUEUE_OPTIONS } from './queue.js';
import { TokenBucket } from './rate-limit.js';
import { sanitizeError } from './sanitize.js';
import { DEFAULT_QR_TTL_MS } from './whatsapp.js';

export const NOTIFY_RATE_LIMIT = Object.freeze({ limit: 120, windowMs: 60_000 });

const SECURITY_HEADERS = Object.freeze({
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'no-referrer',
  'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'",
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
  'Strict-Transport-Security': 'max-age=31536000',
  'Cache-Control': 'no-store',
});

function applySecurityHeaders(res) {
  for (const [name, value] of Object.entries(SECURITY_HEADERS)) res.setHeader(name, value);
}

function sendJson(res, status, body, { close = false, headers } = {}) {
  if (res.writableEnded) return status;
  const payload = Buffer.from(JSON.stringify(body), 'utf8');
  res.statusCode = status;
  if (close) res.setHeader('Connection', 'close');
  if (headers) {
    for (const [name, value] of Object.entries(headers)) res.setHeader(name, value);
  }
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.setHeader('Content-Length', String(payload.length));
  res.end(payload);
  return status;
}

function errorBody(error) {
  const status = Number.isInteger(error?.status) ? error.status : 500;
  const body = {
    ok: false,
    error: status >= 500 && !error?.code ? 'internal_error' : error?.code ?? 'internal_error',
    message: status >= 500 && error?.code === undefined ? 'Internal server error.' : error?.message ?? 'Internal server error.',
  };
  if (Array.isArray(error?.details) && error.details.length > 0) body.details = error.details;
  return { status, body };
}

function unauthorized(res) {
  return sendJson(
    res,
    401,
    { ok: false, error: 'unauthorized', message: 'Unauthorized.' },
    { headers: { 'WWW-Authenticate': 'Bearer' } },
  );
}

function methodNotAllowed(res, allow) {
  return sendJson(
    res,
    405,
    { ok: false, error: 'method_not_allowed', message: 'Method not allowed.' },
    { headers: { Allow: allow } },
  );
}

function assertJsonContentType(req) {
  const raw = req.headers['content-type'];
  if (typeof raw !== 'string' || raw.trim() === '') {
    throw new HttpError(415, 'unsupported_media_type', 'Content-Type must be application/json.');
  }
  const [mediaType, ...params] = raw.split(';').map((part) => part.trim());
  if (mediaType.toLowerCase() !== 'application/json') {
    throw new HttpError(415, 'unsupported_media_type', 'Content-Type must be application/json.');
  }
  for (const param of params) {
    if (!param) continue;
    const idx = param.indexOf('=');
    const key = (idx === -1 ? param : param.slice(0, idx)).trim().toLowerCase();
    const value = idx === -1 ? '' : param.slice(idx + 1).trim().replace(/^"|"$/g, '').toLowerCase();
    if (key === 'charset' && value !== 'utf-8' && value !== 'utf8') {
      throw new HttpError(415, 'unsupported_media_type', 'Only UTF-8 JSON is supported.');
    }
  }
  const encoding = req.headers['content-encoding'];
  if (typeof encoding === 'string' && encoding.trim() !== '' && encoding.trim().toLowerCase() !== 'identity') {
    throw new HttpError(415, 'unsupported_media_type', 'Compressed request bodies are not supported.');
  }
}

/**
 * Read the request body with a hard byte limit. Content-Length is checked
 * up-front; chunked bodies are counted as they arrive.
 * @returns {Promise<Buffer>}
 */
function readBody(req, limitBytes) {
  return new Promise((resolve, reject) => {
    const contentLength = req.headers['content-length'];
    if (contentLength !== undefined) {
      const raw = Array.isArray(contentLength) ? contentLength.join(',') : String(contentLength);
      if (!/^\d+$/.test(raw)) {
        reject(new HttpError(400, 'invalid_request', 'Invalid Content-Length header.'));
        return;
      }
      if (Number(raw) > limitBytes) {
        reject(new HttpError(413, 'payload_too_large', `Request body must not exceed ${limitBytes} bytes.`));
        return;
      }
    }

    let size = 0;
    let settled = false;
    const chunks = [];
    const cleanup = () => {
      req.off('data', onData);
      req.off('end', onEnd);
      req.off('error', onError);
      req.off('aborted', onAborted);
    };
    const finish = (error) => {
      if (settled) return;
      settled = true;
      cleanup();
      if (error) reject(error);
      else resolve(Buffer.concat(chunks, size));
    };
    const onData = (chunk) => {
      if (settled) return;
      size += chunk.length;
      if (size > limitBytes) {
        finish(new HttpError(413, 'payload_too_large', `Request body must not exceed ${limitBytes} bytes.`));
        return;
      }
      chunks.push(chunk);
    };
    const onEnd = () => finish();
    const onError = () => finish(new HttpError(400, 'invalid_request', 'Request body could not be read.'));
    const onAborted = () => finish(new HttpError(400, 'invalid_request', 'Request was aborted.'));
    req.on('data', onData);
    req.on('end', onEnd);
    req.on('error', onError);
    req.on('aborted', onAborted);
  });
}

/**
 * Create the request handler.
 *
 * @param {object} options
 * @param {any} options.config validated config
 * @param {any} options.store alert store (insertNotification, claimNextDue, getHealthSnapshot)
 * @param {any} options.whatsapp WhatsAppManager-compatible ({getStatus, getQr, connected/state in status})
 * @param {any} options.queue {wake}
 * @param {any} [options.rateLimiter]
 * @param {any} [options.logger]
 * @param {number} [options.startedAt]
 * @param {() => number} [options.now]
 * @param {() => boolean} [options.shuttingDown]
 * @param {object} [options.queueOptions]
 * @param {number} [options.maxBodyBytes]
 * @param {number} [options.maxPayloadBytes]
 */
export function createHttpApp({
  config,
  store,
  whatsapp,
  queue,
  rateLimiter,
  logger,
  startedAt = Date.now(),
  now = () => Date.now(),
  shuttingDown = () => false,
  queueOptions = DEFAULT_QUEUE_OPTIONS,
  maxBodyBytes = MAX_BODY_BYTES,
  maxPayloadBytes = MAX_PAYLOAD_BYTES,
} = {}) {
  if (!config) throw new Error('createHttpApp requires config');
  if (!store) throw new Error('createHttpApp requires store');
  if (!whatsapp) throw new Error('createHttpApp requires whatsapp');
  if (!queue) throw new Error('createHttpApp requires queue');
  const limiter =
    rateLimiter ??
    new TokenBucket({ limit: NOTIFY_RATE_LIMIT.limit, windowMs: NOTIFY_RATE_LIMIT.windowMs, now });
  const notifier = new NotificationService({
    store,
    alertsEnabled: config.alertsEnabled,
    now: () => new Date(now()),
    maxPayloadBytes,
  });

  function healthPayload() {
    const snapshot = store.getHealthSnapshot?.() ?? {
      database: { ok: false, status: 'unknown' },
      counts: null,
    };
    const wa = whatsapp.getStatus();
    const dbOk = Boolean(snapshot?.database?.ok);
    const blockedReason = wa.send_blocked_reason ?? null;
    const senderReady = blockedReason === null;
    const deliveryReady = config.dryRun
      ? true
      : config.alertsEnabled
        ? Boolean(wa.connected) && senderReady
        : true;
    const counts = snapshot?.counts ?? {
      pending: null,
      sent: null,
      failed: null,
      skipped: null,
      total: null,
    };
    return {
      ok: dbOk && deliveryReady && !shuttingDown(),
      service: config.serviceName,
      version: config.version,
      connection: wa.state,
      connected: Boolean(wa.connected),
      qr_available: Boolean(wa.qr_available),
      sender_ready: senderReady,
      send_blocked_reason: blockedReason,
      queue: {
        pending: counts.pending,
        sent: counts.sent,
        failed: counts.failed,
        skipped: counts.skipped,
        total: counts.total,
      },
      database: {
        ok: dbOk,
        status: snapshot?.database?.status ?? 'unknown',
      },
      uptime_seconds: Math.max(0, Math.floor((now() - startedAt) / 1000)),
      last_connected_at: wa.last_connected_at ?? null,
    };
  }

  function statusPayload() {
    const health = healthPayload();
    const wa = whatsapp.getStatus();
    return {
      ...health,
      admin_phone_masked: maskPhone(config.adminPhone),
      sender: {
        expected_phone_masked: config.senderPhone ? maskPhone(config.senderPhone) : null,
        linked_phone_masked: wa.own_phone_masked ?? null,
        matches: wa.sender_matches ?? null,
        self_send_blocked: Boolean(wa.self_send_blocked),
        send_blocked_reason: wa.send_blocked_reason ?? null,
      },
      config: {
        node_env: config.nodeEnv,
        alerts_enabled: config.alertsEnabled,
        dry_run: config.dryRun,
        queue: {
          poll_interval_ms: queueOptions.pollIntervalMs,
          send_gap_ms: queueOptions.sendGapMs,
          max_attempts: queueOptions.maxAttempts,
          retry_base_ms: queueOptions.retryBaseMs,
          retry_max_ms: queueOptions.retryMaxMs,
        },
        notify: {
          rate_limit_per_minute: Math.round(limiter.limit * (60_000 / limiter.windowMs)),
          rate_limit_burst: limiter.capacity,
          body_limit_bytes: maxBodyBytes,
          payload_limit_bytes: maxPayloadBytes,
        },
        qr_ttl_seconds: Math.round(DEFAULT_QR_TTL_MS / 1000),
      },
      last_disconnect_code: wa.last_disconnect_code ?? null,
      reconnect_attempt: wa.reconnect_attempt ?? 0,
    };
  }

  async function dispatch(req, res, pathname) {
    const method = req.method ?? 'GET';

    if (pathname === '/health') {
      if (method !== 'GET') return methodNotAllowed(res, 'GET');
      if (shuttingDown()) {
        return sendJson(res, 503, {
          ok: false,
          error: 'shutting_down',
          service: config.serviceName,
          version: config.version,
        });
      }
      return sendJson(res, 200, healthPayload());
    }

    if (pathname !== '/status' && pathname !== '/qr' && pathname !== '/notify') {
      return sendJson(res, 404, { ok: false, error: 'not_found', message: 'Not found.' });
    }

    // Every non-health endpoint requires a valid Bearer token, compared in
    // constant time. No cookie/session auth, no CORS.
    if (!verifyBearerToken(req.headers.authorization, config.alertsToken)) {
      return unauthorized(res);
    }

    if (pathname === '/status') {
      if (method !== 'GET') return methodNotAllowed(res, 'GET');
      if (shuttingDown()) {
        return sendJson(res, 503, {
          ok: false,
          error: 'shutting_down',
          service: config.serviceName,
          version: config.version,
        });
      }
      return sendJson(res, 200, statusPayload());
    }

    if (pathname === '/qr') {
      if (method !== 'GET') return methodNotAllowed(res, 'GET');
      const qr = whatsapp.getQr(now());
      if (qr.available) {
        // `qr` is a convenience alias of `qr_data_url`; never the raw QR string.
        return sendJson(res, 200, {
          ok: true,
          qr_data_url: qr.qr_data_url,
          qr: qr.qr_data_url,
          expires_at: qr.expires_at,
          expires_in_seconds: qr.expires_in_seconds,
        });
      }
      if (qr.reason === 'already_connected') {
        return sendJson(res, 409, {
          ok: false,
          error: 'already_connected',
          message: 'WhatsApp is already connected; no QR is pending.',
        });
      }
      if (qr.reason === 'dry_run') {
        return sendJson(res, 409, {
          ok: false,
          error: 'dry_run',
          message: 'WA_DRY_RUN is enabled; no WhatsApp socket or QR exists in this mode.',
        });
      }
      return sendJson(res, 404, {
        ok: false,
        error: 'qr_not_available',
        message: 'No QR is pending right now. It appears shortly before pairing or after a session reset; scan it promptly.',
        qr_available: false,
        connection: whatsapp.getStatus().state,
      });
    }

    // ---- POST /notify ------------------------------------------------------
    if (method !== 'POST') return methodNotAllowed(res, 'POST');

    const rate = limiter.consume(1);
    if (!rate.allowed) {
      const retryAfterSeconds = Math.max(1, Math.ceil(rate.retryAfterMs / 1000));
      return sendJson(
        res,
        429,
        {
          ok: false,
          error: 'rate_limited',
          message: 'Too many alert requests; retry later.',
          retry_after_seconds: retryAfterSeconds,
        },
        { headers: { 'Retry-After': String(retryAfterSeconds) } },
      );
    }

    assertJsonContentType(req);
    const raw = await readBody(req, maxBodyBytes);
    let body;
    try {
      body = JSON.parse(raw.toString('utf8'));
    } catch {
      throw new HttpError(400, 'invalid_json', 'Request body must be valid JSON.');
    }

    let result;
    try {
      result = await notifier.submit(body);
    } catch (error) {
      if (error instanceof HttpError) throw error;
      if (error instanceof ServiceUnavailableError) {
        // Log the underlying cause safely; never return DB details.
        logger?.error(
          { event: 'notify_database_error', error: sanitizeError(error.cause ?? error) },
          'Could not record alert because PostgreSQL is unavailable',
        );
        return sendJson(
          res,
          503,
          {
            ok: false,
            error: 'service_unavailable',
            message: 'Database unavailable; the alert was not recorded. Retry later.',
          },
          { headers: { 'Retry-After': '5' } },
        );
      }
      throw error;
    }

    if (result.httpStatus === 202) queue.wake?.();
    return sendJson(res, result.httpStatus, result.body);
  }

  return async function handleRequest(req, res) {
    const requestStarted = now();
    const requestId = randomUUID();
    let route = 'unmatched';
    let status = 500;

    try {
      applySecurityHeaders(res);
      let pathname;
      try {
        const url = new URL(req.url ?? '/', 'http://localhost');
        pathname = url.pathname;
      } catch {
        throw new HttpError(400, 'invalid_request', 'Malformed request URL.');
      }
      if (pathname === '/health') route = 'health';
      else if (pathname === '/status') route = 'status';
      else if (pathname === '/qr') route = 'qr';
      else if (pathname === '/notify') route = 'notify';

      status = await dispatch(req, res, pathname);
    } catch (error) {
      if (error instanceof HttpError) {
        status = error.status;
        const closeConnection = status === 413 && !req.complete;
        if (closeConnection) {
          // The remainder of an oversized body is not read; close the socket
          // instead of leaving it in the keep-alive pipeline.
          try {
            req.resume();
          } catch {
            // ignore
          }
        }
        status = sendJson(res, status, errorBody(error), { close: closeConnection });
        if (status >= 500) {
          logger?.error(
            { event: 'request_failed', request_id: requestId, route, status, error: sanitizeError(error) },
            'Request failed',
          );
        } else if (status >= 400) {
          logger?.debug(
            { event: 'request_rejected', request_id: requestId, route, status, code: error.code },
            'Request rejected',
          );
        }
      } else if (error instanceof ServiceUnavailableError) {
        status = sendJson(
          res,
          503,
          {
            ok: false,
            error: 'service_unavailable',
            message: 'Service temporarily unavailable; please retry shortly.',
          },
          { headers: { 'Retry-After': '5' } },
        );
        logger?.error(
          { event: 'request_failed', request_id: requestId, route, error: sanitizeError(error.cause ?? error) },
          'Request failed because the service is unavailable',
        );
      } else {
        status = sendJson(res, 500, {
          ok: false,
          error: 'internal_error',
          message: 'Internal server error.',
        });
        logger?.error(
          { event: 'unhandled_request_error', request_id: requestId, route, error: sanitizeError(error) },
          'Unhandled error while processing request',
        );
      }
    } finally {
      const durationMs = Math.max(0, now() - requestStarted);
      const fields = {
        event: 'http_request',
        request_id: requestId,
        method: typeof req.method === 'string' ? req.method : 'UNKNOWN',
        route,
        status,
        duration_ms: durationMs,
      };
      if (route === 'health') logger?.debug(fields, 'HTTP request');
      else logger?.info(fields, 'HTTP request');
    }
  };
}
