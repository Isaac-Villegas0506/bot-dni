import { useCallback, useEffect, useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/settingsContextValue';
import { formatCreditCost, useCreditCosts } from '../hooks/useCredits';
import { useLoading } from '../context/LoadingContext';
import { getApiUrl, queryFetch, QUERY_TIMEOUTS } from '../utils/api';
import { ERRORES_CONSULTA, mensajeDeError } from '../utils/mensajes';
import { OptionCard, ResultAsideCard, ResultAsideRow, ResultActionButton } from '../components/ui/ConsultSurface';
import SearchInputModal from '../components/ui/SearchInputModal';
import HelpModal from '../components/HelpModal';
import AlertModal from '../components/AlertModal';
import PdfViewer from '../components/PdfViewer';

import ExitWithoutDownloadModal from '../components/ui/ExitWithoutDownloadModal';

const LOGOS = '/pagosrealesimg';
const TIPOS_BILLETERA = [
    { value: 'YAPE', label: 'Yape' },
    { value: 'PLIN', label: 'Plin' },
];
const TIPOS_SIPE = [
    { value: '1', label: '1. Yape' },
    { value: '2', label: '2. Plin' },
    { value: '3', label: '3. Sip' },
    { value: '4', label: '4. Bim' },
    { value: '5', label: '5. Dale' },
];

const CAMPOS = {
    nombre: { label: 'Nombre completo', placeholder: 'Ej: Juan Perez', maxLength: 80, uppercase: true },
    nombres: { label: 'Nombres', placeholder: 'Ej: Carmen', maxLength: 80, uppercase: true },
    apellidos: { label: 'Apellidos', placeholder: 'Ej: Mendoza G', maxLength: 80, uppercase: true },
    celular: { key: 'numero', label: 'Número de celular', placeholder: 'Ej: 987654321', maxLength: 9, numeric: true },
    operacion: { key: 'numero', label: 'Código de operación', placeholder: 'Ej: 947', maxLength: 15, numeric: true },
    monto: { label: 'Monto (S/)', placeholder: 'Ej: 20.00', maxLength: 7, inputMode: 'decimal', mask: (valor) => valor.replace(/[^\d.,]/g, '').replace(',', '.') },
    tipo: { label: 'Tipo de operación', type: 'select', options: TIPOS_BILLETERA },
    opcion: { label: 'Tipo de voucher', type: 'select', options: TIPOS_SIPE },
};

const OPCIONES = [
    {
        id: 'voucher_yape', title: 'Voucher Yape', logo: `${LOGOS}/yapelogo.avif`,
        desc: 'Generador de voucher Yape HD', endpoint: '/api/pagos/yape',
        campos: ['nombre', 'celular', 'tipo', 'monto'], defaults: { tipo: 'YAPE' },
        helpDesc: 'Genera un voucher Yape en imagen HD con el nombre, número, tipo de operación y monto indicados.',
        helpDetails: ['Voucher Yape en HD', 'Opciones Yape o Plin', 'Descarga de la imagen generada'],
    },
    {
        id: 'voucher_plin', title: 'Voucher Plin', logo: `${LOGOS}/promo-plin.avif`,
        desc: 'Generador de voucher Plin HD', endpoint: '/api/pagos/plin',
        campos: ['nombre', 'celular', 'tipo', 'monto'], defaults: { tipo: 'PLIN' },
        helpDesc: 'Genera un voucher Plin en imagen HD con el nombre, número, tipo de operación y monto indicados.',
        helpDetails: ['Voucher Plin en HD', 'Opciones Yape o Plin', 'Descarga de la imagen generada'],
    },
    {
        id: 'voucher_bcp', title: 'Voucher BCP', logo: `${LOGOS}/bcp-logo.avif`,
        desc: 'Generador de voucher BCP oficial', endpoint: '/api/pagos/bcp',
        campos: ['monto', 'nombres', 'apellidos', 'operacion', 'tipo'], defaults: { tipo: 'YAPE' },
        helpDesc: 'Genera el voucher BCP con los nombres, apellidos, código de operación, tipo y monto indicados.',
        helpDetails: ['Voucher BCP oficial', 'Nombres y apellidos por separado', 'Imagen lista para descargar'],
    },
    {
        id: 'voucher_ibk', title: 'Voucher Interbank', logo: `${LOGOS}/Interbank_logo_2019_con_fondo.avif`,
        desc: 'Generador de voucher Interbank oficial', endpoint: '/api/pagos/interbank',
        campos: ['monto', 'nombre', 'operacion', 'tipo'], defaults: { tipo: 'YAPE' },
        helpDesc: 'Genera el voucher Interbank con el nombre, código de operación, tipo y monto indicados.',
        helpDetails: ['Voucher Interbank oficial', 'Código de operación', 'Imagen lista para descargar'],
    },
    {
        id: 'voucher_sco', title: 'Voucher Scotiabank', logo: `${LOGOS}/logo-scotiabank-anterior.avif`,
        desc: 'Generador de voucher Scotiabank oficial', endpoint: '/api/pagos/scotiabank',
        campos: ['monto', 'nombre', 'operacion', 'tipo'], defaults: { tipo: 'YAPE' },
        helpDesc: 'Genera el voucher Scotiabank con el nombre, código de operación, tipo y monto indicados.',
        helpDetails: ['Voucher Scotiabank oficial', 'Código de operación', 'Imagen lista para descargar'],
    },
    {
        id: 'voucher_agora', title: 'Voucher Ágora', logo: `${LOGOS}/agora.avif`,
        desc: 'Generador de voucher Ágora', endpoint: '/api/pagos/agora',
        campos: ['monto', 'nombre', 'operacion', 'opcion'], defaults: { opcion: '1' },
        helpDesc: 'Genera un voucher Ágora con el nombre, código de operación, monto y el tipo seleccionado.',
        helpDetails: ['Yape, Plin, Sip, Bim o Dale', 'Voucher Ágora en imagen', 'Descarga del resultado'],
    },
    {
        id: 'voucher_sipe', title: 'Voucher Sipe', logo: `${LOGOS}/sipe.avif`,
        desc: 'Generador de vouchers múltiples', endpoint: '/api/pagos/sipe',
        campos: ['monto', 'nombre', 'operacion', 'opcion'], defaults: { opcion: '1' },
        helpDesc: 'Genera vouchers múltiples de Sipe con el nombre, código de operación, monto y el tipo seleccionado.',
        helpDetails: ['Yape, Plin, Sip, Bim o Dale', 'Generador de vouchers múltiples', 'Descarga de las imágenes'],
    },
];

export default function PagosReales() {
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
        setForm({ ...option.defaults });
        setShowInputModal(true);
    };

    const handleGenerate = useCallback(async () => {
        if (!selectedOption || loading) return;
        const nombre = String(form.nombre || '').trim();
        const nombres = String(form.nombres || '').trim();
        const apellidos = String(form.apellidos || '').trim();
        const numero = String(form.numero || '').trim();
        const monto = String(form.monto || '').trim();

        if (selectedOption.campos.includes('nombre') && nombre.length < 3) {
            mostrarAlerta('warning', 'Falta el nombre', 'Escribe el nombre completo del titular.');
            return;
        }
        if (selectedOption.campos.includes('nombres') && (nombres.length < 2 || apellidos.length < 2)) {
            mostrarAlerta('warning', 'Datos incompletos', 'Escribe los nombres y apellidos del titular.');
            return;
        }
        const esCelular = selectedOption.campos.includes('celular');
        if ((esCelular && !/^9\d{8}$/.test(numero)) || (!esCelular && !/^\d{3,15}$/.test(numero))) {
            mostrarAlerta('warning', 'Número no válido', esCelular
                ? 'El celular debe tener 9 dígitos y empezar por 9.'
                : 'El código de operación debe tener entre 3 y 15 dígitos.');
            return;
        }
        if (!/^\d{1,4}([.,]\d{1,2})?$/.test(monto) || Number(monto.replace(',', '.')) <= 0) {
            mostrarAlerta('warning', 'Monto no válido', 'Escribe un monto mayor que cero. Ejemplo: 20.00');
            return;
        }
        if (!user) {
            setShowInputModal(false);
            mostrarAlerta('warning', 'Necesitas una cuenta', 'Inicia sesión para generar vouchers.');
            openLoginModal();
            return;
        }
        const ilimitado = user.is_premium || Boolean(user.unlimited_until);
        if (!ilimitado && (user.credits ?? 0) < selectedOption.credits) {
            mostrarAlerta('warning', 'Créditos insuficientes', ERRORES_CONSULTA.sinCreditos(user.credits ?? 0, selectedOption.credits));
            return;
        }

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
                const error = mensajeDeError({ status: res.status, detail: data.detail, error_code: data.error_code, field: data.field }, 'dni', monto);
                mostrarAlerta(error.type, error.title, error.message, error);
                return;
            }
            const archivos = data.file_paths || (data.file_path ? [data.file_path] : []);
            if (!archivos.length) {
                mostrarAlerta('error', 'Sin resultado', 'El proveedor no devolvió el voucher. No se descontaron créditos.');
                return;
            }
            setResult({ title: selectedOption.title, logo: selectedOption.logo, archivos });
            setHasDownloaded(false);
            setExitCountDown(5);
        } catch (error) {
            const mensaje = mensajeDeError(error, 'dni', monto);
            mostrarAlerta(mensaje.type, mensaje.title, mensaje.message, mensaje);
        } finally {
            hideLoading();
            setLoading(false);
        }
    }, [form, hideLoading, loading, openLoginModal, registerAbort, selectedOption, showLoading, user]);

    const descargar = async () => {
        if (!result) return;
        try {
            for (const [index, ruta] of result.archivos.entries()) {
                const res = await fetch(getApiUrl(`/api/static/${ruta}`));
                if (!res.ok) throw new Error('No se pudo descargar');
                const blob = await res.blob();
                const url = URL.createObjectURL(blob);
                const link = document.createElement('a');
                link.href = url;
                link.download = ruta.split('/').pop();
                document.body.appendChild(link);
                link.click();
                link.remove();
                setTimeout(() => URL.revokeObjectURL(url), 200);
                if (index < result.archivos.length - 1) await new Promise((resolve) => setTimeout(resolve, 350));
            }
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
        return selectedOption.campos.map((id) => {
            const definicion = CAMPOS[id];
            const key = definicion.key || id;
            return {
                ...definicion,
                key,
                value: form[key] || '',
                onChange: (valor) => setForm((actual) => ({ ...actual, [key]: valor })),
            };
        });
    }, [form, selectedOption]);

    const esImagen = (ruta) => /\.(png|jpe?g|webp)$/i.test(ruta);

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
                            actionLabel="Generar"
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
                        <div className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white dark:bg-slate-900 p-1 dark:border-slate-700">
                            <img src={result.logo} alt="" className="size-full object-contain" />
                        </div>
                        <div className="min-w-0 flex-1">
                            <h1 className="text-base font-bold text-balance text-slate-900 dark:text-white">{result.title}</h1>
                            <p className="text-xs text-slate-500 dark:text-slate-400">Voucher generado correctamente</p>
                        </div>
                    </div>
                    <div className="rounded-xl border border-slate-200 bg-white dark:bg-slate-900 p-3 dark:border-slate-700 dark:bg-slate-800">
                        <div className="space-y-3">
                            {result.archivos.map((ruta) => (
                                esImagen(ruta)
                                    ? <img key={ruta} src={getApiUrl(`/api/static/${ruta}`)} alt={result.title} className="w-full rounded-lg border border-slate-200 dark:border-slate-700" />
                                    : <PdfViewer key={ruta} url={getApiUrl(`/api/static/${ruta}`)} height="440px" className="w-full rounded-lg" />
                            ))}
                        </div>
                        <button onClick={descargar} className="btn-primary-minimal mt-3 w-full px-4 text-sm">
                            <span className="material-icons-round text-[18px]">download</span>
                            {result.archivos.length > 1 ? 'Descargar vouchers' : 'Descargar voucher'}
                        </button>
                    </div>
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
                submitLabel="Generar voucher"
                maxWidth="max-w-lg"
                hint="Completa los datos exactamente como deben aparecer en el voucher."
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
