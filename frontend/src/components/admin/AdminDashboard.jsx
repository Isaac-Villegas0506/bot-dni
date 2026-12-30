import { useState, useEffect, useRef, lazy, Suspense } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useAuth } from '../../context/AuthContext';
import { useSearchParamState } from '../../hooks/useSearchParamState';
import { getApiUrl } from '../../utils/api';

// ─── Secciones cargadas bajo demanda ──────────────────────────────────────────
// Antes las 10 secciones se importaban de golpe: el chunk del panel pesaba
// 171 KB aunque solo se abriera el dashboard. Ahora cada pestaña se descarga
// la primera vez que se visita y queda cacheada por el navegador.
import DashboardHome from './DashboardHome';
import { ERRORES_RED } from '../../utils/mensajes';
import ErrorBanner from './ErrorBanner';

const UserManagement         = lazy(() => import('./UserManagement'));
const BotManagement          = lazy(() => import('./BotManagement'));
const AccountManagement      = lazy(() => import('./AccountManagement'));
const EmailCampaigns = lazy(() => import('./EmailCampaigns'));
const AnnouncementManagement = lazy(() => import('./AnnouncementManagement'));
const PriceManagement        = lazy(() => import('./PriceManagement'));
const HistorialAdmin         = lazy(() => import('./HistorialAdmin'));
const CreditRequests         = lazy(() => import('./CreditRequests'));
const PromoRequests          = lazy(() => import('./PromoRequests'));
const SettingsManagement     = lazy(() => import('./SettingsManagement'));
const BannersManagement      = lazy(() => import('./BannersManagement'));
const SecurityPanel          = lazy(() => import('./SecurityPanel'));
const AuditoriaPanel         = lazy(() => import('./AuditoriaPanel'));
const WhatsAppPanel          = lazy(() => import('./WhatsAppPanel'));
const TestDniPanel           = lazy(() => import('./TestDniPanel'));
const BannedIpsPanel         = lazy(() => import('./BannedIpsPanel'));
const ErrorIncidentsPanel    = lazy(() => import('./ErrorIncidentsPanel'));

// Placeholder mientras llega el chunk de la sección
function SectionSkeleton() {
    return (
        <div className="animate-pulse space-y-4" aria-hidden="true">
            <div className="h-8 w-52 rounded-lg bg-slate-200 dark:bg-slate-800" />
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
                {[0, 1, 2, 3].map((i) => (
                    <div key={i} className="h-24 rounded-xl bg-slate-200 dark:bg-slate-800" />
                ))}
            </div>
            <div className="h-64 rounded-xl bg-slate-200 dark:bg-slate-800" />
        </div>
    );
}

// ─── Nav config ───────────────────────────────────────────────────────────────
const NAV_GROUPS = [
    {
        title: "Principal",
        items: [
            { id: 'dashboard', icon: 'dashboard', label: 'Dashboard', mobileLabel: 'Home' },
            // Seguridad va arriba a propósito: es lo primero que debe revisar
            // el propietario al entrar (OTP, sesiones, alertas, bitácora).
            { id: 'security', icon: 'shield', label: 'Seguridad', mobileLabel: 'Seguridad' },
            { id: 'auditoria', icon: 'fact_check', label: 'Registro de auditoría', mobileLabel: 'Auditoría' },
            { id: 'whatsapp', icon: 'chat', label: 'Alertas WhatsApp', mobileLabel: 'WhatsApp' },
            { id: 'testdni', icon: 'fingerprint', label: 'DNI de prueba', mobileLabel: 'DNI prueba' },
            { id: 'banned_ips', icon: 'block', label: 'IPs baneadas', mobileLabel: 'IPs' },
            { id: 'errores', icon: 'bug_report', label: 'Errores', mobileLabel: 'Errores' }
        ]
    },
    {
        title: "Comunidad",
        items: [
            { id: 'users', icon: 'people', label: 'Usuarios', mobileLabel: 'Usuarios' },
            { id: 'historial', icon: 'manage_search', label: 'Historial', mobileLabel: 'Búsquedas' }
        ]
    },
    {
        title: "Ventas y Planes",
        items: [
            { id: 'purchases', icon: 'point_of_sale', label: 'Pagos', mobileLabel: 'Pagos' },
            { id: 'promos', icon: 'smart_display', label: 'Promos TikTok', mobileLabel: 'Promos' },
            { id: 'precios', icon: 'sell', label: 'Precios', mobileLabel: 'Precios' },
            { id: 'banners', icon: 'view_carousel', label: 'Banners', mobileLabel: 'Banners' }
        ]
    },
    {
        title: "Sistema",
        items: [
            { id: 'correos', icon: 'forward_to_inbox', label: 'Correos', mobileLabel: 'Correos' },
            { id: 'announcements', icon: 'campaign', label: 'Anuncios', mobileLabel: 'Avisos' },
            { id: 'bots', icon: 'smart_toy', label: 'Bots', mobileLabel: 'Bots' },
            { id: 'accounts', icon: 'switch_account', label: 'Cuentas', mobileLabel: 'Cuentas' },
            { id: 'settings', icon: 'tune', label: 'Configuración', mobileLabel: 'Ajustes' }
        ]
    }
];

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

// Helper to get all items flat (useful for mobile menu iteration)
const ALL_NAV_ITEMS = NAV_GROUPS.flatMap(g => g.items);

// ─── Sidebar NavButton ────────────────────────────────────────────────────────
function NavButton({ active, onClick, icon, label }) {
    return (
        <button
      aria-current={active ? 'page' : undefined}
            onClick={onClick}
            className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[12px] font-medium transition-colors focus-ring ${active
                ? 'bg-primary/10 text-primary dark:bg-primary-dark/15 dark:text-primary-dark'
                : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-900 dark:hover:text-white'
                }`}
        >
            <span aria-hidden="true" className={`material-icons-round shrink-0 text-[17px] ${active ? 'text-primary dark:text-primary-dark' : 'text-slate-400 dark:text-slate-500'}`}>{icon}</span>
            <span>{label}</span>
            
        </button>
    );
}

// ─── Main Admin Dashboard ────────────────────────────────────────────────────
export default function AdminDashboard({ onBackToHome }) {
    const { logout } = useAuth();
    const [tabParam, setActiveTab] = useSearchParamState('tab', 'dashboard');
// Alias de enlaces compartidos: /admin?tab=compras abre Pagos.
const activeTab = tabParam === 'compras' ? 'purchases' : tabParam;
    const [stats, setStats]         = useState(null);
    const [errorCarga, setErrorCarga] = useState(null);
    const [loading, setLoading]     = useState(true);
    const [showMobileMenu, setShowMobileMenu] = useState(false);
  const mobileSheetRef = useRef(null);
  const mobileMenuBtnRef = useRef(null);

    useEffect(() => { fetchStats(); }, []);

    const fetchStats = async () => {
        try {
            const token = localStorage.getItem('token');
            const res = await fetch(getApiUrl('/api/admin/stats'), { headers: { 'Authorization': `Bearer ${token}` } });
            if (res.ok) setStats(await res.json());
        } catch {
            setErrorCarga(ERRORES_RED.sinConexion);
        } finally { setLoading(false); }
    };

  // Menú móvil del panel: diálogo real, no una página aparte.
  useEffect(() => {
    if (!showMobileMenu) return;
    const sheet = mobileSheetRef.current;
    if (!sheet) return;
    const previousFocus = document.activeElement;
    const previousOverflow = document.documentElement.style.overflow;
    document.documentElement.style.overflow = 'hidden';
    const focusTimer = requestAnimationFrame(() => sheet.focus({ preventScroll: true }));
    const onKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        setShowMobileMenu(false);
        return;
      }
      if (event.key !== 'Tab') return;
      const items = [...sheet.querySelectorAll(FOCUSABLE)].filter((el) => el.offsetParent !== null);
      if (!items.length) { event.preventDefault(); sheet.focus(); return; }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (event.shiftKey && (active === first || active === sheet || !sheet.contains(active))) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (active === last || !sheet.contains(active))) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      cancelAnimationFrame(focusTimer);
      document.removeEventListener('keydown', onKeyDown);
      document.documentElement.style.overflow = previousOverflow;
      if (previousFocus instanceof HTMLElement && previousFocus.isConnected) previousFocus.focus({ preventScroll: true });
    };
  }, [showMobileMenu]);

    const renderContent = () => {
        switch (activeTab) {
            case 'dashboard':     return <DashboardHome stats={stats} />;
            case 'users':         return <UserManagement />;
            case 'bots':          return <BotManagement />;
            case 'accounts':      return <AccountManagement />;
            case 'correos':        return <EmailCampaigns />;
            case 'announcements': return <AnnouncementManagement />;
            case 'precios':       return <PriceManagement />;
            case 'historial':     return <HistorialAdmin />;
            case 'purchases':     return <CreditRequests />;
            case 'promos':        return <PromoRequests />;
            case 'banners':       return <BannersManagement />;
            case 'settings':      return <SettingsManagement />;
            case 'security':      return <SecurityPanel />;
            case 'auditoria':     return <AuditoriaPanel />;
            case 'whatsapp':      return <WhatsAppPanel />;
            case 'testdni':       return <TestDniPanel />;
            case 'banned_ips':    return <BannedIpsPanel />;
            case 'errores':       return <ErrorIncidentsPanel />;
            default:              return <DashboardHome stats={stats} />;
        }
    };

    return (
        <div className="flex h-[100dvh] overflow-hidden bg-slate-50 font-body text-slate-900 dark:bg-slate-950 dark:text-white">

            {/* ── Desktop Sidebar ─────────────────────────────────────────── */}
            <aside className="z-20 hidden w-60 shrink-0 flex-col border-r border-slate-200/80 bg-white shadow-[0_0_40px_-20px_rgba(15,23,42,0.28)] dark:border-slate-700/70 dark:bg-slate-900 dark:shadow-[0_0_50px_-16px_rgba(0,0,0,0.9)] md:flex">
                <div className="shrink-0 border-b border-slate-100 px-4 py-4 dark:border-slate-800">
                    <div className="flex items-center gap-2.5"><img src="/logo.png" alt="" className="h-8 w-auto max-w-[52px] shrink-0 object-contain" /><div className="min-w-0"><p className="text-[15px] font-medium tracking-[-0.01em] text-slate-900 dark:text-white">
                        Bot DNI
                    </p>
                    <p className="text-[11px] text-slate-400 mt-0.5 dark:text-slate-500">Administración</p>
 </div>
 </div>
 </div>

                <nav data-lenis-prevent className="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain px-2.5 py-2 scrollbar-gutter-stable">
                    {NAV_GROUPS.map((group, i) => (
                        <div key={i}>
                            <p className="mb-1.5 px-2.5 text-[10px] font-medium uppercase tracking-[0.12em] text-slate-400 dark:text-slate-500">
                                {group.title}
                            </p>
                            <div className="space-y-0.5">
                                {group.items.map(item => (
                                    <NavButton
                                        key={item.id}
                                        active={activeTab === item.id}
                                        onClick={() => setActiveTab(item.id)}
                                        icon={item.icon}
                                        label={item.label}
                                    />
                                ))}
                            </div>
                        </div>
                    ))}
                </nav>

                <div className="shrink-0 space-y-0.5 border-t border-slate-200/80 p-2.5 dark:border-slate-800">
                    {onBackToHome && (
                        <button
                            onClick={onBackToHome}
                            className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[12px] font-medium text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-900 dark:hover:text-white"
                        >
                            <span className="material-icons-round text-[20px]">home</span>
                            Volver a la web
                        </button>
                    )}
                    <button
                        onClick={logout}
                        className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[12px] font-medium text-slate-500 transition-colors hover:bg-slate-100 hover:text-red-600 dark:text-slate-400 dark:hover:bg-slate-900 dark:hover:text-red-400"
                    >
                        <span className="material-icons-round text-[17px]">logout</span>
                        Cerrar sesión
                    </button>
                </div>
            </aside>

            {/* ── Main Area ──────────────────────────────────────────────── */}
            <div className="flex-1 flex flex-col min-w-0 relative overflow-hidden">

                {/* Mobile top bar */}
                <div className="flex shrink-0 items-center justify-between border-b border-slate-200/80 bg-white px-4 py-2.5 dark:border-slate-800 dark:bg-slate-950 md:hidden">
                    <p className="text-[14px] font-medium text-slate-900 dark:text-white">
                        Bot DNI
                    </p>
          <button onClick={logout} aria-label="Cerrar sesión" className="flex size-10 items-center justify-center rounded-lg text-slate-500 transition-colors hover:bg-slate-100 focus-ring dark:text-slate-400 dark:hover:bg-slate-900">
                        <span aria-hidden="true" className="material-icons-round text-xl">logout</span>
                    </button>
                </div>

                {/* Scrollable Content */}
                <div tabIndex={0} role="region" aria-label="Contenido del panel" data-lenis-prevent className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4 pb-20 scroll-smooth md:p-6 md:pb-6">
                <h1 className="sr-only">Administración de Bot DNI</h1>
                    {loading ? (
                        <div className="flex flex-col items-center justify-center h-full gap-3">
                            <div className="size-7 animate-spin rounded-full border border-slate-200 border-t-slate-900 dark:border-slate-700 dark:border-t-white" />
                            <p className="text-[12px] text-slate-500 dark:text-slate-400">Cargando panel…</p>
                        </div>
                    ) : (
                        <AnimatePresence mode="wait">
                            <motion.div
                                key={activeTab}
                                initial={{ opacity: 0 }}
                                animate={{ opacity: 1 }}
                                exit={{ opacity: 0 }}
                                transition={{ duration: 0.15 }}
                                className="w-full max-w-full"
                            >
                                <ErrorBanner mensaje={errorCarga} onReintentar={() => { setErrorCarga(null); fetchStats(); }} />
                            <Suspense fallback={<SectionSkeleton />}>
                                    {renderContent()}
                                </Suspense>
                            </motion.div>
                        </AnimatePresence>
                    )}
                </div>

                {/* ── Apple-Style Mobile Bottom Tab Bar ──────────── */}
                <nav
                    aria-label="Navegación admin"
                    className="fixed bottom-0 left-0 right-0 z-30 border-t border-slate-200/70 bg-white/95 px-2 pb-[env(safe-area-inset-bottom)] backdrop-blur-xl dark:border-slate-800 dark:bg-slate-950/95 md:hidden"
                >
                    <div className="flex justify-between items-center h-16 max-w-sm mx-auto">
                        {[
                            { id: 'dashboard', icon: 'dashboard', label: 'Inicio' },
                            { id: 'users', icon: 'group', label: 'Usuarios' },
                            { id: 'purchases', icon: 'point_of_sale', label: 'Ventas' },
                            { id: 'menu', icon: 'menu', label: 'Menú' }
                        ].map(({ id, icon, label }) => {
                            const isActive = id === 'menu' ? showMobileMenu : activeTab === id;
                            return (
                                <button
              ref={id === 'menu' ? mobileMenuBtnRef : undefined}
              aria-expanded={id === 'menu' ? showMobileMenu : undefined}
              aria-controls={id === 'menu' ? 'admin-mobile-sheet' : undefined}
              aria-current={id !== 'menu' && isActive ? 'page' : undefined}
                                    key={id}
                                    onClick={() => id === 'menu' ? setShowMobileMenu(true) : setActiveTab(id)}
                                    className={`relative flex h-full flex-1 flex-col items-center justify-center gap-1 transition-colors ${isActive ? 'text-primary dark:text-primary-dark' : 'text-slate-400 hover:text-slate-700 dark:text-slate-500 dark:hover:text-slate-200'}`}
                                >
                                    <span aria-hidden="true" className={`material-icons-round text-[20px] transition-transform ${isActive ? 'scale-105' : ''}`}>
                                        {icon}
                                    </span>
                                    <span className="text-[10px] font-medium leading-none">{label}</span>
            {isActive && <span className="absolute top-1.5 h-0.5 w-5 rounded-full bg-primary dark:bg-primary-dark" aria-hidden="true" />}
                                </button>
                            );
                        })}
                    </div>
                </nav>

                {/* ── Mobile Menu Bottom Sheet ──────────── */}
                <AnimatePresence>
                    {showMobileMenu && (
                        <>
                            {/* Backdrop */}
                            <motion.div
                                initial={{ opacity: 0 }}
                                animate={{ opacity: 1 }}
                                exit={{ opacity: 0 }}
                                onClick={() => setShowMobileMenu(false)}
                                className="fixed inset-0 z-40 bg-slate-950/60 backdrop-blur-[2px] md:hidden"
                            />
                            {/* Sheet */}
                            <motion.div
        ref={mobileSheetRef}
        id="admin-mobile-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby="admin-mobile-menu-title"
        tabIndex={-1}
                                initial={{ y: '100%' }}
                                animate={{ y: 0 }}
                                exit={{ y: '100%' }}
                                transition={{ type: 'spring', damping: 25, stiffness: 200 }}
                                className="fixed bottom-0 left-0 right-0 z-50 flex max-h-[85dvh] flex-col rounded-t-2xl border border-slate-200/80 bg-white shadow-[0_-24px_80px_-28px_rgba(15,23,42,0.45)] outline-none dark:border-slate-700/60 dark:bg-slate-900 dark:shadow-[0_-30px_90px_-28px_rgba(0,0,0,0.95)] md:hidden"
                            >
                                <div className="flex justify-center pt-3 pb-2 shrink-0">
                                    <div className="h-1 w-10 rounded-full bg-slate-300 dark:bg-slate-600" />
                                </div>
                                <div className="px-6 pb-2 shrink-0 flex justify-between items-center">
                                    <h2 id="admin-mobile-menu-title" className="text-[17px] font-medium text-slate-900 dark:text-white">Menú</h2>
                                    <button onClick={() => setShowMobileMenu(false)} aria-label="Cerrar menú" className="flex size-11 items-center justify-center rounded-full bg-slate-100 text-slate-500 transition-colors hover:bg-slate-200 focus-ring dark:bg-slate-800 dark:hover:bg-slate-700">
                                        <span aria-hidden="true" className="material-icons-round text-xl">close</span>
                                    </button>
                                </div>
                                <div data-lenis-prevent className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pb-[max(1.5rem,var(--safe-bottom))] space-y-4">
                                    {NAV_GROUPS.map((group, i) => (
                                        <div key={i}>
                                            <p className="mb-1.5 px-2.5 text-[10px] font-medium uppercase tracking-[0.12em] text-slate-400 dark:text-slate-500">
                                                {group.title}
                                            </p>
                                            <div className="space-y-1">
                                                {group.items.map(item => (
                                                    <button
                                                        key={item.id}
                                                        onClick={() => {
                                                            setActiveTab(item.id);
                                                            setShowMobileMenu(false);
                                                        }}
                  aria-current={activeTab === item.id ? 'page' : undefined}
                                                        className={`w-full flex items-center gap-4 px-4 py-3.5 rounded-xl transition-colors ${activeTab === item.id ? 'bg-primary/10 text-primary dark:bg-primary-dark/15 dark:text-primary-dark' : 'text-slate-700 dark:text-slate-300 active:bg-slate-100 dark:active:bg-slate-800'}`}
                                                    >
                                                        <span aria-hidden="true" className={`material-icons-round text-[22px] ${activeTab === item.id ? 'text-primary dark:text-primary-dark' : 'text-slate-400 dark:text-slate-500'}`}>
                                                            {item.icon}
                                                        </span>
                                                        <span className="text-sm font-semibold">{item.label}</span>
                                                    </button>
                                                ))}
                                            </div>
                                        </div>
                                    ))}
                                    
                                    <div className="my-2 border-t border-slate-100 dark:border-slate-800" />
                                    
                                    <button
                                        onClick={() => {
                                            setShowMobileMenu(false);
                                            if(onBackToHome) onBackToHome();
                                        }}
                                        className="w-full flex items-center gap-4 px-4 py-3.5 rounded-xl text-slate-700 dark:text-slate-300 active:bg-slate-100 dark:active:bg-slate-800"
                                    >
                                        <span className="material-icons-round text-[22px] text-slate-400">home</span>
                                        <span className="text-sm font-semibold">Volver a la web</span>
                                    </button>
                                </div>
                            </motion.div>
                        </>
                    )}
                </AnimatePresence>
            </div>
        </div>
    );
}
