/**
 * Entrypoint and wiring for the whatsapp-alerts microservice.
 *
 * Run:   npm start   (node src/server.js)
 * Local: copy .env.example to .env, fill it, then `npm start`.
 *
 * Startup order: validate env -> connect/migrate PostgreSQL (with retries) ->
 * listen on PORT -> load/decrypt WhatsApp auth state and open the socket ->
 * start the queue worker. Invalid env, DB init failure or an undecryptable
 * session exit non-zero with a safe message. Runtime DB/socket errors are
 * handled without crashing the process.
 */
import http from 'node:http';
import { realpathSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import dotenv from 'dotenv';
import { loadConfig } from './config.js';
import { deriveEncryptionKey } from './crypto.js';
import { ConfigError } from './errors.js';
import { NOTIFY_RATE_LIMIT, createHttpApp } from './http-app.js';
import { createLogger } from './logger.js';
import { PgAlertStore } from './persistence.js';
import { AlertQueue, DEFAULT_QUEUE_OPTIONS } from './queue.js';
import { TokenBucket } from './rate-limit.js';
import { sanitizeError } from './sanitize.js';
import { createPostgresAuthState, isAuthStateError } from './wa-auth-state.js';
import { WhatsAppManager } from './whatsapp.js';

/** Load `whatsapp-alerts/.env` when present (real env vars win). */
export function loadDotEnv() {
  try {
    dotenv.config({
      path: fileURLToPath(new URL('../.env', import.meta.url)),
      quiet: true,
    });
  } catch {
    // Missing/invalid .env is not fatal in production; required env vars are
    // validated explicitly by loadConfig().
  }
}

const defaultSleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Initialise the store (DDL + health) with a few retries for transient
 * database startup. Throws the last error when all attempts fail.
 */
export async function initializeStoreWithRetry(
  store,
  { logger, attempts = 5, delaysMs = [1000, 2000, 4000, 8000], sleep = defaultSleep } = {},
) {
  let lastError;
  for (let attempt = 1; attempt <= attempts; attempt++) {
    try {
      await store.init();
      return;
    } catch (error) {
      lastError = error;
      if (attempt < attempts) {
        logger?.warn(
          { event: 'database_init_retry', attempt, attempts, error: sanitizeError(error) },
          'Could not initialise PostgreSQL yet; retrying',
        );
        const delay = delaysMs[Math.min(attempt - 1, delaysMs.length - 1)] ?? 1000;
        await sleep(delay);
      }
    }
  }
  throw lastError;
}

/**
 * Create the HTTP server, WhatsApp manager, queue worker and start them.
 * The store must already be initialised (init/migrate + health).
 *
 * @param {object} options
 * @param {any} options.config validated config
 * @param {any} options.store initialised store
 * @param {any} [options.logger]
 * @param {string} [options.host]
 * @param {number} [options.port]
 * @param {() => number} [options.now]
 * @param {any} [options.rateLimiter]
 * @param {object} [options.queueOptions]
 * @param {object} [options.whatsappOptions]
 */
export async function startService({
  config,
  store,
  logger,
  host = '0.0.0.0',
  port = config?.port,
  now = () => Date.now(),
  rateLimiter,
  queueOptions = DEFAULT_QUEUE_OPTIONS,
  whatsappOptions = {},
} = {}) {
  if (!config) throw new Error('startService requires config');
  if (!store) throw new Error('startService requires store');

  const log = logger ?? createLogger({ level: config.nodeEnv === 'production' ? 'info' : 'debug' });
  const encryptionKey = deriveEncryptionKey(config.sessionEncryptionKey);
  let shuttingDown = false;
  const startedAt = now();

  const whatsapp = new WhatsAppManager({
    adminPhone: config.adminPhone,
    senderPhone: config.senderPhone,
    dryRun: config.dryRun,
    authStateFactory: () => createPostgresAuthState({ store, encryptionKey }),
    logger: log,
    now,
    ...whatsappOptions,
  });
  const queue = new AlertQueue({ store, transport: whatsapp, logger: log, now, ...queueOptions });
  // Process due alerts as soon as the WhatsApp connection opens.
  whatsapp.on('open', () => queue.wake());

  const limiter =
    rateLimiter ??
    new TokenBucket({ limit: NOTIFY_RATE_LIMIT.limit, windowMs: NOTIFY_RATE_LIMIT.windowMs, now });
  const handler = createHttpApp({
    config,
    store,
    whatsapp,
    queue,
    rateLimiter: limiter,
    logger: log,
    startedAt,
    now,
    shuttingDown: () => shuttingDown,
    queueOptions,
  });

  const server = http.createServer(handler);
  server.headersTimeout = 10_000;
  server.requestTimeout = 15_000;
  server.keepAliveTimeout = 5_000;
  server.maxHeadersCount = 100;
  server.on('clientError', (_error, socket) => {
    if (socket.writable) socket.end('HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n');
    else socket.destroy();
  });

  try {
    await new Promise((resolve, reject) => {
      const onError = (error) => reject(error);
      server.once('error', onError);
      server.listen(port, host, () => {
        server.off('error', onError);
        resolve();
      });
    });
  } catch (error) {
    encryptionKey.fill(0);
    throw error;
  }
  server.on('error', (error) => {
    log.error({ event: 'http_server_error', error: sanitizeError(error) }, 'HTTP server error');
  });

  const healthTimer = setInterval(() => {
    void store.refreshHealth?.().catch(() => {});
  }, 5000);
  healthTimer.unref?.();

  try {
    // In dry-run mode this only flips state to 'dry_run'; no socket is created.
    await whatsapp.start();
    queue.start();
  } catch (error) {
    shuttingDown = true;
    clearInterval(healthTimer);
    try {
      await queue.stop();
    } catch {
      // Best-effort cleanup before rethrowing the startup error.
    }
    try {
      await whatsapp.stop();
    } catch {
      // Best-effort cleanup before rethrowing the startup error.
    }
    await new Promise((resolve) => {
      server.close(() => resolve());
      server.closeAllConnections?.();
    });
    encryptionKey.fill(0);
    throw error;
  }

  const address = server.address();
  const actualPort = address && typeof address === 'object' ? address.port : port;
  log.info(
    {
      event: 'service_started',
      port: actualPort,
      node_env: config.nodeEnv,
      alerts_enabled: config.alertsEnabled,
      dry_run: config.dryRun,
    },
    'whatsapp-alerts service started',
  );

  let stopPromise = null;

  /**
   * Graceful shutdown: stop accepting requests, stop the queue after the
   * in-flight row settles, close WhatsApp without logging out (session stays
   * persisted), zero the derived encryption key, close the DB pool.
   */
  async function stop({ closeStore = true } = {}) {
    if (stopPromise) return stopPromise;
    stopPromise = (async () => {
      shuttingDown = true;
      clearInterval(healthTimer);
      const closed = new Promise((resolve) => server.close(() => resolve()));
      server.closeIdleConnections?.();
      try {
        await queue.stop();
      } catch (error) {
        log.warn({ event: 'queue_stop_error', error: sanitizeError(error) }, 'Error while stopping the alert queue');
      }
      try {
        await whatsapp.stop();
      } catch (error) {
        log.warn({ event: 'whatsapp_stop_error', error: sanitizeError(error) }, 'Error while stopping WhatsApp');
      }
      encryptionKey.fill(0);
      const forceTimer = setTimeout(() => {
        server.closeAllConnections?.();
      }, 3000);
      forceTimer.unref?.();
      await closed;
      clearTimeout(forceTimer);
      if (closeStore) {
        try {
          await store.close?.();
        } catch (error) {
          log.warn({ event: 'store_close_error', error: sanitizeError(error) }, 'Error while closing PostgreSQL pool');
        }
      }
    })();
    return stopPromise;
  }

  return {
    server,
    port: actualPort,
    host,
    whatsapp,
    queue,
    store,
    rateLimiter: limiter,
    logger: log,
    stop,
  };
}

/** Process entrypoint. */
export async function main() {
  loadDotEnv();

  let config;
  try {
    config = loadConfig(process.env);
  } catch (error) {
    const message = error instanceof ConfigError ? error.message : 'Invalid configuration.';
    process.stderr.write(`[whatsapp-alerts] ${message}\n`);
    process.exitCode = 1;
    return;
  }

  const log = createLogger({ level: config.nodeEnv === 'production' ? 'info' : 'debug' });
  const store = new PgAlertStore({ connectionString: config.databaseUrl, logger: log });

  let runtime;
  try {
    await initializeStoreWithRetry(store, { logger: log });
    runtime = await startService({ config, store, logger: log });
  } catch (error) {
    if (isAuthStateError(error)) {
      log.error(
        { event: 'startup_failed', reason: 'auth_state', error: sanitizeError(error) },
        `Could not load the stored WhatsApp session: ${error.message} The wa_alerts_auth_* rows were NOT modified.`,
      );
    } else {
      log.error({ event: 'startup_failed', error: sanitizeError(error) }, 'Could not start whatsapp-alerts');
    }
    try {
      await store.close();
    } catch {
      // ignore
    }
    process.exitCode = 1;
    return;
  }

  let stopping = false;
  const shutdown = async (reason, code) => {
    if (stopping) {
      // Second signal / fatal error during shutdown: do not wait indefinitely.
      process.exit(code === 0 ? 1 : code);
    }
    stopping = true;
    log.info({ event: 'shutting_down', reason }, 'Shutting down whatsapp-alerts');
    const force = setTimeout(() => {
      log.error({ event: 'shutdown_timeout' }, 'Graceful shutdown timed out; forcing exit');
      process.exit(1);
    }, 12_000);
    force.unref?.();
    try {
      await runtime.stop();
    } catch (error) {
      log.error({ event: 'shutdown_error', error: sanitizeError(error) }, 'Error during graceful shutdown');
    }
    clearTimeout(force);
    process.exit(code);
  };

  process.once('SIGTERM', () => {
    void shutdown('SIGTERM', 0);
  });
  process.once('SIGINT', () => {
    void shutdown('SIGINT', 0);
  });
  process.on('unhandledRejection', (reason) => {
    log.error(
      { event: 'unhandled_rejection', error: sanitizeError(reason) },
      'Unhandled promise rejection; shutting down',
    );
    void shutdown('unhandledRejection', 1);
  });
  process.on('uncaughtException', (error) => {
    log.error({ event: 'uncaught_exception', error: sanitizeError(error) }, 'Uncaught exception; shutting down');
    void shutdown('uncaughtException', 1);
  });
}

const isMain = (() => {
  try {
    return Boolean(process.argv[1]) && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url));
  } catch {
    return false;
  }
})();

if (isMain) {
  main().catch((error) => {
    process.stderr.write(`[whatsapp-alerts] Fatal startup error: ${sanitizeError(error).message}\n`);
    process.exit(1);
  });
}
