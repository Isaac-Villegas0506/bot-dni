import { useState, useEffect } from 'react';

/**
 * Tarifario en memoria compartido por todas las pantallas.
 *
 * La fuente de verdad es `/api/credits/costs` (respaldado por la tabla
 * `credit_costs` que edita el admin). Para que un cambio hecho en el panel se
 * refleje en cualquier pestaña/dispositivo abierto sin recargar:
 *   - al guardar, PriceManagement llama a `invalidateCreditCosts()`, que
 *     limpia la caché, emite `credit-costs-updated` y deja una marca en
 *     localStorage para las demás pestañas;
 *   - cada hook revalida al recuperar foco/visibilidad si la caché venció
 *     (TTL corto) o si hay una marca más reciente que la última descarga;
 *   - las peticiones simultáneas se deduplican con `_fetchPromise` y la marca
 *     se consume al actualizar `_lastFetchedAt`, así que no hay bucles.
 */

const COST_CACHE_TTL_MS = 30_000;
const COST_UPDATE_EVENT = 'credit-costs-updated';
const COST_UPDATE_STORAGE_KEY = 'dni-credit-costs-updated-at';

/** Alias históricos (mismos que `backend/price_catalog.py`). */
export const COST_ALIASES = {
    record: 'record_vehicular',
    fiscalia_caso: 'caso_fiscal',
    antecedentes: 'antecedentes_policiales',
};

// Opciones gratuitas por definición. Nunca consumen créditos aunque una fila
// antigua de la BD tuviera otro precio (el backend también devuelve 0).
const FREE_COST_IDS = new Set(['dni_gratis', 'busqueda_nombres', 'verificador_op']);
// `daily_reward` no es una consulta: es el bono diario (mismo default que el
// catálogo del backend).
const SYSTEM_COST_FALLBACKS = { daily_reward: 5 };

const canonicalCostId = (optionId) => {
    const id = String(optionId ?? '');
    return COST_ALIASES[id] || id;
};

/**
 * Texto de precio para tarjetas, botones y modales.
 * 0 → "Gratis"; 1 → "1 crédito"; N → "N créditos".
 */
export function formatCreditCost(cost) {
    const n = Number(cost);
    if (!Number.isFinite(n)) return '—';
    if (n === 0) return 'Gratis';
    return `${n} crédito${n === 1 ? '' : 's'}`;
}

let _cachedCosts = null;
let _lastFetchedAt = 0;
let _fetchPromise = null;

function isStale() {
    return Date.now() - _lastFetchedAt >= COST_CACHE_TTL_MS;
}

function lastUpdateMarker() {
    try {
        return Number(window.localStorage.getItem(COST_UPDATE_STORAGE_KEY) || 0) || 0;
    } catch {
        return 0;
    }
}

async function fetchCosts(force = false) {
    if (!force && _cachedCosts && !isStale()) return _cachedCosts;
    if (_fetchPromise) return _fetchPromise;
    _fetchPromise = fetch('/api/credits/costs')
        .then((r) => {
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            return r.json();
        })
        .then((data) => {
            _cachedCosts = data.costs || {};
            _lastFetchedAt = Date.now();
            _fetchPromise = null;
            return _cachedCosts;
        })
        .catch(() => {
            _fetchPromise = null;
            // Si había una tarifa en caché se conserva; si no, el hook aplica
            // sus valores por defecto (1 crédito / gratuitas 0).
            return _cachedCosts || {};
        });
    return _fetchPromise;
}

/**
 * Returns { costs, getCost, canAfford, loading }
 *
 * costs        — { [option_id]: { cost, label } }
 * getCost(id)  — integer cost, resuelto desde la API (con alias y gratuitas)
 * canAfford(optionId, userCredits, isPremium) — boolean
 */
export function useCreditCosts() {
    const [costs, setCosts] = useState(_cachedCosts || {});
    const [loading, setLoading] = useState(!_cachedCosts);

    // Carga inicial: si hay caché se pinta al instante; si está vencida se
    // revalida en segundo plano sin parpadeo.
    useEffect(() => {
        let active = true;
        const aplicar = (valores) => {
            if (!active) return;
            setCosts(valores || {});
            setLoading(false);
        };
        if (_cachedCosts) {
            setCosts(_cachedCosts);
            setLoading(false);
            if (isStale()) fetchCosts(true).then(aplicar);
        } else {
            fetchCosts().then(aplicar);
        }
        return () => { active = false; };
    }, []);

    // Revalidación al volver a la pestaña, recuperar foco o recibir un aviso
    // de otra pestaña. Solo consulta la API si la caché venció o si hay una
    // invalidación más reciente que la última descarga.
    useEffect(() => {
        let active = true;
        const aplicar = (valores) => {
            if (!active) return;
            setCosts(valores || {});
            setLoading(false);
        };
        const revalidar = (forzar = false) => {
            const marca = lastUpdateMarker();
            const forzarPorMarca = marca > _lastFetchedAt;
            if (!forzar && !forzarPorMarca && !isStale()) return;
            fetchCosts(forzar || forzarPorMarca).then(aplicar);
        };
        const onCustom = () => revalidar(true);
        const onStorage = (event) => {
            if (event.key === COST_UPDATE_STORAGE_KEY) revalidar(true);
        };
        const onVisibility = () => {
            if (document.visibilityState === 'visible') revalidar();
        };
        const onFocus = () => revalidar();
        const onPageShow = (event) => {
            if (event.persisted) revalidar(true);
        };

        window.addEventListener(COST_UPDATE_EVENT, onCustom);
        window.addEventListener('storage', onStorage);
        window.addEventListener('focus', onFocus);
        window.addEventListener('pageshow', onPageShow);
        document.addEventListener('visibilitychange', onVisibility);
        return () => {
            active = false;
            window.removeEventListener(COST_UPDATE_EVENT, onCustom);
            window.removeEventListener('storage', onStorage);
            window.removeEventListener('focus', onFocus);
            window.removeEventListener('pageshow', onPageShow);
            document.removeEventListener('visibilitychange', onVisibility);
        };
    }, []);

    const getCost = (optionId, fallback = 1) => {
        const id = canonicalCostId(optionId);
        if (FREE_COST_IDS.has(id)) return 0;
        const value = costs[id]?.cost;
        if (value === undefined || value === null) {
            return SYSTEM_COST_FALLBACKS[id] ?? fallback;
        }
        return value;
    };

    const canAfford = (optionId, userCredits, isPremium) => {
        if (isPremium) return true;
        return (userCredits ?? 0) >= getCost(optionId, 1);
    };

    return { costs, getCost, canAfford, loading };
}

/**
 * Invalida la caché y avisa a todas las pantallas abiertas (misma pestaña por
 * evento; otras pestañas por `storage`). Se llama tras guardar un precio.
 */
export function invalidateCreditCosts() {
    _cachedCosts = null;
    _lastFetchedAt = 0;
    try {
        window.localStorage.setItem(COST_UPDATE_STORAGE_KEY, String(Date.now()));
    } catch {
        // Sin almacenamiento disponible: el evento en la misma pestaña basta.
    }
    try {
        window.dispatchEvent(new Event(COST_UPDATE_EVENT));
    } catch {
        // Entorno sin window (SSR/pruebas).
    }
}

/** Fuerza una recarga inmediata de tarifas. */
export async function refreshCreditCosts() {
    _cachedCosts = null;
    _lastFetchedAt = 0;
    return fetchCosts(true);
}
