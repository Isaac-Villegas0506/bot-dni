import axios from 'axios';

// Detectar si estamos en local o producción
const isLocal = window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1';

// En local usamos rutas relativas para que el proxy de Vite funcione
// En producción usamos la URL de Render
export const API_URL = isLocal ? '' : (import.meta.env.VITE_API_URL || 'https://bot-dni-backend.onrender.com');

// Configuración global de Axios
axios.defaults.baseURL = API_URL;

// Interceptor global para inyectar el token en todas las peticiones
axios.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
}, (error) => {
  return Promise.reject(error);
});
export const getApiUrl = (path) => {
  if (typeof path !== 'string') return path;
  if (path.startsWith('http')) return path;

  let cleanPath = path.startsWith('/') ? path : `/${path}`;

  // Soporte para rutas viejas en la DB (ej: "images/123.jpg" -> "/api/static/images/123.jpg")
  if (!cleanPath.startsWith('/api/')) {
    cleanPath = `/api/static${cleanPath}`;
  }

  return `${API_URL}${cleanPath}`;
};

// Tiempos máximos por tipo de consulta. El backend espera al bot de forma
// sincrónica, pero además conserva el resultado para recuperarlo si el móvil
// suspende la pestaña.
export const QUERY_TIMEOUTS = {
  reniec: 90_000,
  generador: 240_000,
  fiscalia: 240_000,
  delitos: 120_000,
  policiales: 90_000,
  judiciales: 90_000,
  penales: 90_000,
  vehiculos: 90_000,
  telefonos: 90_000,
  familiares: 150_000,
  metadata: 90_000,
  facial: 120_000,
  default: 90_000,
};

const QUERY_STORAGE_PREFIX = 'botdni_query_';
const QUERY_MAX_AGE_MS = 30 * 60 * 1000;
const COMPLETED_REUSE_MS = 30 * 60 * 1000;
const STATUS_POLL_MS = 1_800;

export class QueryPendingError extends Error {
  constructor(message, queryId) {
    super(message);
    this.name = 'QueryPendingError';
    this.queryId = queryId;
  }
}

export class QueryFailedError extends Error {
  constructor(message, queryId) {
    super(message);
    this.name = 'QueryFailedError';
    this.queryId = queryId;
  }
}

function uuid() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  const bytes = new Uint8Array(16);
  globalThis.crypto?.getRandomValues?.(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = [...bytes].map((b) => b.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function hash(text) {
  let h = 2166136261;
  for (let i = 0; i < text.length; i += 1) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0).toString(36);
}

async function bodySignature(body) {
  if (!body) return '';
  if (typeof body === 'string') return body;
  if (typeof FormData !== 'undefined' && body instanceof FormData) {
    const parts = [];
    for (const [key, value] of body.entries()) {
      if (typeof value === 'string') parts.push(`${key}=${value}`);
      else parts.push(`${key}=file:${value?.name || ''}:${value?.size || 0}`);
    }
    return parts.sort().join('&');
  }
  try {
    return JSON.stringify(body);
  } catch {
    return String(body);
  }
}

function storageKey(url, options, signature) {
  return `${QUERY_STORAGE_PREFIX}${hash(`${options.method || 'GET'}:${url}:${signature}`)}`;
}

function readRecord(key) {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return null;
    const record = JSON.parse(raw);
    if (!record?.id || !record.createdAt) return null;
    if (Date.now() - record.createdAt > QUERY_MAX_AGE_MS) {
      localStorage.removeItem(key);
      return null;
    }
    return record;
  } catch {
    return null;
  }
}

function writeRecord(key, record) {
  try {
    localStorage.setItem(key, JSON.stringify(record));
  } catch {
    // El almacenamiento puede estar lleno o bloqueado; la consulta sigue.
  }
}

function authHeader() {
  const token = localStorage.getItem('token');
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/**
 * Avisa al backend de un fallo de red/timeout/cancelación del navegador para
 * correlacionarlo con la consulta (mismo X-Query-Id). Es best-effort: nunca
 * lanza ni bloquea la consulta ni envía tokens/contraseñas.
 */
function reportClientFailure(payload) {
  try {
    const url = getApiUrl('/api/error-incidents/client');
    fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeader() },
      body: JSON.stringify(payload || {}),
      keepalive: true,
    }).catch(() => {});
  } catch {
    // Un fallo al reportar no debe afectar a la consulta.
  }
}

function withQueryId(options, queryId) {
  const headers = new Headers(options.headers || {});
  headers.set('X-Query-Id', queryId);
  if (!headers.has('Authorization')) {
    const auth = authHeader();
    if (auth.Authorization) headers.set('Authorization', auth.Authorization);
  }
  return { ...options, headers };
}

async function fetchTimed(url, options, timeoutMs) {
  const controller = new AbortController();
  const external = options.signal;
  let removeExternal = null;
  if (external) {
    const forward = () => controller.abort(external.reason);
    if (external.aborted) forward();
    else {
      external.addEventListener('abort', forward, { once: true });
      removeExternal = () => external.removeEventListener('abort', forward);
    }
  }
  const timer = setTimeout(
    () => controller.abort(new DOMException('timeout', 'TimeoutError')),
    Math.max(1_000, timeoutMs),
  );
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } finally {
    clearTimeout(timer);
    removeExternal?.();
  }
}

async function statusOnce(queryId, timeoutMs = 20_000) {
  return fetchTimed(getApiUrl(`/api/query-status/${queryId}`), {
    method: 'GET',
    headers: authHeader(),
    cache: 'no-store',
  }, timeoutMs);
}

async function waitForResult(queryId, deadline) {
  let lastStatus = 0;
  while (Date.now() < deadline) {
    if (typeof document !== 'undefined' && document.hidden) {
      // En móvil, la pestaña puede estar suspendida: no declaramos fallo hasta
      // que vuelva a estar visible y hayamos consultado el estado real.
      await new Promise((resolve) => setTimeout(resolve, 5_000));
    }
    try {
      const res = await statusOnce(queryId);
      lastStatus = res.status;
      if (res.status === 202) {
        await new Promise((resolve) => setTimeout(resolve, STATUS_POLL_MS));
        continue;
      }
      if (res.status === 409) {
        let mensaje = 'La consulta anterior no se pudo completar. Inicia una nueva.';
        try {
          const data = await res.clone().json();
          mensaje = data.detail || mensaje;
        } catch { /* respuesta no JSON */ }
        throw new QueryFailedError(mensaje, queryId);
      }
      if (res.status === 404) {
        throw new QueryFailedError('No encontramos el resultado de esa consulta. Inicia una nueva.', queryId);
      }
      if (res.ok) return res;
      if (res.status === 401 || res.status === 403) {
        throw new QueryPendingError('Tu sesión venció mientras se procesaba la consulta. Inicia sesión para recuperar el resultado.', queryId);
      }
      throw new QueryFailedError('No pudimos recuperar la consulta. Intenta nuevamente.', queryId);
    } catch (err) {
      if (err instanceof QueryFailedError || err instanceof QueryPendingError) throw err;
      // Error de red transitorio: seguir consultando hasta el plazo.
      await new Promise((resolve) => setTimeout(resolve, STATUS_POLL_MS));
    }
  }
  throw new QueryPendingError(
    lastStatus === 202
      ? 'La consulta sigue procesándose en el servidor. No la envíes otra vez: al volver a esta página se recuperará sin cobrar créditos.'
      : 'No pudimos confirmar el resultado por la conexión. No vuelvas a enviar la consulta todavía; se recuperará al restablecerse la conexión.',
    queryId,
  );
}

/**
 * Ejecuta una consulta con idempotencia real.
 *
 * El mismo formulario reutiliza su UUID mientras el servidor conserve el
 * resultado. Si el móvil suspende la petición, se consulta /api/query-status
 * y se devuelve el resultado ya cobrado en lugar de mostrar un falso fallo.
 */
export async function queryFetch(url, options = {}, { timeoutMs = QUERY_TIMEOUTS.default, registerAbort } = {}) {
  const signature = await bodySignature(options.body);
  const key = storageKey(url, options, signature);
  const existing = readRecord(key);
  const queryId = options.queryId || existing?.id || uuid();
  const reuseCompleted = existing?.completedAt && (Date.now() - existing.completedAt) < COMPLETED_REUSE_MS;
  const record = {
    id: queryId,
    url,
    createdAt: existing?.id === queryId ? existing.createdAt : Date.now(),
    completedAt: reuseCompleted ? existing.completedAt : null,
  };
  writeRecord(key, record);

  const controller = new AbortController();
  registerAbort?.(controller);

  let res;
  try {
    res = await fetchTimed(url, withQueryId({ ...options, signal: controller.signal }, queryId), timeoutMs);
  } catch (err) {
    if (err?.name === 'AbortError' && controller.signal.aborted) {
      // Cancelación explícita del usuario: no se presenta como fallo de red,
      // pero queda registrada como consulta cancelada.
      reportClientFailure({
        query_id: queryId,
        module: 'frontend',
        query_type: 'consulta',
        error_name: 'AbortError',
        error_code: 'CLIENT_CANCELLED',
        message: err?.message || 'Consulta cancelada por el usuario',
        status: 0,
        stage: 'queryFetch',
        url_path: typeof url === 'string' ? url : '',
        duration_ms: Date.now() - record.createdAt,
        user_message: getQueryErrorMessage(err),
        received: 'cancelada antes de recibir respuesta',
        cancelled: true,
        details: { url, method: options.method || 'GET' },
      });
      throw err;
    }
    // Puede que el backend haya terminado aunque el navegador no recibiera la
    // respuesta (frecuente al bloquear/desbloquear el móvil).
    const deadline = Date.now() + Math.max(30_000, Math.min(timeoutMs, 90_000));
    try {
      return await waitForResult(queryId, deadline);
    } catch (recoveryError) {
      reportClientFailure({
        query_id: queryId,
        module: 'frontend',
        query_type: 'consulta',
        error_name: err?.name || 'NetworkError',
        error_code: recoveryError?.name || err?.name || 'CLIENT_QUERY_ERROR',
        message: err?.message || String(err),
        status: recoveryError instanceof QueryFailedError ? 409 : 0,
        stage: 'queryFetch',
        url_path: typeof url === 'string' ? url : '',
        duration_ms: Date.now() - record.createdAt,
        user_message: getQueryErrorMessage(recoveryError),
        received: 'sin respuesta del servidor',
        cancelled: false,
        details: { url, method: options.method || 'GET' },
      });
      if (recoveryError instanceof QueryPendingError || recoveryError instanceof QueryFailedError) {
        throw recoveryError;
      }
      throw err;
    }
  }

  if (res.status === 202) {
    const deadline = Date.now() + timeoutMs + 120_000;
    try {
      const recovered = await waitForResult(queryId, deadline);
      writeRecord(key, { ...record, completedAt: Date.now() });
      return recovered;
    } catch (recoveryError) {
      reportClientFailure({
        query_id: queryId,
        module: 'frontend',
        query_type: 'consulta',
        error_name: recoveryError?.name || 'QueryPendingError',
        error_code: recoveryError?.name || 'QUERY_RECOVERY_ERROR',
        message: recoveryError?.message || 'No se pudo recuperar la consulta',
        status: 202,
        stage: 'waitForResult',
        url_path: typeof url === 'string' ? url : '',
        duration_ms: Date.now() - record.createdAt,
        user_message: getQueryErrorMessage(recoveryError),
        received: 'la consulta quedó pendiente en el servidor',
        cancelled: false,
        details: { url, method: options.method || 'GET' },
      });
      throw recoveryError;
    }
  }

  if (res.status === 401 || res.status === 403) {
    try { localStorage.removeItem(key); } catch { /* ignore */ }
    return res;
  }

  if (res.ok) {
    writeRecord(key, { ...record, completedAt: Date.now() });
 } else if (res.status === 409 || res.status >= 500) {
 // Fallo definitivo o error del servidor: no congelamos el mismo UUID.
 // La próxima pulsación del usuario inicia una consulta nueva.
    try { localStorage.removeItem(key); } catch { /* ignore */ }
  }
  return res;
}

export function getQueryErrorMessage(e) {
  if (e instanceof QueryPendingError) return e.message;
  if (e instanceof QueryFailedError) return e.message;
  if (e?.name === 'TimeoutError') return 'La consulta tardó demasiado en responder. Puedes volver a abrir la página: el resultado se recuperará sin cobrar dos veces.';
  if (e?.name === 'AbortError') return 'Consulta cancelada. Si el servidor terminó, el resultado quedará disponible al reintentar.';
  return e?.message || 'Error en la consulta';
}
