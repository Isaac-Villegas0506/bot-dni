import { useCallback, useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { AnimatePresence, motion } from 'framer-motion';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/settingsContextValue';
import { useCreditCosts } from '../hooks/useCredits';
import { useLoading } from '../context/LoadingContext';
import { getApiUrl } from '../utils/api';
import { ERRORES_CONSULTA, mensajeDeError } from '../utils/mensajes';
import { OptionCard } from './ui/ConsultSurface';
import HelpModal from './HelpModal';
import AlertModal from './AlertModal';
import PdfViewer from './PdfViewer';

/**
 * Pestaña SUNAT.
 *
 * De las cuatro consultas del bot se publican tres, tras probarlas una a una:
 *   · RUC por DNI        (/rucdni)    funciona — solo RUC 10 (persona natural)
 *   · RUC por razón social (/rucsocial) funciona en la mayoría de nombres
 *   · Ficha RUC en PDF   (/sunatpdf)  funciona
 * La consulta por RUC directa (/ruc) se descartó: devuelve "sin resultados"
 * incluso con RUC válidos de empresas reales.
 */

const OPCIONES = [
    {
        id: 'ruc_por_dni',
        title: 'RUC por DNI',
        icon: 'person_search',
        color: 'bg-emerald-600 text-white',
        desc: 'Busca el RUC 10 asociado a un DNI',
        placeholder: 'Ej: 44445555',
        campo: 'dni',
        endpoint: '/api/sunat/ruc-por-dni',
        helpDesc: 'Consulta el RUC de persona natural con negocio asociado a un DNI en SUNAT.',
        helpDetails: [
            'Número de RUC y nombre del contribuyente',
            'Estado (activo o de baja) y condición',
            'Dirección y departamento',
        ],
        nota: 'Solo devuelve resultado si la persona tiene RUC 10 registrado.',
    },
    {
        id: 'ruc_razon_social',
        title: 'RUC por Razón Social',
        icon: 'business',
        color: 'bg-sky-600 text-white',
        desc: 'Busca empresas por su nombre comercial',
        placeholder: 'Ej: INTERBANK',
        campo: 'razon_social',
        endpoint: '/api/sunat/razon-social',
        helpDesc: 'Encuentra el RUC de una o varias empresas ingresando su nombre o razón social.',
        helpDetails: [
            'Todos los RUC que coincidan con el nombre',
            'Razón social, estado y dirección de cada uno',
            'Ubicación (departamento o provincia)',
        ],
        nota: 'Con algunos nombres el proveedor no responde. Si falla, prueba con menos palabras.',
    },
    {
        id: 'sunat_pdf',
        title: 'Ficha RUC en PDF',
        icon: 'picture_as_pdf',
        color: 'bg-indigo-600 text-white',
        desc: 'Ficha oficial del RUC en PDF',
        placeholder: 'Ej: 20467534026',
        campo: 'ruc',
        endpoint: '/api/sunat/pdf',
        helpDesc: 'Genera la ficha oficial del RUC en PDF con los datos del contribuyente.',
        helpDetails: [
            'Ficha RUC en PDF descargable',
            'Estado y condición del contribuyente',
            'Domicilio fiscal',
        ],
    },
];

/** RUC: 11 dígitos. */
function rucValido(t) {
    return /^\d{11}$/.test(t || '');
}

export default function Sunat() {
    const { user, openLoginModal } = useAuth();
    const { isFeatureEnabled } = useSettings();
    const { getCost } = useCreditCosts();
    const { showLoading, hideLoading } = useLoading();

    const [view, setView] = useState('selection');
    const [selectedOption, setSelectedOption] = useState(null);
    const [showInputModal, setShowInputModal] = useState(false);
    const [generatedData, setGeneratedData] = useState(null);
    const [valor, setValor] = useState('');
    const [hasDownloaded, setHasDownloaded] = useState(false);
    const [showExitModal, setShowExitModal] = useState(false);
    const [exitCountDown, setExitCountDown] = useState(5);
    const [loading, setLoading] = useState(false);
    const [helpModal, setHelpModal] = useState({ isOpen: false });
    const [alert, setAlert] = useState({ isOpen: false, type: 'info', title: '', message: '' });

    const opciones = useMemo(
        () => OPCIONES.map((o) => ({ ...o, credits: getCost(o.id, 5) })),
        [getCost],
    );

    useEffect(() => {
        if (showExitModal && exitCountDown > 0) {
            const t = setTimeout(() => setExitCountDown((n) => n - 1), 1000);
            return () => clearTimeout(t);
        }
    }, [showExitModal, exitCountDown]);

    const abrirAyuda = (e, opt) => {
        e.stopPropagation();
        setHelpModal({ isOpen: true, title: opt.title, description: opt.helpDesc, details: opt.helpDetails });
    };

    const abrirOpcion = (opt) => {
        setSelectedOption(opt);
        setValor('');
        setShowInputModal(true);
    };

    // Validación por tipo de campo.
    const validar = (opt, texto) => {
        if (opt.campo === 'dni') {
            if (!/^\d{8}$/.test(texto)) return ERRORES_CONSULTA.dniIncompleto;
            return null;
        }
        if (opt.campo === 'ruc') {
            if (!rucValido(texto)) return 'El RUC debe tener 11 dígitos. Ejemplo: 20467534026';
            return null;
        }
        if (opt.campo === 'razon_social') {
            if (texto.trim().length < 3) return 'Escribe al menos 3 letras del nombre de la empresa.';
            return null;
        }
        return null;
    };

    const handleGenerate = useCallback(async (override) => {
        if (loading || !selectedOption) return;
        const texto = (override ?? valor).trim();

        const error = validar(selectedOption, texto);
        if (error) {
            setAlert({ isOpen: true, type: 'warning', title: 'Revisa el dato', message: error });
            return;
        }

        if (!user) {
            setShowInputModal(false);
            setAlert({
                isOpen: true, type: 'warning', title: 'Necesitas una cuenta',
                message: 'Inicia sesión para consultar SUNAT.',
            });
            openLoginModal();
            return;
        }

        const cost = selectedOption.credits;
        const ilimitado = user.is_premium || Boolean(user.unlimited_until);
        if (!ilimitado && (user.credits ?? 0) < cost) {
            setAlert({
                isOpen: true, type: 'warning', title: 'Créditos insuficientes',
                message: ERRORES_CONSULTA.sinCreditos(user.credits ?? 0, cost),
            });
            return;
        }

        setShowInputModal(false);
        setLoading(true);
        showLoading(null, 'sunat');

        try {
            const token = localStorage.getItem('token');
            const res = await fetch(getApiUrl(selectedOption.endpoint), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify({ [selectedOption.campo]: texto }),
            });

            const data = await res.json();
            if (!res.ok) {
                const { type, title, message } = mensajeDeError(
                    { status: res.status, detail: data.detail }, 'dni', texto,
                );
                setAlert({ isOpen: true, type, title, message });
                return;
            }

            const paths = data.file_paths || (data.file_path ? [data.file_path] : []);
            setGeneratedData({ ...data.data, archivos: paths, consulta: texto, tipo: selectedOption.id });
            setHasDownloaded(false);
            setExitCountDown(5);
            setView('result');
        } catch (err) {
            const { type, title, message } = mensajeDeError(err, 'dni', texto);
            setAlert({ isOpen: true, type, title, message });
        } finally {
            hideLoading();
            setLoading(false);
        }
    }, [loading, selectedOption, valor, user, showLoading, hideLoading, openLoginModal]);

    // Dispara sola al completar: DNI (8) o RUC (11). Razón social, con Enter
    // o con el botón, porque el nombre puede ser de cualquier longitud.
    useEffect(() => {
        if (!showInputModal || !selectedOption || loading) return;
        const campo = selectedOption.campo;
        if (campo === 'dni' && /^\d{8}$/.test(valor)) handleGenerate(valor);
        if (campo === 'ruc' && rucValido(valor)) handleGenerate(valor);
    }, [valor, showInputModal, selectedOption, loading, handleGenerate]);

    const descargar = async () => {
        const ruta = generatedData?.archivos?.[0];
        if (!ruta) return;
        try {
            const res = await fetch(getApiUrl(`/api/static/${ruta}`));
            if (!res.ok) throw new Error('No se pudo descargar');
            const blob = await res.blob();
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = ruta.split('/').pop();
            document.body.appendChild(a);
            a.click();
            window.URL.revokeObjectURL(url);
            document.body.removeChild(a);
            setHasDownloaded(true);
        } catch {
            setAlert({
                isOpen: true, type: 'error', title: 'Descarga fallida',
                message: ERRORES_CONSULTA.archivoNoDisponible,
            });
        }
    };

    const volver = () => {
        if (!hasDownloaded && generatedData?.archivos?.length > 0) {
            setShowExitModal(true);
            return;
        }
        setView('selection');
        setGeneratedData(null);
    };

    const confirmarSalida = () => {
        if (exitCountDown > 0) return;
        setShowExitModal(false);
        setView('selection');
        setGeneratedData(null);
    };

    const visibles = opciones.filter((o) => isFeatureEnabled(`option_${o.id}`));

    // Campos que se muestran al usuario (sin los internos del parser).
    const IGNORAR = new Set(['raw_text', 'file_path', 'file_paths', 'image_paths', 'archivos', 'consulta', 'tipo']);
    const ETIQUETAS = {
        ruc: 'RUC', nombre: 'Nombre', razon_social: 'Razón social', estado: 'Estado',
        condicion: 'Condición', direccion: 'Dirección', domicilio: 'Domicilio',
        lugar: 'Ubicación', ubicacion: 'Ubicación',
    };
    const campos = Object.entries(generatedData || {}).filter(
        ([k, v]) => !IGNORAR.has(k) && !k.startsWith('_') && v !== '' && v !== null &&
            !k.startsWith('datos_del_contribuyente') && !k.startsWith('ubicacion_') &&
            !k.startsWith('resultados_para') && !/^ruc_\d+$/.test(k),
    );

    return (
        <div className="mx-auto w-full max-w-5xl p-4">
            {view === 'selection' && !loading && (
                <motion.div
                    initial={{ opacity: 0, y: 16 }}
                    animate={{ opacity: 1, y: 0 }}
                    className="grid w-full grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3"
                >
                    {visibles.map((opt) => (
                        <OptionCard
                            key={opt.id}
                            option={opt}
                            onSelect={abrirOpcion}
                            onHelp={abrirAyuda}
                            creditsLabel={`${opt.credits} Creditos`}
                        />
                    ))}
                </motion.div>
            )}

            {view === 'result' && generatedData && (
                <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    className="mx-auto flex w-full max-w-3xl flex-col"
                >
                    <div className="mb-4 flex items-center gap-3">
                        <button
                            onClick={volver}
                            aria-label="Volver"
                            className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700"
                        >
                            <span className="material-icons-round text-[20px]">arrow_back</span>
                        </button>
                        <div className="min-w-0 flex-1">
                            <h3 className="text-base font-bold leading-tight text-slate-900 text-balance dark:text-white">
                                Resultado SUNAT
                            </h3>
                            <p className="truncate text-xs text-slate-500 tabular-nums dark:text-slate-400">
                                {generatedData.consulta}
                            </p>
                        </div>
                        <span className="shrink-0 rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-bold text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400">
                            Encontrado
                        </span>
                    </div>

                    {/* Datos principales */}
                    {campos.length > 0 && (
                        <div className="mb-3 overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
                            <div className="divide-y divide-slate-100 dark:divide-slate-700">
                                {campos.map(([k, v]) => (
                                    <div key={k} className="flex items-baseline justify-between gap-3 px-3.5 py-2.5">
                                        <span className="shrink-0 text-xs font-semibold text-slate-500 dark:text-slate-400">
                                            {ETIQUETAS[k] || k.replace(/_/g, ' ')}
                                        </span>
                                        <span className="min-w-0 break-words text-right text-xs font-bold text-slate-900 dark:text-white">
                                            {String(v)}
                                        </span>
                                    </div>
                                ))}
                            </div>
                        </div>
                    )}

                    {/* Empresas (razón social devuelve varias) */}
                    {generatedData.raw_text && generatedData.tipo === 'ruc_razon_social' && (
                        <div className="mb-3 whitespace-pre-wrap rounded-xl border border-slate-200 bg-white p-3 text-xs leading-relaxed text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
                            {generatedData.raw_text
                                .split('\n')
                                .filter((l) => !l.includes('CUENTA') && !l.includes('USUARIO') && !l.includes('#BITX'))
                                .join('\n')
                                .replace(/\*\*/g, '')
                                .trim()}
                        </div>
                    )}

                    {/* PDF */}
                    {generatedData.archivos.length > 0 && (
                        <div className="rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-800">
                            <PdfViewer
                                url={getApiUrl(`/api/static/${generatedData.archivos[0]}`)}
                                height="440px"
                                className="w-full rounded-lg"
                            />
                            <button onClick={descargar} className="btn-primary-minimal mt-3 w-full px-4 text-sm">
                                <span className="material-icons-round text-[18px]">download</span>
                                Descargar PDF
                            </button>
                        </div>
                    )}

                    <button onClick={volver} className="btn-secondary-minimal mt-3 w-full px-4 text-sm">
                        Volver
                    </button>
                </motion.div>
            )}

            {/* Modal de entrada */}
            {createPortal(
                <AnimatePresence>
                    {showInputModal && selectedOption && (
                        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/50 px-[max(1rem,var(--safe-left))] py-[max(1rem,var(--safe-top))] backdrop-blur-sm">
                            <motion.div
                                initial={{ scale: 0.94, opacity: 0 }}
                                animate={{ scale: 1, opacity: 1 }}
                                exit={{ scale: 0.94, opacity: 0 }}
                                className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-700 dark:bg-slate-900"
                            >
                                <div className="mb-5 flex items-start justify-between gap-3">
                                    <div className="min-w-0">
                                        <h3 className="text-base font-bold leading-tight text-slate-900 dark:text-white">
                                            {selectedOption.title}
                                        </h3>
                                        <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                                            {selectedOption.desc}
                                        </p>
                                    </div>
                                    <button
                                        onClick={() => setShowInputModal(false)}
                                        aria-label="Cerrar"
                                        className="flex size-9 shrink-0 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-slate-100 dark:hover:bg-slate-800"
                                    >
                                        <span className="material-icons-round text-[20px]">close</span>
                                    </button>
                                </div>

                                <label className="block">
                                    <span className="mb-1 block text-xs font-semibold text-slate-600 dark:text-slate-300">
                                        {selectedOption.campo === 'dni' ? 'DNI'
                                            : selectedOption.campo === 'ruc' ? 'RUC'
                                                : 'Razón social'}
                                    </span>
                                    <input
                                        type="text"
                                        autoFocus
                                        inputMode={selectedOption.campo === 'razon_social' ? 'text' : 'numeric'}
                                        maxLength={selectedOption.campo === 'razon_social' ? 60 : 11}
                                        value={valor}
                                        onChange={(e) => {
                                            const v = selectedOption.campo === 'razon_social'
                                                ? e.target.value.toUpperCase()
                                                : e.target.value.replace(/\D/g, '');
                                            setValor(v);
                                        }}
                                        onKeyDown={(e) => { if (e.key === 'Enter') handleGenerate(); }}
                                        placeholder={selectedOption.placeholder}
                                        className={`w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5 text-slate-900 outline-none focus:border-primary focus:ring-2 focus:ring-primary/15 dark:border-slate-700 dark:bg-slate-800 dark:text-white ${selectedOption.campo === 'razon_social' ? 'text-sm font-semibold' : 'text-center font-mono text-lg font-bold tabular-nums'}`}
                                    />
                                </label>

                                {selectedOption.nota && (
                                    <p className="mt-2 text-[11px] leading-relaxed text-slate-400">
                                        {selectedOption.nota}
                                    </p>
                                )}

                                <button
                                    onClick={() => handleGenerate()}
                                    disabled={loading}
                                    className="btn-primary-minimal mt-4 w-full px-4 text-sm disabled:opacity-60"
                                >
                                    <span className="material-icons-round text-[18px]">search</span>
                                    Consultar
                                </button>
                            </motion.div>
                        </div>
                    )}
                </AnimatePresence>,
                document.body,
            )}

            {/* Aviso de salida */}
            {showExitModal && (
                <div className="fixed inset-0 z-[110] flex items-center justify-center px-[max(1rem,var(--safe-left))] py-[max(1rem,var(--safe-top))]">
                    <div className="absolute inset-0 bg-slate-900/60 backdrop-blur-sm" onClick={() => setShowExitModal(false)} />
                    <motion.div
                        initial={{ scale: 0.9, opacity: 0 }}
                        animate={{ scale: 1, opacity: 1 }}
                        className="relative z-10 w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-700 dark:bg-slate-900"
                    >
                        <div className="mb-4 flex items-center gap-3">
                            <div className="flex size-10 items-center justify-center rounded-xl bg-amber-100 dark:bg-amber-900/30">
                                <span className="material-icons-round text-amber-600 dark:text-amber-400">warning</span>
                            </div>
                            <h3 className="text-base font-bold text-slate-900 dark:text-white">
                                ¿Salir sin descargar?
                            </h3>
                        </div>
                        <p className="mb-6 text-sm text-slate-600 dark:text-slate-400">
                            El documento no se ha descargado. Si sales, perderás el resultado y
                            <strong> no se reembolsarán los créditos</strong>.
                        </p>
                        <div className="flex gap-3">
                            <button
                                onClick={() => setShowExitModal(false)}
                                className="flex-1 rounded-xl border border-slate-200 py-3 text-sm font-bold text-slate-600 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                            >
                                Quedarse
                            </button>
                            <button
                                onClick={confirmarSalida}
                                disabled={exitCountDown > 0}
                                className={`flex flex-1 items-center justify-center gap-2 rounded-xl py-3 text-sm font-bold text-white transition-colors ${exitCountDown > 0 ? 'cursor-not-allowed bg-slate-400' : 'bg-red-500 hover:bg-red-600'}`}
                            >
                                {exitCountDown > 0 ? `Salir (${exitCountDown}s)` : 'Sí, salir'}
                            </button>
                        </div>
                    </motion.div>
                </div>
            )}

            <HelpModal
                isOpen={helpModal.isOpen}
                onClose={() => setHelpModal({ ...helpModal, isOpen: false })}
                {...helpModal}
            />
            <AlertModal
                isOpen={alert.isOpen}
                onClose={() => setAlert({ ...alert, isOpen: false })}
                title={alert.title}
                message={alert.message}
                type={alert.type}
            />
        </div>
    );
}
