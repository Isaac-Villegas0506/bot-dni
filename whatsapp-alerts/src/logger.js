/**
 * Minimal structured JSON logger with redaction. No dependency besides the
 * sanitizers. The logger is deliberately conservative: sensitive-looking
 * field names are redacted, digit runs are masked and values are truncated.
 */
import { maskDigitRuns, redactSecretsInText, sanitizeError, truncateText } from './sanitize.js';

export const LOG_LEVELS = Object.freeze({ debug: 10, info: 20, warn: 30, error: 40, silent: 100 });

const SENSITIVE_KEY_RE =
  /(pass(word|wd|phrase)?|contrasena|contrasenia|secret|token|authorization|auth$|cookie|session|api[_-]?key|private[_-]?key|encryption[_-]?key|credential|qr(_?(data|value|url|code))?|phone|telefono|numero|database[_-]?url|dsn|^key$)/i;

function sanitizeLogString(value) {
  return truncateText(maskDigitRuns(redactSecretsInText(value)), 600);
}

function sanitizeLogValue(value, depth = 0, seen = new WeakSet()) {
  if (value === null || value === undefined) return value;
  if (typeof value === 'string') return sanitizeLogString(value);
  if (typeof value === 'number' || typeof value === 'boolean') return value;
  if (typeof value === 'bigint') return value.toString();
  if (value instanceof Error) return sanitizeError(value);
  if (typeof value !== 'object') return sanitizeLogString(String(value));
  if (depth >= 4) return '[truncated]';
  if (seen.has(value)) return '[circular]';
  seen.add(value);
  if (Array.isArray(value)) {
    return value.slice(0, 25).map((item) => sanitizeLogValue(item, depth + 1, seen));
  }
  const out = {};
  let keys = 0;
  for (const key of Object.keys(value)) {
    if (++keys > 40) break;
    if (SENSITIVE_KEY_RE.test(key)) {
      out[key] = '[redacted]';
    } else {
      out[key] = sanitizeLogValue(value[key], depth + 1, seen);
    }
  }
  return out;
}

/**
 * @param {{level?: keyof typeof LOG_LEVELS, name?: string, stream?: {write: Function}, now?: () => Date}} [options]
 */
export function createLogger({ level = 'info', name = 'whatsapp-alerts', stream = process.stdout, now = () => new Date() } = {}) {
  if (!(level in LOG_LEVELS)) {
    throw new Error(`Unknown log level: ${String(level)}`);
  }
  const threshold = LOG_LEVELS[level];

  function emit(levelName, fields, message) {
    if (LOG_LEVELS[levelName] < threshold) return;
    const record = {
      time: now().toISOString(),
      level: levelName,
      service: name,
      msg: typeof message === 'string' ? sanitizeLogString(message) : '',
    };
    if (fields && typeof fields === 'object') {
      for (const [key, value] of Object.entries(fields)) {
        if (value === undefined) continue;
        if (SENSITIVE_KEY_RE.test(key)) {
          record[key] = '[redacted]';
        } else {
          record[key] = sanitizeLogValue(value);
        }
      }
    }
    try {
      stream.write(`${JSON.stringify(record)}\n`);
    } catch {
      // Logging must never take down the service.
    }
  }

  const logger = {
    level,
    debug(fields, message) {
      emit('debug', fields, message);
    },
    info(fields, message) {
      emit('info', fields, message);
    },
    warn(fields, message) {
      emit('warn', fields, message);
    },
    error(fields, message) {
      emit('error', fields, message);
    },
    child(extra = {}) {
      const base = logger;
      const bound = (typeof extra === 'object' && extra !== null ? extra : {});
      return {
        ...base,
        debug(fields, message) {
          base.debug({ ...bound, ...(fields ?? {}) }, message);
        },
        info(fields, message) {
          base.info({ ...bound, ...(fields ?? {}) }, message);
        },
        warn(fields, message) {
          base.warn({ ...bound, ...(fields ?? {}) }, message);
        },
        error(fields, message) {
          base.error({ ...bound, ...(fields ?? {}) }, message);
        },
        child(more = {}) {
          return base.child({ ...bound, ...(more ?? {}) });
        },
      };
    },
  };
  return logger;
}

function describeBaileysCall(obj, msg) {
  let text = '';
  if (typeof msg === 'string' && msg) text = msg;
  else if (typeof obj === 'string') text = obj;
  else if (obj && typeof obj === 'object') {
    const err = obj.err ?? obj.error;
    if (err) {
      const safe = sanitizeError(err);
      text = `${text || 'Baileys error'}: ${safe.name}${safe.statusCode ? ` (status ${safe.statusCode})` : ''}: ${safe.message}`;
    }
  }
  return truncateText(maskDigitRuns(redactSecretsInText(text || 'Baileys log')), 500);
}

/**
 * Adapter for Baileys' pino-like ILogger. Info/debug/trace are suppressed
 * because Baileys logs account identifiers there; warnings/errors are
 * summarised and sanitised. This keeps QR values, JIDs and phone numbers out
 * of the application log stream.
 */
export function createBaileysLogger(baseLogger) {
  const adapter = {
    level: 'warn',
    child() {
      return adapter;
    },
    trace() {},
    debug() {},
    info() {},
    warn(obj, msg) {
      baseLogger.warn({ source: 'baileys' }, describeBaileysCall(obj, msg));
    },
    error(obj, msg) {
      baseLogger.error({ source: 'baileys' }, describeBaileysCall(obj, msg));
    },
  };
  return adapter;
}
