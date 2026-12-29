import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/settingsContextValue';
import { formatCreditCost, useCreditCosts } from '../hooks/useCredits';
import { useLoading } from '../context/LoadingContext';
import { getApiUrl, queryFetch, QUERY_TIMEOUTS } from '../utils/api';
import { ERRORES_CONSULTA, mensajeDeError } from '../utils/mensajes';
import { pdfTitulosSunedu } from '../utils/pdfEstudios';
import { OptionCard, ResultAsideCard, ResultAsideRow, ResultActionButton, FieldList, ResultPanel } from '../components/ui/ConsultSurface';
import PdfViewer from '../components/PdfViewer';
import SearchInputModal from '../components/ui/SearchInputModal';
import HelpModal from '../components/HelpModal';
import AlertModal from '../components/AlertModal';

import ExitWithoutDownloadModal from '../components/ui/ExitWithoutDownloadModal';

const CAMPOS = {
    dni: { label: 'DNI', placeholder: 'Ej: 60628659', maxLength: 8, numeric: true, autoSearch: (valor) => valor.length === 8 },
};

const OPCIONES = [
    {
        id: 'notas_minedu',
        title: 'Notas MINEDU',
        desc: 'MINEDU · certificados de estudio en PDF',
        icon: 'school',
        color: 'bg-slate-800 dark:bg-slate-700',
        endpoint: '/api/estudios/minedu',
        campos: ['dni'],
        helpDesc: 'Consulta el historial de matrículas registrado en el MINEDU y descarga el certificado de estudios cuando está disponible.',
        helpDetails: ['Matrículas de inicial, primaria y secundaria', 'Estado del certificado por cada matrícula', 'PDF oficial cuando el colegio lo tiene disponible'],
    },
    {
        id: 'titulos_sunedu',
        title: 'Títulos SUNEDU',
        desc: 'SUNEDU · grados y títulos universitarios',
        icon: 'workspace_premium',
        color: 'bg-slate-800 dark:bg-slate-700',
        endpoint: '/api/estudios/sunedu',
        campos: ['dni'],
        helpDesc: 'Consulta los grados y títulos universitarios registrados en SUNEDU: universidad, carrera, diploma y resolución.',
        helpDetails: ['Grados de bachiller y títulos profesionales', 'Universidad, facultad y carrera', 'N° de diploma, fecha y resolución'],
    },
];

const archivoSeguro = (texto) => String(texto || 'estudio')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^A-Za-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 40) || 'estudio';

const nombreArchivo = (ruta) => String(ruta || '').split('/').pop() || 'certificado.pdf';

const camposMinedu = (item) => [
    { label: 'Nivel', value: item.nivel },
    { label: 'Grado / año', value: item.grado },
    { label: 'Ubicación', value: item.ubicacion },
    { label: 'UGEL', value: item.ugel },
].filter((campo) => campo.value);

const camposSunedu = (item) => [
    { label: 'Facultad', value: item.facultad },
    { label: 'Carrera', value: item.carrera },
    { label: 'Especialidad', value: item.especialidad },
    { label: 'Tipo de obtención', value: item.tipo_obtencion },
    { label: 'Fecha de diploma', value: item.fecha_diploma },
    { label: 'N° de diploma', value: item.n_diploma },
    { label: 'Resolución', value: item.resolucion },
].filter((campo) => campo.value);

export default function Estudios() {
    const { user, openLoginModal } = useAuth();
    const { isFeatureEnabled } = useSettings();
    const { getCost } = useCreditCosts();
    const { showLoading, hideLoading, registerAbort } = useLoading();

    const [selectedOption, setSelectedOption] = useState(null);
    const [showInputModal, setShowInputModal] = useState(false);
    const [form, setForm] = useState({});
    const [result, setResult] = useState(null);
    const [loading, setLoading] = useState(false);
    const [generandoPdf, setGenerandoPdf] = useState(false);
    const [certificadoActivo, setCertificadoActivo] = useState(0);
    const [hasDownloaded, setHasDownloaded] = useState(false);
    const [showExitModal, setShowExitModal] = useState(false);
    const [exitCountDown, setExitCountDown] = useState(5);
    const [helpModal, setHelpModal] = useState({ isOpen: false });
    const [alert, setAlert] = useState({ isOpen: false, type: 'info', title: '', message: '' });
    const enviandoRef = useRef(false);

    const opciones = useMemo(
        () => OPCIONES.map((option) => ({ ...option, credits: getCost(option.id, 1) })),
        [getCost],
    );

    useEffect(() => {
        if (!showExitModal || exitCountDown <= 0) return undefined;
        const timer = setTimeout(() => setExitCountDown((value) => value - 1), 1000);
        return () => clearTimeout(timer);
    }, [showExitModal, exitCountDown]);

    const mostrarAlerta = (type, title, message, meta = {}) => setAlert({
        isOpen: true, type, title, message,
        errorCode: meta.errorCode || null,
        field: meta.field || null,
        retryable: Boolean(meta.retryable),
    });

    const abrirOpcion = (option) => {
        setSelectedOption(option);
        setForm({});
        setShowInputModal(true);
    };

    const handleGenerate = useCallback(async () => {
        if (!selectedOption || loading || enviandoRef.current) return;
        const dni = String(form.dni || '').replace(/\D/g, '');
        if (!/^\d{8}$/.test(dni)) {
            mostrarAlerta('warning', 'DNI no válido', 'Escribe los 8 dígitos del DNI. Ejemplo: 60628659');
            return;
        }

        if (!user) {
            setShowInputModal(false);
            mostrarAlerta('warning', 'Necesitas una cuenta', 'Inicia sesión para hacer la consulta.');
            openLoginModal();
            return;
        }
        const ilimitado = user.is_premium || Boolean(user.unlimited_until);
        if (!ilimitado && (user.credits ?? 0) < selectedOption.credits) {
            mostrarAlerta('warning', 'Créditos insuficientes', ERRORES_CONSULTA.sinCreditos(user.credits ?? 0, selectedOption.credits));
            return;
        }

        enviandoRef.current = true;
        setShowInputModal(false);
        setLoading(true);
        showLoading(null, 'pagos');
        try {
            const res = await queryFetch(getApiUrl(selectedOption.endpoint), {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    Authorization: `Bearer ${localStorage.getItem('token')}`,
                },
                body: JSON.stringify({ dni }),
            }, { timeoutMs: QUERY_TIMEOUTS.generador, registerAbort });
            const data = await res.json();
            if (!res.ok) {
                const error = mensajeDeError({ status: res.status, detail: data.detail, error_code: data.error_code, field: data.field }, 'dni');
                mostrarAlerta(error.type, error.title, error.message, error);
                return;
            }
            const archivos = data.file_paths || (data.file_path ? [data.file_path] : []);
            if (!archivos.length && !data.data) {
                mostrarAlerta('error', 'Sin resultado', 'El proveedor no devolvió datos. No se descontaron créditos.');
                return;
            }
            setResult({ option: selectedOption, data: data.data || {}, archivos });
            setCertificadoActivo(0);
            setHasDownloaded(false);
            setExitCountDown(5);
        } catch (error) {
            const mensaje = mensajeDeError(error, 'dni');
            mostrarAlerta(mensaje.type, mensaje.title, mensaje.message, mensaje);
        } finally {
            enviandoRef.current = false;
            hideLoading();
            setLoading(false);
        }
    }, [form, hideLoading, loading, openLoginModal, registerAbort, selectedOption, showLoading, user]);

    const descargarLista = useCallback(async (lista) => {
        if (!lista.length) return;
        try {
            for (const [index, item] of lista.entries()) {
                const res = await fetch(getApiUrl(`/api/static/${item.ruta}`));
                if (!res.ok) throw new Error('No se pudo descargar');
                const blob = await res.blob();
                const url = URL.createObjectURL(blob);
                const link = document.createElement('a');
                link.href = url;
                link.download = item.nombre || nombreArchivo(item.ruta);
                document.body.appendChild(link);
                link.click();
                link.remove();
                setTimeout(() => URL.revokeObjectURL(url), 200);
                if (index < lista.length - 1) await new Promise((resolve) => setTimeout(resolve, 350));
            }
            setHasDownloaded(true);
        } catch {
            mostrarAlerta('error', 'Descarga fallida', ERRORES_CONSULTA.archivoNoDisponible);
        }
    }, []);

    const volver = () => {
        if (result && !hasDownloaded) {
            setShowExitModal(true);
            setExitCountDown(5);
            return;
        }
        setResult(null);
        setSelectedOption(null);
    };

    const camposFormulario = useMemo(() => {
        if (!selectedOption) return [];
        return selectedOption.campos.map((id) => {
            const definicion = CAMPOS[id];
            return {
                ...definicion,
                key: id,
                value: form[id] || '',
                onChange: (valor) => setForm((actual) => ({ ...actual, [id]: valor })),
            };
        });
    }, [form, selectedOption]);

    const estudios = useMemo(() => {
        if (!result) return null;
        const datos = result.data?.estudios;
        if (datos && Array.isArray(datos.items)) return datos;
        return null;
    }, [result]);

    const esMinedu = result?.option.id === 'notas_minedu';
    const items = estudios?.items || [];
    const consulta = estudios?.consulta || {};
    const disponibles = items.filter((item) => item.disponible).length;

    const descargarCertificados = () => {
        const dni = consulta.dni || form.dni || 'dni';
        descargarLista(result.archivos.map((ruta, index) => ({
            ruta,
            nombre: result.archivos.length > 1
                ? `certificado_minedu_${archivoSeguro(dni)}_${index + 1}.pdf`
                : `certificado_minedu_${archivoSeguro(dni)}.pdf`,
        })));
    };

    const descargarTitulosPdf = async () => {
        if (!estudios || generandoPdf) return;
        setGenerandoPdf(true);
        try {
            await pdfTitulosSunedu({
                dni: consulta.dni || form.dni || 'dni',
                titular: consulta.titular,
                items,
            });
            setHasDownloaded(true);
        } catch {
            mostrarAlerta('error', 'No se pudo generar el PDF', 'Vuelve a intentarlo en unos segundos.');
        } finally {
            setGenerandoPdf(false);
        }
    };

    return (
        <div className="mx-auto w-full max-w-5xl p-4">
            {!result && !loading && (
                <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} className="grid w-full grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
                    {opciones.filter((option) => isFeatureEnabled(`option_${option.id}`)).map((option) => (
                        <OptionCard
                            key={option.id}
                            option={option}
                            onSelect={abrirOpcion}
                            onHelp={(event, opt) => {
                                event.stopPropagation();
                                setHelpModal({ isOpen: true, title: opt.title, description: opt.helpDesc, details: opt.helpDetails });
                            }}
                            creditsLabel={formatCreditCost(option.credits)}
                            actionLabel="Consultar"
                        />
                    ))}
                </motion.div>
            )}

            {result && (
                <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="mx-auto flex w-full max-w-3xl flex-col lg:grid lg:max-w-5xl lg:[&>*:not(.result-aside)]:col-start-1 lg:grid-cols-[minmax(0,1fr)_18rem] lg:items-start lg:gap-6">
                    <div className="mb-4 flex items-center gap-3">
                        <button onClick={volver} aria-label="Volver" className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white dark:bg-slate-900 text-slate-500 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700">
                            <span className="material-icons-round text-[20px]">arrow_back</span>
                        </button>
                        <div className={`flex size-10 shrink-0 items-center justify-center rounded-lg text-white ${result.option.color}`}>
                            <span className="material-icons-round text-[20px]">{result.option.icon}</span>
                        </div>
                        <div className="min-w-0 flex-1">
                            <h1 className="text-base font-bold text-balance text-slate-900 dark:text-white">{result.option.title}</h1>
                            <p className="text-xs text-slate-500 dark:text-slate-400">Consulta generada correctamente</p>
                        </div>
                    </div>

                    <ResultPanel className="p-4">
                        <div className="flex flex-wrap items-start justify-between gap-3">
                            <div className="min-w-0">
                                <p className="text-[11px] font-bold uppercase tracking-wide text-slate-400">Documento consultado</p>
                                <p className="mt-0.5 font-mono text-lg font-bold text-slate-900 tabular-nums dark:text-white">{consulta.dni || form.dni || '-'}</p>
                                {esMinedu && consulta.registros && (
                                    <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{consulta.registros}</p>
                                )}
                                {!esMinedu && consulta.titular && (
                                    <p className="mt-1 text-sm font-semibold text-slate-900 break-words dark:text-white">{consulta.titular}</p>
                                )}
                            </div>
                            {estudios && (
                                <span className="shrink-0 rounded-full bg-slate-100 px-3 py-1 text-xs font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                                    {items.length} {esMinedu ? (items.length === 1 ? 'matrícula' : 'matrículas') : (items.length === 1 ? 'registro' : 'registros')}
                                </span>
                            )}
                        </div>
                        {esMinedu && items.length > 0 && (
                            <p className="mt-3 border-t border-slate-100 pt-3 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
                                {disponibles > 0
                                    ? `${disponibles} de ${items.length} certificados ${disponibles === 1 ? 'está disponible' : 'están disponibles'} para descargar.`
                                    : 'Ningún certificado está disponible para descargar en este momento.'}
                            </p>
                        )}
                        {!estudios && result.data?.raw_text && (
                            <p className="mt-3 border-t border-slate-100 pt-3 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
                                El proveedor no devolvió el detalle estructurado. El texto completo está en el archivo de la consulta.
                            </p>
                        )}
                    </ResultPanel>

                    {esMinedu && result.archivos.length > 0 && (
                        <div className="mt-3">
                            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                                <p className="min-w-0 text-[11px] font-bold uppercase tracking-wide text-slate-400">Vista previa del certificado</p>
                                <a
                                    href={getApiUrl(`/api/static/${result.archivos[certificadoActivo] || result.archivos[0]}`)}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="flex shrink-0 items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-bold text-slate-600 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                                >
                                    <span className="material-icons-round text-[16px]" aria-hidden="true">open_in_new</span>
                                    Abrir en pestaña
                                </a>
                            </div>
                            {result.archivos.length > 1 && (
                                <div className="mb-2 flex gap-1.5 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
                                    {result.archivos.map((ruta, index) => (
                                        <button
                                            key={ruta}
                                            onClick={() => setCertificadoActivo(index)}
                                            className={`shrink-0 rounded-full px-3 py-1 text-xs font-bold transition-colors ${index === certificadoActivo ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900' : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}
                                        >
                                            Certificado {index + 1}
                                        </button>
                                    ))}
                                </div>
                            )}
                            <PdfViewer
                                key={result.archivos[certificadoActivo] || result.archivos[0]}
                                url={getApiUrl(`/api/static/${result.archivos[certificadoActivo] || result.archivos[0]}`)}
                                height="440px"
                            />
                        </div>
                    )}

                    {items.map((item) => (
                        <ResultPanel key={`${result.option.id}-${item.numero}`} className="mt-3 p-4">
                            <div className="mb-3 flex items-start justify-between gap-3 border-b border-slate-100 pb-3 dark:border-slate-800">
                                <div className="min-w-0">
                                    <p className="text-[11px] font-bold uppercase tracking-wide text-slate-400">
                                        {esMinedu ? 'Matrícula' : 'Título / Grado'} #{item.numero}
                                    </p>
                                    <h2 className="mt-0.5 text-sm font-bold leading-snug text-slate-900 break-words dark:text-white">
                                        {esMinedu ? (item.colegio || 'Colegio no registrado') : (item.grado_titulo || item.carrera || 'Registro sin título')}
                                    </h2>
                                    <p className="mt-0.5 text-xs text-slate-500 break-words dark:text-slate-400">
                                        {esMinedu ? item.grado : item.universidad}
                                    </p>
                                </div>
                                {esMinedu && (
                                    <span className={`shrink-0 rounded-full px-2.5 py-1 text-[11px] font-bold ${item.disponible ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300' : 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400'}`}>
                                        {item.disponible ? 'Disponible' : 'No disponible'}
                                    </span>
                                )}
                            </div>
                            <FieldList items={esMinedu ? camposMinedu(item) : camposSunedu(item)} />
                        </ResultPanel>
                    ))}

                    {!items.length && estudios && (
                        <ResultPanel className="mt-3 p-4">
                            <p className="rounded-lg bg-slate-50 px-3 py-2.5 text-xs leading-relaxed text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">
                                El proveedor no devolvió matrículas ni títulos para este DNI.
                            </p>
                        </ResultPanel>
                    )}

                    {esMinedu && result.archivos.length > 0 && (
                        <button onClick={descargarCertificados} className="btn-primary-minimal mt-3 w-full px-4 text-sm">
                            <span className="material-icons-round text-[18px]">download</span>
                            {result.archivos.length > 1 ? `Descargar certificados (${result.archivos.length})` : 'Descargar certificado PDF'}
                        </button>
                    )}

                    {!esMinedu && items.length > 0 && (
                        <button
                            onClick={descargarTitulosPdf}
                            disabled={generandoPdf}
                            className="btn-primary-minimal mt-3 w-full px-4 text-sm disabled:cursor-not-allowed disabled:opacity-60"
                        >
                            <span className="material-icons-round text-[18px]">download</span>
                            {generandoPdf ? 'Generando PDF…' : 'Descargar títulos PDF'}
                        </button>
                    )}

                    <button onClick={volver} className="btn-secondary-minimal mt-3 w-full px-4 text-sm">Volver</button>
            <div className="result-aside hidden lg:col-start-2 lg:row-start-1 lg:block">
                <ResultAsideCard title="Resumen" icon="fact_check">
                    <ResultAsideRow
                        label="Documento"
                        value={form.dni || result?.data?.dni || result?.data?.numero || result?.data?.documento || result?.data?.placa || ""}
                        mono
                    />
                    {result.tipo && <ResultAsideRow label="Tipo" value={result.tipo} />}
                    <ResultAsideRow label="Estado" value="Listo" />
                </ResultAsideCard>
                <div className="mt-3">
                    <ResultActionButton variant="secondary" onClick={volver}>
                        <span className="material-icons-round text-[18px]" aria-hidden="true">refresh</span>
                        Nueva consulta
                    </ResultActionButton>
                </div>
            </div>
                </motion.div>
            )}

            <SearchInputModal
                isOpen={showInputModal}
                onClose={() => setShowInputModal(false)}
                onSubmit={handleGenerate}
                loading={loading}
                option={selectedOption}
                fields={camposFormulario}
                submitLabel="Consultar"
                hint="Escribe los 8 dígitos del DNI: la búsqueda se inicia automáticamente."
            />

            <ExitWithoutDownloadModal
                isOpen={showExitModal}
                countdown={exitCountDown}
                onStay={() => setShowExitModal(false)}
                onExit={() => { setShowExitModal(false); setResult(null); setSelectedOption(null); }}
            />

            <HelpModal isOpen={helpModal.isOpen} onClose={() => setHelpModal({ isOpen: false })} {...helpModal} />
            <AlertModal isOpen={alert.isOpen} onClose={() => setAlert({ ...alert, isOpen: false })} title={alert.title} message={alert.message} type={alert.type}
                errorCode={alert.errorCode || null}
                field={alert.field || null}
                retryable={Boolean(alert.retryable)}
            />
        </div>
    );
}
