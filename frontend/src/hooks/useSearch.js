import { useState, useEffect, useCallback } from 'react';
import { useAuth } from '../context/AuthContext';
import { useLoading } from '../context/LoadingContext';
import { getApiUrl, queryFetch, QUERY_TIMEOUTS } from '../utils/api';
import {
    ERRORES_CONSULTA,
    ERRORES_RED,
    mensajeDeExcepcion,
    mensajeDeRespuesta,
} from '../utils/mensajes';

function detalleObjeto(data) {
    return data && typeof data.detail === 'object' && data.detail !== null ? data.detail : null;
}

function bloqueoDeSeguridad(data) {
    const detalle = detalleObjeto(data);
    const code = data?.code || detalle?.code;
    switch (code) {
        case 'GEO_BLOCKED':
            return {
                type: 'warning', title: 'Consulta no disponible en tu ubicación',
                message: 'Por seguridad, las consultas solo están disponibles desde Perú.',
            };
        case 'GEO_PROXY_BLOCKED':
            return {
                type: 'warning', title: 'Conexión no permitida',
                message: 'No se permiten consultas mediante proxy o VPN. Desactívalo y vuelve a intentarlo.',
            };
        case 'IP_BLOCKED':
            return {
                type: 'warning', title: 'Consulta bloqueada',
                message: 'Tu conexión está bloqueada para realizar consultas. Si crees que es un error, contacta con soporte.',
            };
        case 'TEST_DNI_AUTO_BAN':
            return {
                type: 'warning', title: 'Consulta bloqueada',
                message: 'No se permitió la consulta por seguridad. La dirección IP quedó bloqueada.',
            };
        case 'BANNED_QUERY_REPEAT':
            return {
                type: 'warning', title: 'Consulta bloqueada',
                message: 'No se permitió la consulta por seguridad. La cuenta fue suspendida y la dirección IP quedó bloqueada.',
            };
        case 'BANNED_QUERY_REPEAT_IP':
            return {
                type: 'warning', title: 'Consulta bloqueada',
                message: 'No se permitió la consulta por seguridad. La dirección IP quedó bloqueada.',
            };
        case 'ACCOUNT_BANNED':
            return {
                type: 'warning', title: 'Cuenta suspendida',
                message: 'Tu cuenta ha sido suspendida. Contacta con soporte si crees que es un error.',
            };
        default:
            return null;
    }
}

export function useSearch({ notify, onQuotaBlocked } = {}) {
    const { token, openWelcomeModal, refreshUser } = useAuth();
    const { loading, showLoading, hideLoading, registerAbort, showDonation, openDonation, closeDonation } = useLoading();

    const [searchMode, setSearchMode] = useState(() => sessionStorage.getItem('searchMode') || 'dni');
    const [searchType, setSearchType] = useState(() => sessionStorage.getItem('searchType') || 'basic');
    const [dni, setDni] = useState(() => sessionStorage.getItem('dni') || '');
    const [nombres, setNombres] = useState(() => sessionStorage.getItem('nombres') || '');
    const [result, setResult] = useState(() => {
        const saved = sessionStorage.getItem('result');
        return saved ? JSON.parse(saved) : null;
    });
    const [nameResults, setNameResults] = useState(() => {
        const saved = sessionStorage.getItem('nameResults');
        return saved ? JSON.parse(saved) : null;
    });
    const [downloadUrl, setDownloadUrl] = useState(null);
    const [totalResults, setTotalResults] = useState(0);
    const [alertMessage, setAlertMessage] = useState(null);
    const [freeQuota, setFreeQuota] = useState(null);

    const refreshFreeQuota = useCallback(async () => {
        try {
            const headers = token ? { Authorization: `Bearer ${token}` } : {};
            const r = await fetch(getApiUrl('/api/free-search/status'), { headers, cache: 'no-store' });
            if (!r.ok) return null;
            const data = await r.json();
            setFreeQuota(data);
            return data;
        } catch {
            // El servidor seguirá validando la cuota al consultar.
            return null;
        }
    }, [token]);

    useEffect(() => { refreshFreeQuota(); }, [refreshFreeQuota]);

    /**
     * Publica un aviso para el modal.
     *
     * Si Home pasa `notify` (alert del hook de modales), se usa esa vía para
     * que el mensaje llegue al modal con su tipo y título. Sin `notify` se cae
     * al estado local: así el hook sigue funcionando aislado en tests.
     */
    const avisar = (message, type = 'info', title = null, meta = null) => {
        if (notify) notify(message, type, title, meta);
        else setAlertMessage(message);
    };

    const RE_NOMBRE = /^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' .\-]+$/;

    useEffect(() => { sessionStorage.setItem('searchMode', searchMode); }, [searchMode]);
    useEffect(() => { sessionStorage.setItem('searchType', searchType); }, [searchType]);
    useEffect(() => { sessionStorage.setItem('dni', dni); }, [dni]);
    useEffect(() => { sessionStorage.setItem('nombres', nombres); }, [nombres]);
    useEffect(() => { 
        if (result) sessionStorage.setItem('result', JSON.stringify(result));
        else sessionStorage.removeItem('result');
    }, [result]);
    useEffect(() => { 
        if (nameResults) sessionStorage.setItem('nameResults', JSON.stringify(nameResults));
        else sessionStorage.removeItem('nameResults');
    }, [nameResults]);

    const searchDirectDni = async (dniVal, type = 'basic', captchaToken = null) => {
        const dniLimpio = String(dniVal || '').trim();
        if (!/^\d{8}$/.test(dniLimpio)) {
            avisar(ERRORES_CONSULTA.dniIncompleto, 'warning', 'Formato de datos incorrecto', {
                errorCode: 'INVALID_INPUT', field: 'dni',
            });
            return;
        }
        showLoading(null, 'reniec');
        try {
            const headers = token ? { 'Authorization': `Bearer ${token}` } : {};
            if (captchaToken) headers['X-Turnstile-Token'] = captchaToken;
            const url = type === 'premium'
                ? getApiUrl(`/api/dni/${dniVal}?type=premium`)
                : getApiUrl(`/api/dni/${dniVal}`);
            const res = await queryFetch(url, { headers }, { timeoutMs: QUERY_TIMEOUTS.reniec, registerAbort });

            let data = {};
            try { data = await res.json(); } catch { /* respuesta no-JSON */ }

            if (!res.ok) {
                const extra = detalleObjeto(data);
                if (res.status === 429 && extra?.code === 'FREE_SEARCH_LIMIT') {
                    onQuotaBlocked?.(extra);
                    return;
                }
                if (extra?.code === 'FREE_SEARCH_BUSY' || extra?.code === 'FREE_QUOTA_UNAVAILABLE') {
                    avisar(extra.message || 'No se pudo verificar tu cupo gratuito. Inténtalo de nuevo.', 'warning', 'Espera un momento');
                    return;
                }
                const bloqueo = bloqueoDeSeguridad(data);
                if (bloqueo) {
                    avisar(bloqueo.message, bloqueo.type, bloqueo.title);
                    return;
                }
                const info = mensajeDeRespuesta(
                    res.status, data.detail, 'dni', dniVal, data.error_code || null,
                );
                const onRetry = (token && info.retryable)
                    ? () => searchDirectDni(dniVal, type)
                    : null;
                avisar(info.message, info.type, info.title, {
                    errorCode: info.errorCode,
                    field: data.field || null,
                    retryable: Boolean(info.retryable),
                    onRetry,
                });
                return;
            }

            const isEmpty =
                (!data.nombres || data.nombres === 'N/A') &&
                (!data.apellidos || data.apellidos === 'N/A N/A' || data.apellidos === 'N/A') &&
                (!data.genero || data.genero === 'NO ESPECIFICADO');
            if (isEmpty) {
                avisar(ERRORES_CONSULTA.dniSinDatos(dniVal), 'warning', 'No se encontraron datos', {
                    errorCode: 'NO_DATA_FOUND',
                });
                return;
            }
            setResult(data);
            if (token) refreshUser();
        } catch (e) {
            if (e?.name === 'TimeoutError') {
                avisar(ERRORES_RED.timeout, 'error', 'El servidor no respondió a tiempo', {
                    errorCode: 'SERVER_TIMEOUT',
                    retryable: true,
                    onRetry: token ? () => searchDirectDni(dniVal, type) : null,
                });
            } else {
                avisar(mensajeDeExcepcion(e), 'error', 'No se pudo completar la consulta', {
                    errorCode: e instanceof TypeError ? 'SERVER_ERROR' : null,
                    retryable: true,
                    onRetry: token ? () => searchDirectDni(dniVal, type) : null,
                });
                if (e?.message?.includes('Regístrate')) openWelcomeModal();
            }
        } finally {
            hideLoading();
            refreshFreeQuota();
        }
    };

    const searchByName = async (n, apP, apM, captchaToken = null) => {
        const nombre = String(n || '').trim();
        const partes = [nombre, String(apP || '').trim(), String(apM || '').trim()];
        if (!nombre) {
            avisar(ERRORES_CONSULTA.nombreVacio, 'warning', 'Falta el nombre', {
                errorCode: 'INVALID_INPUT', field: 'nombres',
            });
            return;
        }
        if (nombre.length > 60 || partes.some((p) => p && !RE_NOMBRE.test(p))
            || partes.join(' ').length > 120) {
            avisar(ERRORES_CONSULTA.nombreInvalido, 'warning', 'Formato de datos incorrecto', {
                errorCode: 'INVALID_INPUT', field: 'nombres',
            });
            return;
        }
        showLoading(null, 'reniec');
        setSearchMode('name');
        setTotalResults(0);
        try {
            const p = new URLSearchParams();
            p.append('nombres', n);
            if (apP) p.append('ap_paterno', apP);
            if (apM) p.append('ap_materno', apM);
            const headers = token ? { 'Authorization': `Bearer ${token}` } : {};
            if (captchaToken) headers['X-Turnstile-Token'] = captchaToken;
            const res = await queryFetch(getApiUrl(`/api/search/name?${p.toString()}`), { headers }, { timeoutMs: QUERY_TIMEOUTS.reniec, registerAbort });

            let data = {};
            try { data = await res.json(); } catch { /* respuesta no-JSON */ }

            if (!res.ok) {
                const extra = detalleObjeto(data);
                if (res.status === 429 && extra?.code === 'FREE_SEARCH_LIMIT') {
                    onQuotaBlocked?.(extra);
                    return;
                }
                if (extra?.code === 'FREE_SEARCH_BUSY' || extra?.code === 'FREE_QUOTA_UNAVAILABLE') {
                    avisar(extra.message || 'No se pudo verificar tu cupo gratuito. Inténtalo de nuevo.', 'warning', 'Espera un momento');
                    return;
                }
                const bloqueo = bloqueoDeSeguridad(data);
                if (bloqueo) {
                    avisar(bloqueo.message, bloqueo.type, bloqueo.title);
                    return;
                }
                const info = mensajeDeRespuesta(
                    res.status, data.detail, 'name', '', data.error_code || null,
                );
                const onRetry = (token && info.retryable)
                    ? () => searchByName(n, apP, apM)
                    : null;
                avisar(info.message, info.type, info.title, {
                    errorCode: info.errorCode,
                    field: data.field || null,
                    retryable: Boolean(info.retryable),
                    onRetry,
                });
                return;
            }

            const lista = Array.isArray(data) ? data : (data.resultados || []);
            if (lista.length === 0) {
                const sinCoincidencias = data && data.error_code === 'NO_RESULTS';
                avisar(
                    sinCoincidencias
                        ? 'La búsqueda se procesó correctamente, pero no se obtuvieron coincidencias. Verifica los datos o prueba con otros criterios.'
                        : ERRORES_CONSULTA.nombreSinDatos,
                    sinCoincidencias ? 'info' : 'warning',
                    sinCoincidencias ? 'Consulta sin resultados' : 'No se encontraron datos',
                    { errorCode: sinCoincidencias ? 'NO_RESULTS' : 'NO_DATA_FOUND' },
                );
                return;
            }

            setNameResults(lista);
            setDownloadUrl(data.archivo_url || null);
            setTotalResults(data.total_count || lista.length);
        } catch (e) {
            if (e?.name === 'TimeoutError') {
                avisar(ERRORES_RED.timeout, 'error', 'El servidor no respondió a tiempo', {
                    errorCode: 'SERVER_TIMEOUT',
                    retryable: true,
                    onRetry: token ? () => searchByName(n, apP, apM) : null,
                });
            } else {
                avisar(mensajeDeExcepcion(e), 'error', 'No se pudo completar la búsqueda', {
                    errorCode: e instanceof TypeError ? 'SERVER_ERROR' : null,
                    retryable: true,
                    onRetry: token ? () => searchByName(n, apP, apM) : null,
                });
            }
        } finally {
            hideLoading();
            refreshFreeQuota();
        }
    };

    const resetSearch = () => {
        setResult(null);
        setNameResults(null);
        setDownloadUrl(null);
        setTotalResults(0);
        setDni('');
        setNombres('');
    };

    // Limpia solo el resultado manteniendo nameResults (para volver a la lista desde Flujo A)
    const clearResult = () => {
        setResult(null);
    };

    return {
        // State
        searchMode, setSearchMode,
        searchType, setSearchType,
        dni, setDni,
        nombres, setNombres,
        result,
        nameResults,
        downloadUrl,
        totalResults,
        loading,
        showDonation, openDonation, closeDonation,
        alertMessage, setAlertMessage,
        freeQuota, refreshFreeQuota,
        // Actions
        searchDirectDni,
        searchByName,
        resetSearch,
        clearResult,
    };
}
