import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/settingsContextValue';
import { formatCreditCost, useCreditCosts } from '../hooks/useCredits';
import { useLoading } from '../context/LoadingContext';
import { getApiUrl, queryFetch, QUERY_TIMEOUTS } from '../utils/api';
import { ERRORES_CONSULTA, mensajeDeError } from '../utils/mensajes';
import { OptionCard, ResultAsideCard, ResultAsideRow, ResultActionButton, ResultPanel } from '../components/ui/ConsultSurface';
import PdfViewer from '../components/PdfViewer';
import SearchInputModal from '../components/ui/SearchInputModal';
import HelpModal from '../components/HelpModal';
import AlertModal from '../components/AlertModal';
import ExitWithoutDownloadModal from '../components/ui/ExitWithoutDownloadModal';

const maskFecha = (valor) => {
    const digitos = String(valor || '').replace(/\D/g, '').slice(0, 8);
    if (digitos.length <= 2) return digitos;
    if (digitos.length <= 4) return `${digitos.slice(0, 2)}-${digitos.slice(2)}`;
    return `${digitos.slice(0, 2)}-${digitos.slice(2, 4)}-${digitos.slice(4)}`;
};

const maskHora = (valor) => {
    const digitos = String(valor || '').replace(/\D/g, '').slice(0, 4);
    if (digitos.length <= 2) return digitos;
    return `${digitos.slice(0, 2)}:${digitos.slice(2)}`;
};

const CAMPOS = {
    hospital: { label: 'Hospital o establecimiento', placeholder: 'Ej: HOSPITAL REBAGLIATI', maxLength: 60, uppercase: true },
    nombre: { label: 'Nombre del paciente', placeholder: 'Ej: JUAN PEREZ', maxLength: 60, uppercase: true },
    dni: { label: 'DNI del paciente', placeholder: 'Ej: 12345678', maxLength: 8, numeric: true },
    motivo: { label: 'Motivo o diagnóstico', placeholder: 'Ej: GRIPE', maxLength: 60, uppercase: true },
    inicio: { label: 'Fecha de inicio', placeholder: 'DD-MM-AAAA', maxLength: 10, mask: maskFecha, inputMode: 'numeric' },
    fin: { label: 'Fecha de fin', placeholder: 'DD-MM-AAAA', maxLength: 10, mask: maskFecha, inputMode: 'numeric' },
    provincia: { label: 'Provincia', placeholder: 'Ej: AREQUIPA', maxLength: 40, uppercase: true },
    diagnostico: { label: 'Diagnóstico', placeholder: 'Ej: FIEBRE Y TOS', maxLength: 80, uppercase: true },
    especialidad: { label: 'Especialidad', placeholder: 'Ej: MEDICINA INTERNA', maxLength: 60, uppercase: true },
    dias: { label: 'Días de descanso', placeholder: 'Ej: 3', maxLength: 3, numeric: true },
    fecha: { label: 'Fecha de atención', placeholder: 'DD-MM-AAAA', maxLength: 10, mask: maskFecha, inputMode: 'numeric' },
    hora: { label: 'Hora de atención', placeholder: 'HH:MM', maxLength: 5, mask: maskHora, inputMode: 'numeric' },
};

const OPCIONES = [
    {
        id: 'descanso_essalud',
        title: 'Descanso EsSalud',
        desc: 'EsSalud · certificado CITT en PDF',
        icon: 'medical_services',
        color: 'bg-slate-800 dark:bg-slate-700',
        endpoint: '/api/descansos/essalud',
        campos: ['hospital', 'nombre', 'dni', 'motivo', 'inicio', 'fin'],
        ejemplo: 'HOSPITAL REBAGLIATI | JUAN PEREZ | 12345678 | GRIPE | 14-09-2026 | 20-09-2026',
        helpDesc: 'Genera el descanso médico de EsSalud en PDF, listo para imprimir o presentar.',
        helpDetails: ['Certificado CITT de EsSalud', 'Fechas de inicio y fin del descanso', 'PDF escaneable de una página'],
    },
    {
        id: 'descanso_laluz',
        title: 'Descanso La Luz',
        desc: 'Clínica La Luz · descanso médico en PDF',
        icon: 'local_hospital',
        color: 'bg-slate-800 dark:bg-slate-700',
        endpoint: '/api/descansos/laluz',
        campos: ['nombre', 'dni', 'provincia', 'diagnostico', 'especialidad', 'dias', 'fecha', 'hora'],
        ejemplo: 'JORGE LUIS BORGES | 09876543 | AREQUIPA | FIEBRE Y TOS | MEDICINA INTERNA | 3 | 30-01-2026 | 10:30',
        helpDesc: 'Genera el descanso médico de la Clínica La Luz en PDF, con diagnóstico, especialidad y días de reposo.',
        helpDetails: ['Datos del paciente y ubicación', 'Diagnóstico, especialidad y fecha de atención', 'Días de descanso y código del documento'],
    },
    {
        id: 'descanso_minsa',
        title: 'Descanso MINSA',
        desc: 'MINSA · descanso médico en PDF',
        icon: 'health_and_safety',
        color: 'bg-slate-800 dark:bg-slate-700',
        endpoint: '/api/descansos/minsa',
        campos: ['hospital', 'nombre', 'dni', 'motivo', 'inicio', 'fin'],
        ejemplo: 'HOSP. LOAYZA | JUAN PEREZ | 12345678 | GRIPE | 14-09-2026 | 20-09-2026',
        helpDesc: 'Genera el descanso médico del MINSA en PDF para presentar ante el empleador o la entidad.',
        helpDetails: ['Certificado de descanso del MINSA', 'Establecimiento, paciente y diagnóstico', 'PDF escaneable de una página'],
    },
];

const fechaValida = (texto) => {
    const partes = /^(\d{2})-(\d{2})-(\d{4})$/.exec(String(texto || ''));
    if (!partes) return false;
    const dia = Number(partes[1]);
    const mes = Number(partes[2]);
    const anio = Number(partes[3]);
    const fecha = new Date(anio, mes - 1, dia);
    return fecha.getFullYear() === anio && fecha.getMonth() === mes - 1 && fecha.getDate() === dia;
};

const aFecha = (texto) => {
    const partes = /^(\d{2})-(\d{2})-(\d{4})$/.exec(String(texto || ''));
    return partes ? new Date(Number(partes[3]), Number(partes[2]) - 1, Number(partes[1])) : null;
};


const camposDocumento = (id, datos) => {
    if (id === 'descanso_laluz') {
        return [
            ['Paciente', datos.paciente],
            ['DNI', datos.dni],
            ['Ubicación', datos.ubicacion],
            ['Diagnóstico', datos.diagnostico],
            ['Especialidad', datos.especialidad],
            ['Fecha de atención', datos.f_atencion],
            ['Reposo', datos.reposo],
            ['Código', datos.codigo_doc],
        ].filter(([, valor]) => valor);
    }
    return [
        ['Establecimiento', datos.establecimiento],
        ['Paciente', datos.paciente],
        ['DNI', datos.dni_paciente],
        ['Diagnóstico', datos.diagnostico],
        ['Código CITT', datos.codigo_citt],
        ['Periodo', datos.periodo],
    ].filter(([, valor]) => valor);
};

const validarFormulario = (option, form) => {
    const faltan = option.campos.filter((id) => !String(form[id] || '').trim());
    if (faltan.length) {
        return `Completa estos campos: ${faltan.map((id) => CAMPOS[id].label.toLowerCase()).join(', ')}.`;
    }
    if (!/^\d{8}$/.test(String(form.dni || ''))) return 'El DNI debe tener 8 dígitos. Ejemplo: 12345678';

    if (option.campos.includes('inicio')) {
        if (!fechaValida(form.inicio) || !fechaValida(form.fin)) return 'Las fechas deben estar en formato DD-MM-AAAA.';
        if (aFecha(form.fin) < aFecha(form.inicio)) return 'La fecha de fin no puede ser anterior a la de inicio.';
    }

    if (option.id === 'descanso_laluz') {
        if (!fechaValida(form.fecha)) return 'La fecha de atención debe estar en formato DD-MM-AAAA.';
        if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(String(form.hora || ''))) return 'La hora debe tener el formato HH:MM (24 horas).';
        const dias = Number(form.dias);
        if (!Number.isInteger(dias) || dias < 1 || dias > 365) return 'Los días de descanso deben estar entre 1 y 365.';
    }

    return null;
};

export default function Descansos() {
    const { user, openLoginModal } = useAuth();
    const { isFeatureEnabled } = useSettings();
    const { getCost } = useCreditCosts();
    const { showLoading, hideLoading, registerAbort } = useLoading();

    const [selectedOption, setSelectedOption] = useState(null);
    const [showInputModal, setShowInputModal] = useState(false);
    const [form, setForm] = useState({});
    const [result, setResult] = useState(null);
    const [loading, setLoading] = useState(false);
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

        const error = validarFormulario(selectedOption, form);
        if (error) {
            mostrarAlerta('warning', 'Revisa los datos', error);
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
            const cuerpo = {};
            Object.entries(form).forEach(([clave, valor]) => {
                cuerpo[clave] = String(valor || '').trim();
            });
            const res = await queryFetch(getApiUrl(selectedOption.endpoint), {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    Authorization: `Bearer ${localStorage.getItem('token')}`,
                },
                body: JSON.stringify(cuerpo),
            }, { timeoutMs: QUERY_TIMEOUTS.generador, registerAbort });
            const data = await res.json();
            if (!res.ok) {
                const fallo = mensajeDeError({ status: res.status, detail: data.detail, error_code: data.error_code, field: data.field }, 'documento');
                mostrarAlerta(fallo.type, fallo.title, fallo.message, fallo);
                return;
            }
            const archivos = data.file_paths || (data.file_path ? [data.file_path] : []);
            if (!archivos.length) {
                mostrarAlerta('error', 'Sin resultado', 'El proveedor no devolvió el documento. No se descontaron créditos.');
                return;
            }
            setResult({ option: selectedOption, datos: data.data || {}, archivos });
            setHasDownloaded(false);
            setExitCountDown(5);
        } catch (err) {
            const fallo = mensajeDeError(err, 'documento');
            mostrarAlerta(fallo.type, fallo.title, fallo.message, fallo);
        } finally {
            enviandoRef.current = false;
            hideLoading();
            setLoading(false);
        }
    }, [form, hideLoading, loading, openLoginModal, registerAbort, selectedOption, showLoading, user]);

    const camposFormulario = useMemo(() => {
        if (!selectedOption) return [];
        return selectedOption.campos.map((id) => ({
            ...CAMPOS[id],
            key: id,
            value: form[id] || '',
            onChange: (valor) => setForm((actual) => ({ ...actual, [id]: valor })),
        }));
    }, [form, selectedOption]);

    const archivo = result?.archivos?.[0];
    const urlDocumento = archivo ? getApiUrl(`/api/static/${archivo}`) : null;
    const esImagen = /\.(png|jpe?g|webp)$/i.test(archivo || '');

    const descargarDocumento = async () => {
        if (!archivo) return;
        try {
            const res = await fetch(urlDocumento);
            if (!res.ok) throw new Error('No disponible');
            const blob = await res.blob();
            const url = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            const dni = String(form.dni || result?.datos?.dni || result?.datos?.dni_paciente || 'dni');
            const extension = esImagen ? (archivo.split('.').pop() || 'png') : 'pdf';
            link.download = `descanso_medico_${dni}.${extension}`;
            document.body.appendChild(link);
            link.click();
            link.remove();
            setTimeout(() => URL.revokeObjectURL(url), 200);
            setHasDownloaded(true);
        } catch {
            mostrarAlerta('error', 'Descarga fallida', ERRORES_CONSULTA.archivoNoDisponible);
        }
    };

    const volver = () => {
        if (result && !hasDownloaded) {
            setShowExitModal(true);
            setExitCountDown(5);
            return;
        }
        setResult(null);
        setSelectedOption(null);
    };

    return (
        <div className="mx-auto w-full max-w-5xl p-4">
            {!result && !loading && (
                <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} className="w-full">
                    <div className="grid w-full grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">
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
                                actionLabel="Generar"
                            />
                        ))}
                    </div>
                </motion.div>
            )}

            {result && (
                <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="mx-auto flex w-full max-w-3xl flex-col lg:grid lg:max-w-5xl lg:[&>*:not(.result-aside)]:col-start-1 lg:grid-cols-[minmax(0,1fr)_18rem] lg:items-start lg:gap-6">
                    <div className="mb-4 flex items-center gap-3">
                        <button onClick={volver} aria-label="Volver" className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white dark:bg-slate-900 text-slate-500 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700">
                            <span className="material-icons-round text-[20px]" aria-hidden="true">arrow_back</span>
                        </button>
                        <div className={`flex size-10 shrink-0 items-center justify-center rounded-lg text-white ${result.option.color}`}>
                            <span className="material-icons-round text-[20px]" aria-hidden="true">{result.option.icon}</span>
                        </div>
                        <div className="min-w-0 flex-1">
                            <h1 className="text-base font-bold text-balance text-slate-900 dark:text-white">{result.option.title}</h1>
                            <p className="text-xs text-slate-500 dark:text-slate-400">Descanso médico generado correctamente</p>
                        </div>
                    </div>

                    <ResultPanel className="p-4">
                        <div className="flex items-start justify-between gap-3">
                            <div className="min-w-0 flex-1">
                                <p className="text-[11px] font-bold uppercase tracking-wide text-slate-400">Documento</p>
                                <p className="mt-0.5 text-sm font-bold break-words text-slate-900 dark:text-white">{result.datos.paciente || result.datos.datos_del_paciente_paciente || 'Paciente'}</p>
                            </div>
                            <span className="shrink-0 rounded-full bg-emerald-50 px-3 py-1 text-xs font-bold text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">Listo</span>
                        </div>

                        {camposDocumento(result.option.id, result.datos).length > 0 && (
                            <dl className="mt-3 grid grid-cols-1 gap-x-4 gap-y-2 border-t border-slate-100 pt-3 sm:grid-cols-2 dark:border-slate-800">
                                {camposDocumento(result.option.id, result.datos).map(([etiqueta, valor]) => (
                                    <div key={etiqueta} className="flex min-w-0 items-baseline justify-between gap-3 sm:block">
                                        <dt className="text-[11px] font-bold uppercase tracking-wide text-slate-400">{etiqueta}</dt>
                                        <dd className="break-words text-sm font-semibold text-slate-900 tabular-nums dark:text-white">{valor}</dd>
                                    </div>
                                ))}
                            </dl>
                        )}

                        <p className="mt-3 border-t border-slate-100 pt-3 text-[11px] leading-relaxed text-slate-500 dark:border-slate-800 dark:text-slate-400">
                            Documento generado por el proveedor. Revisa que los datos coincidan con la atención médica antes de presentarlo.
                        </p>
                    </ResultPanel>

                    {urlDocumento && (
                        <div className="mt-3">
                            <div className="mb-2 flex items-center justify-between gap-2">
                                <p className="text-[11px] font-bold uppercase tracking-wide text-slate-400">Vista previa</p>
                                <a
                                    href={urlDocumento}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="flex shrink-0 items-center gap-1 rounded-md px-2 py-1 text-[11px] font-bold text-slate-600 transition-colors hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-800"
                                >
                                    <span className="material-icons-round text-[14px]" aria-hidden="true">open_in_new</span>
                                    Abrir en pestaña
                                </a>
                            </div>
                            {esImagen ? (
                                <img src={urlDocumento} alt={`Vista previa de ${result.option.title}`} className="max-h-[620px] w-full rounded-xl border border-slate-200 bg-slate-50 object-contain dark:border-slate-700 dark:bg-slate-800" />
                            ) : (
                                <PdfViewer url={urlDocumento} height="440px" />
                            )}
                        </div>
                    )}

                    <button onClick={descargarDocumento} className="btn-primary-minimal mt-3 w-full px-4 text-sm">
                        <span className="material-icons-round text-[18px]" aria-hidden="true">download</span>
                        {esImagen ? 'Descargar imagen' : 'Descargar PDF'}
                    </button>

                    <button onClick={volver} className="btn-secondary-minimal mt-2 w-full px-4 text-sm">Volver</button>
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
                submitLabel="Generar descanso"
                submitIcon="description"
                maxWidth="max-w-md"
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
