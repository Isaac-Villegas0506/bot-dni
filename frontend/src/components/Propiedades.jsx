import { useCallback, useEffect, useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/settingsContextValue';
import { useCreditCosts } from '../hooks/useCredits';
import { useLoading } from '../context/LoadingContext';
import { getApiUrl } from '../utils/api';
import { ERRORES_CONSULTA, mensajeDeError } from '../utils/mensajes';
import { OptionCard } from './ui/ConsultSurface';
import SearchInputModal from './ui/SearchInputModal';
import HelpModal from './HelpModal';
import AlertModal from './AlertModal';
import PdfViewer from './PdfViewer';

/**
 * Pestaña de Propiedades (SUNARP).
 *
 * Se probaron las tres consultas del bot con datos reales:
 *   · /bol <placa>     → FUNCIONA. Genera la boleta informativa en PDF.
 *   · /tarjpro <placa> → FUNCIONA. Devuelve dos imágenes (frontal y trasera).
 *                        Exige el guion en la placa (ABC-123).
 *   · /propdf <dni>    → DESCARTADA. El comando responde, pero no devolvió
 *                        propiedades con ninguno de los 12 DNIs probados, así
 *                        que no se ofrece como opción.
 */

const OPCIONES = [
    {
        id: 'boleta_informativa',
        title: 'Boleta Informativa',
        icon: 'description',
        color: 'bg-emerald-600 text-white',
        desc: 'Boleta informativa SUNARP del vehículo',
        placeholder: 'Ej: P2G636',
        endpoint: '/api/propiedades/boleta',
        helpDesc: 'Genera la boleta informativa oficial de SUNARP con los datos registrales del vehículo.',
        helpDetails: [
            'Datos del vehículo: marca, modelo, motor y serie',
            'Partida registral y oficina',
            'Documento en PDF',
        ],
        nota: 'Algunos vehículos devuelven los campos como "N/A" si SUNARP no los tiene cargados.',
    },
    {
        id: 'tarjeta_propiedad',
        title: 'Tarjeta de Propiedad',
        icon: 'badge',
        color: 'bg-sky-600 text-white',
        desc: 'Tarjeta de propiedad en imagen (frontal y trasera)',
        placeholder: 'ABC-123',
        endpoint: '/api/propiedades/tarjeta',
        helpDesc: 'Genera la tarjeta de propiedad del vehículo en imagen: anverso y reverso.',
        helpDetails: [
            'Imagen frontal y trasera de la tarjeta',
            'Datos del vehículo y propietario',
            'Descarga en JPG',
        ],
        nota: 'La placa debe llevar guion (ABC-123). Se añade solo si escribes 6 caracteres.',
    },
];

/** Placa: 6 caracteres alfanuméricos, con guion opcional. */
function placaValida(t) {
    return /^[A-Z0-9]{3}-?[A-Z0-9]{3}$/.test(t || '');
}

export default function Propiedades() {
    const { user, openLoginModal } = useAuth();
    const { isFeatureEnabled } = useSettings();
    const { getCost } = useCreditCosts();
    const { showLoading, hideLoading } = useLoading();

    const [view, setView] = useState('selection');
    const [selectedOption, setSelectedOption] = useState(null);
    const [showInputModal, setShowInputModal] = useState(false);
    const [generatedData, setGeneratedData] = useState(null);
    const [placa, setPlaca] = useState('');
    const [hasDownloaded, setHasDownloaded] = useState(false);
    const [showExitModal, setShowExitModal] = useState(false);
    const [exitCountDown, setExitCountDown] = useState(5);
    const [loading, setLoading] = useState(false);
    const [helpModal, setHelpModal] = useState({ isOpen: false });
    const [alert, setAlert] = useState({ isOpen: false, type: 'info', title: '', message: '' });

    const opciones = useMemo(
        () => OPCIONES.map((o) => ({ ...o, credits: getCost(o.id, 15) })),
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
        setPlaca('');
        setShowInputModal(true);
    };

    const handleGenerate = useCallback(async (override) => {
        if (loading || !selectedOption) return;
        let texto = String(override ?? placa).trim().toUpperCase();

        if (!placaValida(texto)) {
            setAlert({
                isOpen: true, type: 'warning', title: 'Placa no válida',
                message: 'La placa debe tener 6 caracteres. Ejemplo: ABC123 o ABC-123.',
            });
            return;
        }

        if (!user) {
            setShowInputModal(false);
            setAlert({
                isOpen: true, type: 'warning', title: 'Necesitas una cuenta',
                message: 'Inicia sesión para consultar SUNARP.',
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
        showLoading(null, 'propiedades');

        try {
            const token = localStorage.getItem('token');
            const res = await fetch(getApiUrl(selectedOption.endpoint), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify({ placa: texto }),
            });

            const data = await res.json();
            if (!res.ok) {
                const { type, title, message } = mensajeDeError(
                    { status: res.status, detail: data.detail }, 'placa', texto,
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
            const { type, title, message } = mensajeDeError(err, 'placa', texto);
            setAlert({ isOpen: true, type, title, message });
        } finally {
            hideLoading();
            setLoading(false);
        }
    }, [loading, selectedOption, placa, user, showLoading, hideLoading, openLoginModal]);

    // Campo del modal: placa con auto-búsqueda al completar los 6 caracteres.
    const camposPropiedad = useMemo(() => {
        if (!selectedOption) return [];
        return [{
            key: 'placa',
            label: 'Placa del vehículo',
            placeholder: selectedOption.placeholder,
            maxLength: 7,
            uppercase: true,
            value: placa,
            onChange: (v) => {
                // Se permiten letras, números y el guion.
                const limpio = v.toUpperCase().replace(/[^A-Z0-9-]/g, '');
                setPlaca(limpio);
                // Auto-búsqueda al completar ABC123 o ABC-123.
                if (placaValida(limpio)) handleGenerate(limpio);
            },
        }];
    }, [selectedOption, placa, handleGenerate]);

    const descargar = async (ruta, indice = 0) => {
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
            // Pequeña pausa entre descargas múltiples para que el navegador
            // no bloquee la segunda.
            if (indice > 0) await new Promise((r) => setTimeout(r, 300));
        } catch {
            setAlert({
                isOpen: true, type: 'error', title: 'Descarga fallida',
                message: ERRORES_CONSULTA.archivoNoDisponible,
            });
        }
    };

    const descargarTodo = async () => {
        const archivos = generatedData?.archivos || [];
        for (let i = 0; i < archivos.length; i += 1) {
            await descargar(archivos[i], i);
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

    // Datos del bot sin las claves internas.
    const IGNORAR = new Set(['raw_text', 'file_path', 'file_paths', 'image_paths', 'archivos', 'consulta', 'tipo']);
    const ETIQUETAS = {
        placa: 'Placa', n_partida: 'N.º partida', marca: 'Marca', modelo: 'Modelo',
        a_o_fab: 'Año de fabricación', color: 'Color', n_motor: 'N.º motor',
        n_serie: 'N.º serie', combustible: 'Combustible', estado: 'Estado',
        oficina: 'Oficina registral', propietario: 'Propietario',
    };
    // El bot devuelve "N/A" en casi todos los campos cuando SUNARP no tiene
    // los datos cargados (pasa con la mayoría de placas). Mostrar una tabla
    // llena de "N/A" no aporta nada, así que se descartan esos valores y, si
    // no queda ninguno real, el bloque de datos no se pinta.
    const esVacio = (v) => {
        const s = String(v ?? '').trim().toUpperCase();
        return s === '' || s === 'N/A' || s === 'NA' || s === '-' || s === '—';
    };

    // Se descartan los "N/A" y también la placa: ya se muestra en el subtítulo
    // de la cabecera. Si al final no queda ningún dato real, el bloque entero
    // no se pinta y el usuario ve solo el documento.
    const campos = Object.entries(generatedData || {}).filter(
        ([k, v]) => !IGNORAR.has(k) && !k.startsWith('_') &&
            !esVacio(v) &&
            k !== 'placa' &&
            !k.startsWith('datos_del_vehiculo') && !k.startsWith('propietarios_'),
    );

    const esImagen = (ruta) => /\.(png|jpe?g|webp)$/i.test(ruta || '');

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
                                {generatedData.tipo === 'tarjeta_propiedad' ? 'Tarjeta de Propiedad' : 'Boleta Informativa'}
                            </h3>
                            <p className="truncate text-xs text-slate-500 tabular-nums dark:text-slate-400">
                                Placa {generatedData.placa || generatedData.consulta}
                            </p>
                        </div>
                        <span className="shrink-0 rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-bold text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400">
                            Listo
                        </span>
                    </div>

                    {/* Datos del vehículo */}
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

                    {/* Documentos: PDF o imágenes según la consulta */}
                    {generatedData.archivos.length > 0 && (
                        <div className="rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-800">
                            {esImagen(generatedData.archivos[0]) ? (
                                <div className="space-y-3">
                                    {generatedData.archivos.map((ruta, i) => (
                                        <div key={i}>
                                            <p className="mb-1.5 text-[10px] font-bold uppercase tracking-wide text-slate-400">
                                                {ruta.includes('Frontal') ? 'Frontal' : ruta.includes('Trasera') ? 'Reverso' : `Imagen ${i + 1}`}
                                            </p>
                                            <img
                                                src={getApiUrl(`/api/static/${ruta}`)}
                                                alt={`Tarjeta de propiedad ${i + 1}`}
                                                className="w-full rounded-lg border border-slate-200 dark:border-slate-700"
                                            />
                                        </div>
                                    ))}
                                </div>
                            ) : (
                                <PdfViewer
                                    url={getApiUrl(`/api/static/${generatedData.archivos[0]}`)}
                                    height="440px"
                                    className="w-full rounded-lg"
                                />
                            )}
                            <button onClick={descargarTodo} className="btn-primary-minimal mt-3 w-full px-4 text-sm">
                                <span className="material-icons-round text-[18px]">download</span>
                                {generatedData.archivos.length > 1
                                    ? `Descargar las ${generatedData.archivos.length} imágenes`
                                    : 'Descargar'}
                            </button>
                        </div>
                    )}

                    <button onClick={volver} className="btn-secondary-minimal mt-3 w-full px-4 text-sm">
                        Volver
                    </button>
                </motion.div>
            )}

            <SearchInputModal
                isOpen={showInputModal}
                onClose={() => setShowInputModal(false)}
                onSubmit={() => handleGenerate()}
                loading={loading}
                option={selectedOption}
                fields={camposPropiedad}
                hint={selectedOption?.nota}
            />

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
