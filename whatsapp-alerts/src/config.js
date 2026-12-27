/**
 * Environment validation. Fails fast at startup with clear messages that
 * name variables only; values (tokens, keys, phone, database URL) are never
 * included in errors or logs.
 */
import { readFileSync } from 'node:fs';
import { ConfigError } from './errors.js';

const SERVICE_NAME = 'whatsapp-alerts';
const NODE_ENVS = new Set(['development', 'test', 'production']);
const PLACEHOLDER_RE =
  /(change[-_ ]?me|cambia[-_ ]?esto|placeholder|reemplaz|replace[-_ ]?(with|me|this)|your[-_ ]?(token|secret|key)|example[-_ ]?(only|token|secret|key)|todo[-_]?cambiar)/i;

let cachedVersion;
function packageVersion() {
  if (cachedVersion !== undefined) return cachedVersion;
  try {
    const pkg = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
    cachedVersion = typeof pkg.version === 'string' ? pkg.version : '0.0.0';
  } catch {
    cachedVersion = '0.0.0';
  }
  return cachedVersion;
}

function distinctChars(value) {
  return new Set(Array.from(value)).size;
}

/** @returns {string|undefined} trimmed string or undefined for unset/empty */
function readRaw(env, name) {
  const value = env?.[name];
  if (value === undefined || value === null) return undefined;
  const text = String(value);
  return text === '' ? undefined : text;
}

function parseBoolEnv(env, name, problems, defaultValue) {
  const raw = readRaw(env, name);
  if (raw === undefined) return defaultValue;
  const normalized = raw.trim().toLowerCase();
  if (['true', '1'].includes(normalized)) return true;
  if (['false', '0'].includes(normalized)) return false;
  problems.push(`${name} must be "true" or "false".`);
  return defaultValue;
}

/**
 * @param {Record<string, string|undefined>} [env]
 * @returns {Readonly<{serviceName: string, version: string, nodeEnv: string, port: number, adminPhone: string, adminJid: string, alertsToken: string, sessionEncryptionKey: string, databaseUrl: string, alertsEnabled: boolean, dryRun: boolean}>}
 */
export function loadConfig(env = process.env) {
  const problems = [];

  // --- Required values -----------------------------------------------------
  const required = ['ADMIN_PHONE', 'ALERTS_TOKEN', 'SESSION_ENCRYPTION_KEY', 'DATABASE_URL'];
  const missing = required.filter((name) => readRaw(env, name) === undefined);
  for (const name of missing) problems.push(`${name} is required.`);

  // --- NODE_ENV -------------------------------------------------------------
  let nodeEnv = 'development';
  const rawNodeEnv = readRaw(env, 'NODE_ENV');
  if (rawNodeEnv !== undefined) {
    nodeEnv = rawNodeEnv.trim().toLowerCase();
    if (!NODE_ENVS.has(nodeEnv)) {
      problems.push('NODE_ENV must be one of: development, test, production.');
      nodeEnv = 'development';
    }
  }

  // --- PORT -----------------------------------------------------------------
  let port = 10000;
  const rawPort = readRaw(env, 'PORT');
  if (rawPort !== undefined) {
    const trimmed = rawPort.trim();
    if (!/^\d{1,5}$/.test(trimmed) || Number(trimmed) < 0 || Number(trimmed) > 65535) {
      problems.push('PORT must be an integer between 0 and 65535.');
    } else {
      port = Number(trimmed);
    }
  }

  // --- ADMIN_PHONE ----------------------------------------------------------
  let adminPhone = '';
  const rawPhone = readRaw(env, 'ADMIN_PHONE');
  if (rawPhone !== undefined) {
    const trimmed = rawPhone.trim();
    if (!/^\+?[0-9\s().-]+$/.test(trimmed)) {
      problems.push('ADMIN_PHONE must contain only digits, an optional leading +, spaces, parentheses, dots or dashes.');
    } else {
      const digits = trimmed.replace(/\D+/g, '');
      if (digits.length < 10 || digits.length > 15) {
        problems.push(
          'ADMIN_PHONE must be a full international WhatsApp number with country code (10-15 digits, e.g. +51999999999).',
        );
      } else {
        adminPhone = digits;
      }
    }
  }

  // --- ALERTS_TOKEN ---------------------------------------------------------
  let alertsToken = '';
  const rawToken = readRaw(env, 'ALERTS_TOKEN');
  if (rawToken !== undefined) {
    if (/\s/.test(rawToken)) {
      problems.push('ALERTS_TOKEN must not contain whitespace.');
    } else if (rawToken.length < 32) {
      problems.push('ALERTS_TOKEN must be at least 32 characters long (e.g. openssl rand -hex 32).');
    } else if (distinctChars(rawToken) < 10) {
      problems.push('ALERTS_TOKEN is too repetitive; use a random secret of at least 32 characters.');
    } else if (PLACEHOLDER_RE.test(rawToken)) {
      problems.push('ALERTS_TOKEN looks like a placeholder; generate a real random secret.');
    } else {
      alertsToken = rawToken;
    }
  }

  // --- SESSION_ENCRYPTION_KEY ----------------------------------------------
  let sessionEncryptionKey = '';
  const rawKey = readRaw(env, 'SESSION_ENCRYPTION_KEY');
  if (rawKey !== undefined) {
    if (rawKey !== rawKey.trim()) {
      problems.push('SESSION_ENCRYPTION_KEY must not have leading or trailing whitespace.');
    } else if (rawKey.length < 32) {
      problems.push(
        'SESSION_ENCRYPTION_KEY must be at least 32 characters (preferably openssl rand -base64 32).',
      );
    } else if (distinctChars(rawKey) < 10) {
      problems.push('SESSION_ENCRYPTION_KEY is too repetitive; use a random secret of at least 32 bytes.');
    } else if (PLACEHOLDER_RE.test(rawKey)) {
      problems.push('SESSION_ENCRYPTION_KEY looks like a placeholder; generate a real random key.');
    } else {
      sessionEncryptionKey = rawKey;
    }
  }
  if (alertsToken && sessionEncryptionKey && alertsToken === sessionEncryptionKey) {
    problems.push('ALERTS_TOKEN and SESSION_ENCRYPTION_KEY must be different secrets.');
  }

  // --- DATABASE_URL ---------------------------------------------------------
  let databaseUrl = '';
  const rawDb = readRaw(env, 'DATABASE_URL');
  if (rawDb !== undefined) {
    const trimmed = rawDb.trim();
    try {
      const parsed = new URL(trimmed);
      if (!['postgres:', 'postgresql:'].includes(parsed.protocol)) {
        problems.push('DATABASE_URL must use the postgres:// or postgresql:// scheme.');
      } else if (!parsed.hostname) {
        problems.push('DATABASE_URL must include a database host.');
      } else {
        databaseUrl = trimmed;
      }
    } catch {
      problems.push('DATABASE_URL must be a valid PostgreSQL connection URL.');
    }
  }

  // --- Feature flags --------------------------------------------------------
  const alertsEnabled = parseBoolEnv(env, 'ALERTS_ENABLED', problems, true);
  const dryRun = parseBoolEnv(env, 'WA_DRY_RUN', problems, false);
  if (dryRun && nodeEnv === 'production') {
    problems.push('WA_DRY_RUN=true is only allowed outside production (it is a local test mode).');
  }

  if (problems.length > 0) throw new ConfigError(problems);

  const config = {
    serviceName: SERVICE_NAME,
    version: packageVersion(),
    nodeEnv,
    port,
    adminPhone,
    adminJid: `${adminPhone}@s.whatsapp.net`,
    alertsToken,
    sessionEncryptionKey,
    databaseUrl,
    alertsEnabled,
    dryRun,
  };
  return Object.freeze(config);
}
