import { useCallback, useEffect, useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/settingsContextValue';
import { formatCreditCost, useCreditCosts } from '../hooks/useCredits';
import { useLoading } from '../context/LoadingContext';
import { getApiUrl, queryFetch } from '../utils/api';
import { ERRORES_CONSULTA } from '../utils/mensajes';
import { mensajeDeError } from '../utils/mensajes';
import { OptionCard, ResultDesktopLayout, ResultAsideCard, ResultAsideRow, ResultActionButton } from './ui/ConsultSurface';
import SearchInputModal from './ui/SearchInputModal';
import HelpModal from './HelpModal';
import AlertModal from './AlertModal';
import PdfViewer from './PdfViewer';

import ExitWithoutDownloadModal from './ui/ExitWithoutDownloadModal';

/**
 * Pestaña de Actas (RENIEC).
 *
 * Tres tipos de acta, cada uno con sus propios campos:
 *   · Nacimiento: solo DNI.
 *   · Defunción:  DNI + fecha del acta.
 *   · Matrimonio: DNI de ella + DNI de él + fecha.
 *
 * Se sigue la misma lógica que Denuncias y Vehículos: modal de entrada,
 * búsqueda automática cuando los datos están completos, y aviso antes de
 * salir si no se descargó el PDF.
 */

const OPCIONES = [
    {
        id: 'acta_nacimiento',
        title: 'Acta de Nacimiento',
        icon: 'cake',
        color: 'bg-slate-800 dark:bg-slate-700',
        desc: 'Partida de nacimiento oficial por DNI',
        placeholder: 'Ej: 72928276',
        campos: ['dni'],
        endpoint: '/api/actas/nacimiento',
        helpDesc: 'Genera la partida de nacimiento digital oficial de una persona a partir de su DNI.',
        helpDetails: [
            'Nombres completos del titular',
            'Constancia de acta digital oficial',
            'Documento en PDF',
        ],
    },
    {
        id: 'acta_defuncion',
        title: 'Acta de Defunción',
        icon: 'history_edu',
        color: 'bg-slate-700 text-white',
        desc: 'Acta de defunción con la fecha indicada',
        placeholder: 'Ej: 44445555',
        campos: ['dni', 'fecha'],
        endpoint: '/api/actas/defuncion',
        helpDesc: 'Genera el acta de defunción indicando el DNI y la fecha en que se registró el fallecimiento.',
        helpDetails: [
            'DNI del fallecido y fecha del acta',
            'Estado de la consulta',
            'Documento en PDF',
        ],
    },
    {
        id: 'acta_matrimonio',
        title: 'Acta de Matrimonio',
        icon: 'favorite',
        color: 'bg-slate-800 dark:bg-slate-700',
        desc: 'Acta matrimonial de ambos cónyuges',
        placeholder: 'Ej: 44445555',
        campos: ['dni', 'dni_el', 'fecha'],
        endpoint: '/api/actas/matrimonio',
        helpDesc: 'Genera el acta de matrimonio indicando el DNI de ella, el de él y la fecha de celebración.',
        helpDetails: [
            'DNI de ambos cónyuges',
            'Fecha de celebración',
            'Documento en PDF',
        ],
    },
];

/** Valida DD-MM-AAAA y que la fecha exista. */
function fechaValida(texto) {
    if (!/^\d{2}-\d{2}-\d{4}$/.test(texto || '')) return false;
    const [d, m, a] = texto.split('-').map(Number);
    const fecha = new Date(a, m - 1, d);
    return fecha.getFullYear() === a && fecha.getMonth() === m - 1 && fecha.getDate() === d;
}

export default function Actas() {
    const { user, openLoginModal } = useAuth();
    const { isFeatureEnabled } = useSettings();
    const { getCost } = useCreditCosts();
    const { showLoading, hideLoading, registerAbort } = useLoading();

    const [view, setView] = useState(() => sessionStorage.getItem('actas_view') || 'selection');
    const [selectedOption, setSelectedOption] = useState(null);
    const [showInputModal, setShowInputModal] = useState(false);
    const [generatedData, setGeneratedData] = useState(null);
    const [hasDownloaded, setHasDownloaded] = useState(false);
    const [showExitModal, setShowExitModal] = useState(false);
    const [exitCountDown, setExitCountDown] = useState(5);
    const [loading, setLoading] = useState(false);
    const [helpModal, setHelpModal] = useState({ isOpen: false });
    const [alert, setAlert] = useState({ isOpen: false, type: 'info', title: '', message: '' });

    // Campos del formulario según el tipo de acta.
    const [dni, setDni] = useState('');
    const [dniEl, setDniEl] = useState('');
    const [fecha, setFecha] = useState('');

    const opciones = useMemo(
        () => OPCIONES.map((o) => ({ ...o, credits: getCost(o.id, 1) })),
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
        setHelpModal({
            isOpen: true,
            title: opt.title,
            description: opt.helpDesc,
            details: opt.helpDetails,
        });
    };

    const abrirOpcion = (opt) => {
        setSelectedOption(opt);
        setDni('');
        setDniEl('');
        setFecha('');
        setShowInputModal(true);
    };

    const ejecutarConsulta = useCallback(async (d, dEl, fch) => {
        if (loading || !selectedOption) return;

        if (!user) {
            setShowInputModal(false);
            setAlert({
                isOpen: true,
                type: 'warning',
                title: 'Necesitas una cuenta',
                message: 'Inicia sesión para generar actas.',
            });
            openLoginModal();
            return;
        }

        // Validaciones por tipo de acta.
        if (!/^\d{8}$/.test(d)) {
            setAlert({
                isOpen: true,
                type: 'warning',
                title: 'DNI incompleto',
                message: ERRORES_CONSULTA.dniIncompleto,
            });
            return;
        }
        if (selectedOption.campos.includes('dni_el') && !/^\d{8}$/.test(dEl)) {
            setAlert({
                isOpen: true,
                type: 'warning',
                title: 'Falta el DNI del cónyuge',
                message: 'Escribe los 8 dígitos del DNI de la otra persona.',
            });
            return;
        }
        if (selectedOption.campos.includes('fecha') && !fechaValida(fch)) {
            setAlert({
                isOpen: true,
                type: 'warning',
                title: 'Fecha no válida',
                message: 'Usa el formato DD-MM-AAAA y una fecha real. Ejemplo: 15-05-2026',
            });
            return;
        }

        const cost = selectedOption.credits;
        const ilimitado = user.is_premium || Boolean(user.unlimited_until);
        if (!ilimitado && (user.credits ?? 0) < cost) {
            setAlert({
                isOpen: true,
                type: 'warning',
                title: 'Créditos insuficientes',
                message: ERRORES_CONSULTA.sinCreditos(user.credits ?? 0, cost),
            });
            return;
        }

        setShowInputModal(false);
        setLoading(true);
        // Se pasa el id del acta (acta_nacimiento, acta_defuncion,
        // acta_matrimonio) para que el modal muestre mensajes acordes.
        showLoading(null, selectedOption.id);

        try {
            const token = localStorage.getItem('token');
            const body = { dni: d };
            if (selectedOption.campos.includes('dni_el')) body.dni_el = dEl;
            if (selectedOption.campos.includes('fecha')) body.fecha = fch;

            const res = await queryFetch(getApiUrl(selectedOption.endpoint), {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    Authorization: `Bearer ${token}`,
                },
                body: JSON.stringify(body),
                signal: registerAbort ? undefined : undefined,
            });

            const data = await res.json();
            if (!res.ok) {
                const { type, title, message, errorCode = null, field = null, retryable = false } = mensajeDeError(
                    { status: res.status, detail: data.detail, error_code: data.error_code, field: data.field },
                    'dni',
                    d,
                );
                setAlert({ isOpen: true, type, title, message, errorCode, field, retryable });
                return;
            }

            const paths = data.file_paths
                || (data.file_path ? [data.file_path] : []);

            setGeneratedData({
                ...data.data,
                archivos: paths,
                queryType: selectedOption.id,
                queryTarget: d,
                fecha: fch,
            });
            setHasDownloaded(false);
            setExitCountDown(5);
            setView('result');
        } catch (err) {
            const { type, title, message, errorCode = null, field = null, retryable = false } = mensajeDeError(err, 'dni', d);
            setAlert({ isOpen: true, type, title, message, errorCode, field, retryable });
        } finally {
            hideLoading();
            setLoading(false);
        }
    }, [
        loading, selectedOption, user,
        showLoading, hideLoading, registerAbort, openLoginModal,
    ]);

    // Permite pasar valores concretos (auto-búsqueda o Enter) sin depender del
    // estado, que puede no haberse actualizado todavía en el mismo tick.
    const handleGenerateCon = useCallback((extra = {}) => {
        const d = extra.dni ?? dni;
        const dEl = extra.dni_el ?? dniEl;
        const fch = extra.fecha ?? fecha;
        return ejecutarConsulta(d, dEl, fch);
    }, [dni, dniEl, fecha, ejecutarConsulta]);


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
                isOpen: true,
                type: 'error',
                title: 'Descarga fallida',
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
        sessionStorage.removeItem('actas_view');
    };

    const confirmarSalida = () => {
        if (exitCountDown > 0) return;
        setShowExitModal(false);
        setView('selection');
        setGeneratedData(null);
        sessionStorage.removeItem('actas_view');
    };

    const visibles = opciones.filter((o) => isFeatureEnabled(`option_${o.id}`));

    /**
     * Campos del modal según el tipo de acta.
     *
     * La auto-búsqueda solo se activa cuando TODOS los campos del acta están
     * completos: en matrimonio no tiene sentido buscar con un solo DNI, y la
     * fecha es obligatoria en defunción y matrimonio.
     */
    const camposActas = useMemo(() => {
        if (!selectedOption) return [];

        const lista = [{
            key: 'dni',
            label: selectedOption.campos.includes('dni_el') ? 'DNI de ella' : 'DNI',
            placeholder: '8 dígitos',
            maxLength: 8,
            numeric: true,
            value: dni,
            onChange: (v) => {
                setDni(v);
                // Se busca sola solo si el acta no requiere más datos.
                if (selectedOption.campos.length === 1 && v.length === 8) {
                    handleGenerateCon({ dni: v });
                }
            },
        }];

        if (selectedOption.campos.includes('dni_el')) {
            lista.push({
                key: 'dni_el',
                label: 'DNI de él',
                placeholder: '8 dígitos',
                maxLength: 8,
                numeric: true,
                value: dniEl,
                onChange: (v) => {
                    setDniEl(v);
                    // Matrimonio: se dispara cuando ambos DNI y la fecha están listos.
                    if (v.length === 8 && /^\d{8}$/.test(dni) && fechaValida(fecha)) {
                        handleGenerateCon({ dni, dni_el: v });
                    }
                },
            });
        }

        if (selectedOption.campos.includes('fecha')) {
            lista.push({
                key: 'fecha',
                label: 'Fecha del acta',
                placeholder: 'DD-MM-AAAA',
                maxLength: 10,
                mask: (v) => {
                    const n = v.replace(/\D/g, '').slice(0, 8);
                    if (n.length > 4) return `${n.slice(0, 2)}-${n.slice(2, 4)}-${n.slice(4)}`;
                    if (n.length > 2) return `${n.slice(0, 2)}-${n.slice(2)}`;
                    return n;
                },
                value: fecha,
                onChange: (v) => {
                    setFecha(v);
                    if (fechaValida(v) && /^\d{8}$/.test(dni)) {
                        const conyuge = selectedOption.campos.includes('dni_el') ? /^\d{8}$/.test(dniEl) : true;
                        if (conyuge) handleGenerateCon({ fecha: v });
                    }
                },
            });
        }

        return lista;
    }, [selectedOption, dni, dniEl, fecha, handleGenerateCon]);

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
                            creditsLabel={formatCreditCost(opt.credits)}
                            badge={opt.isNew ? 'Nuevo' : undefined}
                        />
                    ))}
                </motion.div>
            )}

            {view === 'result' && generatedData && (
                <ResultDesktopLayout
                aside={(
                    <div className="space-y-3">
                        <ResultAsideCard title="Acta" icon="description">
                            <ResultAsideRow label="DNI consultado" value={generatedData.queryTarget} mono />
                            {generatedData.fecha && <ResultAsideRow label="Fecha del acta" value={generatedData.fecha} />}
                            <ResultAsideRow label="Documentos" value={generatedData.archivos.length} />
                            <ResultAsideRow label="Estado" value="Listo" />
                        </ResultAsideCard>
                        {generatedData.archivos.length > 0 && (
                            <ResultActionButton onClick={descargar}>
                                <span className="material-icons-round text-[18px]" aria-hidden="true">download</span>
                                Descargar PDF
                            </ResultActionButton>
                        )}
                        <ResultActionButton variant="secondary" onClick={volver}>
                            <span className="material-icons-round text-[18px]" aria-hidden="true">refresh</span>
                            Nueva consulta
                        </ResultActionButton>
                    </div>
                )}
            >
                <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    className="flex w-full flex-col"
                >
                    <div className="mb-4 flex items-center gap-3">
                        <button
                            onClick={volver}
                            aria-label="Volver"
                            className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white dark:bg-slate-900 text-slate-500 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700"
                        >
                            <span className="material-icons-round text-[20px]">arrow_back</span>
                        </button>
                        <div className="min-w-0 flex-1">
                            <h3 className="text-base font-bold leading-tight text-slate-900 text-balance dark:text-white">
                                Acta generada
                            </h3>
                            <p className="truncate text-xs text-slate-500 tabular-nums dark:text-slate-400">
                                DNI {generatedData.queryTarget}
                                {generatedData.fecha ? ` · ${generatedData.fecha}` : ''}
                            </p>
                        </div>
                        <span className="shrink-0 rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-bold text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400">
                            Listo
                        </span>
                    </div>

                    {generatedData.archivos.length > 0 ? (
                        <div className="rounded-xl border border-slate-200 bg-white dark:bg-slate-900 p-3 dark:border-slate-700 dark:bg-slate-800">
                            <PdfViewer
                                url={getApiUrl(`/api/static/${generatedData.archivos[0]}`)}
                                height="460px"
                                className="w-full rounded-lg"
                            />
                            <button
                                onClick={descargar}
                                className="btn-primary-minimal mt-3 w-full px-4 text-sm lg:hidden"
                            >
                                <span className="material-icons-round text-[18px]">download</span>
                                Descargar PDF
                            </button>
                        </div>
                    ) : (
                        <p className="rounded-xl border border-slate-200 bg-slate-50 p-6 text-center text-sm text-slate-500 dark:border-slate-700 dark:bg-slate-800/50">
                            La consulta no devolvió ningún documento.
                        </p>
                    )}

                    <button onClick={volver} className="btn-secondary-minimal mt-3 w-full px-4 text-sm lg:hidden">
                        Volver
                    </button>
                </motion.div>
        </ResultDesktopLayout>
            )}

            {/* Modal de búsqueda compartido: mismo diseño en todas las pestañas */}
            <SearchInputModal
                isOpen={showInputModal}
                onClose={() => setShowInputModal(false)}
                onSubmit={() => handleGenerateCon()}
                loading={loading}
                option={selectedOption}
                submitLabel="Generar acta"
                fields={camposActas}
                hint={selectedOption?.campos.includes('fecha')
                    ? 'La fecha debe ser DD-MM-AAAA y existir en el calendario.'
                    : undefined}
            />


            {/* Aviso de salida */}
            <ExitWithoutDownloadModal
                isOpen={showExitModal}
                countdown={exitCountDown}
                onStay={() => setShowExitModal(false)}
                onExit={confirmarSalida}
            />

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
                errorCode={alert.errorCode || null}
                field={alert.field || null}
                retryable={Boolean(alert.retryable)}
            />
        </div>
    );
}
