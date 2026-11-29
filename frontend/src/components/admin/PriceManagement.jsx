import SkeletonSection from './Skeleton';
import { useState, useEffect, useCallback } from 'react';
import AlertModal from '../AlertModal';
import { motion, AnimatePresence } from 'framer-motion';
import { getApiUrl } from '../../utils/api';
import { ERRORES_RED } from '../../utils/mensajes';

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
    daily_reward: { label: 'Créditos Gratuitos Diarios',cat: 'Sistema', icon: 'card_giftcard' },
};

const CAT_COLORS = { 
    RENIEC: 'text-primary', 
    Familiares: 'text-emerald-600', 
    Teléfonos: 'text-indigo-600', 
    Denuncias: 'text-rose-600',
    Vehículos: 'text-sky-600',
    Facial: 'text-purple-600',
    Certificados: 'text-amber-600',
    Sistema: 'text-pink-600'
};
const CAT_BG = { 
    RENIEC: 'bg-primary/10 dark:bg-primary-dark/15', 
    Familiares: 'bg-emerald-50 dark:bg-emerald-900/20', 
    Teléfonos: 'bg-indigo-50 dark:bg-indigo-900/20', 
    Denuncias: 'bg-rose-50 dark:bg-rose-900/20',
    Vehículos: 'bg-sky-50 dark:bg-sky-900/20',
    Facial: 'bg-purple-50 dark:bg-purple-900/20',
    Certificados: 'bg-amber-50 dark:bg-amber-900/20',
    Sistema: 'bg-pink-50 dark:bg-pink-900/20'
};
const CAT_ICONS = { 
    RENIEC: 'badge', 
    Familiares: 'group', 
    Teléfonos: 'sensors', 
    Denuncias: 'local_police',
    Vehículos: 'directions_car',
    Facial: 'portrait',
    Certificados: 'description',
    Sistema: 'settings_applications'
};
const CATEGORIES = ['Sistema', 'RENIEC', 'Familiares', 'Teléfonos', 'Denuncias', 'Vehículos', 'Facial', 'Certificados'];

/**
 * Tarjeta de un paquete de créditos.
 *
 * Rediseño: antes cada tarjeta tenía cabecera + 4 campos apilados +
 * botón destacado, ocupando ~340 px de alto en móvil. Ahora el resumen
 * (nombre, precio, créditos) va arriba y el resto se despliega con
 * "Editar", así se ven 6 tarjetas donde antes cabían 2.
 */
const PackageCard = ({ pkg, index, onChange, onSave, onDelete }) => {
    const [editando, setEditando] = useState(false);

    const campo = 'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-900 outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/15 dark:border-slate-700 dark:bg-slate-900 dark:text-white';

    return (
        <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: index * 0.04 }}
            className={`flex flex-col rounded-2xl border bg-white transition-shadow hover:shadow-md dark:bg-slate-800 ${
                pkg.is_active
                    ? 'border-slate-200 dark:border-slate-700'
                    : 'border-dashed border-slate-300 opacity-70 dark:border-slate-600'
            }`}
        >
            {/* ── Resumen ─────────────────────────────────────────────── */}
            <div className="flex items-start gap-3 p-4">
                <div className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ${
                    pkg.is_premium
                        ? 'bg-amber-100 text-amber-600 dark:bg-amber-900/30 dark:text-amber-400'
                        : 'bg-primary/10 text-primary dark:bg-primary-dark/15 dark:text-primary-dark'
                }`}>
                    <span className="material-icons-round text-[22px]">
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
                        <button
                            onClick={() => { onChange(pkg.id, 'is_active', !pkg.is_active); onSave({ ...pkg, is_active: !pkg.is_active }); }}
                            role="switch"
                            aria-checked={pkg.is_active}
                            aria-label={pkg.is_active ? 'Pausar paquete' : 'Activar paquete'}
                            className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors ${
                                pkg.is_active ? 'bg-emerald-500' : 'bg-slate-300 dark:bg-slate-600'
                            }`}
                        >
                            <span className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${
                                pkg.is_active ? 'translate-x-6' : 'translate-x-1'
                            }`} />
                        </button>
                    </div>

                    <div className="mt-2 flex flex-wrap items-baseline gap-x-2 gap-y-1">
                        <span className="text-xl font-black leading-none text-slate-900 dark:text-white">
                            S/ {parseFloat(pkg.price_soles || 0).toFixed(2)}
                        </span>
                        <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                            {pkg.unlimited_days
                                ? `${pkg.unlimited_days} días ilimitados`
                                : `${pkg.credits} créditos`}
                        </span>
                    </div>
                </div>
            </div>

            {/* ── Badges ──────────────────────────────────────────────── */}
            <div className="flex flex-wrap gap-1.5 px-4 pb-3">
                {pkg.is_premium && (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-700 dark:bg-amber-900/30 dark:text-amber-400">
                        Destacado
                    </span>
                )}
                {pkg.unlimited_days ? (
                    <span className="rounded-full bg-sky-100 px-2 py-0.5 text-[10px] font-bold text-sky-700 dark:bg-sky-900/30 dark:text-sky-400">
                        Ilimitado
                    </span>
                ) : (
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-600 dark:bg-slate-700 dark:text-slate-300">
                        Créditos
                    </span>
                )}
                {!pkg.is_active && (
                    <span className="rounded-full bg-red-100 px-2 py-0.5 text-[10px] font-bold text-red-700 dark:bg-red-900/30 dark:text-red-400">
                        Pausado
                    </span>
                )}
            </div>

            {/* ── Acciones ────────────────────────────────────────────── */}
            <div className="mt-auto flex gap-2 border-t border-slate-100 px-4 py-3 dark:border-slate-700">
                <button
                    onClick={() => setEditando((v) => !v)}
                    className="flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-bold text-slate-700 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-700"
                >
                    <span className="material-icons-round text-[16px]">{editando ? 'expand_less' : 'edit'}</span>
                    {editando ? 'Cerrar' : 'Editar'}
                </button>
                <button
                    onClick={() => { onChange(pkg.id, 'is_premium', !pkg.is_premium); onSave({ ...pkg, is_premium: !pkg.is_premium }); }}
                    aria-label={pkg.is_premium ? 'Quitar destacado' : 'Marcar como destacado'}
                    className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border transition-colors ${
                        pkg.is_premium
                            ? 'border-amber-300 bg-amber-50 text-amber-600 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-400'
                            : 'border-slate-200 text-slate-400 hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-700'
                    }`}
                >
                    <span className="material-icons-round text-[18px]">{pkg.is_premium ? 'star' : 'star_outline'}</span>
                </button>
                {onDelete && (
                    <button
                        onClick={() => onDelete(pkg)}
                        aria-label="Eliminar paquete"
                        className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-200 text-slate-400 transition-colors hover:border-red-300 hover:bg-red-50 hover:text-red-600 dark:border-slate-700 dark:hover:bg-red-900/20"
                    >
                        <span className="material-icons-round text-[18px]">delete_outline</span>
                    </button>
                )}
            </div>

            {/* ── Edición (se despliega) ──────────────────────────────── */}
            <AnimatePresence initial={false}>
                {editando && (
                    <motion.div
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: 'auto', opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.2 }}
                        className="overflow-hidden border-t border-slate-100 dark:border-slate-700"
                    >
                        <div className="grid grid-cols-2 gap-3 p-4">
                            <label className="col-span-2 block">
                                <span className="mb-1 block text-[11px] font-semibold text-slate-500 dark:text-slate-400">Nombre comercial</span>
                                <input
                                    type="text"
                                    value={pkg.name}
                                    onChange={(e) => onChange(pkg.id, 'name', e.target.value)}
                                    onBlur={() => onSave(pkg)}
                                    className={campo}
                                />
                            </label>

                            <label className="block">
                                <span className="mb-1 block text-[11px] font-semibold text-slate-500 dark:text-slate-400">Precio (S/)</span>
                                <input
                                    type="number"
                                    step="0.5"
                                    min="0"
                                    value={pkg.price_soles}
                                    onChange={(e) => onChange(pkg.id, 'price_soles', e.target.value)}
                                    onBlur={() => onSave(pkg)}
                                    className={campo}
                                />
                            </label>

                            <label className="block">
                                <span className="mb-1 block text-[11px] font-semibold text-slate-500 dark:text-slate-400">Créditos</span>
                                <input
                                    type="number"
                                    min="0"
                                    value={pkg.credits}
                                    onChange={(e) => onChange(pkg.id, 'credits', e.target.value)}
                                    onBlur={() => onSave(pkg)}
                                    className={campo}
                                />
                            </label>

                            <label className="col-span-2 block">
                                <span className="mb-1 block text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                                    Días ilimitados <span className="font-normal text-slate-400">(0 = no aplica)</span>
                                </span>
                                <input
                                    type="number"
                                    min="0"
                                    value={pkg.unlimited_days || ''}
                                    placeholder="Sin límite de días"
                                    onChange={(e) => onChange(pkg.id, 'unlimited_days', e.target.value)}
                                    onBlur={() => onSave(pkg)}
                                    className={campo}
                                />
                            </label>
                        </div>
                    </motion.div>
                )}
            </AnimatePresence>
        </motion.div>
    );
};

export default function PriceManagement() {
    const [costs, setCosts] = useState({});
        
    const [savingCost, setSavingCost] = useState({});
    const [packages, setPackages] = useState([]);
    const [savingPackage, setSavingPackage] = useState({});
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
    const handlePackageChange = (id, field, value) => setPackages(prev => prev.map(p => p.id === id ? { ...p, [field]: value } : p));

    const handleSaveCost = async (optionId) => {
        setSavingCost(prev => ({ ...prev, [optionId]: true }));
        const token = localStorage.getItem('token');
        try {
            const res = await fetch(getApiUrl(`/api/admin/credits/costs/${optionId}`), {
                method: 'PUT',
                headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' },
                body: JSON.stringify({ cost: costs[optionId]?.cost ?? 1 })
            });
            if (res.ok) setAlert({ isOpen: true, type: 'success', title: 'Precio Actualizado', message: `El costo de "${PRICE_LABELS[optionId]?.label || optionId}" ahora es ${costs[optionId]?.cost} cr.` });
            else setAlert({ isOpen: true, type: 'error', title: 'Error', message: ERRORES_RED.generico });
        } catch { setAlert({ isOpen: true, type: 'error', title: 'No se pudo guardar', message: ERRORES_RED.sinConexion }); } finally { setSavingCost(prev => ({ ...prev, [optionId]: false })); }
    };

    const handleSavePackage = async (pkg) => {
        setSavingPackage(prev => ({ ...prev, [pkg.id]: true }));
        const token = localStorage.getItem('token');
        try {
            const res = await fetch(getApiUrl(`/api/admin/credit-packages/${pkg.id}`), {
                method: 'PUT',
                headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: pkg.name, price_soles: Number(pkg.price_soles), credits: Number(pkg.credits), is_premium: Boolean(pkg.is_premium), is_active: Boolean(pkg.is_active), unlimited_days: pkg.unlimited_days ? Number(pkg.unlimited_days) : null })
            });
            if (res.ok) { setAlert({ isOpen: true, type: 'success', title: 'Paquete Guardado', message: `El plan "${pkg.name}" se actualizó correctamente.` }); loadPackages(); }
            else setAlert({ isOpen: true, type: 'error', title: 'Error', message: ERRORES_RED.generico });
        } catch { setAlert({ isOpen: true, type: 'error', title: 'No se pudo guardar', message: ERRORES_RED.sinConexion }); } finally { setSavingPackage(prev => ({ ...prev, [pkg.id]: false })); }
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
            <AlertModal isOpen={alert.isOpen} onClose={() => setAlert({ ...alert, isOpen: false })} title={alert.title} message={alert.message} type={alert.type} />

            {/* Credit Packages Section */}
            <section>
                <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-3 md:gap-4 mb-4 md:mb-6">
                    <div>
                        <h2 className="text-lg md:text-2xl font-black text-primary dark:text-primary-dark">Paquetes Comerciales</h2>
                        <p className="text-slate-500 dark:text-slate-400 mt-1 text-xs md:text-sm font-medium">Define los precios y beneficios de cada nivel de suscripción.</p>
                    </div>
                </div>

                <div className="space-y-6 md:space-y-8">
                    {/* Sección: Paquetes de Créditos */}
                    <div>
                        <div className="flex items-center gap-2 mb-3 md:mb-4">
                            <span className="material-icons-round text-violet-500 text-sm">monetization_on</span>
                            <h3 className="text-[9px] md:text-[10px] font-black text-slate-400 ">Paquetes de Créditos</h3>
                        </div>
                        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                            <AnimatePresence>
                                {packages.filter(p => !p.unlimited_days).map((pkg, i) => (
                                    <PackageCard key={pkg.id} pkg={pkg} index={i} 
                                        onChange={handlePackageChange} onSave={handleSavePackage} 
                                        isSaving={savingPackage[pkg.id]} />
                                ))}
                            </AnimatePresence>
                        </div>
                    </div>

                    {/* Sección: Planes Ilimitados */}
                    <div>
                        <div className="flex items-center gap-2 mb-3 md:mb-4">
                            <span className="material-icons-round text-amber-500 text-sm">all_inclusive</span>
                            <h3 className="text-[9px] md:text-[10px] font-black text-slate-400 ">Planes Ilimitados</h3>
                        </div>
                        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                            <AnimatePresence>
                                {packages.filter(p => p.unlimited_days > 0).map((pkg, i) => (
                                    <PackageCard key={pkg.id} pkg={pkg} index={i} 
                                        onChange={handlePackageChange} onSave={handleSavePackage} 
                                        isSaving={savingPackage[pkg.id]} />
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
                    <h2 className="text-lg md:text-2xl font-black text-primary dark:text-primary-dark">Tarifario de Consultas</h2>
                    <p className="text-slate-500 dark:text-slate-400 mt-1 text-xs md:text-sm font-medium">Establece cuántos créditos consume cada herramienta del bot.</p>
                </div>

                <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 md:gap-6">
                    {CATEGORIES.map(cat => (
                        <div key={cat} className="bg-white dark:bg-slate-800 rounded-2xl md:rounded-3xl border-2 border-slate-100 dark:border-slate-800 overflow-hidden shadow-sm">
                            <div className={`px-4 md:px-6 py-3 md:py-4 flex items-center gap-2.5 md:gap-3 border-b border-slate-50 dark:border-slate-700/50 ${CAT_BG[cat]}`}>
                                <div className={`w-9 h-9 md:w-10 md:h-10 rounded-lg md:rounded-xl flex items-center justify-center ${CAT_BG[cat]} border-2 border-white dark:border-slate-800 shadow-sm`}>
                                    <span className={`material-icons-round text-lg md:text-xl ${CAT_COLORS[cat]}`}>{CAT_ICONS[cat]}</span>
                                </div>
                                <h3 className={`font-black text-xs md:text-sm ${CAT_COLORS[cat]}`}>{cat}</h3>
                            </div>
                            <div className="divide-y divide-slate-50 dark:divide-slate-700/50">
                                {Object.entries(PRICE_LABELS).filter(([, v]) => v.cat === cat).map(([id, meta]) => (
                                    <div key={id} className="flex flex-row items-center justify-between px-3 md:px-6 py-3 md:py-4 gap-2 md:gap-4 hover:bg-slate-50/50 dark:hover:bg-slate-800/40 transition-colors group">
                                        <div className="flex items-center gap-3 md:gap-4 flex-1 min-w-0">
                                            <div className="w-9 h-9 md:w-10 md:h-10 rounded-full bg-slate-50 dark:bg-slate-900 flex items-center justify-center shrink-0 border-2 border-transparent group-hover:border-slate-100 dark:group-hover:border-slate-700 transition">
                                                <span className={`material-icons-round text-base md:text-lg ${CAT_COLORS[cat]} opacity-70 group-hover:opacity-100`}>{meta.icon}</span>
                                            </div>
                                            <div className="min-w-0 flex-1">
                                                <p className="font-bold text-slate-900 dark:text-white text-xs md:text-sm tracking-tight truncate">{meta.label}</p>
                                                <p className="text-[9px] md:text-[10px] text-slate-400 font-mono mt-0.5 truncate">{id}</p>
                                            </div>
                                        </div>
                                        <div className="flex items-center gap-1.5 md:gap-3 shrink-0">
                                            <div className="relative flex items-center bg-slate-50 dark:bg-slate-900 border-2 border-slate-100 dark:border-slate-700 rounded-xl md:rounded-2xl px-3 md:px-4 py-1.5 md:py-2 focus-within:border-primary transition">
                                                <input type="number" min="0" max="99" value={costs[id]?.cost ?? ''} onChange={e => handleCostChange(id, e.target.value)} onBlur={() => handleSaveCost(id)}
                                                    className="w-7 md:w-8 text-center font-black text-slate-900 dark:text-white bg-transparent outline-none text-xs md:text-sm" />
                                                <span className="text-[9px] md:text-[10px] font-black text-slate-400 ml-1 tracking-tighter">CR.</span>
                                            </div>
                                            {savingCost[id] && (
                                                <div className="w-10 h-9 md:w-12 md:h-10 flex items-center justify-center">
                                                    <span className="material-icons-round animate-spin text-primary">refresh</span>
                                                </div>
                                            )}
                                        </div>
                                    </div>
                                ))}
                            </div>
                        </div>
                    ))}
                </div>
            </section>
        </div>
    );
}
