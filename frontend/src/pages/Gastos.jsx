import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/settingsContextValue';
import { formatCreditCost, useCreditCosts } from '../hooks/useCredits';
import { useLoading } from '../context/LoadingContext';
import { getApiUrl, queryFetch, QUERY_TIMEOUTS } from '../utils/api';
import { ERRORES_CONSULTA, mensajeDeError } from '../utils/mensajes';
import { pdfConsumosSunat, pdfHistorialLaboral } from '../utils/pdfGastos';
import { OptionCard, ResultAsideCard, ResultAsideRow, ResultActionButton, ResultPanel } from '../components/ui/ConsultSurface';
import SearchInputModal from '../components/ui/SearchInputModal';
import HelpModal from '../components/HelpModal';
import AlertModal from '../components/AlertModal';
import ExitWithoutDownloadModal from '../components/ui/ExitWithoutDownloadModal';

const CAMPOS = {
    dni: { label: 'DNI', placeholder: 'Ej: 74468312', maxLength: 8, numeric: true, autoSearch: (valor) => valor.length === 8 },
};

const OPCIONES = [
    {
        id: 'compras_sunat',
        title: 'Compras de una persona',
        desc: 'SUNAT · consumos y comprobantes electrónicos',
        icon: 'receipt_long',
        color: 'bg-slate-800 dark:bg-slate-700',
        endpoint: '/api/gastos/compras',
        campos: ['dni'],
        helpDesc: 'Consulta los consumos declarados ante SUNAT: comprobantes electrónicos, montos y emisores. El detalle llega del más reciente al más antiguo y puedes descargarlo en PDF.',
        helpDetails: ['Total consumido, promedio y montos máximo y mínimo', 'Top de emisores por monto', 'Detalle de cada comprobante con fecha, emisor y categoría'],
    },
    {
        id: 'historial_trabajos',
        title: 'Historial de trabajos',
        desc: 'SUNAT · aportes y empleos registrados',
        icon: 'work_history',
        color: 'bg-slate-800 dark:bg-slate-700',
        endpoint: '/api/gastos/historial',
        campos: ['dni'],
        helpDesc: 'Consulta el historial laboral registrado en SUNAT: meses aportados, trabajos, RUC del empleador, plan y código de seguro. Se muestra del trabajo más reciente al más antiguo.',
        helpDetails: ['Total de meses aportados y trabajos registrados', 'Estado de cada trabajo: activo o cancelado', 'Descarga el informe completo en PDF con publicidad'],
    },
];

const soles = (valor) => `S/ ${(Number(valor) || 0).toLocaleString('es-PE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const anioDe = (fecha) => String(fecha || '').split('/').pop() || '';

const nombreArchivo = (ruta) => String(ruta || '').split('/').pop() || 'reporte';

const esActivo = (estado) => String(estado || '').toUpperCase().startsWith('ACTIVO');

function FiltroAnios({ anios, valor, onChange }) {
    if (anios.length < 2) return null;
    const base = 'shrink-0 rounded-full px-3 py-1 text-xs font-bold transition-colors';
    return (
        <div className="flex gap-1.5 overflow-x-auto pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            <button onClick={() => onChange('todos')} className={`${base} ${valor === 'todos' ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900' : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}>
                Todos
            </button>
            {anios.map((anio) => (
                <button key={anio} onClick={() => onChange(anio)} className={`${base} tabular-nums ${valor === anio ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900' : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}>
                    {anio}
                </button>
            ))}
        </div>
    );
}

function CajaIndicador({ etiqueta, valor, destacado = false }) {
    return (
        <div className="rounded-lg bg-slate-50 px-3 py-2.5 dark:bg-slate-800/60">
            <p className="text-[10px] font-bold uppercase tracking-wide text-slate-400">{etiqueta}</p>
            <p className={`mt-0.5 font-bold tabular-nums break-words ${destacado ? 'text-lg text-slate-900 dark:text-white' : 'text-sm text-slate-700 dark:text-slate-200'}`}>{valor}</p>
        </div>
    );
}

function DetalleCompras({ compras }) {
    const [anio, setAnio] = useState('todos');
    const comprobantes = useMemo(() => compras?.comprobantes || [], [compras]);
    const emisores = useMemo(() => compras?.emisores || [], [compras]);
    const anios = useMemo(() => [...new Set(comprobantes.map((item) => item.anio).filter(Boolean))].sort((a, b) => b.localeCompare(a)), [comprobantes]);
    const visibles = useMemo(() => (anio === 'todos' ? comprobantes : comprobantes.filter((item) => item.anio === anio)), [anio, comprobantes]);
    const maximo = Math.max(...emisores.map((item) => Number(item.porcentaje) || 0), 1);

    return (
        <>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <CajaIndicador etiqueta="Total consumos" valor={soles(compras?.resumen?.total_consumos)} destacado />
                <CajaIndicador etiqueta="Comprobantes" valor={String(comprobantes.length)} />
                <CajaIndicador etiqueta="Promedio" valor={soles(compras?.resumen?.promedio)} />
                <CajaIndicador etiqueta="Mediana" valor={soles(compras?.resumen?.mediana)} />
                <CajaIndicador etiqueta="Monto máximo" valor={soles(compras?.resumen?.monto_maximo)} />
                <CajaIndicador etiqueta="Monto mínimo" valor={soles(compras?.resumen?.monto_minimo)} />
                <CajaIndicador etiqueta="Meses activos" valor={String(compras?.resumen?.meses_activos ?? 0)} />
                <CajaIndicador etiqueta="Años con actividad" valor={String(compras?.resumen?.anios_actividad ?? anios.length)} />
            </div>

            {emisores.length > 0 && (
                <section className="mt-4">
                    <h2 className="mb-2 text-[11px] font-bold uppercase tracking-wide text-slate-400">Top emisores por monto</h2>
                    <ul className="space-y-2">
                        {emisores.map((emisor) => (
                            <li key={`${emisor.nombre}-${emisor.monto}`}>
                                <div className="flex items-baseline justify-between gap-3">
                                    <p className="min-w-0 flex-1 truncate text-xs font-semibold text-slate-800 dark:text-slate-100">{emisor.nombre}</p>
                                    <p className="shrink-0 text-xs font-bold tabular-nums text-slate-900 dark:text-white">{soles(emisor.monto)}</p>
                                </div>
                                <div className="mt-1 flex items-center gap-2">
                                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                                        <div className="h-full rounded-full bg-rose-500" style={{ width: `${Math.max((Number(emisor.porcentaje) / maximo) * 100, 4)}%` }} />
                                    </div>
                                    <span className="shrink-0 text-[10px] font-bold tabular-nums text-slate-500 dark:text-slate-400">{emisor.porcentaje}%</span>
                                </div>
                            </li>
                        ))}
                    </ul>
                </section>
            )}

            <section className="mt-4">
                <div className="mb-2 flex items-center justify-between gap-2">
                    <h2 className="text-[11px] font-bold uppercase tracking-wide text-slate-400">Comprobantes</h2>
                    <span className="text-[11px] font-bold text-slate-400">{visibles.length}</span>
                </div>
                <FiltroAnios anios={anios} valor={anio} onChange={setAnio} />
                <ul className="mt-2 divide-y divide-slate-100 dark:divide-slate-800">
                    {visibles.map((item) => (
                        <li key={`${item.fecha}-${item.razon_social}-${item.monto}`} className="flex items-start justify-between gap-3 py-2.5">
                            <div className="min-w-0">
                                <p className="text-sm font-semibold leading-snug text-slate-900 break-words dark:text-white">{item.razon_social}</p>
                                <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                                    <span className="tabular-nums">{item.fecha}</span>
                                    <span aria-hidden="true">·</span>
                                    <span>{item.tipo_doc}</span>
                                    <span aria-hidden="true">·</span>
                                    <span className="truncate">{item.categoria}</span>
                                </p>
                            </div>
                            <p className="shrink-0 text-sm font-bold tabular-nums text-slate-900 dark:text-white">{soles(item.monto)}</p>
                        </li>
                    ))}
                </ul>
                {!visibles.length && (
                    <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2.5 text-xs text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">
                        El reporte no incluyó comprobantes para este periodo.
                    </p>
                )}
            </section>
        </>
    );
}

function DetalleHistorial({ historial }) {
    const [anio, setAnio] = useState('todos');
    const [limite, setLimite] = useState(30);
    const trabajos = useMemo(() => historial?.trabajos || [], [historial]);
    const resumen = useMemo(() => historial?.resumen || {}, [historial]);
    const anios = useMemo(() => {
        const lista = [...new Set(trabajos.map((item) => anioDe(item.periodo)).filter(Boolean))];
        return lista.sort((a, b) => b.localeCompare(a));
    }, [trabajos]);
    const filtrados = useMemo(() => (anio === 'todos' ? trabajos : trabajos.filter((item) => anioDe(item.periodo) === anio)), [anio, trabajos]);
    const visibles = filtrados.slice(0, limite);

    const cambiarAnio = (valor) => {
        setAnio(valor);
        setLimite(30);
    };

    return (
        <>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <CajaIndicador etiqueta="Meses aportados" valor={String(resumen.total_meses ?? trabajos.length)} destacado />
                <CajaIndicador etiqueta="Trabajos" valor={String(resumen.total_trabajos ?? trabajos.length)} />
                <CajaIndicador etiqueta="Empresas" valor={String(resumen.empresas ?? 0)} />
                <CajaIndicador etiqueta="Activos" valor={String(resumen.activos ?? 0)} />
            </div>
            {(resumen.desde || resumen.hasta) && (
                <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
                    Periodo registrado: <span className="font-bold tabular-nums text-slate-700 dark:text-slate-200">{resumen.desde || '—'} a {resumen.hasta || '—'}</span>
                </p>
            )}

            <section className="mt-4">
                <div className="mb-2 flex items-center justify-between gap-2">
                    <h2 className="text-[11px] font-bold uppercase tracking-wide text-slate-400">Trabajos registrados</h2>
                    <span className="text-[11px] font-bold text-slate-400">{filtrados.length}</span>
                </div>
                <FiltroAnios anios={anios} valor={anio} onChange={cambiarAnio} />
                <ul className="mt-2 divide-y divide-slate-100 dark:divide-slate-800">
                    {visibles.map((item) => (
                        <li key={`${item.numero}-${item.ruc}-${item.periodo}`} className="py-2.5">
                            <div className="flex items-center justify-between gap-3">
                                <p className="text-sm font-bold tabular-nums text-slate-900 dark:text-white">{item.periodo}</p>
                                <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${esActivo(item.estado) ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300' : 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400'}`}>
                                    {esActivo(item.estado) ? 'Activo' : 'Cancelado'}
                                </span>
                            </div>
                            <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">
                                <span className="font-semibold">RUC</span> <span className="font-mono tabular-nums">{item.ruc || '—'}</span>
                            </p>
                            <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                                <span className="truncate">{item.plan || 'Sin plan'}</span>
                                <span aria-hidden="true">·</span>
                                <span>{item.fuente || 'SUNAT'}</span>
                                {item.cod_seguro && (<>
                                    <span aria-hidden="true">·</span>
                                    <span>Cód. {item.cod_seguro}</span>
                                </>)}
                            </p>
                        </li>
                    ))}
                </ul>
                {filtrados.length > visibles.length && (
                    <button onClick={() => setLimite((valor) => valor + 30)} className="mt-3 w-full rounded-lg border border-slate-200 py-2 text-xs font-bold text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800">
                        Mostrar más registros ({filtrados.length - visibles.length} restantes)
                    </button>
                )}
                {!filtrados.length && (
                    <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2.5 text-xs text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">
                        El reporte no incluyó trabajos para este periodo.
                    </p>
                )}
            </section>
        </>
    );
}

export default function Gastos() {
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
            mostrarAlerta('warning', 'DNI no válido', 'Escribe los 8 dígitos del DNI. Ejemplo: 74468312');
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
            const detalle = selectedOption.id === 'compras_sunat' ? data.data?.compras : data.data?.historial;
            if (!archivos.length && !detalle) {
                mostrarAlerta('error', 'Sin resultado', 'El proveedor no devolvió datos. No se descontaron créditos.');
                return;
            }
            setResult({ option: selectedOption, datos: data.data || {}, detalle: detalle || {}, archivos });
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

    const dni = String(form.dni || '').replace(/\D/g, '');
    const esCompras = result?.option.id === 'compras_sunat';
    const disponible = result?.detalle?.disponible !== false;

    const descargarPdf = async () => {
        if (!result || generandoPdf) return;
        setGenerandoPdf(true);
        try {
            if (esCompras) {
                await pdfConsumosSunat({ dni: dni || 'dni', compras: result.detalle });
            } else {
                await pdfHistorialLaboral({ dni: dni || 'dni', historial: result.detalle });
            }
            setHasDownloaded(true);
        } catch {
            mostrarAlerta('error', 'No se pudo generar el PDF', 'Vuelve a intentarlo en unos segundos.');
        } finally {
            setGenerandoPdf(false);
        }
    };

    const descargarOriginal = async (ruta) => {
        try {
            const res = await fetch(getApiUrl(`/api/static/${ruta}`));
            if (!res.ok) throw new Error('No disponible');
            const blob = await res.blob();
            const url = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = nombreArchivo(ruta);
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

    const camposFormulario = useMemo(() => {
        if (!selectedOption) return [];
        return selectedOption.campos.map((id) => ({
            ...CAMPOS[id],
            key: id,
            value: form[id] || '',
            onChange: (valor) => setForm((actual) => ({ ...actual, [id]: valor })),
        }));
    }, [form, selectedOption]);

    const titular = result?.detalle?.titular || {};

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
                                <p className="text-[11px] font-bold uppercase tracking-wide text-slate-400">{esCompras ? 'Contribuyente' : 'Trabajador'}</p>
                                <p className="mt-0.5 font-mono text-lg font-bold tabular-nums text-slate-900 dark:text-white">{titular.dni || dni || '-'}</p>
                                {(titular.razon_social || titular.nombre) && (
                                    <p className="mt-1 text-sm font-semibold text-slate-900 break-words dark:text-white">{titular.razon_social || titular.nombre}</p>
                                )}
                            </div>
                            <span className="shrink-0 rounded-full bg-slate-100 px-3 py-1 text-xs font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                                {esCompras
                                    ? `${result.detalle.comprobantes?.length || 0} comprobantes`
                                    : `${result.detalle.trabajos?.length || 0} registros`}
                            </span>
                        </div>

                        {!disponible && (
                            <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2.5 text-xs leading-relaxed text-amber-800 dark:bg-amber-900/20 dark:text-amber-200">
                                El proveedor no devolvió el detalle estructurado. Aun así puedes descargar el archivo original de la consulta.
                            </p>
                        )}

                        {esCompras && disponible && <DetalleCompras compras={result.detalle} />}
                        {!esCompras && disponible && <DetalleHistorial historial={result.detalle} />}

                        <p className="mt-3 border-t border-slate-100 pt-3 text-[11px] leading-relaxed text-slate-500 dark:border-slate-800 dark:text-slate-400">
                            Información declarada ante SUNAT. Los montos pueden variar si el proveedor corrige el reporte.
                        </p>
                    </ResultPanel>

                    <button onClick={descargarPdf} disabled={generandoPdf} className="btn-primary-minimal mt-3 w-full px-4 text-sm disabled:cursor-not-allowed disabled:opacity-60">
                        <span className="material-icons-round text-[18px]">download</span>
                        {generandoPdf ? 'Generando PDF…' : `Descargar ${esCompras ? 'consumos' : 'historial'} PDF`}
                    </button>

                    {result.archivos.length > 0 && (
                        <button onClick={() => descargarOriginal(result.archivos[0])} className="btn-secondary-minimal mt-2 w-full px-4 text-sm">
                            <span className="material-icons-round text-[18px]">description</span>
                            Descargar archivo original
                        </button>
                    )}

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
