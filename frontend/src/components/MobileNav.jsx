import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/settingsContextValue';
import { gsap, EASE, prefersReducedMotion } from '../lib/gsap';

const TABS = [
    { id: '/', icon: 'home', label: 'Inicio', requireAuth: false },
    { id: '/historial', icon: 'history', label: 'Historial', requireAuth: true },
    { id: '/tienda', icon: 'shopping_cart', label: 'Créditos', requireAuth: true },
    { id: 'menu', icon: 'menu', label: 'Menú', requireAuth: false },
];

const SERVICES = [
    { id: '/facial', icon: 'face', label: 'Búsqueda facial', featureKey: 'feature_facial', isNew: true },
    { id: '/infoglobal', icon: 'manage_search', label: 'Info global', featureKey: 'feature_infoglobal', isNew: true },
    { id: '/generador', icon: 'badge', label: 'Generador Reniec', featureKey: 'feature_generador' },
    { id: '/familiares', icon: 'family_restroom', label: 'Familiares', featureKey: 'feature_familiares' },
    { id: '/telefono', icon: 'phone_android', label: 'Teléfonos', featureKey: 'feature_telefono' },
    { id: '/delitos', icon: 'gavel', label: 'Delitos', featureKey: 'feature_delitos', isNew: true },
    { id: '/fiscalia', icon: 'balance', label: 'Fiscalía', featureKey: 'feature_fiscalia', isNew: true },
    { id: '/recetas', icon: 'medication', label: 'Recetas', featureKey: 'feature_recetas' },
    { id: '/propiedades', icon: 'home_work', label: 'Propiedades', featureKey: 'feature_propiedades' },
    { id: '/sunat', icon: 'receipt_long', label: 'SUNAT', featureKey: 'feature_sunat' },
    { id: '/actas', icon: 'description', label: 'Actas', featureKey: 'feature_actas' },
    { id: '/policiales', icon: 'policy', label: 'Antecedentes', featureKey: 'feature_policiales' },
    { id: '/pagos-reales', icon: 'payments', label: 'Pagos reales', featureKey: 'feature_pagos_reales', isNew: true },
    { id: '/venezolanos', icon: 'flag', label: 'Venezolanos', featureKey: 'feature_venezolanos', isNew: true },
    { id: '/estudios', icon: 'school', label: 'Estudios', featureKey: 'feature_estudios', isNew: true },
    { id: '/gastos', icon: 'receipt_long', label: 'Gastos', featureKey: 'feature_gastos', isNew: true },
    { id: '/descansos', icon: 'medical_services', label: 'Descansos', featureKey: 'feature_descansos', isNew: true },
    { id: '/vehiculos', icon: 'directions_car', label: 'Vehículos', featureKey: 'feature_vehiculos', isNew: true },
];

const ACCOUNT = [
    { id: '/tienda', icon: 'shopping_cart', label: 'Créditos' },
    { id: '/historial', icon: 'history', label: 'Historial' },
    { id: '/creditos', icon: 'group_add', label: 'Referidos' },
];

const FOCUSABLE = 'button:not([disabled]), [href], input, [tabindex]:not([tabindex="-1"])';

// ─── Cuenta atrás del crédito diario (dato real del usuario) ─────────────────
function CompactCountdown({ lastSearch }) {
    const [timeLeft, setTimeLeft] = useState(null);

    useEffect(() => {
        if (!lastSearch) {
            const reset = setTimeout(() => setTimeLeft(null), 0);
            return () => clearTimeout(reset);
        }
        const calculate = () => {
            try {
                const safe = typeof lastSearch === 'string' ? lastSearch.replace(' ', 'T') : lastSearch;
                const last = new Date(safe);
                if (Number.isNaN(last.getTime())) { setTimeLeft(null); return; }
                const diff = new Date(last.getTime() + 24 * 60 * 60 * 1000) - new Date();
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

    if (!timeLeft) return <span className="text-emerald-700 dark:text-emerald-400">Disponible</span>;
    return <span className="font-mono tabular-nums text-red-600 dark:text-red-400">{timeLeft}</span>;
}

export default function MobileNav() {
    const navigate = useNavigate();
    const location = useLocation();
    const { user, openLoginModal, openRegisterModal } = useAuth();
    const { isFeatureEnabled } = useSettings();
    const [open, setOpen] = useState(false);
    const mountedRef = useRef(false);
    const backdropRef = useRef(null);
    const sheetRef = useRef(null);
    const scrollerRef = useRef(null);
    const closeButtonRef = useRef(null);
    const drag = useRef({ startY: 0, startTime: 0, offset: 0, active: false });
    const path = location.pathname;

    const services = SERVICES.filter((item) => !item.featureKey || isFeatureEnabled(item.featureKey));

    // ── Apertura / cierre: una timeline GSAP, sin depender de framer-motion ──
    useEffect(() => {
        if (!open) return undefined;
        const backdrop = backdropRef.current;
        const sheet = sheetRef.current;
        if (!backdrop || !sheet) return undefined;

        const reduce = prefersReducedMotion();
        const ctx = gsap.context(() => {
            gsap.set([backdrop, sheet], { willChange: 'transform, opacity' });
            if (reduce) {
                gsap.set(sheet, { y: 0, opacity: 1 });
                gsap.set(backdrop, { opacity: 1 });
                return;
            }
            const tl = gsap.timeline({ defaults: { ease: EASE } });
            tl.fromTo(backdrop, { opacity: 0 }, { opacity: 1, duration: 0.24 })
                .fromTo(sheet, { yPercent: 100, opacity: 0.6 }, { yPercent: 0, opacity: 1, duration: 0.44 }, 0)
                .fromTo(sheet.querySelectorAll('[data-sheet-item]'),
                    { opacity: 0, y: 8 },
                    { opacity: 1, y: 0, duration: 0.3, stagger: 0.012, clearProps: 'transform,opacity' },
                    0.12);
            return () => tl.kill();
        }, sheetRef);

        return () => ctx.revert();
    }, [open]);

    const close = useCallback(() => {
        const sheet = sheetRef.current;
        const backdrop = backdropRef.current;
        if (!sheet || !backdrop || prefersReducedMotion()) { setOpen(false); return; }
        gsap.to(sheet, { yPercent: 100, duration: 0.28, ease: EASE, overwrite: true });
        gsap.to(backdrop, { opacity: 0, duration: 0.22, ease: EASE, onComplete: () => setOpen(false) });
    }, []);

    // Bloqueo del scroll de fondo + foco + Escape mientras la hoja está abierta.
    useEffect(() => {
        if (!open) {
            mountedRef.current = false;
            return undefined;
        }
        mountedRef.current = true;
        const previouslyFocused = document.activeElement;
        document.documentElement.style.overflow = 'hidden';
        // El foco inicial va al contenedor, no al botón de cerrar: así no se
        // dibuja un anillo de foco antes de que el usuario navegue con Tab.
        const id = requestAnimationFrame(() => sheetRef.current?.focus({ preventScroll: true }));

        const onKeyDown = (event) => {
            if (event.key === 'Escape') { close(); return; }
            if (event.key !== 'Tab') return;
            const sheet = sheetRef.current;
 const focusables = sheet?.querySelectorAll(FOCUSABLE);
            if (!focusables?.length) return;
            const first = focusables[0];
            const last = focusables[focusables.length - 1];
 const active = document.activeElement;
 // El foco inicial vive en el contenedor: Shift+Tab debe ir al último
 // control, no escapar al contenido que queda detrás del modal.
 if (!sheet.contains(active) || active === sheet) {
 event.preventDefault();
 (event.shiftKey ? last : first).focus();
 return;
 }
            if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
            else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
        };
        document.addEventListener('keydown', onKeyDown);

        return () => {
            cancelAnimationFrame(id);
            document.removeEventListener('keydown', onKeyDown);
            document.documentElement.style.overflow = '';
            if (previouslyFocused instanceof HTMLElement) previouslyFocused.focus({ preventScroll: true });
        };
    }, [open, close]);

    // Se cierra al navegar.
    useEffect(() => {
        // Sincroniza el sheet con el router: al cambiar de ruta debe cerrarse.
        // eslint-disable-next-line react-hooks/set-state-in-effect
        if (mountedRef.current) setOpen(false);
    }, [path]);

    const go = (target) => {
        setOpen(false);
        navigate(target);
    };

    const handleTab = (tab) => {
        if (tab.id === 'menu') { setOpen(true); return; }
        if (tab.requireAuth && !user) { setOpen(false); openLoginModal(); return; }
        go(tab.id);
    };

    const handleService = (item) => {
        if (!isFeatureEnabled(item.featureKey)) return;
        go(item.id);
    };

    // ── Arrastre vertical desde el asa y la cabecera ────────────────────────
    const onDragStart = (event) => {
        if (prefersReducedMotion()) return;
        // Un botón dentro de la cabecera debe poder pulsarse sin arrastrar.
        if (event.target.closest('button, a, input')) return;
        drag.current = { startY: event.clientY, startTime: performance.now(), offset: 0, active: true };
         // Capturar en el asa/cabecera que inició el gesto: si se captura en el
 // panel, los pointermove se entregan al panel y no llegan a este handler.
 event.currentTarget.setPointerCapture?.(event.pointerId);
    };

    const onDragMove = (event) => {
        if (!drag.current.active || !sheetRef.current) return;
        const delta = Math.max(0, event.clientY - drag.current.startY);
        drag.current.offset = delta;
        gsap.set(sheetRef.current, { y: delta });
    };

    const onDragEnd = () => {
        if (!drag.current.active) return;
        const { offset, startTime } = drag.current;
        drag.current.active = false;
        const velocity = offset / Math.max(1, performance.now() - startTime);
        if (offset > 120 || velocity > 0.5) {
            close();
            return;
        }
        gsap.to(sheetRef.current, { y: 0, duration: 0.28, ease: EASE });
    };

    const sheet = open ? (
        <>
            <div
                ref={backdropRef}
                onClick={close}
                aria-hidden="true"
                className="md:hidden fixed inset-0 z-40 bg-slate-950/60 backdrop-blur-[2px]"
            />
            <div
                ref={sheetRef}
 id="mobile-menu-sheet"
                role="dialog"
                aria-modal="true"
                aria-label="Menú principal"
                tabIndex={-1}
                className="no-focus-outline md:hidden fixed inset-x-0 bottom-0 z-50 flex h-[88dvh] flex-col overflow-hidden rounded-t-3xl border border-slate-200/80 bg-white shadow-[0_-24px_80px_-28px_rgba(15,23,42,0.45)] outline-none dark:border-slate-700/60 dark:bg-slate-900 dark:shadow-[0_-30px_90px_-28px_rgba(0,0,0,0.95)]"
            >
                {/* Asa: zona de arrastre, nunca compite con el scroll interno */}
                <div
                    className="flex shrink-0 cursor-grab touch-none justify-center pb-2 pt-3 active:cursor-grabbing"
                    onPointerDown={onDragStart}
                    onPointerMove={onDragMove}
                    onPointerUp={onDragEnd}
                    onPointerCancel={onDragEnd}
                >
                    <span className="h-1 w-10 rounded-full bg-slate-300 dark:bg-slate-600" aria-hidden="true" />
                </div>

                {/* Cabecera del usuario */}
                <div
                    className="flex shrink-0 items-center justify-between gap-3 border-b border-slate-100 px-5 pb-4 pt-1 dark:border-slate-800"
                    onPointerDown={onDragStart}
                    onPointerMove={onDragMove}
                    onPointerUp={onDragEnd}
                    onPointerCancel={onDragEnd}
                >
                    {user ? (
                        <div className="flex min-w-0 items-center gap-3">
                            <div className="flex h-11 w-11 shrink-0 items-center justify-center overflow-hidden rounded-full bg-slate-100 text-base font-medium text-slate-700 ring-1 ring-slate-200/80 dark:bg-slate-800 dark:text-slate-200 dark:ring-white/10">
                                {user.avatar_url ? (
                                    <img src={user.avatar_url} alt="" className="h-full w-full object-cover" />
                                ) : (
                                    user.full_name?.charAt(0).toUpperCase() || 'U'
                                )}
                            </div>
                            <div className="min-w-0">
                                <p className="truncate text-[15px] font-medium leading-tight text-slate-900 dark:text-slate-50">{user.full_name}</p>
                                <p className="mt-0.5 truncate text-xs leading-tight text-slate-500 dark:text-slate-400">{user.email}</p>
                                <p className="mt-1.5 flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300">
                                    {user.is_premium ? (
                                        <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 font-medium text-amber-700 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-300">Premium</span>
                                    ) : user.credits > 0 ? (
                                        <span className="tabular-nums">
                                            <span className="font-medium text-slate-900 dark:text-slate-50">{user.credits}</span>
                                            {` crédito${user.credits !== 1 ? 's' : ''}`}
                                        </span>
                                    ) : (
                                        <CompactCountdown lastSearch={user.last_premium_search} />
                                    )}
                                </p>
                            </div>
                        </div>
                    ) : (
                        <div className="flex min-w-0 flex-1 flex-col gap-3">
                            <div>
                                <p className="text-[15px] font-medium text-slate-900 dark:text-slate-50">Menú principal</p>
                                <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">Ingresa para ver historial, créditos y compras</p>
                            </div>
                            <div className="grid grid-cols-2 gap-2">
                                <button type="button" onClick={() => { setOpen(false); openLoginModal(); }} className="flex h-11 items-center justify-center rounded-xl bg-slate-900 text-sm font-medium text-white transition-colors hover:bg-slate-700 focus-ring dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200">
                                    Ingresar
                                </button>
                                <button type="button" onClick={() => { setOpen(false); openRegisterModal(); }} className="flex h-11 items-center justify-center rounded-xl border border-slate-200 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800 focus-ring">
                                    Crear cuenta
                                </button>
                            </div>
                        </div>
                    )}
                    <button
                        ref={closeButtonRef}
                        onClick={close}
                        className="flex size-11 shrink-0 items-center justify-center rounded-full bg-slate-100 text-slate-500 transition-colors hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:hover:bg-slate-700 focus-ring"
                        aria-label="Cerrar menú"
                    >
                        <span className="material-icons-round text-[18px]" aria-hidden="true">close</span>
                    </button>
                </div>

                {/* Scroll independiente: el fondo no se mueve con él */}
                <div ref={scrollerRef} data-lenis-prevent className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 pb-[calc(1.5rem+var(--safe-bottom))] pt-4">
                    {user && (
                        <section data-sheet-item className="mb-5">
                            <p className="mb-2 px-1 text-xs font-medium text-slate-500 dark:text-slate-400">Mi cuenta</p>
                            <div className="grid grid-cols-3 gap-2">
                                {ACCOUNT.map((item) => (
                                    <button
                                        key={item.id}
                                        onClick={() => go(item.id)}
                                        className="flex flex-col items-center justify-center gap-1.5 rounded-xl border border-slate-200/70 bg-slate-50 px-2 py-3 text-slate-700 transition-colors hover:bg-slate-100 active:bg-slate-200 dark:border-slate-800 dark:bg-slate-800/40 dark:text-slate-200 dark:hover:bg-slate-800 focus-ring"
                                    >
                                        <span className="material-icons-round text-[20px] text-slate-500 dark:text-slate-400" aria-hidden="true">{item.icon}</span>
                                        <span className="text-xs font-medium">{item.label}</span>
                                    </button>
                                ))}
                            </div>
                        </section>
                    )}

                    <section data-sheet-item>
                        <p className="mb-2 px-1 text-xs font-medium text-slate-500 dark:text-slate-400">Servicios</p>
                        <div className="grid grid-cols-2 gap-2">
                            {services.map((item) => {
                                const active = path === item.id;
                                return (
                                    <button
                                        key={item.id}
                                        onClick={() => handleService(item)}
                                        aria-current={active ? 'page' : undefined}
                                        className={`flex flex-col items-start gap-2 rounded-xl border p-3 text-left transition-colors ${active
                                            ? 'border-primary/30 bg-primary/5 dark:border-primary-dark/40 dark:bg-primary-dark/10'
                                            : 'border-slate-200/70 bg-white hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:hover:bg-slate-800/60'} focus-ring`}
                                    >
                                        <span className="flex w-full items-start justify-between gap-2">
                                            <span className={`material-icons-round text-[20px] ${active ? 'text-primary dark:text-primary-dark' : 'text-slate-500 dark:text-slate-400'}`} aria-hidden="true">{item.icon}</span>
                                            {item.isNew && (
                                                <span className="rounded-full border border-blue-200 bg-blue-50 px-1.5 py-0.5 text-[9px] font-medium leading-none tracking-[0.04em] text-blue-700 dark:border-primary-dark/25 dark:bg-primary-dark/15 dark:text-primary-dark">Nuevo</span>
                                            )}
                                        </span>
                                        <span className={`text-[13px] font-medium leading-tight ${active ? 'text-slate-900 dark:text-white' : 'text-slate-700 dark:text-slate-200'}`}>{item.label}</span>
                                    </button>
                                );
                            })}
                        </div>
                    </section>

                    {user?.role === 'admin' && (
                        <section data-sheet-item className="mt-5 border-t border-slate-100 pt-4 dark:border-slate-800">
                            <button
                                onClick={() => go('/admin')}
                                className="flex w-full items-center gap-3 rounded-xl border border-slate-200/70 bg-slate-50 px-4 py-3 text-slate-700 transition-colors hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-800/40 dark:text-slate-200 dark:hover:bg-slate-800 focus-ring"
                            >
                                <span className="material-icons-round text-[20px] text-slate-500 dark:text-slate-400" aria-hidden="true">admin_panel_settings</span>
                                <span className="text-sm font-medium">Panel de administración</span>
                            </button>
                        </section>
                    )}
                </div>
            </div>
        </>
    ) : null;

    return (
        <>
            {/* Barra inferior: pestañas principales */}
            <nav
               
                aria-label="Navegación principal"
                className="fixed inset-x-0 bottom-0 z-30 border-t border-slate-200/70 bg-white/90 px-2 pb-[var(--safe-bottom)] shadow-[0_-8px_30px_-24px_rgba(15,23,42,0.35)] backdrop-blur-xl backdrop-saturate-150 dark:border-slate-700/70 dark:bg-slate-950/90 dark:shadow-[0_-10px_32px_-22px_rgba(0,0,0,0.9)] md:hidden"
            >
                <div className="mx-auto flex h-16 max-w-md items-center justify-between">
                    {TABS.map((tab) => {
                        const isActive = tab.id === 'menu' ? open : path === tab.id;
                        return (
                            <button
                                key={tab.id}
                                onClick={() => handleTab(tab)}
                                aria-label={tab.label}
          aria-current={tab.id !== 'menu' && isActive ? 'page' : undefined}
          aria-controls={tab.id === 'menu' ? 'mobile-menu-sheet' : undefined}
          aria-haspopup={tab.id === 'menu' ? 'dialog' : undefined}
                                aria-expanded={tab.id === 'menu' ? open : undefined}
                                className={`relative flex min-h-14 flex-1 flex-col items-center justify-center gap-1 rounded-xl transition-colors focus-ring ${isActive ? 'text-primary dark:text-primary-dark' : 'text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200'}`}
                            >
                                <span className={`material-icons-round text-[22px] transition-transform ${isActive ? 'scale-100' : 'scale-95'}`} aria-hidden="true">{tab.icon}</span>
                                <span className={`text-[11px] leading-none ${isActive ? 'font-medium' : 'font-normal'}`}>{tab.label}</span>
            {isActive && <span className="absolute top-1.5 h-0.5 w-6 rounded-full bg-primary dark:bg-primary-dark" aria-hidden="true" />}
                            </button>
                        );
                    })}
                </div>
            </nav>

            {typeof document !== 'undefined' && sheet ? createPortal(sheet, document.body) : null}
        </>
    );
}
