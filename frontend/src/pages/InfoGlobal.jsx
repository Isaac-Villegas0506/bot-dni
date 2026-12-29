import { useState, useEffect, useCallback } from 'react';
import { motion } from 'framer-motion';
import { useAuth } from '../context/AuthContext';
import { useCreditCosts } from '../hooks/useCredits';
import { useLoading } from '../context/LoadingContext';
import { getApiUrl, queryFetch, QUERY_TIMEOUTS } from '../utils/api';
import { mensajeDeError , ERRORES_CONSULTA} from '../utils/mensajes';
import AlertModal from '../components/AlertModal';
import { OptionCard, ResultPanel, BackButton, ResultAsideCard, ResultAsideRow, ResultActionButton } from '../components/ui/ConsultSurface';
import HelpModal from '../components/HelpModal';
import PdfViewer from '../components/PdfViewer';
import SearchInputModal from '../components/ui/SearchInputModal';

import ExitWithoutDownloadModal from '../components/ui/ExitWithoutDownloadModal';

const option = {
    id: 'metadata',
    title: 'Info Global',
    icon: 'manage_search',
    color: 'bg-slate-800 dark:bg-slate-700',
    desc: 'Toda la información de una persona por su DNI.',
    helpDesc: 'Obtiene el reporte integrado con toda la información de la persona consultada, incluyendo datos personales, teléfonos y denuncias.',
    helpDetails: ['Datos Personales Completos', 'Teléfonos y Líneas Asociadas', 'Denuncias y Registro Judicial']
};

export default function InfoGlobal() {
    const { getCost } = useCreditCosts();
    const { user, token, openLoginModal } = useAuth();
    const { showLoading, hideLoading, registerAbort } = useLoading();
    const [view, setView] = useState('selection');
    const [showInputModal, setShowInputModal] = useState(false);
    const [dni, setDni] = useState('');
    const [result, setResult] = useState(null);
    const [alert, setAlert] = useState({ isOpen: false, type: 'info', title: null, message: null, errorCode: null, field: null, retryable: false });
    const mostrarAlerta = (type, title, message, meta = {}) => setAlert({
        isOpen: true, type, title, message,
        errorCode: meta.errorCode || null,
        field: meta.field || null,
        retryable: Boolean(meta.retryable),
    });
    const [helpModal, setHelpModal] = useState({ isOpen: false, title: '', description: '', details: [] });

    const [hasDownloaded, setHasDownloaded] = useState(false);
    const [showExitModal, setShowExitModal] = useState(false);
    const [exitCountDown, setExitCountDown] = useState(5);
  const [loading, setLoading] = useState(false);

    // El proveedor (/seekerpdf) devuelve muchos menos campos que antes: solo
    // DNI y estado. Antes se pintaban 6 tarjetas con "No registrado" cada una.
    // Con este helper se oculta la tarjeta y, si no queda ninguna, la seccion.
    const tieneDato = (v) => v !== undefined && v !== null
        && String(v).trim() !== ''
        && String(v).trim().toUpperCase() !== 'N/A'
        && String(v).trim().toUpperCase() !== 'NO REGISTRADO';

    // Auto-scroll a resultados
    useEffect(() => {
        if (view === 'result') {
            window.scrollTo({ top: 0, behavior: 'smooth' });
        }
    }, [view]);

    // Exit countdown effect
    useEffect(() => {
        let timer;
        if (showExitModal && exitCountDown > 0) {
            timer = setInterval(() => {
                setExitCountDown(prev => prev - 1);
            }, 1000);
        }
        return () => clearInterval(timer);
    }, [showExitModal, exitCountDown]);

    const openHelp = (e) => {
        e.stopPropagation();
        setHelpModal({
            isOpen: true,
            title: option.title,
            description: option.helpDesc,
            details: option.helpDetails
        });
    };

    const handleGenerate = useCallback(async (targetDni = dni) => {
        if (!targetDni || targetDni.length !== 8) {
            mostrarAlerta('warning', 'DNI incompleto', ERRORES_CONSULTA.dniIncompleto, { errorCode: 'INVALID_INPUT', field: 'dni' });
            return;
        }

        if (!user) {
            mostrarAlerta('warning', 'Necesitas una cuenta', ERRORES_CONSULTA.requiereSesion);
            setShowInputModal(false);
            openLoginModal();
            return;
        }

        setShowInputModal(false);
        setLoading(true);
    showLoading(null, 'metadata');
        setAlert((prev) => ({ ...prev, isOpen: false }));

        try {
            const response = await queryFetch(getApiUrl('/api/metadata'), {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': `Bearer ${token}`
                },
                body: JSON.stringify({ dni: targetDni })
            }, { timeoutMs: QUERY_TIMEOUTS.metadata, registerAbort });

            const data = await response.json();

            if (!response.ok) {
                const fallo = mensajeDeError(
                    { status: response.status, detail: data.detail, error_code: data.error_code, field: data.field },
                    'dni', targetDni,
                );
                mostrarAlerta(fallo.type, fallo.title, fallo.message, fallo);
                return;
            }

            setResult(data);
            setHasDownloaded(false);
            setView('result');
        } catch (e) {
            const fallo = mensajeDeError(e, 'dni', targetDni);
            mostrarAlerta(fallo.type, fallo.title, fallo.message, fallo);
        } finally {
            setLoading(false);
    hideLoading();
        }
    }, [dni, user, token, openLoginModal, showLoading, hideLoading, registerAbort]);

    const handleDniChange = (value) => {
        const val = value.replace(/\D/g, '').slice(0, 8);
        setDni(val);

    };

    const handleOptionClick = () => {
        setDni('');
        setShowInputModal(true);
    };

    const handleBackClick = () => {
        if (view === 'result' && !hasDownloaded && result?.pdf_url) {
            setExitCountDown(5);
            setShowExitModal(true);
        } else {
            confirmExit();
        }
    };

    const confirmExit = () => {
        setShowExitModal(false);
        setView('selection');
        setDni('');
        setResult(null);
    };

    const handleDownloadPdf = async (pdfUrl) => {
        try {
            const response = await fetch(getApiUrl(`/api/static/${pdfUrl}`));
            const blob = await response.blob();
            const url = window.URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = pdfUrl.split('/').pop() || 'metadata.pdf';
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
            // Delay revoke
            setTimeout(() => window.URL.revokeObjectURL(url), 200);
            setHasDownloaded(true);
        } catch (error) {
            console.error('Error downloading PDF:', error);
            mostrarAlerta('error', 'Descarga fallida', ERRORES_CONSULTA.archivoNoDisponible);
        }
    };

    return (
        <div className="w-full max-w-5xl mx-auto p-4 flex flex-col items-center">

            <HelpModal
                isOpen={helpModal.isOpen}
                onClose={() => setHelpModal({ ...helpModal, isOpen: false })}
                title={helpModal.title}
                description={helpModal.description}
                details={helpModal.details}
            />

            {/* VISTA 1: Selección (Option Card) */}
            {view === 'selection' && (
                <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} className="w-full grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 max-w-5xl">
                        <OptionCard
                            option={option}
                            onSelect={handleOptionClick}
                            onHelp={openHelp}
                            creditsLabel={`${getCost('metadata', 1)} crédito${getCost('metadata', 1) === 1 ? '' : 's'}`}
                            actionLabel="Generar"
                            accent="blue"
                        />
                </motion.div>
            )}

            {/* VISTA 2: Resultados */}
            {view === 'result' && result && (
                <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="w-full max-w-4xl space-y-6 pb-20 lg:grid lg:max-w-6xl lg:grid-cols-[minmax(0,1fr)_17rem] lg:items-start lg:gap-6 lg:space-y-0">
                    <ResultPanel className="overflow-hidden">

                        {/* Header de Resultados */}
                        <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 bg-slate-50 dark:bg-slate-800/50 p-4 md:px-6 border-b border-slate-200 dark:border-slate-800">
                            <div>
                                <h2 className="text-xl font-semibold flex items-center gap-2">
                                    <span className="material-icons-round text-emerald-600 dark:text-emerald-400">check_circle</span>
                                    Reporte Integrado de Persona
                                </h2>
                                <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">Resultados para el DNI: <span className="font-bold text-slate-700 dark:text-slate-200">{result.dni}</span></p>
                            </div>
                        </div>

                        {/* Datos Personales: solo si hay alguno */}
                        {(tieneDato(result.datos?.nombre) || tieneDato(result.datos?.sexo) ||
                          tieneDato(result.datos?.nacimiento) || tieneDato(result.datos?.edad) ||
                          tieneDato(result.datos?.estado_civil) || tieneDato(result.datos?.caducidad_dni)) && (
                        <>
                        <div className="bg-slate-50 dark:bg-slate-800/50 px-6 py-4 border-b border-slate-200 dark:border-slate-700 mt-4">
                            <h3 className="font-bold text-slate-800 dark:text-white flex items-center gap-2">
                                <span className="material-icons-round text-blue-500">person</span>
                                Datos Personales
                            </h3>
                        </div>
                        <div className="p-6">
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-6">
                                {tieneDato(result.datos?.nombre) && (
                                <div className="space-y-1">
                                    <p className="text-xs font-bold text-slate-400">Nombre completo</p>
                                    <p className="font-semibold text-lg">{result.datos.nombre}</p>
                                </div>
                                )}
                                {tieneDato(result.datos?.sexo) && (
                                <div className="space-y-1">
                                    <p className="text-xs font-bold text-slate-400">Sexo</p>
                                    <p className="font-semibold text-lg">{result.datos.sexo}</p>
                                </div>
                                )}
                                {tieneDato(result.datos?.nacimiento) && (
                                <div className="space-y-1">
                                    <p className="text-xs font-bold text-slate-400">Fecha de nacimiento</p>
                                    <p className="font-semibold text-lg">{result.datos.nacimiento}</p>
                                </div>
                                )}
                                {tieneDato(result.datos?.edad) && (
                                <div className="space-y-1">
                                    <p className="text-xs font-bold text-slate-400">Edad</p>
                                    <p className="font-semibold text-lg">{result.datos.edad}</p>
                                </div>
                                )}
                                {tieneDato(result.datos?.estado_civil) && (
                                <div className="space-y-1">
                                    <p className="text-xs font-bold text-slate-400">Estado civil</p>
                                    <p className="font-semibold text-lg">{result.datos.estado_civil}</p>
                                </div>
                                )}
                                {tieneDato(result.datos?.caducidad_dni) && (
                                <div className="space-y-1">
                                    <p className="text-xs font-bold text-slate-400">Caducidad DNI</p>
                                    <p className="font-semibold text-lg">{result.datos.caducidad_dni}</p>
                                </div>
                                )}
                            </div>
                        </div>
                        </>
                        )}

                        {/* Ubicacion: solo si hay alguno */}
                        {(tieneDato(result.datos?.direccion) || tieneDato(result.datos?.distrito) || tieneDato(result.datos?.provincia)) && (
                        <>
                        <div className="bg-slate-50 dark:bg-slate-800/50 px-6 py-4 border-y border-slate-200 dark:border-slate-700">
                            <h3 className="font-bold text-slate-800 dark:text-white flex items-center gap-2">
                                <span className="material-icons-round text-blue-500">location_on</span>
                                Ubicación
                            </h3>
                        </div>
                        <div className="p-6">
                            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                                {tieneDato(result.datos?.direccion) && (
                                <div className="md:col-span-3 space-y-1">
                                    <p className="text-xs font-bold text-slate-400">Dirección</p>
                                    <p className="font-semibold text-lg">{result.datos.direccion}</p>
                                </div>
                                )}
                                {tieneDato(result.datos?.distrito) && (
                                <div className="space-y-1">
                                    <p className="text-xs font-bold text-slate-400">Distrito</p>
                                    <p className="font-semibold text-lg">{result.datos.distrito}</p>
                                </div>
                                )}
                                {tieneDato(result.datos?.provincia) && (
                                <div className="space-y-1">
                                    <p className="text-xs font-bold text-slate-400">Provincia</p>
                                    <p className="font-semibold text-lg">{result.datos.provincia}</p>
                                </div>
                                )}
                            </div>
                        </div>
                        </>
                        )}

                        {/* Telefonos: solo si hay alguno. Antes se pintaba el
                            bloque con el mensaje "no se encontraron". */}
                        {Array.isArray(result.datos?.telefonos) && result.datos.telefonos.length > 0 && (
                        <>
                        <div className="bg-slate-50 dark:bg-slate-800/50 px-6 py-4 border-y border-slate-200 dark:border-slate-700">
                            <h3 className="font-bold text-slate-800 dark:text-white flex items-center gap-2">
                                <span className="material-icons-round text-blue-500">phone_android</span>
                                Teléfonos asociados
                            </h3>
                        </div>
                        <div className="p-6">
                            <div className="flex flex-wrap gap-4">
                                {result.datos.telefonos.map((tel, idx) => (
                                    <div key={idx} className="bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 px-4 py-3 rounded-xl flex items-center gap-3">
                                        <div className="w-10 h-10 rounded-full bg-blue-100 dark:bg-blue-900/30 flex items-center justify-center">
                                            <span className="material-icons-round text-blue-600 dark:text-blue-400">phone</span>
                                        </div>
                                        <div>
                                            <p className="font-semibold text-lg text-slate-800 dark:text-white leading-tight">{tel.numero}</p>
                                            <p className="text-xs font-bold text-slate-500 dark:text-slate-400">{tel.operadora}</p>
                                        </div>
                                    </div>
                                ))}
                            </div>
                        </div>
                        </>
                        )}

                        {/* Denuncias: solo si el dato viene informado */}
                        {tieneDato(result.datos?.denuncias) && (
                        <>
                        <div className="bg-slate-50 dark:bg-slate-800/50 px-6 py-4 border-y border-slate-200 dark:border-slate-700">
                            <h3 className="font-bold text-slate-800 dark:text-white flex items-center gap-2">
                                <span className="material-icons-round text-red-600 dark:text-red-400">gavel</span>
                                Denuncias Policiales / Judiciales
                            </h3>
                        </div>
                        <div className="p-6">
                            <div className="flex items-center gap-4">
                                <div className={`w-14 h-14 rounded-full flex items-center justify-center ${parseInt(result.datos.denuncias) > 0 ? 'bg-red-100 dark:bg-red-900/30 text-red-600' : 'bg-emerald-100 dark:bg-emerald-900/30 text-emerald-600'}`}>
                                    <span className="material-icons-round text-3xl">{parseInt(result.datos.denuncias) > 0 ? 'warning' : 'verified_user'}</span>
                                </div>
                                <div>
                                    <p className="font-semibold text-2xl">{result.datos.denuncias}</p>
                                    <p className="text-sm font-bold text-slate-500">Denuncias registradas</p>
                                </div>
                            </div>
                            {parseInt(result.datos.denuncias) > 0 && (
                                <p className="mt-4 text-sm text-red-600 dark:text-red-400 font-medium bg-red-50 dark:bg-red-900/10 p-3 rounded-lg">
                                    Esta persona cuenta con registros. Revisa el documento PDF a continuación para ver el detalle completo de las denuncias, roles y comisarías.
                                </p>
                            )}
                        </div>
                        </>
                        )}

                        {/* Visor de PDF embebido */}
                        {result.pdf_url && (
                            <div className="mt-4 px-6 pb-4">
                                <h3 className="text-xs font-bold text-slate-500 mb-3 uppercase tracking-wider">Vista Previa del Informe</h3>
                                <PdfViewer
                                    url={getApiUrl(`/api/static/${result.pdf_url}`)}
                                    height="500px"
                                />
                            </div>
                        )}

                        {/* 3. Buttons Bottom */}
                        <div className="flex flex-row w-full gap-3 p-6 border-t border-slate-200 dark:border-slate-800">
                            {result.pdf_url && (
                                <button
                                    onClick={() => handleDownloadPdf(result.pdf_url)}
                                    className="flex-1 py-4 rounded-lg bg-blue-600 text-white font-bold hover:bg-blue-700 transition-colors flex items-center justify-center gap-2 text-lg"
                                >
                                    <span className="material-icons-round">download</span>
                                    Descargar PDF
                                </button>
                            )}

                            <button
                                onClick={handleBackClick}
                                className="flex-1 py-3 rounded-xl border border-slate-200 dark:border-slate-700 text-slate-500 dark:text-slate-400 font-bold hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors text-sm"
                            >
                                Volver
                            </button>
                        </div>

                    </ResultPanel>

            <aside className="hidden lg:sticky lg:top-24 lg:col-start-2 lg:row-start-1 lg:block" aria-label="Resumen del reporte">
                <ResultAsideCard title="Resumen" icon="fact_check">
                    <ResultAsideRow label="DNI" value={result.dni} mono />
                    {tieneDato(result.datos?.denuncias) && <ResultAsideRow label="Denuncias" value={result.datos.denuncias} />}
                    <ResultAsideRow label="Informe PDF" value={result.pdf_url ? "Disponible" : "No disponible"} />
                    <ResultAsideRow label="Estado" value="Listo" />
                </ResultAsideCard>
                <div className="mt-3 space-y-2">
                    {result.pdf_url && (
                        <ResultActionButton onClick={() => handleDownloadPdf(result.pdf_url)}>
                            <span className="material-icons-round text-[18px]" aria-hidden="true">download</span>
                            Descargar PDF
                        </ResultActionButton>
                    )}
                    <ResultActionButton variant="secondary" onClick={handleBackClick}>
                        <span className="material-icons-round text-[18px]" aria-hidden="true">refresh</span>
                        Nueva consulta
                    </ResultActionButton>
                </div>
            </aside>
                </motion.div>
            )}

            <SearchInputModal
                isOpen={showInputModal}
                onClose={() => setShowInputModal(false)}
                onSubmit={() => handleGenerate()}
                loading={loading}
                option={option}
                fields={[{
                    key: 'dni',
                    label: 'Documento de identidad',
                    placeholder: 'DNI (8 dígitos)',
                    numeric: true,
                    maxLength: 8,
                    value: dni,
                    onChange: handleDniChange,
                    autoSearch: (value) => value.length === 8,
                }]}
                submitLabel="Generar"
                hint="La consulta se realiza automáticamente al completar los 8 dígitos."
            />

            {/* EXIT CONFIRMATION MODAL */}
            <ExitWithoutDownloadModal
                isOpen={showExitModal}
                countdown={exitCountDown}
                onStay={() => setShowExitModal(false)}
                onExit={confirmExit}
            />

            <AlertModal
                isOpen={alert.isOpen}
                type={alert.type}
                title={alert.title}
                message={alert.message}
                errorCode={alert.errorCode}
                field={alert.field}
                retryable={alert.retryable}
                onClose={() => setAlert((prev) => ({ ...prev, isOpen: false }))}
            />
        </div>
    );
}
