import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/settingsContextValue';
import { formatCreditCost, useCreditCosts } from '../hooks/useCredits';
import { useLoading } from '../context/LoadingContext';
import { getApiUrl, queryFetch, QUERY_TIMEOUTS } from '../utils/api';
import { ERRORES_CONSULTA, mensajeDeError } from '../utils/mensajes';
import { OptionCard, ResultAsideCard, ResultAsideRow, ResultActionButton, FieldList, ResultPanel } from '../components/ui/ConsultSurface';
import SearchInputModal from '../components/ui/SearchInputModal';
import HelpModal from '../components/HelpModal';
import AlertModal from '../components/AlertModal';

import ExitWithoutDownloadModal from '../components/ui/ExitWithoutDownloadModal';

const CAMPOS = {
    nombres: { label: 'Nombres', placeholder: 'Ej: JHOANNA XIOMAR', maxLength: 60, uppercase: true },
    apellido1: { label: 'Primer apellido', placeholder: 'Ej: SANTANA', maxLength: 60, uppercase: true },
    apellido2: { label: 'Segundo apellido', placeholder: 'Ej: AGUINO', maxLength: 60, uppercase: true },
    cedula: { label: 'Cédula venezolana', placeholder: 'Ej: 007178890', maxLength: 9, numeric: true },
};

const OPCIONES = [
    {
        id: 'nombres_venezuela',
        title: 'Búsqueda por nombres',
        desc: 'Venezuela · nombres y apellidos',
        icon: 'person_search',
        color: 'bg-slate-800 dark:bg-slate-700',
        endpoint: '/api/venezolanos/nombres',
        campos: ['nombres', 'apellido1', 'apellido2'],
        helpDesc: 'Busca personas en Venezuela por nombres y apellidos.',
        helpDetails: ['Nombres y dos apellidos', 'Muestra las primeras 5 coincidencias', 'Listado completo descargable (.txt)'],
    },
    {
        id: 'cedula_venezolana',
        title: 'Cédula venezolana',
        desc: 'Venezuela · datos, foto, huella y firma',
        icon: 'badge',
        color: 'bg-slate-800 dark:bg-slate-700',
        endpoint: '/api/venezolanos/cedula',
        campos: ['cedula'],
        helpDesc: 'Consulta los datos de una cédula venezolana: información, foto, huella y firma.',
        helpDetails: ['Datos personales y del documento', 'Foto, huella y firma', 'Descarga de las imágenes'],
    },
];

const esImagen = (ruta) => /\.(png|jpe?g|webp)$/i.test(ruta || '');

/** Limpia los separadores que deja el parser del bot: «NO | IMPRESO ➮ NO». */
const limpiar = (valor) => String(valor ?? '')
    .replace(/\s*➮\s*/g, ': ')
    .replace(/\s*\|\s*/g, ' · ')
    .trim();

const generoTexto = (valor) => (valor === 'F' ? 'Femenino' : valor === 'M' ? 'Masculino' : valor);

const extension = (ruta) => (ruta.match(/\.[a-z0-9]+$/i) || [''])[0];

const archivoSeguro = (texto) => String(texto || 'consulta')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^A-Za-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 40) || 'consulta';

export default function Venezolanos() {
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
        const esNombres = selectedOption.id === 'nombres_venezuela';

        if (esNombres) {
            const campos = ['nombres', 'apellido1', 'apellido2'];
            const faltante = campos.find((clave) => String(form[clave] || '').trim().length < 2);
            if (faltante) {
                mostrarAlerta('warning', 'Datos incompletos', 'Escribe los nombres y los dos apellidos: el bot busca con los tres datos.');
                return;
            }
            if (campos.some((clave) => !/^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ'\- ]+$/.test(String(form[clave] || '').trim()))) {
                mostrarAlerta('warning', 'Dato no válido', 'Los nombres y apellidos solo pueden contener letras.');
                return;
            }
        } else {
            const cedula = String(form.cedula || '').replace(/\D/g, '');
            if (!/^\d{6,9}$/.test(cedula)) {
                mostrarAlerta('warning', 'Cédula no válida', 'Escribe entre 6 y 9 dígitos. Ejemplo: 007178890');
                return;
            }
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
                body: JSON.stringify(form),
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
                link.download = item.nombre || item.ruta.split('/').pop();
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

    // ── Resultado: búsqueda por nombres ─────────────────────────────────────
    const personas = useMemo(() => {
        if (!result || result.option.id !== 'nombres_venezuela') return [];
        const datos = result.data || {};
        const mapa = new Map();
        for (const [clave, valor] of Object.entries(datos)) {
            const match = /^persona_(\d+)_(nombres|cedula|edad_genero)$/.exec(clave);
            if (!match) continue;
            const numero = Number(match[1]);
            mapa.set(numero, { ...(mapa.get(numero) || {}), [match[2]]: valor });
        }
        if (!mapa.size && datos.nombres) {
            mapa.set(1, { nombres: datos.nombres, cedula: datos.cedula, edad_genero: datos.edad_genero });
        }
        return [...mapa.entries()]
            .sort((a, b) => a[0] - b[0])
            .map(([numero, persona]) => ({ numero, ...persona }));
    }, [result]);

    const listadoTxt = useMemo(() => {
        if (!result || result.option.id !== 'nombres_venezuela') return null;
        return (result.data?.file_paths || result.archivos || []).find((ruta) => /\.txt$/i.test(ruta)) || null;
    }, [result]);

    // ── Resultado: cédula ────────────────────────────────────────────────────
    const secciones = useMemo(() => {
        if (!result || result.option.id !== 'cedula_venezolana') return [];
        const d = result.data || {};
        const genero = generoTexto(d.genero);
        return [
            {
                titulo: 'Datos personales',
                items: [
                    { label: 'Nombres', value: d.nombres },
                    { label: 'Documento', value: d.documento },
                    { label: 'Nacimiento', value: d.nacimiento },
                    { label: 'Género', value: genero },
                    { label: 'Nacionalidad', value: d.nacionalidad },
                ],
            },
            {
                titulo: 'Datos del trámite',
                items: [
                    { label: 'Tipo doc.', value: d.tipo_doc },
                    { label: 'Trámite', value: d.tramite },
                    { label: 'Calidad migr.', value: d.calidad_migr },
                ],
            },
            {
                titulo: 'Datos del documento',
                items: [
                    { label: 'Emisión', value: d.emision },
                    { label: 'Caducidad', value: d.caducidad },
                    { label: 'Inscripción', value: d.inscripcion },
                    { label: 'Venc. residencia', value: d.venc_res },
                ],
            },
            {
                titulo: 'Estado',
                items: [
                    { label: 'Entregado', value: limpiar(d.entregado) },
                    { label: 'Caducado', value: limpiar(d.caducado) },
                    { label: 'Anulado', value: limpiar(d.anulado) },
                ],
            },
        ]
            .map((seccion) => ({ ...seccion, items: seccion.items.filter((item) => item.value) }))
            .filter((seccion) => seccion.items.length);
    }, [result]);

    const imagenes = useMemo(() => {
        if (!result || result.option.id !== 'cedula_venezolana') return [];
        const d = result.data || {};
        if (d.foto_rostro && d.firma_imagen) {
            return [
                { label: 'Foto', ruta: d.foto_rostro },
                { label: 'Firma', ruta: d.firma_imagen },
                { label: 'Huella izquierda', ruta: d.huella_izquierda },
                { label: 'Huella derecha', ruta: d.huella_derecha },
            ].filter((item) => item.ruta);
        }
        const rutas = (d.image_paths || []).filter(esImagen);
        // /ce manda tres imágenes en orden fijo: foto, firma y huella.
        const etiquetas = rutas.length === 3 ? ['Foto', 'Firma', 'Huella'] : [];
        return rutas.map((ruta, index) => ({ ruta, label: etiquetas[index] || `Imagen ${index + 1}` }));
    }, [result]);

    // La foto va en la cabecera del resultado (como en RENIEC Premium) y
    // firma/huella en una tarjeta de biometría justo debajo.
    const foto = imagenes[0] || null;
    const biometria = imagenes.slice(1);

    const descargarImagenes = () => {
        const documento = archivoSeguro(result?.data?.documento || 'cedula');
        descargarLista(imagenes.map((item) => ({
            ruta: item.ruta,
            nombre: `${archivoSeguro(item.label).toLowerCase()}_${documento}${extension(item.ruta)}`,
        })));
    };

    const descargarListado = () => {
        if (!listadoTxt) return;
        descargarLista([{
            ruta: listadoTxt,
            nombre: `busqueda_${archivoSeguro(result.data?.criterio)}.txt`,
        }]);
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
                            actionLabel={option.id === 'cedula_venezolana' ? 'Consultar' : 'Buscar'}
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

                    {result.option.id === 'nombres_venezuela' && (
                        <ResultPanel className="p-4">
                            <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3 dark:border-slate-800">
                                <div className="min-w-0">
                                    <p className="text-[11px] font-bold uppercase tracking-wide text-slate-400">Criterio</p>
                                    <p className="truncate text-sm font-bold text-slate-900 dark:text-white">{limpiar(result.data?.criterio) || '-'}</p>
                                </div>
                                {result.data?.coincidencias && (
                                    <span className="shrink-0 rounded-full bg-amber-100 px-3 py-1 text-xs font-bold text-amber-700 dark:bg-amber-900/30 dark:text-amber-300">
                                        {limpiar(result.data.coincidencias)}
                                    </span>
                                )}
                            </div>

                            <ul className="divide-y divide-slate-100 dark:divide-slate-800">
                                {personas.map((persona) => (
                                    <li key={persona.numero} className="flex items-start justify-between gap-3 py-3">
                                        <div className="min-w-0">
                                            <p className="text-sm font-semibold leading-snug text-slate-900 break-words dark:text-white">{persona.nombres || '-'}</p>
                                            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{limpiar(persona.edad_genero) || 'Sin edad/género'}</p>
                                        </div>
                                        <span className="shrink-0 rounded-md bg-slate-100 px-2 py-1 font-mono text-xs font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                                            {persona.cedula || '-'}
                                        </span>
                                    </li>
                                ))}
                            </ul>

                            {personas.length > 0 && (
                                <p className="mt-3 text-[11px] leading-relaxed text-slate-400">
                                    Se muestran las primeras {personas.length} coincidencias.
                                    {listadoTxt ? ' El listado completo está en el archivo descargable.' : ''}
                                </p>
                            )}

                            {personas.length === 0 && (
                                <p className="rounded-lg bg-slate-50 px-3 py-2.5 text-xs leading-relaxed text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">
                                    El proveedor no devolvió el detalle de las coincidencias para esta búsqueda.
                                    Prueba con nombres y apellidos más específicos.
                                </p>
                            )}

                            {listadoTxt && (
                                <button onClick={descargarListado} className="btn-primary-minimal mt-3 w-full px-4 text-sm">
                                    <span className="material-icons-round text-[18px]">download</span>
                                    Descargar listado completo
                                </button>
                            )}
                        </ResultPanel>
                    )}

                    {result.option.id === 'cedula_venezolana' && (
                        <>
                            <ResultPanel className="p-4">
                                <div className="flex flex-col items-center gap-4 sm:flex-row sm:items-start">
                                    {foto ? (
                                        <img
                                            src={getApiUrl(`/api/static/${foto.ruta}`)}
                                            alt="Foto"
                                            className="h-40 w-32 shrink-0 rounded-xl border border-slate-200 object-cover shadow-sm dark:border-slate-700"
                                        />
                                    ) : null}
                                    <div className="min-w-0 flex-1 text-center sm:text-left">
                                        <h2 className="text-base font-bold leading-snug text-balance text-slate-900 uppercase dark:text-white">
                                            {limpiar(result.data?.nombres) || 'Sin nombre'}
                                        </h2>
                                        <p className="mt-1 text-sm font-semibold text-slate-500 dark:text-slate-400">
                                            {[limpiar(result.data?.tipo_doc), limpiar(result.data?.documento)].filter(Boolean).join(' · ')}
                                        </p>
                                        <div className="mt-3 flex flex-wrap justify-center gap-2 sm:justify-start">
                                            {limpiar(result.data?.nacionalidad) && (
                                                <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                                    {limpiar(result.data.nacionalidad)}
                                                </span>
                                            )}
                                            {limpiar(result.data?.genero) && (
                                                <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                                    {generoTexto(limpiar(result.data.genero))}
                                                </span>
                                            )}
                                        </div>
                                    </div>
                                </div>
                            </ResultPanel>

                            {biometria.length > 0 && (
                                <ResultPanel className="mt-3 p-4">
                                    <h2 className="mb-3 text-[11px] font-bold uppercase tracking-wide text-slate-400">Firma y huella</h2>
                                    <div className="grid grid-cols-2 gap-3">
                                        {biometria.map((item) => (
                                            <figure key={item.ruta} className="overflow-hidden rounded-lg border border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-800/50">
                                                <img src={getApiUrl(`/api/static/${item.ruta}`)} alt={item.label} loading="lazy" className="h-36 w-full object-contain" />
                                                <figcaption className="border-t border-slate-200 bg-white dark:bg-slate-900 px-3 py-2 text-center text-xs font-bold text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">{item.label}</figcaption>
                                            </figure>
                                        ))}
                                    </div>
                                </ResultPanel>
                            )}

                            <ResultPanel className="mt-3 p-4">
                                {secciones.length > 0 && (
                                    <div className="space-y-4">
                                        {secciones.map((seccion) => (
                                            <section key={seccion.titulo}>
                                                <h2 className="mb-2 text-[11px] font-bold uppercase tracking-wide text-slate-400">{seccion.titulo}</h2>
                                                <FieldList items={seccion.items} />
                                            </section>
                                        ))}
                                    </div>
                                )}

                                <button onClick={descargarImagenes} disabled={!imagenes.length} className="btn-primary-minimal mt-4 w-full px-4 text-sm disabled:opacity-50">
                                    <span className="material-icons-round text-[18px]">download</span>
                                    {imagenes.length > 1 ? 'Descargar imágenes' : 'Descargar imagen'}
                                </button>
                            </ResultPanel>
                        </>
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
                submitLabel={selectedOption?.id === 'cedula_venezolana' ? 'Consultar' : 'Buscar'}
                hint={selectedOption?.id === 'cedula_venezolana'
                    ? 'Escribe la cédula con sus ceros a la izquierda. Ejemplo: 007178890.'
                    : 'El segundo apellido también es obligatorio: el bot busca con nombres y los dos apellidos.'}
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
