import SkeletonSection from './Skeleton';
import { useState, useEffect, useCallback } from 'react';
import AlertModal from '../AlertModal';
import Modal from '../ui/Modal';
import { ModalButton, ModalCloseButton } from '../ui/ModalElements';
import { motion, AnimatePresence } from 'framer-motion';
import { getApiUrl } from '../../utils/api';
import { ERRORES_RED } from '../../utils/mensajes';
import OtpPrompt from './OtpPrompt';

const PRICE_LABELS = {
    c4_azul: { label: 'Ficha C4 Azul', cat: 'RENIEC', icon: 'article' },
    inscripcion: { label: 'Ficha de Inscripción', cat: 'RENIEC', icon: 'assignment' },
    virtual_azul: { label: 'DNI Azul Virtual', cat: 'RENIEC', icon: 'credit_card' },
    virtual_electronico: { label: 'DNI Electrónico Virtual', cat: 'RENIEC', icon: 'contact_page' },
    amarillo: { label: 'DNI Amarillo Virtual', cat: 'RENIEC', icon: 'credit_card' },
    familiares_pdf: { label: 'Familiares PDF + Fotos (Antiguo)', cat: 'Familiares',icon: 'family_restroom' },
    familiares_arbol_visual: { label: 'Ver Familiares (PDF + Fotos)', cat: 'Familiares', icon: 'account_tree' },
    familiares_texto:{ label: 'Familiares Texto', cat: 'Familiares',icon: 'family_restroom' },
    numeros_dni: { label: 'Ver Números de un DNI', cat: 'Teléfonos', icon: 'phone_in_talk' },
    info_linea: { label: 'Información Completa Línea',cat:'Teléfonos', icon: 'sim_card' },
    verificador_op: { label: 'Verificador de Operadora', cat: 'Teléfonos', icon: 'wifi_calling' },
    titular_numero: { label: 'Consulta Titular del Número',cat:'Teléfonos',icon: 'contact_phone' },
    dni_premium: { label: 'RENIEC Premium (C4 + Biometría)', cat: 'RENIEC', icon: 'verified' },
    busqueda_nombres:{ label: 'Búsqueda por Nombres', cat: 'RENIEC', icon: 'person_search' },
    dni_gratis: { label: 'Búsqueda por DNI (Gratis)', cat: 'RENIEC', icon: 'badge' },
    fiscalia_dni: { label: 'Fiscalía por DNI', cat: 'Denuncias', icon: 'gavel' },
    fiscalia_nombre: { label: 'Fiscalía por Nombres', cat: 'Denuncias', icon: 'gavel' },
    fiscalia_ruc: { label: 'Fiscalía por RUC', cat: 'Denuncias', icon: 'gavel' },
    fiscalia_caso: { label: 'Información Caso Fiscal',cat: 'Denuncias', icon: 'gavel' },
    busqueda_facial: { label: 'Búsqueda Facial IA', cat: 'Facial', icon: 'face' },
    antecedentes_policiales: { label: 'Certificado de Antecedentes Policiales', cat: 'Certificados', icon: 'policy' },
    antecedentes_penales: { label: 'Certificado de Antecedentes Penales', cat: 'Certificados', icon: 'gavel' },
    antecedentes_judiciales: { label: 'Certificado de Antecedentes Judiciales', cat: 'Certificados', icon: 'account_balance' },
    dni: { label: 'Denuncias por DNI', cat: 'Denuncias', icon: 'badge' },
    antper: { label: 'Antecedentes Global', cat: 'Denuncias', icon: 'gavel' },
    placa: { label: 'Denuncias por Placa', cat: 'Vehículos', icon: 'directions_car' },
    record_vehicular:{ label: 'Récord Vehicular', cat: 'Vehículos', icon: 'directions_car' },
    voucher_yape: { label: 'Voucher Yape HD', cat: 'Pagos reales', icon: 'payments' },
    voucher_plin: { label: 'Voucher Plin HD', cat: 'Pagos reales', icon: 'payments' },
    voucher_bcp: { label: 'Voucher BCP HD', cat: 'Pagos reales', icon: 'account_balance' },
    voucher_ibk: { label: 'Voucher Interbank HD', cat: 'Pagos reales', icon: 'account_balance' },
    voucher_sco: { label: 'Voucher Scotiabank HD', cat: 'Pagos reales', icon: 'account_balance' },
    voucher_agora: { label: 'Voucher Ágora HD', cat: 'Pagos reales', icon: 'payments' },
    voucher_sipe: { label: 'Vouchers Múltiples Sipe', cat: 'Pagos reales', icon: 'payments' },
    nombres_venezuela: { label: 'Búsqueda por Nombres Venezuela', cat: 'Venezolanos', icon: 'person_search' },
    cedula_venezolana: { label: 'Cédula Venezolana', cat: 'Venezolanos', icon: 'badge' },
    notas_minedu: { label: 'Notas MINEDU', cat: 'Estudios', icon: 'school' },
    titulos_sunedu: { label: 'Títulos SUNEDU', cat: 'Estudios', icon: 'workspace_premium' },
    compras_sunat: { label: 'Compras SUNAT', cat: 'Gastos', icon: 'receipt_long' },
    historial_trabajos: { label: 'Historial laboral', cat: 'Gastos', icon: 'work_history' },
    descanso_essalud: { label: 'Descanso EsSalud', cat: 'Descansos', icon: 'medical_services' },
    descanso_laluz: { label: 'Descanso La Luz', cat: 'Descansos', icon: 'local_hospital' },
    descanso_minsa: { label: 'Descanso MINSA', cat: 'Descansos', icon: 'health_and_safety' },
    daily_reward: { label: 'Créditos Gratuitos Diarios',cat: 'Sistema', icon: 'card_giftcard' },
};

const CAT_COLORS = {
RENIEC: 'text-slate-400 dark:text-slate-500',
Familiares: 'text-slate-400 dark:text-slate-500',
Teléfonos: 'text-slate-400 dark:text-slate-500',
Denuncias: 'text-slate-400 dark:text-slate-500',
Vehículos: 'text-slate-400 dark:text-slate-500',
Facial: 'text-slate-400 dark:text-slate-500',
Certificados: 'text-slate-400 dark:text-slate-500',
Sistema: 'text-slate-400 dark:text-slate-500',
'Pagos reales': 'text-slate-400 dark:text-slate-500',
Venezolanos: 'text-slate-400 dark:text-slate-500',
Estudios: 'text-slate-400 dark:text-slate-500',
Gastos: 'text-slate-400 dark:text-slate-500',
Descansos: 'text-slate-400 dark:text-slate-500'
};
const CAT_ICONS = { 
    RENIEC: 'badge', 
    Familiares: 'group', 
    Teléfonos: 'sensors', 
    Denuncias: 'local_police',
    Vehículos: 'directions_car',
    Facial: 'portrait',
    Certificados: 'description',
    Sistema: 'settings_applications',
    'Pagos reales': 'payments',
    Venezolanos: 'flag',
    Estudios: 'school',
    Gastos: 'receipt_long',
    Descansos: 'medical_services'
};
const CATEGORIES = ['Sistema', 'RENIEC', 'Familiares', 'Teléfonos', 'Denuncias', 'Vehículos', 'Facial', 'Certificados', 'Pagos reales', 'Venezolanos', 'Estudios', 'Gastos', 'Descansos'];

/**
 * Tarjeta de un paquete de créditos.
 *
 * Rediseño: antes cada tarjeta tenía cabecera + 4 campos apilados +
 * botón destacado, ocupando ~340 px de alto en móvil. Ahora el resumen
 * (nombre, precio, créditos) va arriba y el resto se despliega con
 * "Editar", así se ven 6 tarjetas donde antes cabían 2.
 */
/**
 * Tarjeta-resumen de un paquete.
 *
 * Solo muestra la información y un botón "Editar" que abre el modal: antes los
 * campos se desplegaban dentro de la propia tarjeta animando `height`, lo que
 * reflowaba el grid y estiraba las tarjetas vecinas durante la transición.
 */
const PackageCard = ({ pkg, index, onOpenEdit }) => (
    <motion.div
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ delay: Math.min(index * 0.03, 0.24), duration: 0.18 }}
        className={`flex flex-col rounded-xl border bg-white dark:bg-slate-900 transition-shadow hover:shadow-sm dark:bg-slate-800 ${
            pkg.is_active
                ? 'border-slate-200 dark:border-slate-700'
                : 'border-dashed border-slate-300 dark:border-slate-600'
        }`}
    >
        <div className="flex items-start gap-3 p-4">
            <div className={`flex size-10 shrink-0 items-center justify-center rounded-lg ${
                pkg.is_premium
                    ? 'bg-amber-100 text-amber-600 dark:bg-amber-900/30 dark:text-amber-400'
                    : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'
            }`}>
                <span className="material-icons-round text-[20px]">
                    {pkg.is_premium ? 'workspace_premium' : 'toll'}
                </span>
            </div>

            <div className="min-w-0 flex-1">
                <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                        <p className="truncate text-sm font-bold leading-tight text-slate-900 dark:text-white">
                            {pkg.name}
                        </p>
                        <p className="mt-0.5 truncate font-mono text-[10px] text-slate-400">{pkg.plan_key}</p>
                    </div>
                    <span
                        className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            pkg.is_active
                                ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400'
                                : 'bg-slate-100 text-slate-500 dark:bg-slate-700 dark:text-slate-300'
                        }`}
                    >
                        {pkg.is_active ? 'Activo' : 'Pausado'}
                    </span>
                </div>

                <div className="mt-2 flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                    <span className="text-lg font-bold leading-none text-slate-900 tabular-nums dark:text-white">
                        S/ {parseFloat(pkg.price_soles || 0).toFixed(2)}
                    </span>
                    <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
                        {pkg.unlimited_days
                            ? `${pkg.unlimited_days} días ilimitados`
                            : `${pkg.credits} créditos`}
                    </span>
                </div>
            </div>
        </div>

        {pkg.is_premium && (
            <div className="px-4 pb-3">
                <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-700 dark:bg-amber-900/30 dark:text-amber-400">
                    Destacado en la tienda
                </span>
            </div>
        )}

        <div className="mt-auto border-t border-slate-100 p-3 dark:border-slate-700">
            <button
                onClick={() => onOpenEdit(pkg)}
                className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-slate-100 px-3 py-2 text-xs font-bold text-slate-700 transition-colors hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-100 dark:hover:bg-slate-600"
            >
                <span className="material-icons-round text-[16px]">edit</span>
                Editar
            </button>
        </div>
    </motion.div>
);

/**
 * Modal de edición completa de un paquete.
 *
 * Reúne todos los campos en un sitio con espacio: nombre, precio, créditos,
 * días ilimitados, estado y destacado. Se guarda con "Guardar cambios".
 */
function PackageEditModal({ pkg, onClose, onSave, guardando }) {
    const [form, setForm] = useState(pkg);
    useEffect(() => { setForm(pkg); }, [pkg]);

    const set = (campo, valor) => setForm((f) => ({ ...f, [campo]: valor }));
    const campo = 'w-full rounded-lg border border-slate-200 bg-white dark:bg-slate-900 px-3 py-2 text-sm font-semibold text-slate-900 outline-none transition focus:border-slate-300 focus:ring-2 focus:ring-slate-400/15 dark:border-slate-700 dark:bg-slate-900 dark:text-white';

    return (
        <Modal showCloseButton={false} isOpen onClose={onClose} size="md">
            <div className="flex items-start justify-between gap-4 border-b border-slate-100 p-5 dark:border-slate-800">
                <div className="min-w-0">
                    <h2 className="text-base font-bold text-slate-900 dark:text-white">Editar paquete</h2>
                    <p className="mt-0.5 truncate font-mono text-[11px] text-slate-400">{pkg.plan_key}</p>
                </div>
                <ModalCloseButton onClick={onClose} />
            </div>

            <div className="grid grid-cols-2 gap-3 p-5">
                <label className="col-span-2 block">
                    <span className="mb-1 block text-xs font-semibold text-slate-500 dark:text-slate-400">Nombre comercial</span>
                    <input type="text" value={form.name} onChange={(e) => set('name', e.target.value)} className={campo} />
                </label>

                <label className="block">
                    <span className="mb-1 block text-xs font-semibold text-slate-500 dark:text-slate-400">Precio (S/)</span>
                    <input type="number" step="0.5" min="0" value={form.price_soles} onChange={(e) => set('price_soles', e.target.value)} className={campo} />
                </label>

                <label className="block">
                    <span className="mb-1 block text-xs font-semibold text-slate-500 dark:text-slate-400">Créditos</span>
                    <input type="number" min="0" value={form.credits} onChange={(e) => set('credits', e.target.value)} className={campo} />
                </label>

                <label className="col-span-2 block">
                    <span className="mb-1 block text-xs font-semibold text-slate-500 dark:text-slate-400">
                        Días ilimitados <span className="font-normal">(vacío = paquete de créditos)</span>
                    </span>
                    <input type="number" min="0" value={form.unlimited_days || ''} placeholder="Sin límite de días" onChange={(e) => set('unlimited_days', e.target.value)} className={campo} />
                </label>

                <div className="col-span-2 mt-1 space-y-2 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
                    <label className="flex cursor-pointer items-center justify-between gap-3">
                        <span className="text-xs font-semibold text-slate-700 dark:text-slate-200">Visible en la tienda</span>
                        <input type="checkbox" checked={!!form.is_active} onChange={(e) => set('is_active', e.target.checked)} className="size-4 accent-emerald-600" />
                    </label>
                    <label className="flex cursor-pointer items-center justify-between gap-3">
                        <span className="text-xs font-semibold text-slate-700 dark:text-slate-200">Destacado (badge &quot;Mejor valor&quot;)</span>
                        <input type="checkbox" checked={!!form.is_premium} onChange={(e) => set('is_premium', e.target.checked)} className="size-4 accent-amber-500" />
                    </label>
                </div>
            </div>

            <div className="flex flex-col-reverse gap-2 border-t border-slate-100 p-5 dark:border-slate-800 sm:flex-row sm:justify-end">
                <ModalButton variant="secondary" onClick={onClose} disabled={guardando}>Cancelar</ModalButton>
                <ModalButton onClick={() => onSave(form)} disabled={guardando}>
                    {guardando ? 'Guardando…' : 'Guardar cambios'}
                </ModalButton>
            </div>
        </Modal>
    );
}

export default function PriceManagement() {
    const [costs, setCosts] = useState({});
        
    const [savingCost, setSavingCost] = useState({});
    const [packages, setPackages] = useState([]);
    const [savingPackage, setSavingPackage] = useState({});
    // Paquete abierto en el modal de edición (null = cerrado).
    const [editando, setEditando] = useState(null);
    const [otpPendiente, setOtpPendiente] = useState(null);
    const [loading, setLoading] = useState(true);
    const [alert, setAlert] = useState({ isOpen: false, type: 'info', title: '', message: '' });

    const loadCosts = useCallback(async () => {
        try {
            const res = await fetch(getApiUrl('/api/credits/costs'));
            if (res.ok) { const d = await res.json(); setCosts(d.costs || {}); }
        } catch {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo cargar', message: ERRORES_RED.sinConexion });
        }
    }, []);

    const loadPackages = useCallback(async () => {
        const token = localStorage.getItem('token');
        try {
            const res = await fetch(getApiUrl('/api/admin/credit-packages'), { headers: { 'Authorization': `Bearer ${token}` } });
            if (res.ok) { const data = await res.json(); if (Array.isArray(data)) setPackages(data); }
        } catch {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo cargar', message: ERRORES_RED.sinConexion });
        }
    }, []);

    const loadData = useCallback(async () => {
        setLoading(true);
        await Promise.all([loadCosts(), loadPackages()]);
        setLoading(false);
    }, [loadCosts, loadPackages]);

    useEffect(() => { loadData(); }, [loadData]);

    const handleCostChange = (id, val) => setCosts(prev => ({ ...prev, [id]: { ...prev[id], cost: Number(val) } }));

    const handleSaveCost = async (optionId, codigo = '') => {
        if (!codigo) {
            setOtpPendiente({ tipo: 'cost', optionId });
            return { abrioOtp: true };
        }
        setSavingCost(prev => ({ ...prev, [optionId]: true }));
        const token = localStorage.getItem('token');
        try {
            const res = await fetch(getApiUrl(`/api/admin/credits/costs/${optionId}`), {
                method: 'PUT',
                headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' },
                body: JSON.stringify({ cost: costs[optionId]?.cost ?? 1, otp: codigo })
            });
            if (res.ok) {
                setOtpPendiente(null);
                setAlert({ isOpen: true, type: 'success', title: 'Precio Actualizado', message: `El costo de "${PRICE_LABELS[optionId]?.label || optionId}" ahora es ${costs[optionId]?.cost} cr.` });
                return { ok: true };
            }
            const data = await res.json().catch(() => ({}));
            const msg = data.detail || ERRORES_RED.generico;
            setAlert({ isOpen: true, type: 'error', title: 'Error', message: msg });
            return { error: msg };
        } catch { setAlert({ isOpen: true, type: 'error', title: 'No se pudo guardar', message: ERRORES_RED.sinConexion }); return { error: ERRORES_RED.sinConexion }; } finally { setSavingCost(prev => ({ ...prev, [optionId]: false })); }
    };

    const handleSavePackage = async (pkg, codigo = '') => {
        if (!codigo) {
            setOtpPendiente({ tipo: 'package', pkg });
            // El OTP se abre como diálogo de seguridad independiente. Cerrar
            // el editor evita que su focus trap deje inerte el campo del OTP;
            // si se cancela, el editor se reabre con los cambios del usuario.
            setEditando(null);
            return { abrioOtp: true };
        }
        setSavingPackage(prev => ({ ...prev, [pkg.id]: true }));
        const token = localStorage.getItem('token');
        try {
            const res = await fetch(getApiUrl(`/api/admin/credit-packages/${pkg.id}`), {
                method: 'PUT',
                headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: pkg.name, price_soles: Number(pkg.price_soles), credits: Number(pkg.credits), is_premium: Boolean(pkg.is_premium), is_active: Boolean(pkg.is_active), unlimited_days: pkg.unlimited_days ? Number(pkg.unlimited_days) : null, otp: codigo })
            });
            if (res.ok) { setOtpPendiente(null); setAlert({ isOpen: true, type: 'success', title: 'Paquete Guardado', message: `El plan "${pkg.name}" se actualizó correctamente.` }); setEditando(null); loadPackages(); return { ok: true }; }
            const data = await res.json().catch(() => ({}));
            const msg = data.detail || ERRORES_RED.generico;
            setAlert({ isOpen: true, type: 'error', title: 'Error', message: msg });
            return { error: msg };
        } catch { setAlert({ isOpen: true, type: 'error', title: 'No se pudo guardar', message: ERRORES_RED.sinConexion }); return { error: ERRORES_RED.sinConexion }; } finally { setSavingPackage(prev => ({ ...prev, [pkg.id]: false })); }
    };

    if (loading) {
        return (
            <div className="w-full pb-10">
                <SkeletonSection rows={4} />
            </div>
        );
    }

    return (
        <div className="space-y-6 md:space-y-10 w-full pb-10">
{/* Edición de paquete en modal: no reflowa el grid. */}
{editando && (
    <PackageEditModal
        pkg={editando}
        onClose={() => setEditando(null)}
        onSave={handleSavePackage}
        guardando={!!savingPackage[editando.id]}
    />
)}

            <AlertModal isOpen={alert.isOpen} onClose={() => setAlert({ ...alert, isOpen: false })} title={alert.title} message={alert.message} type={alert.type} />

            <OtpPrompt
                abierto={Boolean(otpPendiente)}
                titulo={otpPendiente?.tipo === 'cost'
                    ? `Cambiar el costo de ${PRICE_LABELS[otpPendiente.optionId]?.label || otpPendiente.optionId}`
                    : `Guardar el paquete ${otpPendiente?.pkg?.name || ''}`}
                detalle="Los precios determinan cuántos créditos se cobran o acreditan. Confirma con tu código de autenticación."
                onCancelar={() => {
                    const pkgPendiente = otpPendiente?.tipo === 'package' ? otpPendiente.pkg : null;
                    setOtpPendiente(null);
                    loadCosts();
                    if (pkgPendiente) setEditando(pkgPendiente);
                }}
                onVerificar={async (codigo) => {
                    if (!otpPendiente) return { error: 'Operación cancelada.' };
                    if (otpPendiente.tipo === 'cost') return await handleSaveCost(otpPendiente.optionId, codigo);
                    return await handleSavePackage(otpPendiente.pkg, codigo);
                }}
            />

            {/* Credit Packages Section */}
            <section>
                <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-3 md:gap-4 mb-4 md:mb-6">
                    <div>
                        <h2 className="text-[20px] font-medium tracking-[-0.02em] text-slate-900 dark:text-white">Paquetes Comerciales</h2>
                        <p className="text-slate-500 dark:text-slate-400 mt-1 text-xs md:text-sm font-medium">Define los precios y beneficios de cada nivel de suscripción.</p>
                    </div>
                </div>

                <div className="space-y-6 md:space-y-8">
                    {/* Sección: Paquetes de Créditos */}
                    <div>
                        <div className="flex items-center gap-2 mb-3 md:mb-4">
                            <span className="material-icons-round text-[14px] text-slate-400">monetization_on</span>
                            <h3 className="text-[11px] font-medium text-slate-500 dark:text-slate-400">Paquetes de créditos</h3>
                        </div>
                        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                            <AnimatePresence>
                                {packages.filter(p => !p.unlimited_days).length === 0 && (
                                <p className="col-span-full rounded-xl border border-dashed border-slate-200 px-4 py-6 text-[12px] text-slate-500 dark:border-slate-700 dark:text-slate-400">No hay paquetes de créditos.</p>
                            )}
                            {packages.filter(p => !p.unlimited_days).map((pkg, i) => (
                                    <PackageCard key={pkg.id} pkg={pkg} index={i} onOpenEdit={setEditando} />
                                ))}
                            </AnimatePresence>
                        </div>
                    </div>

                    {/* Sección: Planes Ilimitados */}
                    <div>
                        <div className="flex items-center gap-2 mb-3 md:mb-4">
                            <span className="material-icons-round text-[14px] text-slate-400">all_inclusive</span>
                            <h3 className="text-[11px] font-medium text-slate-500 dark:text-slate-400">Planes ilimitados</h3>
                        </div>
                        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                            <AnimatePresence>
                                {packages.filter(p => p.unlimited_days > 0).length === 0 && (
                                <p className="col-span-full rounded-xl border border-dashed border-slate-200 px-4 py-6 text-[12px] text-slate-500 dark:border-slate-700 dark:text-slate-400">No hay planes ilimitados.</p>
                            )}
                            {packages.filter(p => p.unlimited_days > 0).map((pkg, i) => (
                                    <PackageCard key={pkg.id} pkg={pkg} index={i} onOpenEdit={setEditando} />
                                ))}
                            </AnimatePresence>
                        </div>
                    </div>
                </div>
            </section>

            <hr className="border-slate-100 dark:border-slate-800" />

            {/* Query Costs Section */}
            <section>
                <div className="mb-6 md:mb-8">
                    <h2 className="text-[20px] font-medium tracking-[-0.02em] text-slate-900 dark:text-white">Tarifario de Consultas</h2>
                    <p className="text-slate-500 dark:text-slate-400 mt-1 text-xs md:text-sm font-medium">Establece cuántos créditos consume cada herramienta del bot.</p>
                </div>

                {/* Tarifario: una tabla por categoría. Antes cada fila era un
                    flex con avatar circular, código y caja de número, que en
                    móvil truncaba los nombres. Ahora es una lista densa con el
                    contador a la derecha y alineado con tabular-nums. */}
                <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
                    {CATEGORIES.map(cat => {
                        const items = Object.entries(PRICE_LABELS).filter(([, v]) => v.cat === cat);
                        if (items.length === 0) return null;
                        return (
                            <div key={cat} className="overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
                                <div className="flex items-center gap-2 border-b border-slate-100 px-4 py-2.5 dark:border-slate-700">
                                    <span className={`material-icons-round text-[18px] ${CAT_COLORS[cat]}`}>{CAT_ICONS[cat]}</span>
                                    <h3 className="text-sm font-bold text-slate-900 dark:text-white">{cat}</h3>
                                    <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold text-slate-500 dark:bg-slate-700 dark:text-slate-300">
                                        {items.length}
                                    </span>
                                </div>
                                <div className="divide-y divide-slate-100 dark:divide-slate-700">
                                    {items.map(([id, meta]) => (
                                        <div key={id} className="flex items-center justify-between gap-3 px-4 py-2.5">
                                            <div className="min-w-0 flex-1">
                                                <p className="truncate text-xs font-semibold text-slate-800 dark:text-slate-100">
                                                    {meta.label}
                                                </p>
                                                <p className="truncate font-mono text-[10px] text-slate-400">{id}</p>
                                            </div>

                                            <div className="flex shrink-0 items-center gap-2">
                                                <div className="flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 focus-within:border-slate-300 dark:border-slate-700">
                                                    <input
                                                        type="number"
                                                        min="0"
                                                        max="99"
                                                        aria-label={`Créditos de ${meta.label}`}
                                                        value={costs[id]?.cost ?? ''}
                                                        onChange={e => handleCostChange(id, e.target.value)}
                                                        onBlur={() => handleSaveCost(id)}
                                                        className="w-8 bg-transparent text-center text-sm font-bold text-slate-900 outline-none tabular-nums dark:text-white"
                                                    />
                                                    <span className="text-[10px] font-bold text-slate-400">CR</span>
                                                </div>
                                                {savingCost[id] && (
                                                    <span className="material-icons-round animate-spin text-[16px] text-slate-900 dark:text-white">refresh</span>
                                                )}
                                            </div>
                                        </div>
                                    ))}
                                </div>
                            </div>
                        );
                    })}
                </div>
            </section>
        </div>
    );
}
