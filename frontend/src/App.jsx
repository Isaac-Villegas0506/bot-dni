import { useState, useEffect } from 'react';
import { Routes, Route, useNavigate, useLocation, Navigate } from 'react-router-dom';
import { useAuth } from './context/AuthContext';
import { RequireAuth, RequireAdmin } from './router/ProtectedRoute';
import { getApiUrl } from './utils/api';
import { useNotifications } from './hooks/useNotifications';

// Layout
import Header from './components/Header';
import SearchOptionModal from './components/SearchOptionModal';
import AnnouncementModal from './components/AnnouncementModal';
import UserNotificationModal from './components/UserNotificationModal';
import AuthModal from './components/AuthModal';
import WelcomeModal from './components/WelcomeModal';
import ModalLoading from './components/ModalLoading';
import { useLoading } from './context/LoadingContext';
import { createPortal } from 'react-dom';
import MobileNav from './components/MobileNav';
import RouteFallback from './components/ui/RouteFallback';
import PageHeader from './components/ui/PageHeader';
import { PAGE_META } from './config/pageMeta';
import PromoModal from './components/PromoModal';
import UnlimitedExpiredModal from './components/UnlimitedExpiredModal';
import TermsModal from './components/TermsModal';

import { Suspense, lazy } from 'react';

// Pages lazily loaded for Code Splitting
const Home = lazy(() => import('./pages/Home'));
const HistorialPage = lazy(() => import('./pages/Historial'));
const TiendaPage = lazy(() => import('./pages/Tienda'));
const GeneradorPage = lazy(() => import('./pages/Generador'));
const FamiliaresPage = lazy(() => import('./pages/Familiares'));
const TelefonoPage = lazy(() => import('./pages/Telefono'));
const PolicialesPage = lazy(() => import('./pages/Policiales'));
const DelitosPage = lazy(() => import('./components/Delitos'));
const FiscaliaPage = lazy(() => import('./components/Fiscalia'));
const ActasPage = lazy(() => import('./components/Actas'));
const SunatPage = lazy(() => import('./components/Sunat'));
const PropiedadesPage = lazy(() => import('./components/Propiedades'));
const RecetasPage = lazy(() => import('./components/Recetas'));
const PagosRealesPage = lazy(() => import('./pages/PagosReales'));
const VenezolanosPage = lazy(() => import('./pages/Venezolanos'));
const EstudiosPage = lazy(() => import('./pages/Estudios'));
const GastosPage = lazy(() => import('./pages/Gastos'));
const DescansosPage = lazy(() => import('./pages/Descansos'));
const VehiculosPage = lazy(() => import('./pages/Vehiculos'));
const AdminPage = lazy(() => import('./pages/Admin'));
const TermsPage = lazy(() => import('./pages/Terms'));
const FacialPage = lazy(() => import('./pages/Facial'));
const ReferidosPage = lazy(() => import('./pages/Referidos'));
// InfoGlobal se importaba de forma estatica (430 lineas en el bundle inicial)
const InfoGlobalPage = lazy(() => import('./pages/InfoGlobal'));

// --- PARCHE GLOBAL PARA FETCH ---
const originalFetch = window.fetch;
window.fetch = (...args) => {
    if (typeof args[0] === 'string' && args[0].startsWith('/api/')) {
        args[0] = getApiUrl(args[0]);
    }
    return originalFetch(...args);
};

// Mapa de vistas legacy → rutas reales (compatibilidad con Sidebar)
// Si se añade una pestaña nueva hay que registrarla aquí: sin entrada,
// `handleViewChange` cae al fallback '/' y el clic devuelve al inicio.
const VIEW_ROUTES = {
    home: '/', history: '/historial', shop: '/tienda',
    generator: '/generador', familiares: '/familiares',
    telefono: '/telefono', policiales: '/policiales', delitos: '/delitos', vehiculos: '/vehiculos', admin: '/admin',
    terms: '/terminos', facial: '/facial', creditos: '/creditos', fiscalia: '/fiscalia', infoglobal: '/infoglobal',
    actas: '/actas',
    sunat: '/sunat',
    propiedades: '/propiedades',
    recetas: '/recetas',
    'pagos-reales': '/pagos-reales',
    venezolanos: '/venezolanos',
    estudios: '/estudios',
    gastos: '/gastos',
    descansos: '/descansos',
};

const CUSTOM_TITLES = {
    '/historial': 'Historial — Bot DNI',
    '/tienda': 'Tienda de créditos — Bot DNI',
    '/creditos': 'Ganar créditos — Bot DNI',
    '/terminos': 'Términos y condiciones — Bot DNI',
    '/facial': 'Búsqueda facial — Bot DNI',
    '/admin': 'Administración — Bot DNI',
};

export default function App() {
    const navigate = useNavigate();
    const location = useLocation();

    const {
        isLoggedIn, user,
        showAuthModal, setShowAuthModal,
        authMode,
        showWelcomeModal, setShowWelcomeModal,
        login,
        openLoginModal, openRegisterModal,
    } = useAuth();

    const { loading, startedAt, showDonation, closeDonation, cancelLoading } = useLoading();
    const { notifications, markAsRead } = useNotifications();

    const [darkMode, setDarkMode] = useState(() => localStorage.getItem('theme') !== 'light');

    const isAdminRoute = location.pathname === '/admin';
 const pageMeta = PAGE_META[location.pathname];
    useEffect(() => {
        document.title = CUSTOM_TITLES[location.pathname]
            || (PAGE_META[location.pathname] ? `${PAGE_META[location.pathname].title} — Bot DNI` : 'Bot DNI — Consulta Reniec y datos del DNI');
    }, [location.pathname]);
    const [showPromoModal, setShowPromoModal] = useState(false);

    // Dark mode effect
    useEffect(() => {
        document.documentElement.classList.toggle('dark', darkMode);
        localStorage.setItem('theme', darkMode ? 'dark' : 'light');
    }, [darkMode]);

    // Leer código de referido de la URL
    useEffect(() => {
        const queryParams = new URLSearchParams(location.search);
        const ref = queryParams.get('ref');
        if (ref) {
            localStorage.setItem('referralCode', ref);
        }
    }, [location.search]);

    // Lógica para mostrar los Banners dinámicos (carrusel)
    // Solo se programa el timer en la home; el cierre se resuelve derivando del
    // estado (isPromoVisible) en lugar de hacer setState síncrono en el efecto.
    const isPromoAllowed = location.pathname === '/' && isLoggedIn && Boolean(user);

    useEffect(() => {
        if (!isPromoAllowed) return;

        // Si ya se mostró en la última hora, no lo mostramos de nuevo
        const lastShownStr = localStorage.getItem('last_banner_shown_time');
        if (lastShownStr) {
            const lastShown = parseInt(lastShownStr, 10);
            const oneHour = 60 * 60 * 1000;
            if (Date.now() - lastShown < oneHour) return;
        }

        const syncTimer = setTimeout(() => {
            setShowPromoModal(true);
        }, 1500); // 1.5s de retraso para que cargue la app primero

        return () => clearTimeout(syncTimer);
    }, [isPromoAllowed]);

    // El modal solo puede estar abierto si sigue siendo una ruta permitida
    const isPromoVisible = showPromoModal && isPromoAllowed;

    // Compatibilidad con Sidebar/Header que aún usan nombres de vista legacy
    const handleViewChange = (newView) => {
        if (newView === 'home') { navigate('/'); return; }
        navigate(VIEW_ROUTES[newView] || '/');
    };

    return (
        <div className={`relative flex min-h-[100dvh] flex-col overflow-x-hidden font-body text-slate-900 transition-colors duration-300 dark:text-slate-100 ${isAdminRoute
 ? 'h-[100dvh] items-stretch overflow-hidden p-0'
 : 'items-center bg-[var(--color-background-light)] dark:bg-[var(--color-background-dark)]'}`}>

 {/* Header */}
 {!isAdminRoute && (
 <div className="w-full">
 <Header setView={handleViewChange} darkMode={darkMode} setDarkMode={setDarkMode} />
 </div>
 )}

 {/* Main content */}
 <main className={`flex w-full flex-grow flex-col ${isAdminRoute
 ? 'h-full w-full'
 : 'items-center justify-start px-4 pt-6 pb-[calc(5.5rem+var(--safe-bottom))] sm:px-6 md:pb-16 lg:pt-10'}`}>
 <div className={isAdminRoute ? 'contents' : 'flex w-full max-w-5xl flex-col items-center'}>
 {pageMeta && <PageHeader title={pageMeta.title} description={pageMeta.description} />}
 <Suspense fallback={<RouteFallback />}>
 <Routes>
                        <Route path="/" element={<Home darkMode={darkMode} />} />
                        <Route path="/historial" element={<RequireAuth openModalOnFail={true}><HistorialPage /></RequireAuth>} />
                        <Route path="/tienda" element={<RequireAuth openModalOnFail={true}><TiendaPage /></RequireAuth>} />
                        <Route path="/infoglobal" element={<RequireAuth openModalOnFail={true}><InfoGlobalPage /></RequireAuth>} />
                        <Route path="/generador" element={<RequireAuth openModalOnFail={true}><GeneradorPage /></RequireAuth>} />
                        <Route path="/familiares" element={<RequireAuth openModalOnFail={true}><FamiliaresPage /></RequireAuth>} />
                        <Route path="/telefono" element={<RequireAuth openModalOnFail={true}><TelefonoPage /></RequireAuth>} />
                        <Route path="/policiales" element={<RequireAuth openModalOnFail={true}><PolicialesPage /></RequireAuth>} />
                        <Route path="/delitos" element={<RequireAuth openModalOnFail={true}><DelitosPage /></RequireAuth>} />
                        <Route path="/fiscalia" element={<RequireAuth openModalOnFail={true}><FiscaliaPage /></RequireAuth>} />
              <Route path="/actas" element={<RequireAuth openModalOnFail={true}><ActasPage /></RequireAuth>} />
              <Route path="/sunat" element={<RequireAuth openModalOnFail={true}><SunatPage /></RequireAuth>} />
              <Route path="/propiedades" element={<RequireAuth openModalOnFail={true}><PropiedadesPage /></RequireAuth>} />
              <Route path="/recetas" element={<RequireAuth openModalOnFail={true}><RecetasPage /></RequireAuth>} />
              <Route path="/pagos-reales" element={<RequireAuth openModalOnFail={true}><PagosRealesPage /></RequireAuth>} />
              <Route path="/venezolanos" element={<RequireAuth openModalOnFail={true}><VenezolanosPage /></RequireAuth>} />
              <Route path="/estudios" element={<RequireAuth openModalOnFail={true}><EstudiosPage /></RequireAuth>} />
              <Route path="/gastos" element={<RequireAuth openModalOnFail={true}><GastosPage /></RequireAuth>} />
              <Route path="/descansos" element={<RequireAuth openModalOnFail={true}><DescansosPage /></RequireAuth>} />
                        <Route path="/vehiculos" element={<RequireAuth openModalOnFail={true}><VehiculosPage /></RequireAuth>} />
                        <Route path="/facial" element={<RequireAuth openModalOnFail={true}><FacialPage /></RequireAuth>} />
                <Route path="/creditos" element={<RequireAuth openModalOnFail={true}><ReferidosPage /></RequireAuth>} />
                <Route path="/terminos" element={<TermsPage />} />
                <Route path="/admin" element={<RequireAdmin><AdminPage /></RequireAdmin>} />
                <Route path="*" element={<Navigate to="/" replace />} />
                        </Routes>
                    </Suspense>
                </div>
            </main>

            {!isAdminRoute && <MobileNav />}

            {/* Global auth modals — visibles desde cualquier ruta */}
            <AuthModal
                isOpen={showAuthModal}
                onClose={() => setShowAuthModal(false)}
                initialMode={authMode}
                onLoginSuccess={login}
            />
            <WelcomeModal
                isOpen={!isLoggedIn && showWelcomeModal && !showAuthModal}
                onClose={() => setShowWelcomeModal(false)}
                onLogin={openLoginModal}
                onRegister={openRegisterModal}
            />
            <TermsModal />
            {/* Aviso de paquete ilimitado vencido (modal + correo, una vez) */}
            <UnlimitedExpiredModal isLoggedIn={isLoggedIn} />
            
            {/* User Notifications */}
            <PromoModal 
                isOpen={isPromoVisible} 
                onClose={() => {
                    setShowPromoModal(false);
                    localStorage.setItem('last_banner_shown_time', Date.now().toString());
                }} 
            />
            
            {notifications.length > 0 && (
                <UserNotificationModal 
                    notification={notifications[0]} 
                    onClose={markAsRead} 
                />
            )}

            {createPortal(
                <ModalLoading
                    loading={loading}
                    startedAt={startedAt}
                    showDonation={showDonation}
                    onClose={closeDonation}
                    onCancel={cancelLoading}
                />,
                document.body
            )}
        </div>
    );
}
