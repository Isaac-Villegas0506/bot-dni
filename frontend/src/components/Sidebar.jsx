import { useState, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence } from 'framer-motion';
import { useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/settingsContextValue';

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

// ─── Cuenta atrás del crédito diario ─────────────────────────────────────────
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
                if (Number.isNaN(lastDate.getTime())) { setTimeLeft(null); return; }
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

    if (!timeLeft) return <span className="font-medium text-emerald-700 dark:text-emerald-400">Disponible</span>;
    return (
        <span className="flex items-center justify-between gap-2">
            <span className="text-xs text-slate-500 dark:text-slate-400">Próximo crédito</span>
            <span className="font-mono text-xs tabular-nums text-slate-700 dark:text-slate-200">{timeLeft}</span>
        </span>
    );
};

// ─── MenuItem ─────────────────────────────────────────────────────────────────
function MenuItem({ icon, label, active, onClick, isNew, disabled, free = false, requiresAuth = false, isLoggedIn = true }) {
    // Si la función está desactivada desde el panel admin, no se muestra: antes
    // aparecía igual con opacidad baja y un candado, así que el usuario veía
    // opciones que no podía usar (y en móvil no se distinguían hasta tocarlas).
    if (disabled) return null;

    return (
        <button
            onClick={onClick}
            aria-current={active ? 'page' : undefined}
            className={`group relative flex min-h-9 w-full items-center gap-2.5 rounded-lg px-2 text-[13px] transition-colors focus-ring ${active
                ? 'bg-primary/10 font-medium text-primary dark:bg-primary-dark/15 dark:text-primary-dark'
                : 'font-normal text-slate-600 hover:bg-slate-100/70 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800/60 dark:hover:text-slate-100'}`}
        >
            {/* El icono ocupa una columna fija: las etiquetas siempre alinean. */}
            <span
                className={`material-icons-round block w-5 text-center text-[18px] ${active ? 'text-primary dark:text-primary-dark' : 'text-slate-500 group-hover:text-slate-700 dark:text-slate-500 dark:group-hover:text-slate-300'}`}
                aria-hidden="true"
            >
                {icon}
            </span>
            <span className="min-w-0 flex-1 truncate text-left">{label}</span>
            {free && (
 <span className="shrink-0 rounded-full border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[9px] font-medium uppercase leading-none tracking-[0.08em] text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300">Gratis</span>
)}
            {requiresAuth && !isLoggedIn && (
 <span className="material-icons-round shrink-0 text-[14px] text-slate-400 dark:text-slate-500" aria-label="Requiere iniciar sesión" title="Requiere iniciar sesión">lock</span>
)}
            {isNew && (
                <span className="shrink-0 rounded-full border border-blue-200 bg-blue-50 px-1.5 py-0.5 text-[9px] font-medium uppercase leading-none tracking-[0.08em] text-blue-700 dark:border-primary-dark/25 dark:bg-primary-dark/15 dark:text-primary-dark">Nuevo</span>
            )}
        </button>
    );
}

function SectionLabel({ children }) {
    return <p className="mb-1 mt-4 px-2 text-[11px] font-medium text-slate-500 first:mt-0 dark:text-slate-400">{children}</p>;
}

// ─── Sidebar (drawer de escritorio) ──────────────────────────────────────────
export default function Sidebar({ isOpen, onClose, onNav }) {
    const { user, logout, openLoginModal } = useAuth();
    const { isFeatureEnabled } = useSettings();
    const location = useLocation();
    const path = location.pathname;
    const [menuMode, setMenuMode] = useState('main');
 const sidebarRef = useRef(null);
 const closeRef = useRef(onClose);

 // Mantiene el callback de cierre actual sin reiniciar el efecto de foco.
 useEffect(() => { closeRef.current = onClose; }, [onClose]);

    useEffect(() => {
        if (!isOpen) setTimeout(() => setMenuMode('main'), 250);
    }, [isOpen]);

 // Bloqueo de scroll, foco atrapado y Escape mientras el cajón está abierto.
 useEffect(() => {
 if (!isOpen) return undefined;
 const previouslyFocused = document.activeElement;
 const root = document.documentElement;
 const previousOverflow = root.style.overflow;
 root.style.overflow = 'hidden';
 const id = requestAnimationFrame(() => sidebarRef.current?.focus({ preventScroll: true }));

 const onKey = (event) => {
 if (event.key === 'Escape') { closeRef.current(); return; }
 if (event.key !== 'Tab') return;
 const panel = sidebarRef.current;
 const focusables = panel?.querySelectorAll(FOCUSABLE);
 if (!panel || !focusables?.length) return;
 const first = focusables[0];
 const last = focusables[focusables.length - 1];
 const active = document.activeElement;
 if (!panel.contains(active) || active === panel) {
 event.preventDefault();
 (event.shiftKey ? last : first).focus();
 return;
 }
 if (event.shiftKey && active === first) { event.preventDefault(); last.focus(); }
 else if (!event.shiftKey && active === last) { event.preventDefault(); first.focus(); }
 };
 document.addEventListener('keydown', onKey);

 return () => {
 cancelAnimationFrame(id);
 document.removeEventListener('keydown', onKey);
 root.style.overflow = previousOverflow;
 if (previouslyFocused instanceof HTMLElement) previouslyFocused.focus({ preventScroll: true });
 };
 }, [isOpen]);

    const handleNavClick = (target) => { onNav(target); onClose(); };

    const sidebarVariants = {
        closed: { x: '-100%' },
        open: { x: 0, transition: { type: 'tween', duration: 0.24, ease: [0.22, 1, 0.36, 1] } },
    };

    const contentVariants = {
        hidden: { opacity: 0 },
        visible: { opacity: 1, transition: { duration: 0.16 } },
    };

    const services = [
        { icon: 'face', label: 'Búsqueda Facial', target: 'facial', match: '/facial', feature: 'feature_facial', isNew: true },
        { icon: 'home', label: 'Reniec', target: 'home', match: '/', free: true },
        { icon: 'manage_search', label: 'Info Global', target: 'infoglobal', match: '/infoglobal', feature: 'feature_infoglobal', isNew: true },
        { icon: 'badge', label: 'Generador Reniec', target: 'generator', match: '/generador', feature: 'feature_generador' },
        { icon: 'family_restroom', label: 'Familiares', target: 'familiares', match: '/familiares', feature: 'feature_familiares' },
        { icon: 'phone_android', label: 'Teléfono', target: 'telefono', match: '/telefono', feature: 'feature_telefono' },
        { icon: 'gavel', label: 'Delitos', target: 'delitos', match: '/delitos', feature: 'feature_delitos', isNew: true },
        { icon: 'balance', label: 'Fiscalía', target: 'fiscalia', match: '/fiscalia', feature: 'feature_fiscalia', isNew: true },
        { icon: 'policy', label: 'Antecedentes', target: 'policiales', match: '/policiales', feature: 'feature_policiales' },
        { icon: 'description', label: 'Actas', target: 'actas', match: '/actas', feature: 'feature_actas', isNew: true },
        { icon: 'medication', label: 'Recetas', target: 'recetas', match: '/recetas', feature: 'feature_recetas', isNew: true },
        { icon: 'home_work', label: 'Propiedades', target: 'propiedades', match: '/propiedades', feature: 'feature_propiedades', isNew: true },
        { icon: 'receipt_long', label: 'SUNAT', target: 'sunat', match: '/sunat', feature: 'feature_sunat', isNew: true },
        { icon: 'payments', label: 'Pagos reales', target: 'pagos-reales', match: '/pagos-reales', feature: 'feature_pagos_reales', isNew: true },
        { icon: 'flag', label: 'Venezolanos', target: 'venezolanos', match: '/venezolanos', feature: 'feature_venezolanos', isNew: true },
        { icon: 'school', label: 'Estudios', target: 'estudios', match: '/estudios', feature: 'feature_estudios', isNew: true },
        { icon: 'request_quote', label: 'Gastos', target: 'gastos', match: '/gastos', feature: 'feature_gastos', isNew: true },
        { icon: 'medical_services', label: 'Descansos', target: 'descansos', match: '/descansos', feature: 'feature_descansos', isNew: true },
        { icon: 'directions_car', label: 'Vehículos', target: 'vehiculos', match: '/vehiculos', feature: 'feature_vehiculos', isNew: true },
    ].filter((item) => !item.feature || isFeatureEnabled(item.feature));

    return createPortal(
        <AnimatePresence>
            {isOpen && (
                <>
                    <motion.div
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        exit={{ opacity: 0 }}
                        transition={{ duration: 0.2 }}
                        onClick={onClose}
                        aria-hidden="true"
                        className="fixed inset-0 z-40 hidden bg-slate-950/30 md:block"
                    />

 <motion.div
 ref={sidebarRef}
 id="desktop-sidebar"
 role="dialog"
 aria-modal="true"
 aria-label="Menú de navegación"
 tabIndex={-1}
 initial="closed"
                        animate="open"
                        exit="closed"
                        variants={sidebarVariants}
                        className="fixed left-0 top-0 z-45 hidden h-dvh w-[272px] flex-col overflow-hidden border-r border-slate-200/80 bg-white shadow-[0_0_40px_-18px_rgba(0,0,0,0.25)] dark:border-slate-700/70 dark:bg-slate-900 dark:shadow-[0_0_50px_-16px_rgba(0,0,0,0.85)] md:flex"
                    >
                        {/* Cabecera: cuenta o título */}
                        <div className="flex shrink-0 items-center justify-between gap-3 px-4 pb-3 pt-4">
                            {user ? (
                                <button onClick={() => handleNavClick('shop')} className="flex min-w-0 items-center gap-2.5 rounded-lg text-left focus-ring">
                                    <span className="flex size-8 shrink-0 items-center justify-center overflow-hidden rounded-full bg-slate-100 text-[13px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                                        {user.avatar_url ? (
                                            <img src={user.avatar_url} alt="" className="h-full w-full object-cover" />
                                        ) : (
                                            user.full_name?.charAt(0).toUpperCase() || 'U'
                                        )}
                                    </span>
                                    <span className="min-w-0">
                                        <span className="block truncate text-[13px] font-medium leading-tight text-slate-900 dark:text-white">{user.full_name}</span>
                                        <span className="mt-0.5 block truncate text-xs leading-tight text-slate-500 dark:text-slate-400">{user.email}</span>
                                    </span>
                                </button>
                            ) : (
                                <span className="text-[15px] font-medium text-slate-900 dark:text-white">Menú</span>
                            )}
                            <button
                                onClick={onClose}
                                aria-label="Cerrar menú"
                                className="flex size-8 shrink-0 items-center justify-center rounded-lg text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white focus-ring"
                            >
                                <span className="material-icons-round text-[18px]" aria-hidden="true">close</span>
                            </button>
                        </div>

                        {/* Contenido con desplazamiento propio */}
                        <div data-lenis-prevent className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-2 pb-4">
                            <AnimatePresence mode="wait">
                                {menuMode === 'main' ? (
                                    <motion.div key="main" initial="hidden" animate="visible" exit="hidden" variants={contentVariants}>
                                        {/* Saldo */}
                                        {user && (
                                            <div className="mb-2 rounded-xl border border-slate-200/70 bg-slate-50 p-3 dark:border-slate-700/60 dark:bg-slate-950/55">
                                                <div className="flex items-end justify-between gap-2">
                                                    <div className="min-w-0">
                                                        <p className="text-[11px] text-slate-500 dark:text-slate-400">
                                                            {user.is_premium ? 'Plan Premium' : 'Saldo'}
                                                        </p>
                                                        <p className="mt-0.5 flex items-baseline gap-1 text-xl font-medium leading-none tabular-nums text-slate-900 dark:text-white">
                                                            {user.is_premium ? '∞' : (user.credits ?? 0)}
                                                            {!user.is_premium && (
                                                                <span className="text-xs font-normal text-slate-500 dark:text-slate-400">
                                                                    crédito{(user.credits ?? 0) === 1 ? '' : 's'}
                                                                </span>
                                                            )}
                                                        </p>
                                                    </div>
                                                    <button
                                                        onClick={() => handleNavClick('shop')}
                                                        aria-label="Comprar créditos"
                                                        className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-slate-900 text-white transition-colors hover:bg-slate-700 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200 focus-ring"
                                                    >
                                                        <span className="material-icons-round text-[16px]" aria-hidden="true">add</span>
                                                    </button>
                                                </div>
                                                {!user.is_premium && (user.credits ?? 0) === 0 && (
                                                    <div className="mt-2 border-t border-slate-200 pt-2 dark:border-slate-800">
                                                        <CountdownTimer lastSearch={user.last_premium_search} />
                                                    </div>
                                                )}
                                            </div>
                                        )}

                                        <nav aria-label="Servicios">
                                            <SectionLabel>Servicios</SectionLabel>
 {!user && (
 <p className="mb-2 px-2 text-[11px] leading-4 text-slate-500 dark:text-slate-400">
 Reniec básico y búsqueda por nombre son gratis. Los servicios con candado requieren iniciar sesión.
 </p>
 )}
                                            <div className="space-y-0.5">
                                                {services.map((item) => (
                        <MenuItem
                          key={item.target}
                          icon={item.icon}
                          label={item.label}
                          active={path === item.match}
                          isNew={item.isNew}
                          free={item.free}
                          requiresAuth={!item.free}
                          isLoggedIn={Boolean(user)}
                          onClick={() => {
                            if (!item.free && !user) { openLoginModal(); onClose(); return; }
                            handleNavClick(item.target);
                          }}
                        />
                                                ))}
                                            </div>
                                        </nav>

                                        {user && (
                                            <nav aria-label="Mi cuenta">
                                                <SectionLabel>Mi cuenta</SectionLabel>
                                                <div className="space-y-0.5">
                                                    <MenuItem icon="history" label="Historial" active={path === '/historial'} onClick={() => handleNavClick('history')} />
                                                    <MenuItem icon="shopping_cart" label="Comprar créditos" active={path === '/tienda'} onClick={() => handleNavClick('shop')} />
                                                    <MenuItem icon="redeem" label="Ganar créditos" active={path === '/creditos'} onClick={() => handleNavClick('creditos')} />
                                                </div>
                                            </nav>
                                        )}

                                        {user?.role === 'admin' && (
                                            <nav aria-label="Administración">
                                                <SectionLabel>Administración</SectionLabel>
                                                <button
                                                    onClick={() => setMenuMode('admin')}
                                                    className="flex min-h-9 w-full items-center justify-between rounded-lg px-2 text-[13px] text-slate-700 transition-colors hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800 focus-ring"
                                                >
                                                    <span className="flex items-center gap-2.5">
                                                        <span className="material-icons-round w-5 text-center text-[18px] text-slate-500 dark:text-slate-400" aria-hidden="true">admin_panel_settings</span>
                                                        Panel admin
                                                    </span>
                                                    <span className="material-icons-round text-[16px] text-slate-400" aria-hidden="true">chevron_right</span>
                                                </button>
                                            </nav>
                                        )}

                                        {user ? (
                                            <div className="mt-4 border-t border-slate-100 pt-2 dark:border-slate-800">
                                                <button
                                                    onClick={() => { logout(); onClose(); }}
                                                    className="flex min-h-9 w-full items-center gap-2.5 rounded-lg px-2 text-[13px] text-red-600 transition-colors hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-950/30 focus-ring"
                                                >
                                                    <span className="material-icons-round w-5 text-center text-[18px]" aria-hidden="true">logout</span>
                                                    Cerrar sesión
                                                </button>
                                            </div>
                                        ) : (
                                            <div className="mt-4 border-t border-slate-100 px-1 pt-4 dark:border-slate-800">
                                                <button
                                                    onClick={() => { openLoginModal(); onClose(); }}
                                                    className="flex h-10 w-full items-center justify-center rounded-lg bg-slate-900 text-[13px] font-medium text-white transition-colors hover:bg-slate-700 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200 focus-ring"
                                                >
                                                    Ingresar
                                                </button>
                                            </div>
                                        )}
                                    </motion.div>
                                ) : (
                                    <motion.div key="admin" initial="hidden" animate="visible" exit="hidden" variants={contentVariants}>
                                        <button
                                            onClick={() => setMenuMode('main')}
                                            className="mb-2 flex min-h-9 items-center gap-1.5 rounded-lg px-2 text-[13px] text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white focus-ring"
                                        >
                                            <span className="material-icons-round text-[16px]" aria-hidden="true">arrow_back</span>
                                            Volver al menú
                                        </button>

                                        <SectionLabel>Administración</SectionLabel>
                                        <MenuItem icon="dashboard" label="Dashboard general" active={path === '/admin'} onClick={() => handleNavClick('admin')} />

                                        <div className="mt-3 rounded-xl bg-slate-50 p-3 dark:bg-slate-900">
                                            <p className="flex items-start gap-2 text-xs leading-relaxed text-slate-600 dark:text-slate-400">
                                                <span className="material-icons-round mt-px shrink-0 text-[16px] text-slate-500" aria-hidden="true">info</span>
                                                Gestiona usuarios, bots y anuncios desde el panel central.
                                            </p>
                                        </div>
                                    </motion.div>
                                )}
                            </AnimatePresence>
                        </div>

                        {/* Pie */}
                        <div className="shrink-0 border-t border-slate-100 px-4 py-3 dark:border-slate-800">
                            <div className="flex items-center justify-between gap-2">
                                <p className="text-[11px] text-slate-500 dark:text-slate-500">Bot DNI · v1.2</p>
                                <button
                                    onClick={() => handleNavClick('terms')}
                                    className="rounded text-[11px] text-slate-600 underline-offset-2 transition-colors hover:text-slate-900 hover:underline dark:text-slate-400 dark:hover:text-slate-200 focus-ring"
                                >
                                    Términos
                                </button>
                            </div>
                        </div>
                    </motion.div>
                </>
            )}
        </AnimatePresence>,
        document.body,
    );
}
