/**
 * In-memory token-bucket rate limiter for POST /notify.
 * Single-process only: Render Free runs one instance, and a restart resets
 * the bucket. The default budget is 120 requests/minute (burst of 120).
 */
export class TokenBucket {
  /**
   * @param {{limit?: number, windowMs?: number, now?: () => number, capacity?: number}} [options]
   */
  constructor({ limit = 120, windowMs = 60_000, now = () => Date.now(), capacity = limit } = {}) {
    if (!Number.isFinite(limit) || limit <= 0) throw new Error('Rate limit must be a positive number');
    if (!Number.isFinite(windowMs) || windowMs <= 0) throw new Error('Rate limit window must be positive');
    if (!Number.isFinite(capacity) || capacity <= 0) throw new Error('Rate limit capacity must be positive');
    this.limit = limit;
    this.windowMs = windowMs;
    this.capacity = Math.min(capacity, limit);
    this.refillPerMs = limit / windowMs;
    this.now = now;
    this.tokens = this.capacity;
    this.lastRefill = now();
  }

  _refill(nowMs) {
    const elapsed = Math.max(0, nowMs - this.lastRefill);
    if (elapsed > 0) {
      this.tokens = Math.min(this.capacity, this.tokens + elapsed * this.refillPerMs);
      this.lastRefill = nowMs;
    }
    if (nowMs < this.lastRefill) this.lastRefill = nowMs;
  }

  /**
   * @param {number} [count=1]
   * @returns {{allowed: boolean, remaining: number, retryAfterMs: number}}
   */
  consume(count = 1) {
    const nowMs = this.now();
    this._refill(nowMs);
    if (this.tokens >= count) {
      this.tokens -= count;
      return { allowed: true, remaining: Math.floor(this.tokens), retryAfterMs: 0 };
    }
    const missing = count - this.tokens;
    return {
      allowed: false,
      remaining: Math.floor(Math.max(0, this.tokens)),
      retryAfterMs: Math.max(1, Math.ceil(missing / this.refillPerMs)),
    };
  }
}
