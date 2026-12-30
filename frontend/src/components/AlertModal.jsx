import { motion } from 'framer-motion';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import Modal from './ui/Modal';
import { ModalButton, ModalCloseButton, ModalHeader, ModalSection } from './ui/ModalElements';
import { Z_INDEX } from '../lib/zIndex';

// WhatsApp de soporte para apelaciones de baneos (Perú).
const WHATSAPP_APELACION = '51933147585';
const WHATSAPP_APELACION_TEXTO =
    'Hola, quiero apelar al baneo de mi acceso a InfoDNI. ' +
    'Creo que fue un error o necesito el servicio. ' +
    'Mi consulta fue bloqueada y solicito revisar mi caso.';
const WHATSAPP_APELACION_URL =
    `https://wa.me/${WHATSAPP_APELACION}?text=${encodeURIComponent(WHATSAPP_APELACION_TEXTO)}`;
const RE_AVISO_BANEO = /banead|bloquead|suspendid|no est[aá] permitida|no tiene acceso/i;

const TYPE_CONFIG = {
    success: { tone: 'success', icon: 'check_circle', title: '¡Éxito!', progress: 'bg-emerald-600' },
    error: { tone: 'danger', icon: 'error', title: 'Error', progress: 'bg-red-600' },
    warning: { tone: 'warning', icon: 'warning', title: 'Advertencia', progress: 'bg-amber-600' },
    info: { tone: 'info', icon: 'info', title: 'Información', progress: 'bg-blue-600' },
    insufficient_credits: { tone: 'info', icon: 'toll', title: 'Saldo insuficiente', progress: 'bg-blue-600' },
};

const cleanErrorMessage = (msg) => {
    if (!msg) return '';
    let cleaned = msg.replace(/❰❌❱/g, '')
                     .replace(/❰⚠️❱/g, '')
                     .replace(/\*\*/g, '')
                     .replace(/\*/g, '')
                     .replace(/➤/g, '')
                     .replace(/\s+/g, ' ')
                     .trim();
    if (cleaned.length > 0) {
        cleaned = cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
    }
    return cleaned;
};

/**
 * Divide el mensaje en "qué pasó" y "qué hacer".
 *
 * Los mensajes del catálogo son de dos frases: la primera explica el problema y
 * la segunda indica la acción. Al pintarlas en líneas distintas se leen de un
 * vistazo, en vez de quedar un párrafo que nadie termina de leer.
 */
const dividirMensaje = (msg) => {
    const texto = cleanErrorMessage(msg);
    if (!texto) return { principal: '', accion: '' };
    // Corta en el primer punto seguido de espacio, si queda texto detrás.
    const i = texto.indexOf('. ');
    if (i > 20 && i < texto.length - 10) {
        return {
            principal: texto.slice(0, i + 1),
            accion: texto.slice(i + 2),
        };
    }
    return { principal: texto, accion: '' };
};

export default function AlertModal({
    isOpen,
    onClose,
    title,
    message,
    type = 'info',
    errorCode = null,
    field = null,
    retryable = false,
    onRetry = null,
    autoClose = true,
    duration = 10000
}) {
    const navigate = useNavigate();
    const { user } = useAuth();
    const show = isOpen !== undefined ? isOpen : !!message;
    const [timeLeft, setTimeLeft] = useState(duration);
    const [retrying, setRetrying] = useState(false);
    const prevShowRef = useRef(show);

    const normalizedMessage = message?.toLowerCase() || '';
    const isInsufficientCredits = type === 'insufficient_credits' ||
        normalizedMessage.includes('créditos insuficientes') ||
        normalizedMessage.includes('sin créditos') ||
        normalizedMessage.includes('no tienes créditos') ||
        normalizedMessage.includes('necesitas más créditos');

    // Priorizar el código explícito del backend antes de inferir por texto.
    const isTechnicalCode = ['SERVER_ERROR', 'SERVER_TIMEOUT', 'BOT_NO_RESPONSE', 'BOT_UNAVAILABLE', 'PROVIDER_ERROR', 'UNKNOWN_ERROR'].includes(errorCode);
    const isNoDataCode = errorCode === 'NO_DATA_FOUND' || errorCode === 'NO_RESULTS';
    const isInvalidInputCode = errorCode === 'INVALID_INPUT';

    const isBotNoData = isNoDataCode || (!isTechnicalCode && !isInvalidInputCode && (
        normalizedMessage.includes('no se encontró') ||
        normalizedMessage.includes('sin resultados') ||
        normalizedMessage.includes('no hay resultados') ||
        normalizedMessage.includes('no existe')
    ));

    let resolvedType = type;
    if (isInsufficientCredits) resolvedType = 'insufficient_credits';
    else if (isTechnicalCode) resolvedType = errorCode === 'BOT_UNAVAILABLE' ? 'warning' : 'error';
    else if (isInvalidInputCode) resolvedType = 'warning';
    else if (isBotNoData && type !== 'error') resolvedType = errorCode === 'NO_RESULTS' ? 'info' : 'warning';

    const config = TYPE_CONFIG[resolvedType] || TYPE_CONFIG.info;
    const defaultTitleByCode = {
        INVALID_INPUT: 'Revisa los datos',
        NO_DATA_FOUND: 'No se encontraron datos',
        NO_RESULTS: 'Consulta sin resultados',
        SERVER_TIMEOUT: 'La consulta tardó demasiado',
        BOT_NO_RESPONSE: 'El proveedor no respondió',
        BOT_UNAVAILABLE: 'Servicio no disponible temporalmente',
        PROVIDER_ERROR: 'Error temporal del proveedor',
        SERVER_ERROR: 'Error interno del servidor',
        UNKNOWN_ERROR: 'No se pudo completar la consulta',
    };
    const FIELD_LABELS = {
        dni: 'DNI', nombres: 'Nombres', nombre: 'Nombre', ap_paterno: 'Apellido paterno',
        ap_materno: 'Apellido materno', phone: 'Número de celular', celular: 'Número de celular',
        placa: 'Placa', ruc: 'RUC', image: 'Foto', fecha: 'Fecha', monto: 'Monto',
    };
    const displayTitle = title || defaultTitleByCode[errorCode] || (isBotNoData ? 'Sin resultados' : config.title);
    const isBanNotice = type !== 'success' && RE_AVISO_BANEO.test(`${displayTitle || ''} ${message || ''}`);
    const canRetry = Boolean(onRetry) && (retryable || isTechnicalCode);
    // Un aviso de baneo nunca se cierra solo: el botón de WhatsApp debe quedar
    // visible hasta que la persona lo cierre.
    const effectiveAutoClose = autoClose && !canRetry && !isBanNotice;
    const progress = effectiveAutoClose ? Math.max(0, Math.min(100, (timeLeft / duration) * 100)) : 100;
    const secondsLeft = Math.ceil(timeLeft / 1000);

    useEffect(() => {
        let syncTimer;
        if (show && !prevShowRef.current) {
            syncTimer = setTimeout(() => setTimeLeft(duration), 0);
        }
        prevShowRef.current = show;
        return () => clearTimeout(syncTimer);
    }, [show, duration]);

    useEffect(() => {
        if (!show || !effectiveAutoClose) return;
        if (timeLeft <= 0) {
            onClose();
            return;
        }
        const tick = setTimeout(() => setTimeLeft(t => t - 100), 100);
        return () => clearTimeout(tick);
    }, [show, effectiveAutoClose, timeLeft, onClose]);

    const handleAction = () => {
        if (isInsufficientCredits) {
            navigate('/tienda');
        }
        onClose();
    };

    const handleRetry = async () => {
        if (retrying || !onRetry) return;
        setRetrying(true);
        try {
            onClose();
            await onRetry();
        } finally {
            setRetrying(false);
        }
    };

    return (
        <Modal showCloseButton={false} isOpen={show} onClose={onClose} size="sm" panelClassName="overflow-hidden" zIndex={Z_INDEX.modalAbove}>
            <ModalCloseButton onClick={onClose} />

            <div className="space-y-5 p-5 pt-6">
                <ModalHeader
                    title={displayTitle}
                    icon={config.icon}
                    tone={config.tone}
                />

                {/* Mensaje en dos bloques: qué pasó y qué hacer. */}
                {(() => {
                    const { principal, accion } = dividirMensaje(message);
                    return (
                        <div className="space-y-2">
                            <p className="text-sm leading-relaxed text-slate-700 dark:text-slate-200">
                                {principal}
                            </p>
                            {accion && (
                                <p className="flex items-start gap-2 rounded-lg bg-slate-50 px-3 py-2 text-sm leading-relaxed text-slate-600 dark:bg-slate-800/60 dark:text-slate-300">
                                    <span className="material-icons-round mt-0.5 shrink-0 text-[16px] text-slate-400" aria-hidden="true">lightbulb</span>
                                    <span>{accion}</span>
                                </p>
                            )}
                        </div>
                    );
                })()}

                {isBanNotice && (
                    <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 dark:border-emerald-800/50 dark:bg-emerald-950/25">
                        <div className="flex items-start gap-2.5">
                            <span className="material-icons-round mt-0.5 shrink-0 text-[20px] text-emerald-600 dark:text-emerald-400" aria-hidden="true">support_agent</span>
                            <div className="min-w-0 space-y-1">
                                <p className="text-sm font-semibold text-emerald-900 dark:text-emerald-200">
                                    ¿Fue un error o necesitas el servicio? Apela por WhatsApp.
                                </p>
                                <p className="text-xs leading-relaxed text-emerald-800 dark:text-emerald-300">
                                    Escríbenos al <strong>+51 933 147 585</strong>. Revisamos tu caso en un máximo de{' '}
                                    <strong>15 minutos</strong>. Si tu apelación es verdadera, restablecemos tu acceso.
                                </p>
                                <a
                                    href={WHATSAPP_APELACION_URL}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="mt-2 inline-flex min-h-10 w-full items-center justify-center gap-2 rounded-lg bg-emerald-600 px-3.5 py-2 text-sm font-semibold text-white transition-colors hover:bg-emerald-700 focus-ring sm:w-auto"
                                >
                                    <span className="material-icons-round text-[18px]" aria-hidden="true">chat</span>
                                    Apelar por WhatsApp
                                </a>
                            </div>
                        </div>
                    </div>
                )}

                {field && isInvalidInputCode && (
                    <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-800/50 dark:bg-amber-950/20 dark:text-amber-200">
                        Revisa este campo: <strong>{FIELD_LABELS[field] || field}</strong>
                    </p>
                )}

                {isInsufficientCredits && user && (
                    <ModalSection>
                        <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                            Tu saldo
                        </p>
                        <p className="flex items-center gap-2 text-lg font-bold text-slate-900 dark:text-white">
                            <span className="material-icons-round text-amber-600 dark:text-amber-400" aria-hidden="true">toll</span>
                            {user.credits} créditos
                        </p>
                    </ModalSection>
                )}

                <div className={canRetry ? 'grid grid-cols-2 gap-2.5' : ''}>
                    {canRetry && (
                        <ModalButton
                            onClick={handleRetry}
                            disabled={retrying}
                            variant="secondary"
                            className="w-full"
                        >
                            <span className="material-icons-round text-[18px]" aria-hidden="true">refresh</span>
                            <span>{retrying ? 'Reintentando…' : 'Reintentar'}</span>
                        </ModalButton>
                    )}
                    <ModalButton
                        onClick={handleAction}
                        variant={isInsufficientCredits ? 'info' : 'primary'}
                        className="w-full"
                    >
                        {isInsufficientCredits && <span className="material-icons-round text-[18px]" aria-hidden="true">shopping_cart</span>}
                        {isInvalidInputCode && <span className="material-icons-round text-[18px]" aria-hidden="true">edit</span>}
                        <span>
                            {isInsufficientCredits
                                ? 'Comprar créditos'
                                : isInvalidInputCode
                                    ? 'Corregir datos'
                                    : 'Entendido'}
                        </span>
                        {effectiveAutoClose && (
                            <span className="text-xs font-medium opacity-70">
                                ({secondsLeft}s)
                            </span>
                        )}
                    </ModalButton>
                </div>
            </div>

            {effectiveAutoClose && (
                <div className="h-1 w-full bg-slate-100 dark:bg-slate-800" aria-hidden="true">
                    <motion.div
                        className={`h-full ${config.progress}`}
                        initial={{ width: '100%' }}
                        animate={{ width: `${progress}%` }}
                        transition={{ duration: 0.1, ease: 'linear' }}
                    />
                </div>
            )}
        </Modal>
    );
}
