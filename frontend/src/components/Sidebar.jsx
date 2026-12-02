import { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence } from 'framer-motion';
import { useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/settingsContextValue';

// ─── Countdown Timer ─────────────────────────────────────────────────────────
const CountdownTimer = ({ lastSearch }) => {
    const [timeLeft, setTimeLeft] = useState(null);

    useEffect(() => {
        if (!lastSearch) {
            const resetTimer = setTimeout(() => setTimeLeft(null), 0);
            return () => clearTimeout(resetTimer);
        }

        const calculate = () => {
            try {
                const safeStr = typeof lastSearch === 'string' ? lastSearch.replace(' ', 'T') : lastSearch;
                const lastDate = new Date(safeStr);
                if (isNaN(lastDate.getTime())) { setTimeLeft(null); return; }

                const diff = new Date(lastDate.getTime() + 24 * 60 * 60 * 1000) - new Date();
                if (diff > 0) {
                    const h = Math.floor(diff / 3600000).toString().padStart(2, '0');
                    const m = Math.floor((diff % 3600000) / 60000).toString().padStart(2, '0');
                    const s = Math.floor((diff % 60000) / 1000).toString().padStart(2, '0');
                    setTimeLeft(`${h}:${m}:${s}`);
                } else {
                    setTimeLeft(null);
                }
            } catch { setTimeLeft(null); }
        };

        calculate();
        const timer = setInterval(calculate, 1000);
        return () => clearInterval(timer);
    }, [lastSearch]);

    if (!timeLeft) return <span className="text-emerald-600 dark:text-emerald-400 font-semibold">Disponible</span>;
    return (
        <span className="flex flex-col">
            <span className="text-xs text-slate-400 uppercase tracking-wider">Próximo crédito</span>
            <span className="text-red-500 dark:text-red-400 font-mono text-sm font-bold">{timeLeft}</span>
        </span>
    );
};

// ─── MenuItem ─────────────────────────────────────────────────────────────────
function MenuItem({ icon, label, active, onClick, isNew, disabled }) {
    // Si la función está desactivada desde el panel admin, no se muestra: antes
    // aparecía igual con opacidad baja y un candado, así que el usuario veía
    // opciones que no podía usar (y en móvil no se distinguían hasta tocarlas).
    if (disabled) return null;

    return (
        <button
            onClick={onClick}
            aria-current={active ? 'page' : undefined}
            className={`
                group relative w-full min-h-[46px] flex items-center gap-3 px-3 py-2.5 rounded-xl
                text-sm font-semibold transition-colors duration-150 focus-ring
                ${active
                    ? 'bg-primary text-white shadow-sm'
                    : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 hover:text-slate-900 dark:hover:bg-slate-800 dark:hover:text-white'
                }
            `}
        >
            {/* Barra lateral del activo: refuerza la selección sin depender solo del color */}
            {active && (
                <span
                    aria-hidden="true"
                    className="absolute left-0 top-1/2 h-5 w-0.5 -translate-y-1/2 rounded-r-full bg-white/70"
                />
            )}

            {/* El icono en una caja suave: da más presencia que el glifo suelto */}
            <span
                className={`
                    flex size-8 shrink-0 items-center justify-center rounded-lg transition-colors
                    ${active
                        ? 'bg-white/15 text-white'
                        : 'bg-slate-100 text-slate-500 group-hover:bg-white group-hover:text-primary dark:bg-slate-800 dark:text-slate-400 dark:group-hover:bg-slate-700 dark:group-hover:text-white'
                    }
                `}
            >
                <span className="material-icons-round text-[18px]" aria-hidden="true">{icon}</span>
            </span>

            <span className="min-w-0 flex-1 truncate text-left">{label}</span>

            {isNew && (
                <span
                    className={`shrink-0 rounded-full px-1.5 py-0.5 text-[9px] font-black uppercase tracking-wide ${
                        active
                            ? 'bg-white/20 text-white'
                            : 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300'
                    }`}
                >
                    Nuevo
                </span>
            )}
        </button>
    );
}

// ─── Sidebar ─────────────────────────────────────────────────────────────────
export default function Sidebar({ isOpen, onClose, onNav }) {
    const { user, logout, openLoginModal } = useAuth();
    const { isFeatureEnabled } = useSettings();
    const location = useLocation();
    const path = location.pathname;
    const [menuMode, setMenuMode] = useState('main');

    useEffect(() => {
        if (!isOpen) setTimeout(() => setMenuMode('main'), 250);
    }, [isOpen]);

    const handleNavClick = (target) => { onNav(target); onClose(); };

    const sidebarVariants = {
        closed: { x: '-100%', opacity: 0 },
        open: {
            x: 0,
            opacity: 1,
            transition: { type: 'tween', duration: 0.22, ease: [0.4, 0, 0.2, 1] }
        }
    };

    const contentVariants = {
        hidden:  { opacity: 0, x: -12 },
        visible: { opacity: 1, x: 0, transition: { duration: 0.15 } }
    };

    return createPortal(
        <AnimatePresence>
            {isOpen && (
                <>
                    {/* Backdrop */}
                    <motion.div
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        exit={{ opacity: 0 }}
                        transition={{ duration: 0.2 }}
                        onClick={onClose}
                        className="hidden md:block fixed inset-0 bg-black/40 backdrop-blur-sm z-[60]"
                    />

                    {/* Panel */}
                    <motion.div
                        initial="closed"
                        animate="open"
                        exit="closed"
                        variants={sidebarVariants}
                        className="hidden md:flex fixed top-0 left-0 h-full w-80 bg-white dark:bg-slate-900 border-r border-slate-200 dark:border-slate-800 shadow-xl z-[70] flex-col overflow-hidden"
                    >
                        {/* Header */}
                        <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between bg-slate-50/60 dark:bg-slate-800/40 shrink-0">
                            {user ? (
                                <div className="flex items-center gap-3 min-w-0">
                                    <div className="w-9 h-9 rounded-full bg-blue-100 dark:bg-blue-900/40 flex items-center justify-center text-blue-600 dark:text-blue-400 font-bold text-base shrink-0 overflow-hidden">
                                        {user.avatar_url
                                            ? <img src={user.avatar_url} alt="Avatar" className="w-full h-full object-cover" />
                                            : (user.full_name?.charAt(0).toUpperCase() || 'U')
                                        }
                                    </div>
                                    <div className="min-w-0">
                                        <p className="font-bold text-slate-900 dark:text-white text-sm truncate max-w-[160px]">{user.full_name}</p>
                                        <p className="text-xs text-slate-500 dark:text-slate-400 truncate max-w-[160px]">{user.email}</p>
                                    </div>
                                </div>
                            ) : (
                                <span className="font-bold text-slate-800 dark:text-white">Menú</span>
                            )}
                            <button
                                onClick={onClose}
                                aria-label="Cerrar menú"
                                className="min-w-[44px] min-h-[44px] flex items-center justify-center shrink-0 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-200 dark:hover:bg-slate-700 transition-colors duration-150 focus-ring"
                            >
                                <span className="material-icons-round text-xl">close</span>
                            </button>
                        </div>

                        {/* Scrollable Content */}
                        <div className="flex-1 overflow-y-auto p-3">
                            <AnimatePresence mode="wait">
                                {menuMode === 'main' ? (
                                    <motion.div key="main" initial="hidden" animate="visible" exit="hidden" variants={contentVariants} className="space-y-4">

                                        {/* Saldo: tarjeta compacta con el número en grande */}
                                        {user && (
                                            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-800/60">
                                                <div className="flex items-center justify-between gap-2">
                                                    <div className="min-w-0">
                                                        <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                                                            {user.is_premium ? 'Plan Premium' : 'Tu saldo'}
                                                        </p>
                                                        <p className="mt-0.5 text-lg font-bold leading-none text-slate-900 tabular-nums dark:text-white">
                                                            {user.is_premium
                                                                ? '∞'
                                                                : (user.credits ?? 0)}
                                                            {!user.is_premium && (
                                                                <span className="ml-1 text-xs font-semibold text-slate-500 dark:text-slate-400">
                                                                    crédito{(user.credits ?? 0) === 1 ? '' : 's'}
                                                                </span>
                                                            )}
                                                        </p>
                                                    </div>
                                                    <button
                                                        onClick={() => handleNavClick('shop')}
                                                        aria-label="Comprar créditos"
                                                        className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary text-white transition-colors hover:bg-primary-hover"
                                                    >
                                                        <span className="material-icons-round text-[18px]">add</span>
                                                    </button>
                                                </div>
                                                {!user.is_premium && (user.credits ?? 0) === 0 && (
                                                    <div className="mt-2 border-t border-slate-200 pt-2 text-[11px] text-slate-500 dark:border-slate-700 dark:text-slate-400">
                                                        <CountdownTimer lastSearch={user.last_premium_search} />
                                                    </div>
                                                )}
                                            </div>
                                        )}

                                        {/* Servicios */}
                                        <div>
                                            <p className="px-3 text-xs font-bold text-slate-400 dark:text-slate-500 uppercase tracking-widest mb-1.5">Servicios</p>
                                            <div className="space-y-0.5">
                                                <MenuItem icon="face" label="Búsqueda Facial" active={path === '/facial'} disabled={!isFeatureEnabled('feature_facial')} onClick={() => handleNavClick('facial')} isNew={true} />
                                                <MenuItem icon="home" label="Reniec" active={path === '/'} onClick={() => handleNavClick('home')} />
                                                <MenuItem icon="manage_search" label="Info Global" active={path === '/infoglobal'} disabled={!isFeatureEnabled('feature_infoglobal')} onClick={() => handleNavClick('infoglobal')} isNew={true} />
                                                <MenuItem icon="badge" label="Generador Reniec" active={path === '/generador'} disabled={!isFeatureEnabled('feature_generador')} onClick={() => handleNavClick('generator')} />
                                                <MenuItem icon="family_restroom" label="Familiares" active={path === '/familiares'} disabled={!isFeatureEnabled('feature_familiares')} onClick={() => handleNavClick('familiares')} />
                                                <MenuItem icon="phone_android" label="Teléfono" active={path === '/telefono'} disabled={!isFeatureEnabled('feature_telefono')} onClick={() => handleNavClick('telefono')} />
                                                <MenuItem icon="gavel" label="Delitos" active={path === '/delitos'} disabled={!isFeatureEnabled('feature_delitos')} onClick={() => handleNavClick('delitos')} isNew={true} />
                                                <MenuItem icon="balance" label="Fiscalía" active={path === '/fiscalia'} disabled={!isFeatureEnabled('feature_fiscalia')} onClick={() => handleNavClick('fiscalia')} isNew={true} />
                                                <MenuItem icon="policy" label="Antecedentes" active={path === '/policiales'} disabled={!isFeatureEnabled('feature_policiales')} onClick={() => handleNavClick('policiales')} />
                                                <MenuItem icon="description" label="Actas" active={path === '/actas'} disabled={!isFeatureEnabled('feature_actas')} onClick={() => handleNavClick('actas')} isNew={true} />
                                                <MenuItem icon="medication" label="Recetas" active={path === '/recetas'} disabled={!isFeatureEnabled('feature_recetas')} onClick={() => handleNavClick('recetas')} isNew={true} />
                                                <MenuItem icon="home_work" label="Propiedades" active={path === '/propiedades'} disabled={!isFeatureEnabled('feature_propiedades')} onClick={() => handleNavClick('propiedades')} isNew={true} />
                                                <MenuItem icon="receipt_long" label="SUNAT" active={path === '/sunat'} disabled={!isFeatureEnabled('feature_sunat')} onClick={() => handleNavClick('sunat')} isNew={true} />
                                                <MenuItem icon="payments" label="Pagos reales" active={path === '/pagos-reales'} disabled={!isFeatureEnabled('feature_pagos_reales')} onClick={() => handleNavClick('pagos-reales')} isNew={true} />
                    <MenuItem icon="flag" label="Venezolanos" active={path === '/venezolanos'} disabled={!isFeatureEnabled('feature_venezolanos')} onClick={() => handleNavClick('venezolanos')} isNew={true} />
                    <MenuItem icon="school" label="Estudios" active={path === '/estudios'} disabled={!isFeatureEnabled('feature_estudios')} onClick={() => handleNavClick('estudios')} isNew={true} />
                    <MenuItem icon="receipt_long" label="Gastos" active={path === '/gastos'} disabled={!isFeatureEnabled('feature_gastos')} onClick={() => handleNavClick('gastos')} isNew={true} />
                    <MenuItem icon="medical_services" label="Descansos" active={path === '/descansos'} disabled={!isFeatureEnabled('feature_descansos')} onClick={() => handleNavClick('descansos')} isNew={true} />
                                                <MenuItem icon="directions_car" label="Vehículos" active={path === '/vehiculos'} disabled={!isFeatureEnabled('feature_vehiculos')} onClick={() => handleNavClick('vehiculos')} isNew={true} />
                                            </div>
                                        </div>

                                        {/* Mi Cuenta */}
                                        {user && (
                                            <div>
                                                <p className="px-3 text-xs font-bold text-slate-400 dark:text-slate-500 uppercase tracking-widest mb-1.5">Mi Cuenta</p>
                                                <div className="space-y-0.5">
                                                    <MenuItem icon="history" label="Historial de Búsquedas" active={path === '/historial'} onClick={() => handleNavClick('history')} />
                                                    <MenuItem icon="shopping_cart" label="Comprar Créditos" active={path === '/tienda'} onClick={() => handleNavClick('shop')} />
                                                    <MenuItem icon="redeem" label="Ganar Créditos" active={path === '/creditos'} onClick={() => handleNavClick('creditos')} />
                                                </div>
                                            </div>
                                        )}

                                        {/* Admin */}
                                        {user?.role === 'admin' && (
                                            <div>
                                                <p className="px-3 text-xs font-bold text-slate-400 dark:text-slate-500 uppercase tracking-widest mb-1.5">Administración</p>
                                                <button
                                                    onClick={() => setMenuMode('admin')}
                                                    className="w-full min-h-[44px] flex items-center justify-between px-3 py-2.5 rounded-xl bg-blue-50 dark:bg-blue-900/20 text-blue-600 dark:text-blue-400 text-sm font-medium hover:bg-blue-100 dark:hover:bg-blue-900/40 transition-colors duration-150 focus-ring"
                                                >
                                                    <div className="flex items-center gap-3">
                                                        <span className="material-icons-round text-[20px]">admin_panel_settings</span>
                                                        Panel Admin
                                                    </div>
                                                    <span className="material-icons-round text-[18px] opacity-60">chevron_right</span>
                                                </button>
                                            </div>
                                        )}

                                        {/* Auth Actions */}
                                        {user ? (
                                            <div className="pt-1">
                                                <div className="h-px bg-slate-100 dark:bg-slate-800 mb-3" />
                                                <button
                                                    onClick={() => { logout(); onClose(); }}
                                                    className="w-full min-h-[44px] flex items-center gap-3 px-3 py-2.5 rounded-xl text-red-500 hover:bg-red-50 dark:hover:bg-red-900/10 transition-colors duration-150 text-sm font-medium focus-ring"
                                                >
                                                    <span className="material-icons-round text-[20px]">logout</span>
                                                    Cerrar Sesión
                                                </button>
                                            </div>
                                        ) : (
                                            <div className="pt-1">
                                                <div className="h-px bg-slate-100 dark:bg-slate-800 mb-3" />
                                                <button
                                                    onClick={() => { openLoginModal(); onClose(); }}
                                                    className="w-full min-h-[44px] py-2.5 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold text-sm transition-colors duration-150 focus-ring"
                                                >
                                                    Ingresar
                                                </button>
                                            </div>
                                        )}
                                    </motion.div>
                                ) : (
                                    <motion.div key="admin" initial="hidden" animate="visible" exit="hidden" variants={contentVariants} className="space-y-3">
                                        <button
                                            onClick={() => setMenuMode('main')}
                                            className="min-h-[44px] flex items-center gap-2 text-sm text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 transition-colors duration-150 font-medium mb-2 focus-ring rounded-lg px-2"
                                        >
                                            <span className="material-icons-round text-base">arrow_back</span>
                                            Volver al menú
                                        </button>

                                        <p className="px-3 text-xs font-bold text-slate-400 uppercase tracking-widest mb-1.5">Administración</p>
                                        <MenuItem icon="dashboard" label="Dashboard General" active={path === '/admin'} onClick={() => handleNavClick('admin')} />

                                        <div className="mt-3 p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700">
                                            <p className="text-xs text-slate-500 dark:text-slate-400 flex items-start gap-2">
                                                <span className="material-icons-round text-sm text-blue-500 mt-0.5 shrink-0">info</span>
                                                Gestiona usuarios, bots y anuncios desde el panel central.
                                            </p>
                                        </div>
                                    </motion.div>
                                )}
                            </AnimatePresence>
                        </div>

                        {/* Footer */}
                        <div className="px-5 py-4 border-t border-slate-100 dark:border-slate-800 shrink-0">
                            <div className="flex flex-col items-center gap-1">
                                <p className="text-xs text-slate-400 dark:text-slate-600 text-center tracking-wider">
                                    Bot DNI · Isaac Dev · v1.2
                                </p>
                                <button
                                    onClick={() => handleNavClick('terms')}
                                    className="min-h-[44px] px-2 text-xs font-bold text-blue-500 hover:text-blue-600 dark:text-blue-400 dark:hover:text-blue-300 uppercase tracking-tighter transition-colors"
                                >
                                    Términos y Condiciones
                                </button>
                            </div>
                        </div>
                    </motion.div>
                </>
            )}
        </AnimatePresence>,
        document.body
    );
}
