/**
 * Bearer-token authentication for the private HTTP endpoints.
 * The comparison is constant-time: both sides are hashed to 32 bytes and
 * compared with timingSafeEqual, so token length/content do not leak timing.
 */
import { createHash, timingSafeEqual } from 'node:crypto';

/**
 * @param {unknown} header value of req.headers.authorization
 * @param {unknown} expectedToken ALERTS_TOKEN
 * @returns {boolean}
 */
export function verifyBearerToken(header, expectedToken) {
  if (typeof header !== 'string' || typeof expectedToken !== 'string' || expectedToken.length === 0) {
    return false;
  }
  const match = /^Bearer[ \t]+(\S+)$/i.exec(header.trim());
  if (!match) return false;
  const provided = match[1];
  // Hash both values so timingSafeEqual always receives equal-length buffers.
  const a = createHash('sha256').update(provided, 'utf8').digest();
  const b = createHash('sha256').update(expectedToken, 'utf8').digest();
  return timingSafeEqual(a, b);
}

/**
 * Mask a normalized phone number for /status. Keeps a 2-digit prefix and a
 * 2-digit suffix: +51987654321 -> +51*******21. Never returns all digits.
 * @param {string|null|undefined} digits normalized digits (10-15)
 * @returns {string|null} null when there is no number to mask
 */
export function maskPhone(digits) {
  if (digits === null || digits === undefined || digits === '') return null;
  const s = String(digits);
  if (s.length <= 4) return '*'.repeat(s.length);
  return `+${s.slice(0, 2)}${'*'.repeat(s.length - 4)}${s.slice(-2)}`;
}
