/**
 * Error types shared by the HTTP layer, validation and services.
 * Messages are safe to return to authenticated callers: they never include
 * request bodies, credentials or database connection details.
 */

export class HttpError extends Error {
  /**
   * @param {number} status HTTP status code
   * @param {string} code stable machine-readable error code
   * @param {string} message human-readable, safe message (Spanish/English summary)
   * @param {string[]} [details] optional safe field paths, never values
   */
  constructor(status, code, message, details) {
    super(message);
    this.name = 'HttpError';
    this.status = status;
    this.code = code;
    this.details = Array.isArray(details) && details.length > 0 ? details : undefined;
  }
}

export class ServiceUnavailableError extends Error {
  constructor(message = 'Service temporarily unavailable.', options) {
    super(message, options);
    this.name = 'ServiceUnavailableError';
    this.code = 'service_unavailable';
  }
}

/** Thrown when the transport is not connected; the queue releases rows untouched. */
export class NotConnectedError extends Error {
  constructor(message = 'WhatsApp is not connected.') {
    super(message);
    this.name = 'NotConnectedError';
    this.code = 'whatsapp_not_connected';
  }
}

export class ConfigError extends Error {
  /** @param {string[]} problems safe descriptions (variable names only, never values) */
  constructor(problems) {
    super(`Invalid configuration: ${problems.join(' ')}`);
    this.name = 'ConfigError';
    this.problems = problems;
  }
}
