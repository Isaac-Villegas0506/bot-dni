import { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { getApiUrl } from '../utils/api';
import { auth, getRedirectResult } from '../firebaseConfig';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
    const navigate = useNavigate();
    const initialToken = localStorage.getItem('token');

    const [user, setUser] = useState(null);
    const [token, setToken] = useState(initialToken);
    const [isLoggedIn, setIsLoggedIn] = useState(false);
    const [authLoading, setAuthLoading] = useState(Boolean(initialToken));

    // Modal state
    const [showAuthModal, setShowAuthModal] = useState(false);
    const [authMode, setAuthMode] = useState('login');
    const [showWelcomeModal, setShowWelcomeModal] = useState(false);

    // Acción a ejecutar después de un login exitoso (gate de UX no-logueado).
    // Si hay pendingAction, login() NO navega: el usuario se queda donde estaba
    // y la acción solicitada se ejecuta automáticamente.
    const pendingActionRef = useRef(null);

    const logout = useCallback((options = {}) => {
        // El servidor es la autoridad: se revoca el token ANTES (o además) de
        // borrarlo del navegador. Si la red falla, la sesión local se cierra
        // igualmente; el token caducará solo y el backend lo rechazará si se
        // revocó por otra vía ("cerrar todas las sesiones").
        const actual = localStorage.getItem('token');
        if (actual) {
            fetch(getApiUrl('/api/auth/logout'), {
                method: 'POST',
                headers: { 'Authorization': `Bearer ${actual}` },
                // `keepalive` permite completar la petición al navegar fuera.
                keepalive: true,
            }).catch(() => { /* sin red: se limpia local igualmente */ });
        }
        setUser(null);
        setIsLoggedIn(false);
        setToken(null);
        localStorage.removeItem('token');
        localStorage.removeItem('user');
        if (options.redirect !== false) navigate('/');
    }, [navigate]);

    // On mount: validate stored token
    useEffect(() => {
        if (!initialToken) return;

        // Solo se cierra la sesión si el servidor dice EXPLÍCITAMENTE que el
        // token no vale (401/403). Antes se llamaba a logout() ante CUALQUIER
        // fallo, así que un servidor dormido (Render free tarda ~50 s en
        // despertar), un timeout o un corte de red borraban el token y el
        // usuario tenía que volver a entrar aunque su sesión siguiera válida.
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 15000);

        fetch(getApiUrl('/api/auth/me'), {
            headers: { 'Authorization': `Bearer ${initialToken}` },
            signal: controller.signal,
        })
            .then(res => {
                if (res.ok) return res.json();
                // Token caducado o revocado: aquí sí hay que salir.
                if (res.status === 401 || res.status === 403) {
                    const err = new Error('Sesión inválida');
                    err.revocada = true;
                    throw err;
                }
                // 5xx o error del servidor: se conserva la sesión.
                const err = new Error('Servidor no disponible');
                err.temporal = true;
                throw err;
            })
            .then(userData => {
                setUser(userData);
                setToken(initialToken);
                setIsLoggedIn(true);
                try { localStorage.setItem('user', JSON.stringify(userData)); } catch { /* cuota llena */ }
            })
            .catch((e) => {
                if (e?.revocada) {
 // Dejamos que RequireAuth muestre el aviso de la ruta y abra el
 // modal; no expulsamos al usuario al inicio perdiendo el contexto.
 logout({ redirect: false });
                    return;
                }
                // Fallo temporal: se mantiene el token guardado y se restaura
                // la sesión de forma optimista, para que al recargar no tenga
                // que volver a loguearse.
                const guardado = localStorage.getItem('user');
                if (guardado) {
                    try {
                        setUser(JSON.parse(guardado));
                        setToken(initialToken);
                        setIsLoggedIn(true);
                    } catch { /* JSON corrupto: se ignora */ }
                }
            })
            .finally(() => {
                clearTimeout(timeout);
                setAuthLoading(false);
            });
    }, [initialToken, logout]);

    const openLoginModal = useCallback(() => {
        setAuthMode('login');
        setShowAuthModal(true);
        setShowWelcomeModal(false);
    }, []);

    /**
     * Abre el modal de bienvenida cerrando el de auth.
     *
     * Antes cada llamada hacía setShowWelcomeModal(true) por su cuenta y podía
     * quedar el AuthModal abierto debajo con el mismo z-index: el de arriba
     * bloqueaba los clicks y no se podía cerrar ninguno de los dos.
     */
    const openWelcomeModal = useCallback(() => {
        setShowAuthModal(false);
        setShowWelcomeModal(true);
    }, []);

    const openRegisterModal = useCallback(() => {
        setAuthMode('register');
        setShowAuthModal(true);
        setShowWelcomeModal(false);
    }, []);

    /**
     * Gate de acción protegida. Si el usuario está logueado ejecuta `action`
     * inmediatamente. Si no, guarda la acción y abre el modal de login; la
     * acción se ejecuta automáticamente cuando el login completa.
     *
     * Devuelve true si la acción se ejecutó ya; false si quedó pendiente.
     */
    const requireAuth = useCallback((action) => {
        if (isLoggedIn) {
            if (typeof action === 'function') action();
            return true;
        }
        pendingActionRef.current = typeof action === 'function' ? action : null;
        openLoginModal();
        return false;
    }, [isLoggedIn, openLoginModal]);

    const login = useCallback(async (userData, accessToken) => {
        localStorage.setItem('token', accessToken);
        setToken(accessToken);
        setShowAuthModal(false);
        setShowWelcomeModal(false);

        // Si hubo una acción pendiente, no navegamos automáticamente: el usuario
        // se queda en su página y la acción se reanuda. Admin siempre va a /admin.
        const hadPendingAction = pendingActionRef.current != null;

        const finalize = (resolvedUser) => {
            setUser(resolvedUser);
            setIsLoggedIn(true);
            // Se guarda también el usuario: si al recargar el servidor está
            // dormido, la sesión se restaura desde aquí sin obligar a loguearse.
            try { localStorage.setItem('user', JSON.stringify(resolvedUser)); } catch { /* cuota llena */ }
            if (resolvedUser.role === 'admin') {
                navigate('/admin');
            } else if (!hadPendingAction) {
                navigate('/');
            }
            if (pendingActionRef.current) {
                const action = pendingActionRef.current;
                pendingActionRef.current = null;
                // Diferimos para que el state ya esté sincronizado.
                setTimeout(action, 50);
            }
        };

        try {
            const res = await fetch(getApiUrl('/api/auth/me'), {
                headers: { 'Authorization': `Bearer ${accessToken}` }
            });
            if (res.ok) {
                finalize(await res.json());
            } else {
                finalize(userData);
            }
        } catch {
            finalize(userData);
        }
    }, [navigate]);

    // Resultado del login con Google por redirección (respaldo cuando el popup
    // es bloqueado por el navegador). Firebase vuelve a esta página con el
    // usuario autenticado; aquí se intercambia su token por la sesión del backend.
    useEffect(() => {
        let cancelado = false;
        (async () => {
            try {
                const result = await getRedirectResult(auth);
                if (!result) return;
                const idToken = await result.user.getIdToken();
                const referralCode = localStorage.getItem('referralCode');
                const response = await fetch(getApiUrl('/api/auth/firebase-login'), {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ id_token: idToken, referral_code: referralCode }),
                });
                const data = await response.json();
                if (!response.ok) throw new Error(data.detail || 'Error en autenticación con Google');
                if (!cancelado) await login(data.user, data.access_token);
            } catch (err) {
                if (!cancelado) {
                    console.error('Google redirect login error:', err);
                    toast.error('No se pudo completar el inicio de sesión con Google.');
                }
            }
        })();
        return () => { cancelado = true; };
    }, [login]);

    const refreshUser = () => {
        const storedToken = localStorage.getItem('token');
        if (!storedToken) return;
        fetch(getApiUrl('/api/auth/me'), {
            headers: { 'Authorization': `Bearer ${storedToken}` }
        })
            .then(r => r.json())
            .then(userData => setUser(userData))
            .catch(() => { });
    };

    return (
        <AuthContext.Provider value={{
            user, setUser, token, isLoggedIn, authLoading,
            showAuthModal, setShowAuthModal,
            authMode, setAuthMode,
            showWelcomeModal, setShowWelcomeModal,
            login, logout,
            openLoginModal, openRegisterModal, openWelcomeModal,
            requireAuth,
            refreshUser,
        }}>
            {children}
        </AuthContext.Provider>
    );
}

export function useAuth() {
    const ctx = useContext(AuthContext);
    if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
    return ctx;
}
