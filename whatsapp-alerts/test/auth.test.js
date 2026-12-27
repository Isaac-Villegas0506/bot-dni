import test from 'node:test';
import assert from 'node:assert/strict';
import { maskPhone, verifyBearerToken } from '../src/auth.js';

const TOKEN = 'A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v2W3x4';

test('verifyBearerToken accepts only the exact Bearer token', () => {
  assert.equal(verifyBearerToken(`Bearer ${TOKEN}`, TOKEN), true);
  // RFC 6750 scheme is case-insensitive.
  assert.equal(verifyBearerToken(`bearer ${TOKEN}`, TOKEN), true);
  assert.equal(verifyBearerToken(`BEARER ${TOKEN}`, TOKEN), true);
  // Surrounding whitespace on the header is tolerated.
  assert.equal(verifyBearerToken(`  Bearer ${TOKEN}  `, TOKEN), true);
});

test('verifyBearerToken rejects missing, malformed, wrong or extended credentials', () => {
  const bad = [
    undefined,
    null,
    '',
    TOKEN,
    `Basic ${TOKEN}`,
    `Token ${TOKEN}`,
    `Bearer ${TOKEN}x`,
    `Bearer x${TOKEN}`,
    `Bearer ${TOKEN} extra`,
    `Bearer ${TOKEN}, Bearer ${TOKEN}`,
    `Bearer ${TOKEN.slice(0, -1)}`,
    `Bearer ${TOKEN.replace('A', 'B')}`,
    'Bearer ',
  ];
  for (const header of bad) {
    assert.equal(verifyBearerToken(header, TOKEN), false, `should reject: ${String(header)}`);
  }
});

test('verifyBearerToken handles different-length tokens and bad expectations without throwing', () => {
  assert.equal(verifyBearerToken('Bearer short', TOKEN), false);
  assert.equal(verifyBearerToken(`Bearer ${TOKEN}`, ''), false);
  assert.equal(verifyBearerToken(`Bearer ${TOKEN}`, undefined), false);
  assert.equal(verifyBearerToken(123, TOKEN), false);
  assert.equal(verifyBearerToken(['Bearer', TOKEN], TOKEN), false);
});

test('maskPhone hides the middle digits and never returns the full number', () => {
  const digits = '51987654321';
  const masked = maskPhone(digits);
  assert.equal(masked, '+51*******21');
  assert.ok(!masked.includes(digits));
  assert.equal(maskPhone('1234567890'), '+12******90');
  assert.equal(maskPhone('1234'), '****');
  assert.equal(maskPhone('123'), '***');
  // Only the first two and last two digits survive.
  const onlyAllowedDigits = masked.replace(/\D/g, '');
  assert.ok(onlyAllowedDigits.length === 4);
});
