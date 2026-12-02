import { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useAuth } from '../context/AuthContext';
import Modal from './ui/Modal';
import { ModalButton, ModalCloseButton, ModalHeader, ModalSection } from './ui/ModalElements';
import { Z_INDEX } from '../lib/zIndex';

const STATUS_INFO = {
    pending: { label: 'Pendiente', color: 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300', icon: 'schedule' },
    processing: { label: 'En proceso', color: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300', icon: 'autorenew' },
    approved: { label: 'Aprobado', color: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300', icon: 'check_circle' },
    rejected: { label: 'Rechazado', color: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300', icon: 'cancel' },
};

// ─── Payment Method Modal ──────────────────────────────────────────────────
function PaymentMethodModal({ plan, onSelect, onClose }) {
    return (
        <Modal showCloseButton={false} isOpen onClose={onClose} size="sm" panelClassName="overflow-hidden" zIndex={Z_INDEX.modalAbove}>
            <ModalCloseButton onClick={onClose} />
            <div className="space-y-5 p-5 pt-6">
                <ModalHeader
                    title="Método de pago"
                    description="Confirma el plan y elige cómo realizarás el pago."
                    align="center"
                />
                <ModalSection className="text-center">
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">Plan a comprar</p>
                    <p className="mt-1 text-base font-bold text-slate-900 dark:text-white">{plan.name}</p>
                    <p className="mt-2 text-2xl font-bold text-slate-900 dark:text-white">S/ {parseFloat(plan.price_soles).toFixed(2)}</p>
                </ModalSection>
                <div className="grid grid-cols-1 gap-3">
                    {['yape'].map(method => (
                        <button
                            key={method}
                            type="button"
                            onClick={() => onSelect(method)}
                            className="flex min-h-[44px] items-center justify-center gap-3 rounded-lg border border-slate-200 p-4 font-bold uppercase tracking-wide text-slate-700 transition-colors hover:border-blue-400 hover:bg-blue-50 dark:border-slate-700 dark:text-slate-200 dark:hover:border-blue-700 dark:hover:bg-blue-950/20"
                        >
                            <img
                                src={`/payments/${method}/${method}-logo.png`}
                                alt={method}
                                className="h-8 object-contain"
                                onError={e => { e.target.style.display = 'none'; }}
                            />
                            <span className="text-sm">{method}</span>
                        </button>
                    ))}
                </div>
                <ModalButton onClick={onClose} variant="secondary" className="w-full">Cerrar</ModalButton>
            </div>
        </Modal>
    );
}

function _PaymentMethodModalLegacy({ plan, onSelect, onClose }) {
    return (
        <div className="fixed inset-0 z-[200] flex items-center justify-center px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))] bg-slate-950/40 backdrop-blur-md" onClick={onClose}>
            <motion.div
                initial={{ opacity: 0, scale: 0.95, y: 10 }}
                animate={{ opacity: 1, scale: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.95, y: 10 }}
                onClick={e => e.stopPropagation()}
                className="bg-white dark:bg-slate-900 rounded-2xl shadow-2xl p-8 w-full max-w-sm border border-slate-200 dark:border-slate-800"
            >
                <h3 className="text-xl font-bold text-slate-900 dark:text-white text-center mb-4">Método de Pago</h3>
                <div className="bg-slate-50 dark:bg-slate-800/50 rounded-xl p-4 mb-6 flex flex-col items-center border border-slate-200 dark:border-slate-700">
                    <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest mb-1">Plan a comprar</p>
                    <p className="text-lg font-semibold text-slate-900 dark:text-white text-center leading-tight mb-2">{plan.name}</p>
                    <div className="w-full h-px bg-slate-200 dark:bg-slate-700 my-1"></div>
                    <p className="text-2xl font-semibold text-slate-900 dark:text-white mt-1">S/ {parseFloat(plan.price_soles).toFixed(2)}</p>
                </div>
                <div className="grid grid-cols-1 gap-4">
                    {['yape'].map(method => (
                        <button
                            key={method}
                            onClick={() => onSelect(method)}
                            className="flex flex-col items-center gap-3 p-6 rounded-2xl border border-slate-200 dark:border-slate-800 hover:border-slate-400 hover:bg-slate-50 dark:hover:bg-slate-800 transition-all group"
                        >
                            <img
                                src={`/payments/${method}/${method}-logo.png`}
                                alt={method}
                                className="h-10 object-contain grayscale group-hover:grayscale-0 transition-all"
                                onError={e => { e.target.style.display = 'none'; }}
                            />
                            <span className="uppercase font-bold text-xs tracking-widest text-slate-500 dark:text-slate-400 group-hover:text-slate-600 dark:group-hover:text-slate-400">{method}</span>
                        </button>
                    ))}
                </div>
                <button onClick={onClose} className="mt-8 w-full text-xs font-bold uppercase tracking-widest text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition-colors">Cerrar</button>
            </motion.div>
        </div>
    );
}

// ─── QR Payment Modal ──────────────────────────────────────────────────────
function QRPaymentModal({ plan, method, onClose, onSuccess }) {
    const [file, setFile] = useState(null);
    const [preview, setPreview] = useState(null);
    const [submitting, setSubmitting] = useState(false);
    const [error, setError] = useState('');
    const [qrZoom, setQrZoom] = useState(false);
    const [showWarning, setShowWarning] = useState(false);

 useEffect(() => () => {
 if (preview) URL.revokeObjectURL(preview);
 }, [preview]);

 const MAX_RECEIPT_BYTES = 5 * 1024 * 1024;
 const ALLOWED_RECEIPT_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'image/gif', 'image/avif', 'image/bmp'];

 const handleFile = e => {
 const f = e.target.files[0];
 if (!f) return;
 if (!ALLOWED_RECEIPT_TYPES.includes(f.type)) {
 setError('El comprobante debe ser una imagen JPG, PNG, WEBP, GIF, AVIF o BMP.');
 setFile(null);
 setPreview(null);
 e.target.value = '';
 return;
 }
 if (f.size === 0) {
 setError('El archivo está vacío. Elige otra captura del comprobante.');
 setFile(null);
 setPreview(null);
 e.target.value = '';
 return;
 }
 if (f.size > MAX_RECEIPT_BYTES) {
 setError('El comprobante no puede superar los 5 MB. Comprime la imagen o toma una captura más liviana.');
 setFile(null);
 setPreview(null);
 e.target.value = '';
 return;
 }
 setError('');
 setFile(f);
 setPreview(URL.createObjectURL(f));
 };

    const handleSubmit = async () => {
        setSubmitting(true);
        setError('');
        setShowWarning(false);
        try {
            const token = localStorage.getItem('token');
            const fd = new FormData();
            fd.append('plan_key', plan.plan_key);
            fd.append('payment_method', method);
            fd.append('receipt', file);
            const res = await fetch('/api/purchases/', {
                method: 'POST',
                headers: { Authorization: `Bearer ${token}` },
                body: fd,
            });
            if (!res.ok) {
                const d = await res.json();
                throw new Error(d.detail || 'Error al procesar la solicitud');
            }
            onSuccess();
        } catch (e) {
 setError(e instanceof TypeError
 ? 'No pudimos conectar con el servidor. Revisa tu conexión e inténtalo de nuevo.'
 : (e.message || 'No se pudo enviar la solicitud. Inténtalo de nuevo.'));
        } finally {
            setSubmitting(false);
        }
    };

    const preSubmitCheck = () => {
        if (!file) { setError('Por favor sube el comprobante de pago.'); return; }
        setShowWarning(true);
    };

    return (
        <div className="fixed inset-0 z-[200] flex items-center justify-center px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))] bg-slate-950/40 backdrop-blur-md" onClick={onClose}>
            {/* Zoom del QR. Va en un portal conceptual (fixed + z alto) y
                detiene la propagación: antes, al tocar el fondo para cerrar
                solo el QR, el click subía al modal de pago y lo cerraba
                también, perdiendo el formulario ya rellenado. */}
            {qrZoom && (
                <div
                    className="fixed inset-0 z-[210] flex items-center justify-center bg-slate-950/90 px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))]"
                    onClick={(e) => { e.stopPropagation(); setQrZoom(false); }}
                    onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setQrZoom(false); } }}
                    role="dialog"
                    aria-modal="true"
                    aria-label="Código QR ampliado"
                >
                    <button
                        onClick={(e) => { e.stopPropagation(); setQrZoom(false); }}
                        aria-label="Cerrar QR"
                        className="absolute right-4 top-4 flex h-11 w-11 items-center justify-center rounded-full bg-white/15 text-white transition-colors hover:bg-white/25"
                    >
                        <span className="material-icons-round">close</span>
                    </button>
                    <img
                        src={`/payments/${method}/${method}-qr.png`}
                        alt="QR"
                        onClick={(e) => e.stopPropagation()}
                        className="max-w-full max-h-[85dvh] object-contain rounded-xl"
                    />
                    <p className="pointer-events-none absolute bottom-6 text-center text-xs text-white/70">
                        Toca fuera del código para cerrar
                    </p>
                </div>
            )}

            <AnimatePresence>
                {showWarning && (
                    <WarningModal 
                        onConfirm={handleSubmit} 
                        onClose={() => setShowWarning(false)} 
                    />
                )}
            </AnimatePresence>

            <motion.div
                initial={{ opacity: 0, scale: 0.98, y: 20 }}
                animate={{ opacity: 1, scale: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.98, y: 20 }}
                onClick={e => e.stopPropagation()}
                className="bg-white dark:bg-slate-900 rounded-3xl shadow-2xl w-full max-w-4xl overflow-hidden flex flex-col max-h-[85dvh] border border-slate-200 dark:border-slate-800"
            >
                <div className="p-6 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
                    <div className="flex items-center gap-4">
                        <img src={`/payments/${method}/${method}-logo.png`} alt={method} className="h-8 object-contain" />
                        <div>
                            <p className="font-bold text-slate-900 dark:text-white capitalize">{method}</p>
                            <p className="text-xs text-slate-500">{plan.name} — S/{parseFloat(plan.price_soles).toFixed(2)}</p>
                        </div>
                    </div>
                    <button onClick={onClose} className="flex size-9 items-center justify-center rounded-full text-slate-400 transition-colors hover:bg-slate-100 dark:hover:bg-slate-800">
                        <span className="material-icons-round">close</span>
                    </button>
                </div>

                <div className="p-4 md:p-8 overflow-y-auto">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-6 md:gap-12">
                        <div className="flex flex-col items-center gap-4 md:gap-6">
                            <button type="button" className="rounded-3xl border border-slate-100 bg-white p-6 shadow-sm transition-colors hover:border-slate-300 focus-ring dark:border-slate-800 dark:bg-slate-900 dark:hover:border-slate-600" onClick={() => setQrZoom(true)} aria-label="Ampliar código QR de pago">
                                <img src={`/payments/${method}/${method}-qr.png`} alt="Código QR de pago" className="h-32 w-32 md:h-48 md:w-48 object-contain" />
                            </button>
                            <div className="text-center flex flex-col items-center w-full">
                                <div className="mb-5 w-full bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700 p-4 rounded-2xl">
                                    <p className="text-[10px] md:text-xs text-slate-400 uppercase tracking-widest font-bold mb-1">Plan a Comprar</p>
                                    <p className="text-xl md:text-2xl font-semibold text-slate-900 dark:text-white leading-tight">
                                        {plan.name}
                                    </p>
                                </div>
                                <div className="w-full">
                                    <p className="text-xs text-slate-400 uppercase tracking-widest font-bold mb-1">Total a Pagar</p>
                                    <p className="text-4xl md:text-5xl font-semibold text-slate-900 dark:text-white tracking-tighter">S/ {parseFloat(plan.price_soles).toFixed(2)}</p>
                                </div>
                            </div>
                        </div>

                        <div className="space-y-4 md:space-y-8">
                            <div className="p-4 md:p-5 rounded-2xl bg-slate-50 dark:bg-slate-800/50 border border-slate-100 dark:border-slate-800">
                                <p className="text-xs md:text-sm leading-relaxed text-slate-600 dark:text-slate-400">
                                    Escanea el código QR desde tu aplicación y realiza el pago. Luego, adjunta la captura de pantalla del comprobante.
                                </p>
                            </div>

                            <div>
                                <label className="block text-xs font-bold uppercase tracking-widest text-slate-500 mb-4">Comprobante de Pago</label>
                                <label className="relative group flex flex-col items-center justify-center p-4 md:p-8 rounded-2xl border border-dashed border-slate-200 dark:border-slate-700 hover:border-slate-400 dark:hover:border-slate-400 hover:bg-slate-50 dark:hover:bg-slate-800/40 transition-all cursor-pointer">
                                    {preview ? (
                                        <img src={preview} alt="Vista previa del comprobante" className="max-h-48 rounded-lg shadow-sm" />
                                    ) : (
                                        <div className="text-center">
                                            <span className="material-icons-round text-3xl text-slate-300 group-hover:text-slate-400 mb-2">upload_file</span>
                                            <p className="text-sm font-bold text-slate-400 group-hover:text-slate-500">Seleccionar imagen</p>
                                        </div>
                                    )}
                                    <input type="file" accept="image/jpeg,image/png,image/webp,image/gif,image/avif,image/bmp" className="hidden" onChange={handleFile} />
                                </label>
                            </div>

                            {error && <p role="alert" className="text-sm font-medium text-red-600 dark:text-red-400">{error}</p>}

                            <button
                                onClick={preSubmitCheck}
                                disabled={submitting}
                                className="w-full py-3 md:py-4 rounded-2xl bg-slate-900 dark:bg-white text-white dark:text-slate-900 font-bold tracking-wide hover:shadow-xl hover:-translate-y-1 transition-all disabled:opacity-50"
                            >
                                {submitting ? 'Procesando...' : 'Confirmar Envío'}
                            </button>
                        </div>
                    </div>
                </div>
            </motion.div>
        </div>
    );
}

// ─── Warning Modal ──────────────────────────────────────────────────────────
function WarningModal({ onConfirm, onClose }) {
    return (
        <Modal showCloseButton={false} isOpen onClose={onClose} size="sm" panelClassName="overflow-hidden" zIndex={Z_INDEX.modalAbove + 1}>
            <ModalCloseButton onClick={onClose} />
            <div className="space-y-5 p-5 pt-6">
                <ModalHeader
                    title="Aviso de seguridad"
                    description="Confirma que el comprobante corresponde al pago real y al monto indicado."
                    tone="danger"
                    align="center"
                />
                <ModalSection className="border-red-200 bg-red-50 text-sm leading-relaxed text-red-700 dark:border-red-900/60 dark:bg-red-950/25 dark:text-red-300">
                    Los comprobantes falsos o bromas pueden causar expulsión permanente del sistema.
                </ModalSection>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <ModalButton onClick={onClose} variant="secondary" className="w-full">Cancelar</ModalButton>
                    <ModalButton onClick={onConfirm} variant="danger" className="w-full">Entendido, enviar</ModalButton>
                </div>
            </div>
        </Modal>
    );
}

function _WarningModalLegacy({ onConfirm, onClose }) {
    return (
        <div className="fixed inset-0 z-[300] flex items-center justify-center px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))] bg-slate-950/60 backdrop-blur-sm">
            <motion.div
                initial={{ opacity: 0, scale: 0.95 }}
                animate={{ opacity: 1, scale: 1 }}
                exit={{ opacity: 0, scale: 0.95 }}
                className="bg-white dark:bg-slate-900 rounded-3xl shadow-2xl p-8 w-full max-w-md border border-slate-200 dark:border-slate-800"
            >
                <div className="w-16 h-16 rounded-full bg-red-50 dark:bg-red-500/10 flex items-center justify-center mx-auto mb-6">
                    <span className="material-icons-round text-3xl text-red-600 dark:text-red-400">gavel</span>
                </div>
                <h3 className="text-xl font-bold text-slate-900 dark:text-white text-center mb-4">Aviso de Seguridad</h3>
                <div className="space-y-4 text-sm text-slate-600 dark:text-slate-400 leading-relaxed text-center mb-8">
                    <p>
                        Al enviar este comprobante, declaras que el pago es real y corresponde al monto indicado.
                    </p>
                    <div className="p-4 bg-red-50 dark:bg-red-950/20 rounded-2xl border border-red-100 dark:border-red-900/30 text-red-700 dark:text-red-400 font-medium">
                        Cualquier intento de fraude, envío de comprobantes falsos o bromas resultará en la <strong>expulsión permanente</strong> del sistema.
                    </div>
                    <ul className="text-left space-y-2 inline-block mx-auto">
                        <li className="flex items-center gap-2">
                            <span className="w-1.5 h-1.5 rounded-full bg-red-600"></span>
                            Baneo permanente de su cuenta.
                        </li>
                        <li className="flex items-center gap-2">
                            <span className="w-1.5 h-1.5 rounded-full bg-red-600"></span>
                            Bloqueo total de acceso.
                        </li>
                        <li className="flex items-center gap-2">
                            <span className="w-1.5 h-1.5 rounded-full bg-red-600"></span>
                            Bloqueo de dirección IP.
                        </li>
                    </ul>
                </div>
                <div className="flex gap-3">
                    <button onClick={onClose} className="flex-1 py-3.5 rounded-xl border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 font-bold hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors">Cancelar</button>
                    <button onClick={onConfirm} className="flex-1 py-3.5 rounded-xl bg-slate-900 dark:bg-white text-white dark:text-slate-900 font-bold hover:opacity-90 transition-opacity">Entendido, enviar</button>
                </div>
            </motion.div>
        </div>
    );
}

// ─── Success Modal ─────────────────────────────────────────────────────────
function SuccessModal({ onClose }) {
    return (
        <Modal isOpen onClose={onClose} size="sm" panelClassName="overflow-hidden" zIndex={Z_INDEX.modalAbove}>
            <div className="space-y-5 p-5 pt-6">
                <ModalHeader
                    title="Envío exitoso"
                    description="Tu pago está siendo revisado. Recibirás una notificación cuando sea aprobado."
                    tone="success"
                    align="center"
                    reserveCloseSpace={false}
                />
                <ModalButton onClick={onClose} variant="success" className="w-full">Entendido</ModalButton>
            </div>
        </Modal>
    );
}

function _SuccessModalLegacy({ onClose }) {
    return (
        <div className="fixed inset-0 z-[200] flex items-center justify-center px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))] bg-slate-950/40 backdrop-blur-md">
            <motion.div
                initial={{ opacity: 0, scale: 0.9 }}
                animate={{ opacity: 1, scale: 1 }}
                className="bg-white dark:bg-slate-900 rounded-3xl shadow-2xl p-10 w-full max-w-sm text-center border border-slate-200 dark:border-slate-800"
            >
                <div className="w-20 h-20 rounded-full bg-emerald-50 dark:bg-emerald-500/10 flex items-center justify-center mx-auto mb-6">
                    <span className="material-icons-round text-4xl text-emerald-600 dark:text-emerald-400">done_all</span>
                </div>
                <h3 className="text-2xl font-bold text-slate-900 dark:text-white mb-3">Envío Exitoso</h3>
                <p className="text-slate-500 dark:text-slate-400 text-sm leading-relaxed mb-8">
                    Tu pago está siendo revisado. Recibirás una notificación en cuanto sea aprobado (tiempo estimado: 5-15 min).
                </p>
                <button onClick={onClose} className="w-full py-4 rounded-2xl bg-emerald-600 text-white font-bold tracking-wide hover:bg-emerald-600 transition-colors shadow-lg shadow-emerald-500/20">Entendido</button>
            </motion.div>
        </div>
    );
}

// ─── Purchase History Modal ────────────────────────────────────────────────
function PurchaseHistoryModal({ onClose }) {
    const [purchases, setPurchases] = useState([]);
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        const token = localStorage.getItem('token');
        fetch('/api/purchases/mine', { headers: { Authorization: `Bearer ${token}` } })
            .then(r => r.json())
            .then(d => { if (Array.isArray(d)) setPurchases(d); })
            .catch(() => { })
            .finally(() => setLoading(false));
    }, []);

    const getStatusStyles = (status) => {
        switch (status) {
            case 'approved': return 'border-emerald-600 dark:border-emerald-400 bg-emerald-50/30 dark:bg-emerald-500/5 text-emerald-600 dark:text-emerald-400';
            case 'rejected': return 'border-red-600 dark:border-red-400 bg-red-50/30 dark:bg-red-500/5 text-red-600 dark:text-red-400';
            case 'processing': return 'border-blue-500 bg-blue-50/30 dark:bg-blue-500/5 text-blue-600 dark:text-blue-400';
            default: return 'border-amber-600 dark:border-amber-400 bg-amber-50/30 dark:bg-amber-500/5 text-amber-600 dark:text-amber-400';
        }
    };

    return (
        <div className="fixed inset-0 z-[200] flex items-center justify-center px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))] bg-slate-950/60 backdrop-blur-sm" onClick={onClose}>
            <motion.div
                initial={{ opacity: 0, scale: 0.95, y: 20 }}
                animate={{ opacity: 1, scale: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.95, y: 20 }}
                onClick={e => e.stopPropagation()}
                className="bg-white dark:bg-slate-900 rounded-3xl shadow-2xl w-full max-w-xl max-h-[85dvh] flex flex-col overflow-hidden border border-slate-200 dark:border-slate-800"
            >
                <div className="p-8 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between shrink-0 bg-slate-50/50 dark:bg-slate-800/30">
                    <div className="flex items-center gap-3">
                        <div className="flex size-10 items-center justify-center rounded-xl bg-slate-900 text-white dark:bg-white dark:text-slate-900">
                            <span className="material-icons-round">history</span>
                        </div>
                        <h3 className="text-xl font-semibold text-slate-900 dark:text-white tracking-tight">Historial de Compras</h3>
                    </div>
                    <button onClick={onClose} className="w-10 h-10 rounded-full hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-500 dark:text-slate-400 transition-colors flex items-center justify-center">
                        <span className="material-icons-round">close</span>
                    </button>
                </div>

                <div className="p-8 overflow-y-auto flex-1 custom-scrollbar">
                    {loading ? (
                        <div className="flex flex-col items-center justify-center py-20 gap-4">
                            <div className="size-8 animate-spin rounded-full border-2 border-slate-200 border-t-slate-900 dark:border-slate-700 dark:border-t-white"></div>
                            <p className="text-sm font-bold text-slate-400 animate-pulse">Cargando tus registros...</p>
                        </div>
                    ) : purchases.length === 0 ? (
                        <div className="text-center py-20">
                            <div className="w-20 h-20 rounded-full bg-slate-50 dark:bg-slate-800 flex items-center justify-center mx-auto mb-6">
                                <span className="material-icons-round text-4xl text-slate-200 dark:text-slate-700">receipt_long</span>
                            </div>
                            <p className="text-lg font-bold text-slate-900 dark:text-white mb-1">Sin movimientos</p>
                            <p className="text-slate-400 text-sm">Aún no has realizado ninguna compra en el sistema.</p>
                        </div>
                    ) : (
                        <div className="space-y-4">
                            {purchases.map(p => {
                                const info = STATUS_INFO[p.status] || STATUS_INFO.pending;
                                const statusClasses = getStatusStyles(p.status);
                                return (
                                    <motion.div 
                                        key={p.id}
                                        initial={{ opacity: 0, x: -10 }}
                                        animate={{ opacity: 1, x: 0 }}
                                        className={`group relative flex items-center gap-5 p-5 rounded-3xl border-l-4 ${statusClasses} border-t border-r border-b border-transparent dark:border-slate-800 hover:shadow-xl hover:shadow-slate-200/50 dark:hover:shadow-none transition-all duration-300`}
                                    >
                                        <div className={`shrink-0 w-12 h-12 rounded-2xl flex items-center justify-center shadow-inner ${info.color}`}>
                                            <span className="material-icons-round text-2xl">{info.icon}</span>
                                        </div>

                                        <div className="flex-1 min-w-0">
                                            <div className="flex items-center gap-2 mb-1.5">
                                                <p className="font-semibold text-slate-900 dark:text-white truncate tracking-tight text-lg">{p.plan_label}</p>
                                                <span className={`px-2.5 py-0.5 rounded-full text-[9px] font-semibold uppercase tracking-widest ${info.color} shadow-sm`}>
                                                    {info.label}
                                                </span>
                                            </div>
                                            <div className="flex items-center gap-3 text-slate-500 dark:text-slate-400">
                                                <div className="flex items-center gap-1 text-[11px] font-bold">
                                                    <span className="material-icons-round text-xs">calendar_today</span>
                                                    {p.created_at ? new Date(p.created_at).toLocaleDateString('es-PE', {timeZone: 'America/Lima'}) : ''}
                                                </div>
                                                <div className="w-1 h-1 rounded-full bg-slate-300 dark:bg-slate-700"></div>
                                                <div className="flex items-center gap-1 text-[11px] font-bold text-blue-600 dark:text-blue-400">
                                                    <span className="material-icons-round text-xs">payments</span>
                                                    {p.payment_method?.toUpperCase()}
                                                </div>
                                            </div>
                                        </div>

                                        <div className="text-right shrink-0">
                                            <p className="text-xl font-semibold text-slate-900 dark:text-white tracking-tighter">S/ {parseFloat(p.amount_soles).toFixed(2)}</p>
                                            <p className="text-[10px] font-semibold text-slate-400 uppercase tracking-widest">Total</p>
                                        </div>

                                        {p.payment_method && (
                                            <div className="absolute top-4 right-4 opacity-10 group-hover:opacity-20 transition-opacity">
                                                <img src={`/payments/${p.payment_method}/${p.payment_method}-logo.png`} alt={p.payment_method} className="h-6 object-contain grayscale" />
                                            </div>
                                        )}
                                    </motion.div>
                                );
                            })}
                        </div>
                    )}
                </div>
                
                <div className="p-6 bg-slate-50 dark:bg-slate-800/50 border-t border-slate-100 dark:border-slate-800 flex justify-center">
                    <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Bot DNI — Sistema de Facturación</p>
                </div>
            </motion.div>
        </div>
    );
}

import { useSettings } from '../context/settingsContextValue';

// ─── Main Component ────────────────────────────────────────────────────────
export default function CreditShop() {
    const { user } = useAuth();
    const { isFeatureEnabled } = useSettings();
    const [plans, setPlans] = useState([]);
    const [loading, setLoading] = useState(true);
    const [unlimitedStatus, setUnlimitedStatus] = useState(null);

    const [selectedPlan, setSelectedPlan] = useState(null);
    const [paymentMethod, setPaymentMethod] = useState(null);
    const [showSuccess, setShowSuccess] = useState(false);
    const [showHistoryModal, setShowHistoryModal] = useState(false);

    useEffect(() => {
        const fetchPlans = async () => {
            try {
                const r = await fetch('/api/credit-packages');
                const data = await r.json();
                if (Array.isArray(data)) setPlans(data);
            } catch (e) {
                console.error("Error fetching plans:", e);
            }
        };

        const fetchUnlimited = async () => {
            const token = localStorage.getItem('token');
            if (!token) return;
            try {
                const r = await fetch('/api/user/unlimited-status', {
                    headers: { Authorization: `Bearer ${token}` }
                });
                if (r.ok) {
                    const data = await r.json();
                    setUnlimitedStatus(data);
                }
            } catch {
                console.warn('No se pudo cargar estado ilimitado del usuario');
            }
        };

        Promise.all([fetchPlans(), fetchUnlimited()]).finally(() => setLoading(false));
    }, []);

    const handlePlanSelect = (plan) => {
        setSelectedPlan(plan);
        setPaymentMethod(null);
    };

    const handleMethodSelect = (method) => {
        setPaymentMethod(method);
    };

    const handleSuccess = () => {
        setSelectedPlan(null);
        setPaymentMethod(null);
        setShowSuccess(true);
    };

    const creditPlans = plans.filter(p => !p.is_premium).sort((a, b) => a.price_soles - b.price_soles);
    const unlimitedPlans = plans.filter(p => p.is_premium).sort((a, b) => a.price_soles - b.price_soles);

    return (
        <div className="mx-auto w-full max-w-5xl pb-20">
            <header className="flex flex-col gap-4 border-b border-slate-200/80 pb-5 dark:border-slate-800 sm:flex-row sm:items-end sm:justify-between">
                <div>
                    <h1 className="text-[28px] font-medium tracking-[-0.025em] text-slate-900 dark:text-white">Tienda de créditos</h1>
                    <p className="mt-1 text-[13px] text-slate-500 dark:text-slate-400">
                        Compra créditos o acceso ilimitado para tus consultas.
                    </p>
                </div>
                <button
                    onClick={() => setShowHistoryModal(true)}
                    className="inline-flex h-9 shrink-0 items-center gap-1.5 self-start rounded-lg border border-slate-200 px-3 text-[12px] font-medium text-slate-600 transition-colors hover:bg-slate-50 focus-ring dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800 sm:self-auto"
                >
                    <span className="material-icons-round text-[16px]" aria-hidden="true">receipt_long</span>
                    Historial de compras
                </button>
            </header>

            {loading ? (
                <div className="flex justify-center py-20">
                    <div className="size-8 animate-spin rounded-full border-2 border-slate-200 border-t-slate-900 dark:border-slate-700 dark:border-t-white" />
                </div>
            ) : (
                <div className="mt-8 space-y-12">
                    {unlimitedStatus?.active && (
                        <div className="flex flex-col justify-between gap-4 rounded-2xl bg-slate-900 p-5 text-white dark:bg-white dark:text-slate-900 sm:flex-row sm:items-center">
                            <div>
                                <p className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wider opacity-70">
                                    <span className="material-icons-round text-[14px]" aria-hidden="true">verified</span>
                                    Acceso ilimitado activo
                                </p>
                                <p className="mt-1.5 text-[17px] font-medium">
                                    Te quedan {unlimitedStatus.days_remaining} días
                                </p>
                            </div>
                            <p className="text-[12px] opacity-70">
                                Vence el {new Date(unlimitedStatus.unlimited_until).toLocaleDateString('es-PE', { timeZone: 'America/Lima' })}
                            </p>
                        </div>
                    )}

                    <section>
                        <div className="flex items-baseline justify-between gap-4">
                            <h2 className="text-[16px] font-medium text-slate-900 dark:text-white">Paquetes de créditos</h2>
                            <span className="text-[11px] text-slate-400 dark:text-slate-500">Pago único</span>
                        </div>
                        {creditPlans.length === 0 ? (
                            <p className="mt-4 rounded-2xl border border-dashed border-slate-200 px-4 py-10 text-center text-[13px] text-slate-500 dark:border-slate-700 dark:text-slate-400">
                                No hay paquetes disponibles en este momento.
                            </p>
                        ) : (
                            <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                                {creditPlans.map((plan, i) => {
                                    const isPromo = plan.plan_key === 'cr_promo_1sol';
                                    if (isPromo) {
                                        if (!isFeatureEnabled('promo_pack_active')) return null;
                                        if (user?.has_bought_promo) return null;
                                    }
                                    const isBestValue = plan.plan_key === 'cr_pro';
                                    const isPopular = plan.plan_key === 'cr_popular';
                                    const featured = isPopular || isBestValue || isPromo;

                                    return (
                                        <motion.div
                                            key={plan.plan_key}
                                            initial={{ opacity: 0, y: 6 }}
                                            animate={{ opacity: 1, y: 0 }}
                                            transition={{ delay: i * 0.04, duration: 0.25 }}
                                            className={'flex flex-col rounded-2xl border bg-white p-5 dark:bg-slate-900 ' + (featured ? 'border-slate-300 dark:border-slate-500' : 'border-slate-200/80 dark:border-slate-800')}
                                        >
                                            <div className="flex items-start justify-between gap-2">
                                                <p className="text-[12px] text-slate-500 dark:text-slate-400">{plan.name}</p>
                                                {featured && (
                                                    <span className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                                        {isPromo ? 'Oferta' : isPopular ? 'Popular' : 'Mejor valor'}
                                                    </span>
                                                )}
                                            </div>
                                            <div className="mt-3 flex items-baseline gap-1.5">
                                                <span className="text-[38px] font-medium leading-none tracking-[-0.03em] tabular-nums text-slate-900 dark:text-white">
                                                    {plan.credits}
                                                </span>
                                                <span className="text-[13px] text-slate-500 dark:text-slate-400">créditos</span>
                                            </div>
                                            <p className="mt-1 text-[11px] text-slate-400 dark:text-slate-500">
                                                {plan.credits >= 100 ? 'Para uso intensivo' : 'Para consultas puntuales'}
                                            </p>
                                            <div className="mt-5 flex items-center justify-between gap-3 border-t border-slate-100 pt-4 dark:border-slate-800">
                                                <p className="text-[15px] font-medium tabular-nums text-slate-900 dark:text-white">
                                                    S/ {parseFloat(plan.price_soles).toFixed(2)}
                                                </p>
                                                <button
                                                    onClick={() => handlePlanSelect(plan)}
                                                    className="inline-flex h-9 items-center rounded-lg bg-slate-900 px-3.5 text-[12px] font-medium text-white transition-colors hover:bg-slate-700 focus-ring dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
                                                >
                                                    Comprar
                                                </button>
                                            </div>
                                        </motion.div>
                                    );
                                })}
                            </div>
                        )}
                    </section>

                    <section>
                        <div className="flex items-baseline justify-between gap-4">
                            <h2 className="text-[16px] font-medium text-slate-900 dark:text-white">Acceso ilimitado</h2>
                            <span className="text-[11px] text-slate-400 dark:text-slate-500">Suscripción</span>
                        </div>
                        {unlimitedPlans.length === 0 ? (
                            <p className="mt-4 rounded-2xl border border-dashed border-slate-200 px-4 py-10 text-center text-[13px] text-slate-500 dark:border-slate-700 dark:text-slate-400">
                                No hay planes disponibles en este momento.
                            </p>
                        ) : (
                            <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
                                {unlimitedPlans.map((plan, i) => {
                                    const isPremium = plan.plan_key === 'unl_30d';
                                    return (
                                        <motion.div
                                            key={plan.plan_key}
                                            initial={{ opacity: 0, y: 6 }}
                                            animate={{ opacity: 1, y: 0 }}
                                            transition={{ delay: i * 0.04 + 0.1, duration: 0.25 }}
                                            className={'flex flex-col rounded-2xl border p-5 ' + (isPremium
                                                ? 'border-transparent bg-slate-900 text-white dark:bg-white dark:text-slate-900'
                                                : 'border-slate-200/80 bg-white text-slate-900 dark:border-slate-800 dark:bg-slate-900 dark:text-white')}
                                        >
                                            <div className="flex items-center justify-between">
                                                <span className="material-icons-round text-[18px] opacity-60" aria-hidden="true">all_inclusive</span>
                                                {isPremium && <span className="text-[10px] font-medium uppercase tracking-wider opacity-60">Recomendado</span>}
                                            </div>
                                            <h3 className="mt-4 text-[15px] font-medium">{plan.name}</h3>
                                            <p className="mt-1 text-[12px] opacity-60">Búsquedas sin límites</p>
                                            <p className="mt-4 text-[22px] font-medium tabular-nums">S/ {parseFloat(plan.price_soles).toFixed(2)}</p>
                                            <button
                                                onClick={() => handlePlanSelect(plan)}
                                                className={'mt-4 inline-flex h-9 w-full items-center justify-center rounded-lg text-[12px] font-medium transition-colors focus-ring ' + (isPremium
                                                    ? 'bg-white text-slate-900 hover:bg-slate-100 dark:bg-slate-900 dark:text-white dark:hover:bg-slate-800'
                                                    : 'bg-slate-900 text-white hover:bg-slate-700 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200')}
                                            >
                                                Activar
                                            </button>
                                        </motion.div>
                                    );
                                })}
                            </div>
                        )}
                    </section>
                </div>
            )}

            {/* Modals */}
            <AnimatePresence>
                {selectedPlan && !paymentMethod && (
                    <PaymentMethodModal plan={selectedPlan} onSelect={handleMethodSelect} onClose={() => setSelectedPlan(null)} />
                )}
                {selectedPlan && paymentMethod && (
                    <QRPaymentModal
                        plan={selectedPlan}
                        method={paymentMethod}
                        onClose={() => { setSelectedPlan(null); setPaymentMethod(null); }}
                        onSuccess={handleSuccess}
                    />
                )}
                {showSuccess && <SuccessModal onClose={() => setShowSuccess(false)} />}
                {showHistoryModal && <PurchaseHistoryModal onClose={() => setShowHistoryModal(false)} />}
            </AnimatePresence>
        </div>
    );
}
