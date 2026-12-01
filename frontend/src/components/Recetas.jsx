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
import ListaMedicamentos from './ui/ListaMedicamentos';
import { unirMedicamentos } from './ui/medicamentos';
import HelpModal from './HelpModal';
import AlertModal from './AlertModal';
import PdfViewer from './PdfViewer';

/**
 * Pestaña de Recetas Médicas.
 *
 * Las tres opciones se probaron con el bot real. Cada una pide campos distintos
 * porque el comando los espera separados por «|»:
 *   · /ressalud Nombre|DNI|Edad|Medicamentos
 *   · /rminsa   Nombre|DNI|Edad|Medicamentos
 *   · /rlaluz   Nombre|DNI|Edad|Provincia|Diagnóstico|Medicamentos
 *
 * No hay auto-búsqueda: son formularios de varios campos de texto y buscar
 * solo al completar el último gastaría créditos con datos a medio llenar.
 */

const OPCIONES = [
    {
        id: 'receta_essalud',
        title: 'Receta EsSalud',
        icon: 'local_hospital',
        color: 'bg-emerald-600 text-white',
        desc: 'Genera una receta digital de EsSalud',
        endpoint: '/api/recetas/essalud',
        campos: ['nombre', 'dni', 'edad'],
        helpDesc: 'Genera una receta médica digital de EsSalud con los datos del paciente y los medicamentos indicados.',
        helpDetails: [
            'Nombre completo del paciente',
            'DNI y edad',
            'Medicamentos con su indicación',
            'Documento en PDF con código de receta',
        ],
    },
    {
        id: 'receta_minsa',
        title: 'Receta MINSA',
        icon: 'health_and_safety',
        color: 'bg-sky-600 text-white',
        desc: 'Genera una receta digital del MINSA',
        endpoint: '/api/recetas/minsa',
        campos: ['nombre', 'dni', 'edad'],
        helpDesc: 'Genera una receta médica digital del Ministerio de Salud con los datos del paciente y los medicamentos.',
        helpDetails: [
            'Nombre completo del paciente',
            'DNI y edad',
            'Medicamentos con su indicación',
            'Documento en PDF con código de receta',
        ],
    },
    {
        id: 'receta_laluz',
        title: 'Receta La Luz',
        icon: 'medical_services',
        color: 'bg-violet-600 text-white',
        desc: 'Genera una receta de la clínica La Luz',
        endpoint: '/api/recetas/laluz',
        campos: ['nombre', 'dni', 'edad', 'provincia', 'diagnostico'],
        helpDesc: 'Genera una receta médica de la clínica La Luz. Pide dos datos más que las otras: provincia y diagnóstico.',
        helpDetails: [
            'Nombre completo del paciente',
            'DNI, edad y provincia',
            'Diagnóstico y medicamentos',
            'Documento en PDF con código',
        ],
        nota: 'Esta receta pide provincia y diagnóstico además de los datos básicos.',
    },
];

/** Definición de cada campo del formulario. */
const CAMPOS = {
    nombre: {
        label: 'Nombre completo del paciente',
        placeholder: 'Ej: JUAN PEREZ GOMEZ',
        maxLength: 80,
        uppercase: true,
    },
    dni: {
        label: 'DNI',
        placeholder: '8 dígitos',
        maxLength: 8,
        numeric: true,
    },
    edad: {
        label: 'Edad',
        placeholder: 'Ej: 35',
        maxLength: 3,
        numeric: true,
    },
    provincia: {
        label: 'Provincia',
        placeholder: 'Ej: LAMBAYEQUE',
        maxLength: 60,
        uppercase: true,
    },
    diagnostico: {
        label: 'Diagnóstico',
        placeholder: 'Ej: FIEBRE Y TOS',
        maxLength: 200,
        uppercase: true,
    },
    medicamentos: {
        label: 'Medicamentos e indicaciones',
        placeholder: 'Ej: PARACETAMOL 500MG 1 CADA 8 HORAS',
        maxLength: 200,
        uppercase: true,
    },
};

export default function Recetas() {
    const { user, openLoginModal } = useAuth();
    const { isFeatureEnabled } = useSettings();
    const { getCost } = useCreditCosts();
    const { showLoading, hideLoading } = useLoading();

    const [view, setView] = useState('selection');
    const [selectedOption, setSelectedOption] = useState(null);
    const [showInputModal, setShowInputModal] = useState(false);
    const [generatedData, setGeneratedData] = useState(null);
    const [form, setForm] = useState({});
    // Lista de medicamentos: cada fila es {nombre, indicacion}.
    const [medicamentos, setMedicamentos] = useState([{ nombre: '', indicacion: '' }]);
    const [hasDownloaded, setHasDownloaded] = useState(false);
    const [showExitModal, setShowExitModal] = useState(false);
    const [exitCountDown, setExitCountDown] = useState(5);
    const [loading, setLoading] = useState(false);
    const [helpModal, setHelpModal] = useState({ isOpen: false });
    const [alert, setAlert] = useState({ isOpen: false, type: 'info', title: '', message: '' });

    const opciones = useMemo(
        () => OPCIONES.map((o) => ({ ...o, credits: getCost(o.id, 25) })),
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
        setForm({});
        setMedicamentos([{ nombre: '', indicacion: '' }]);
        setShowInputModal(true);
    };

    const setCampo = (clave, valor) => setForm((f) => ({ ...f, [clave]: valor }));

    const handleGenerate = useCallback(async (override) => {
        if (loading || !selectedOption) return;

        const datos = override ?? form;

        // Validaciones locales antes de gastar créditos.
        if (!/^\d{8}$/.test(datos.dni || '')) {
            setAlert({
                isOpen: true, type: 'warning', title: 'DNI incompleto',
                message: ERRORES_CONSULTA.dniIncompleto,
            });
            return;
        }
        if (!datos.nombre || datos.nombre.trim().length < 3) {
            setAlert({
                isOpen: true, type: 'warning', title: 'Falta el nombre',
                message: 'Escribe el nombre completo del paciente.',
            });
            return;
        }
        const edad = Number(datos.edad);
        if (!Number.isInteger(edad) || edad < 0 || edad > 120) {
            setAlert({
                isOpen: true, type: 'warning', title: 'Edad no válida',
                message: 'La edad debe ser un número entre 0 y 120.',
            });
            return;
        }
        // Los medicamentos vienen de la lista, unidos por comas.
        const textoMedicamentos = unirMedicamentos(datos.medicamentos);
        if (!textoMedicamentos || textoMedicamentos.length < 3) {
            setAlert({
                isOpen: true, type: 'warning', title: 'Faltan los medicamentos',
                message: 'Añade al menos un medicamento con su nombre.',
            });
            return;
        }
        if (selectedOption.campos.includes('diagnostico') &&
            (!datos.diagnostico || datos.diagnostico.trim().length < 2)) {
            setAlert({
                isOpen: true, type: 'warning', title: 'Falta el diagnóstico',
                message: 'La receta La Luz requiere el diagnóstico.',
            });
            return;
        }
        if (selectedOption.campos.includes('provincia') &&
            (!datos.provincia || datos.provincia.trim().length < 2)) {
            setAlert({
                isOpen: true, type: 'warning', title: 'Falta la provincia',
                message: 'La receta La Luz requiere la provincia.',
            });
            return;
        }

        if (!user) {
            setShowInputModal(false);
            setAlert({
                isOpen: true, type: 'warning', title: 'Necesitas una cuenta',
                message: 'Inicia sesión para generar recetas.',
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
        showLoading(null, 'recetas');

        try {
            const token = localStorage.getItem('token');
            const cuerpo = { nombre: datos.nombre, dni: datos.dni, edad: String(edad), medicamentos: textoMedicamentos };
            if (selectedOption.campos.includes('provincia')) cuerpo.provincia = datos.provincia;
            if (selectedOption.campos.includes('diagnostico')) cuerpo.diagnostico = datos.diagnostico;

            const res = await fetch(getApiUrl(selectedOption.endpoint), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify(cuerpo),
            });

            const data = await res.json();
            if (!res.ok) {
                const { type, title, message } = mensajeDeError(
                    { status: res.status, detail: data.detail }, 'dni', datos.dni,
                );
                setAlert({ isOpen: true, type, title, message });
                return;
            }

            const paths = data.file_paths || (data.file_path ? [data.file_path] : []);
            setGeneratedData({ ...data.data, archivos: paths, tipo: selectedOption.id, paciente: datos.nombre });
            setHasDownloaded(false);
            setExitCountDown(5);
            setView('result');
        } catch (err) {
            const { type, title, message } = mensajeDeError(err, 'dni', datos.dni);
            setAlert({ isOpen: true, type, title, message });
        } finally {
            hideLoading();
            setLoading(false);
        }
    }, [loading, selectedOption, form, user, showLoading, hideLoading, openLoginModal]);

    // Campos del modal compartido, en el orden que pide el bot.
    // Los medicamentos no van aquí: se editan en la lista de `extra`.
    const camposFormulario = useMemo(() => {
        if (!selectedOption) return [];
        return selectedOption.campos.map((clave) => {
            const def = CAMPOS[clave];
            return {
                key: clave,
                label: def.label,
                placeholder: def.placeholder,
                maxLength: def.maxLength,
                numeric: def.numeric,
                uppercase: def.uppercase,
                value: form[clave] || '',
                onChange: (v) => setCampo(clave, v),
            };
        });
    }, [selectedOption, form]);

    // handleGenerate lee los medicamentos de la lista, no de `form`.
    const generarConMedicamentos = useCallback(() => {
        return handleGenerate({ ...form, medicamentos });
    }, [handleGenerate, form, medicamentos]);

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

    // Datos de la receta sin claves internas.
    const IGNORAR = new Set(['raw_text', 'file_path', 'file_paths', 'image_paths', 'archivos', 'tipo', 'paciente']);
    const ETIQUETAS = {
        paciente: 'Paciente', dni: 'DNI', edad: 'Edad', medicamentos: 'Medicamentos',
        codigo_receta: 'Código de receta', codigo_doc: 'Código de documento',
        diagnostico: 'Diagnóstico', ubicacion: 'Ubicación', provincia: 'Provincia',
    };
    const camposDatos = Object.entries(generatedData || {}).filter(
        ([k, v]) => !IGNORAR.has(k) && !k.startsWith('_') && v !== '' && v !== null &&
            !k.startsWith('datos_del_paciente') && !k.startsWith('detalles_de_la_receta') &&
            !k.startsWith('detalles_clinicos'),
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
                                Receta generada
                            </h3>
                            <p className="truncate text-xs text-slate-500 dark:text-slate-400">
                                {generatedData.paciente || generatedData.paciente_nombre || 'Paciente'}
                            </p>
                        </div>
                        <span className="shrink-0 rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-bold text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400">
                            Listo
                        </span>
                    </div>

                    {camposDatos.length > 0 && (
                        <div className="mb-3 overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
                            <div className="divide-y divide-slate-100 dark:divide-slate-700">
                                {camposDatos.map(([k, v]) => (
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

            <SearchInputModal
                isOpen={showInputModal}
                onClose={() => setShowInputModal(false)}
                onSubmit={generarConMedicamentos}
                loading={loading}
                option={selectedOption}
                fields={camposFormulario}
                submitLabel="Generar receta"
                maxWidth="max-w-lg"
                extra={<ListaMedicamentos valor={medicamentos} onChange={setMedicamentos} />}
                hint={selectedOption?.nota || 'Los datos se envían tal cual al documento de la receta.'}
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
                            La receta no se ha descargado. Si sales, perderás el documento y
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
