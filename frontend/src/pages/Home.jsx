import { useState, useRef, useEffect, useCallback } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import { useAuth } from '../context/AuthContext';
import { useSearch } from '../hooks/useSearch';
import { useAnnouncements } from '../hooks/useAnnouncements';
import { getApiUrl } from '../utils/api';
import SearchBar from '../components/SearchBar';
import ResultCard from '../components/ResultCard';
import SearchOptionModal from '../components/SearchOptionModal';
import AnnouncementModal from '../components/AnnouncementModal';
import { ERRORES_CONSULTA } from '../utils/mensajes';
import HomeModals from './home/HomeModals';
import RecordPreview from '../components/ui/RecordPreview';
import { useHomeModals } from './home/useHomeModals';

export default function Home({ darkMode }) {
    const navigate = useNavigate();
    const { user, openWelcomeModal, openRegisterModal } = useAuth();
    const { announcements, dismissAnnouncement } = useAnnouncements();
    const location = useLocation();

    // ─── Alertas: una sola fuente para toda la página ──────────────────────
    // El modal lee este estado. useSearch escribe aquí vía `notify`, así que
    // los errores de búsqueda sí llegan a la pantalla (antes se guardaban en
    // un estado paralelo que ningún modal mostraba).
    const [alertMessage, setAlertMessage] = useState(null);
    const [alertType, setAlertType] = useState('info');
    const [alertTitle, setAlertTitle] = useState(null);
    // Metadatos del error (error_code del backend, campo, reintento).
    const [alertMeta, setAlertMeta] = useState({});

    const notificar = useCallback((message, type = 'info', title = null, meta = null) => {
        setAlertType(type);
        setAlertTitle(title);
        setAlertMeta(meta || {});
        setAlertMessage(message);
    }, []);

    const limpiarAlerta = useCallback(() => {
        setAlertMessage(null);
        setAlertTitle(null);
        setAlertType('info');
        setAlertMeta({});
    }, []);

    // Modal de búsquedas gratuitas agotadas. El backend envía el detalle real
    // (restantes, límite y próxima disponibilidad) en el 429.
    const [quotaBlock, setQuotaBlock] = useState(null);

    const {
        searchMode, setSearchMode,
        searchType, setSearchType,
        dni, setDni,
        nombres, setNombres,
        result,
        nameResults,
        downloadUrl,
        totalResults,
        loading,
        freeQuota, refreshFreeQuota,
        openDonation,
        searchDirectDni,
        searchByName,
        resetSearch,
        clearResult,
    } = useSearch({ notify: notificar, onQuotaBlocked: setQuotaBlock });

    const quotaAgotada = Boolean(
        freeQuota?.enabled && !freeQuota?.exempt && Number(freeQuota.remaining) <= 0
    );
    const abrirCuota = useCallback(() => {
        if (!freeQuota) {
            // Sin estado cargado: se deja actuar al servidor, que responderá
            // con el 429 y el detalle real.
            return false;
        }
        setQuotaBlock({
            code: 'FREE_SEARCH_LIMIT',
            message: freeQuota.message || '',
            server_time: freeQuota.server_time,
            quota: {
                remaining: freeQuota.remaining,
                limit: freeQuota.limit,
                next_available_at: freeQuota.next_available_at,
                kind: freeQuota.kind,
                window_hours: freeQuota.window_hours,
            },
        });
        return true;
    }, [freeQuota]);

    // DNI cuya consulta premium quedó pendiente de registro.
    const [pendingPremiumDni, setPendingPremiumDni] = useState(null);

    /**
     * Lanza una consulta por DNI limpiando la vista previa.
     *
     * Si había un resultado en pantalla, Home renderiza la vista de resultados
     * y con el mismo DNI React no re-renderiza nada ("no pasa nada"). Se limpia
     * el resultado anterior para volver al buscador y mostrar los datos nuevos.
     */
    const ejecutarBusquedaDni = useCallback((value, type, tokenCaptcha) => {
        clearResult();
        limpiarAlerta();
        setSearchMode('dni');
        setSearchType(type);
        setDni(value);
        searchDirectDni(value, type, tokenCaptcha);
    }, [clearResult, limpiarAlerta, searchDirectDni, setDni, setSearchMode, setSearchType]);

    // Modales centralizados: viven fuera de las vistas para que no se
    // desmonten a mitad de flujo (elegir un nombre -> captcha -> búsqueda).
    const modals = useHomeModals({
        user,
        onSearch: ejecutarBusquedaDni,
        onSearchByName: (n, apP, apM, token) => {
            if (quotaAgotada && abrirCuota()) return;
            searchByName(n, apP, apM, token);
        },
        onPremiumBlocked: (targetDni) => {
            setPendingPremiumDni(targetDni);
            openWelcomeModal();
        },
        quotaExhausted: quotaAgotada,
        onQuotaBlocked: abrirCuota,
        // Alertas compartidas con useSearch
        alertState: [alertMessage, setAlertMessage],
        alertMeta: {
            type: alertType, title: alertTitle,
            setType: setAlertType, setTitle: setAlertTitle,
            extra: alertMeta, setExtra: setAlertMeta,
        },
    });

    // Auto-trigger from state (e.g. from UserHistory)
    const hasAutoTriggered = useRef(false);
    useEffect(() => {
        if (location.state?.autoSearch && !hasAutoTriggered.current) {
            hasAutoTriggered.current = true;
            const { autoSearch, type } = location.state;
            if (type === 'dni' || type === 'dni_premium') {
                setSearchMode('dni');
                setDni(autoSearch);
                setSearchType(type === 'dni_premium' ? 'premium' : 'basic');
            } else if (type === 'name') {
                setSearchMode('name');
                setNombres(autoSearch);
                setTimeout(() => searchByName(autoSearch), 100);
            }
            navigate(location.pathname, { replace: true, state: {} });
        }
    }, [location.state, location.pathname, navigate, searchByName, setDni, setNombres, setSearchMode, setSearchType]);

    // Retoma la consulta premium que quedó pendiente de registro.
    const premiumRef = useRef(null);
    useEffect(() => {
        if (!user || !pendingPremiumDni || premiumRef.current === pendingPremiumDni) return;
        premiumRef.current = pendingPremiumDni;
        const dniPendiente = pendingPremiumDni;
        const id = setTimeout(() => {
            setPendingPremiumDni(null);
            ejecutarBusquedaDni(dniPendiente, 'premium');
        }, 0);
        return () => clearTimeout(id);
    }, [user, pendingPremiumDni, ejecutarBusquedaDni]);

    const handleBack = () => {
        resetSearch();
        navigate('/');
    };

    // ─── Submit handlers ──────────────────────────────────────────────────────
    const handleDniSubmit = async (e) => {
        if (e) e.preventDefault();
        if (!dni || !/^\d{8}$/.test(String(dni).trim())) {
            notificar(ERRORES_CONSULTA.dniIncompleto, 'warning', 'Formato de datos incorrecto', {
                errorCode: 'INVALID_INPUT', field: 'dni',
            });
            return;
        }
        if (searchType === 'premium' && !user) {
            setAlertMessage(null);
            setPendingPremiumDni(dni);
            openWelcomeModal();
            return;
        }
        if (searchType !== 'premium' && quotaAgotada && abrirCuota()) return;
        if (!user && !modals.captchaToken) {
            modals.openCaptcha({ value: dni, searchType });
            return;
        }
        await ejecutarBusquedaDni(dni, searchType, modals.captchaToken);
        modals.setCaptchaToken(null);
    };

    const handleNameSubmit = async (e) => {
        if (e) e.preventDefault();
        if (!nombres || !String(nombres).trim()) {
            notificar(ERRORES_CONSULTA.nombreVacio, 'warning', 'Falta el nombre', {
                errorCode: 'INVALID_INPUT', field: 'nombres',
            });
            return;
        }
        const RE_NOMBRE = /^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' .\-]+$/;
        if (!RE_NOMBRE.test(String(nombres).trim()) || String(nombres).trim().length > 120) {
            notificar(ERRORES_CONSULTA.nombreInvalido, 'warning', 'Formato de datos incorrecto', {
                errorCode: 'INVALID_INPUT', field: 'nombres',
            });
            return;
        }
        const parts = nombres.trim().split(/\s+/);
        let n = nombres, apP = '', apM = '';
        if (parts.length >= 3) { apM = parts.pop(); apP = parts.pop(); n = parts.join(' '); }
        else if (parts.length === 2) { apP = parts.pop(); n = parts[0]; }

        if (quotaAgotada && abrirCuota()) return;
        if (!user && !modals.captchaToken) {
            modals.openCaptcha({ type: 'name', n, apP, apM });
            return;
        }
        setAlertMessage(null);
        await searchByName(n, apP, apM, modals.captchaToken);
        modals.setCaptchaToken(null);
    };

    const quotaModal = {
        detalle: quotaBlock,
        onClose: () => setQuotaBlock(null),
        onRegister: openRegisterModal,
        onBuy: () => navigate('/tienda'),
        onRefresh: async () => {
            const data = await refreshFreeQuota();
            if (!data) return;
            const sigueAgotada = data.enabled && !data.exempt && Number(data.remaining) <= 0;
            if (!sigueAgotada) {
                setQuotaBlock(null);
                return;
            }
            setQuotaBlock({
                code: 'FREE_SEARCH_LIMIT',
                message: data.message || '',
                server_time: data.server_time,
                quota: {
                    remaining: data.remaining,
                    limit: data.limit,
                    next_available_at: data.next_available_at,
                    kind: data.kind,
                    window_hours: data.window_hours,
                },
            });
        },
    };

    // ─── Result views ─────────────────────────────────────────────────────────
    if (result) {
        // Si venía de búsqueda por nombre, "Regresar" vuelve a la lista (Flujo A).
        // Si venía de búsqueda directa por DNI, "Regresar" vuelve al formulario (Flujo B).
        const handleBackFromResult = nameResults ? clearResult : resetSearch;
        return (
            <>
                <ResultCard
                    result={result}
                    searchType={searchType}
                    onOpenDonation={openDonation}
                    onBack={handleBackFromResult}
                />
                <HomeModals modals={modals} user={user} darkMode={darkMode} onLoginClick={openWelcomeModal} quotaModal={quotaModal} />
            </>
        );
    }

    if (nameResults) {
        return (
            <>
                <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="w-full space-y-6">
                    <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4 mb-6">
                        <h2 className="text-2xl font-bold">Resultados ({totalResults})</h2>
                        <div className="flex flex-col md:flex-row gap-3">
                            <button onClick={handleBack} className="order-1 md:order-2 rounded-lg border border-slate-200 bg-white dark:bg-slate-900 px-5 py-2.5 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-white dark:hover:bg-slate-700 w-full md:w-auto focus-ring">
                                Nueva búsqueda
                            </button>
                            {downloadUrl && (
                                <button
                                    onClick={async (e) => {
                                        e.preventDefault();
                                        try {
                                            const res = await fetch(getApiUrl(`/api/static/${downloadUrl}`));
                                            const blob = await res.blob();
                                            const url = URL.createObjectURL(blob);
                                            const a = document.createElement('a');
                                            a.href = url;
                                            a.download = downloadUrl.split('/').pop() || 'nombres.txt';
                                            document.body.appendChild(a); a.click(); document.body.removeChild(a);
                                            URL.revokeObjectURL(url);
                                        } catch (err) { console.error('Error bajando TXT:', err); }
                                    }}
                                    className="order-2 md:order-1 bg-emerald-600 hover:bg-emerald-700 text-white px-4 py-3 rounded-lg font-bold flex items-center justify-center gap-2 transition-colors w-full md:w-auto"
                                >
                                    <span className="material-icons-round">description</span>
                                    Descargar TXT
                                </button>
                            )}
                        </div>
                    </div>
                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                        {nameResults.map((item, i) => (
                            <div
                                key={i}
                                className="relative bg-white dark:bg-slate-900 p-5 rounded-lg border border-slate-200 dark:border-slate-800 cursor-pointer hover:border-primary dark:hover:border-primary-dark transition-colors duration-150 flex justify-between items-center group"
                            >
                                <div>
                                    <p className="font-semibold text-slate-900 dark:text-white">{item.nombre_completo}</p>
                                    <p className="text-sm text-slate-500 dark:text-slate-400 font-mono mt-0.5">{item.documento}{item.edad ? `, ${item.edad} años` : ''}</p>
                                </div>
                                <div className="flex h-11 w-7 shrink-0 items-center justify-end text-slate-400 transition-colors duration-150 group-hover:text-primary dark:text-slate-500 dark:group-hover:text-primary-dark">
                                    <span className="material-icons-round text-xl">chevron_right</span>
                                </div>
                            <button
                              type="button"
                              onClick={() => modals.openOptions(item)}
                              aria-label={`Abrir opciones para ${item.nombre_completo}`}
                              className="absolute inset-0 cursor-pointer rounded-lg focus-ring"
                            />
                            </div>
                        ))}
                    </div>

                    {totalResults > nameResults.length && (
                        <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 dark:border-amber-800/50 dark:bg-amber-950/20">
                            <span className="material-icons-round shrink-0 text-amber-600 dark:text-amber-400">info</span>
                            <p className="text-sm text-amber-900 dark:text-amber-200">
                                Se encontraron <strong>{totalResults}</strong> coincidencias y aquí se muestran{' '}
                                <strong>{nameResults.length}</strong>.
                                {downloadUrl
                                    ? ' Descarga el archivo TXT para ver todas.'
                                    : ' El listado completo lo envía el proveedor por separado.'}
                            </p>
                        </div>
                    )}
                </motion.div>
                <HomeModals modals={modals} user={user} darkMode={darkMode} onLoginClick={openWelcomeModal} quotaModal={quotaModal} />
            </>
        );
    }

    // ─── Default: Search View ─────────────────────────────────────────────────
    return (
        <>
            <motion.div key="search" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="w-full">
                <div className="grid w-full items-start gap-12 lg:grid-cols-[minmax(0,1fr)_330px] lg:gap-16">
                    <div className="flex min-w-0 flex-col items-center lg:items-start">
                        {announcements.length > 0 && (
                            <AnnouncementModal
                                announcement={announcements[0]}
                                onClose={() => dismissAnnouncement(announcements[0].id)}
                            />
                        )}

                        <SearchBar
                            searchMode={searchMode}
                            setSearchMode={setSearchMode}
                            loading={loading}
                            searchDni={{ value: dni, onChange: (e) => setDni(e.target.value.replace(/\D/g, '')), handleSubmit: handleDniSubmit, searchType, setSearchType }}
                            searchName={{ nombres, setNombres, handleSubmit: handleNameSubmit }}
                            user={user}
                            freeQuota={freeQuota}
                        />

                        <div className="mt-7 flex w-full flex-wrap items-center justify-center gap-x-4 gap-y-1 lg:justify-start">
                            <button
                                onClick={() => navigate('/creditos')}
                                className="flex min-h-11 items-center text-[13px] text-slate-600 underline-offset-4 transition-colors hover:text-slate-900 hover:underline dark:text-slate-400 dark:hover:text-white focus-ring"
                            >
                                Ganar créditos gratis
                            </button>
                            <span aria-hidden="true" className="hidden h-3 w-px bg-slate-200 sm:block dark:bg-slate-800" />
                            <button
                                onClick={openDonation}
                                className="flex min-h-11 items-center text-[13px] text-slate-600 underline-offset-4 transition-colors hover:text-slate-900 hover:underline dark:text-slate-400 dark:hover:text-white focus-ring"
                            >
                                Apoyar con Yape
                            </button>
                        </div>
                        
                    </div>

                    <RecordPreview />
                </div>
            </motion.div>
            <HomeModals modals={modals} user={user} darkMode={darkMode} onLoginClick={openWelcomeModal} quotaModal={quotaModal} />
        </>
    );
}
