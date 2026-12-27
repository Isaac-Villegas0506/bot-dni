import test from 'node:test';
import assert from 'node:assert/strict';
import { TokenBucket } from '../src/rate-limit.js';

function fakeClock(start = 1_000_000) {
  const clock = { now: start };
  return { clock, now: () => clock.now, advance: (ms) => { clock.now += ms; } };
}

test('default bucket allows a burst of 120 and rejects the 121st request', () => {
  const { now } = fakeClock();
  const bucket = new TokenBucket({ limit: 120, windowMs: 60_000, now });
  for (let i = 0; i < 120; i++) {
    const result = bucket.consume(1);
    assert.equal(result.allowed, true, `request ${i + 1} should be allowed`);
    assert.equal(result.remaining, 119 - i);
  }
  const rejected = bucket.consume(1);
  assert.equal(rejected.allowed, false);
  assert.equal(rejected.remaining, 0);
  assert.ok(rejected.retryAfterMs >= 499 && rejected.retryAfterMs <= 501, `retryAfterMs=${rejected.retryAfterMs}`);
});

test('tokens refill continuously at limit/window rate and cap at capacity', () => {
  const { now, advance } = fakeClock();
  const bucket = new TokenBucket({ limit: 120, windowMs: 60_000, now });
  for (let i = 0; i < 120; i++) bucket.consume(1);
  assert.equal(bucket.consume(1).allowed, false);

  advance(1000); // 2 tokens per second
  assert.equal(bucket.consume(1).allowed, true);
  assert.equal(bucket.consume(1).allowed, true);
  assert.equal(bucket.consume(1).allowed, false);

  advance(60_000);
  const result = bucket.consume(1);
  assert.equal(result.allowed, true);
  assert.equal(result.remaining, 119); // capped at capacity, not accumulated beyond it
});

test('retryAfterMs shrinks as time passes', () => {
  const { now, advance } = fakeClock();
  const bucket = new TokenBucket({ limit: 2, windowMs: 1000, now });
  assert.equal(bucket.consume(1).allowed, true);
  assert.equal(bucket.consume(1).allowed, true);
  const first = bucket.consume(1);
  assert.equal(first.allowed, false);
  assert.equal(first.retryAfterMs, 500); // 2 tokens/sec => 1 token in 500ms
  advance(250);
  const second = bucket.consume(1);
  assert.equal(second.allowed, false);
  assert.equal(second.retryAfterMs, 250);
  advance(250);
  assert.equal(bucket.consume(1).allowed, true);
});

test('clock adjustments backwards do not create tokens', () => {
  const { clock, now } = fakeClock(5000);
  const bucket = new TokenBucket({ limit: 2, windowMs: 1000, now });
  bucket.consume(2);
  clock.now = 1000; // clock moved backwards
  const result = bucket.consume(1);
  assert.equal(result.allowed, false);
  // The bucket recovers after real time moves forward again.
  clock.now = 7500;
  assert.equal(bucket.consume(1).allowed, true);
});

test('invalid options are rejected', () => {
  assert.throws(() => new TokenBucket({ limit: 0 }), /positive/);
  assert.throws(() => new TokenBucket({ windowMs: 0 }), /positive/);
  assert.throws(() => new TokenBucket({ capacity: 0 }), /positive/);
  assert.throws(() => new TokenBucket({ limit: Number.NaN }), /positive/);
});
