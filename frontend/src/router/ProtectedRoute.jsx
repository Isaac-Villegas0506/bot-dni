import { Navigate, Link, useLocation } from 'react-router-dom';
import { useEffect } from 'react';
import { useAuth } from '../context/AuthContext';
import { PAGE_META } from '../config/pageMeta';

// ─── Spinner mientras se verifica la sesión ──────────────────────────────────
function AuthLoadingSpinner() {
  return (
    <div className="flex min-h-[50dvh] items-center justify-center">
      <div className="flex flex-col items-center gap-4">
        <div className="h-12 w-12 animate-spin rounded-full border-b-2 border-blue-600" />
        <p className="text-sm font-medium text-slate-500 dark:text-slate-400">
          Verificando sesión…
        </p>
      </div>
    </div>
  );
}

const NOMBRES_EXTRA = {
  '/facial': 'Búsqueda facial',
  '/historial': 'Historial',
  '/tienda': 'Tienda de créditos',
  '/creditos': 'Ganar créditos',
  '/admin': 'Administración',
};

function nombreDeRuta(pathname) {
  return PAGE_META[pathname]?.title || NOMBRES_EXTRA[pathname] || 'Esta función';
}

function AuthRequiredScreen({ featureName, openModalOnFail }) {
  const { openLoginModal, openRegisterModal } = useAuth();

  useEffect(() => {
    if (openModalOnFail) openLoginModal();
  }, [openModalOnFail, openLoginModal]);

  return (
    <section
      aria-labelledby="auth-required-title"
      className="mx-auto flex w-full max-w-lg flex-col items-center rounded-2xl border border-slate-200 bg-white px-6 py-10 text-center shadow-sm dark:border-slate-700 dark:bg-slate-900"
    >
      <span
        className="material-icons-round mb-4 flex h-14 w-14 items-center justify-center rounded-full bg-amber-50 text-[28px] text-amber-700 dark:bg-amber-950/40 dark:text-amber-300"
        aria-hidden="true"
      >
        lock
      </span>
      <h1 id="auth-required-title" className="text-xl font-semibold text-slate-900 dark:text-white">
        {featureName} requiere iniciar sesión
      </h1>
      <p className="mt-2 max-w-sm text-sm leading-6 text-slate-600 dark:text-slate-300">
        Esta consulta usa datos privados y créditos de tu cuenta. Inicia sesión
        para verla. La búsqueda básica por DNI y por nombre sigue disponible sin cuenta.
      </p>
      <div className="mt-6 flex w-full flex-col gap-2 sm:flex-row sm:justify-center">
        <button
          type="button"
          onClick={openLoginModal}
          className="inline-flex min-h-11 items-center justify-center rounded-xl bg-slate-900 px-5 text-sm font-medium text-white transition-colors hover:bg-slate-700 focus-ring dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
        >
          Iniciar sesión
        </button>
        <button
          type="button"
          onClick={openRegisterModal}
          className="inline-flex min-h-11 items-center justify-center rounded-xl border border-slate-300 px-5 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50 focus-ring dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          Crear cuenta
        </button>
      </div>
      <Link to="/" className="mt-5 text-sm font-medium text-blue-700 hover:underline dark:text-blue-300">
        Volver al inicio
      </Link>
    </section>
  );
}

// ─── Requiere login ───────────────────────────────────────────────────────────
// No se renderiza ningún contenido privado antes de validar la sesión.
export function RequireAuth({ children, openModalOnFail = false }) {
  const { isLoggedIn, authLoading } = useAuth();
  const location = useLocation();

  if (authLoading) return <AuthLoadingSpinner />;
  if (!isLoggedIn) {
    return (
      <AuthRequiredScreen
        featureName={nombreDeRuta(location.pathname)}
        openModalOnFail={openModalOnFail}
      />
    );
  }
  return children;
}

// ─── Requiere rol admin ───────────────────────────────────────────────────────
export function RequireAdmin({ children }) {
  const { user, authLoading } = useAuth();

  if (authLoading) return <AuthLoadingSpinner />;
  if (!user) {
    return <AuthRequiredScreen featureName="Administración" openModalOnFail />;
  }
  if (user.role !== 'admin') {
    return <Navigate to="/" replace />;
  }
  return children;
}
