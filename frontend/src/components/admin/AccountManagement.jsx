import { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import AlertModal from '../AlertModal';
import ConfirmationModal from './ConfirmationModal';
import { getApiUrl } from '../../utils/api';
import { ERRORES_RED } from '../../utils/mensajes';

// ─── Roles ────────────────────────────────────────────────────────────────
// 'free'    → solo consultas gratuitas (los bots del pool gratis)
// 'premium' → solo consultas de pago (@Bitxdatabot)
// 'both'    → ambas
const ROLES = [
    { value: 'free', label: 'Solo gratis', icon: 'savings', color: 'text-emerald-600 bg-emerald-50 dark:bg-emerald-900/20' },
    { value: 'premium', label: 'Solo premium', icon: 'workspace_premium', color: 'text-amber-600 bg-amber-50 dark:bg-amber-900/20' },
    { value: 'both', label: 'Ambas', icon: 'hub', color: 'text-indigo-600 bg-indigo-50 dark:bg-indigo-900/20' },
];

const roleInfo = (value) => ROLES.find(r => r.value === value) || ROLES[0];

function AccountSkeleton() {
    return (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 animate-pulse">
            {[1, 2, 3].map(i => (
                <div key={i} className="h-40 bg-slate-100 dark:bg-slate-800/50 rounded-xl border border-slate-200 dark:border-slate-700" />
            ))}
        </div>
    );
}

const inputCls = "w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 focus:border-slate-300 outline-none text-sm font-medium dark:text-white transition";
const labelCls = "text-[10px] font-semibold text-slate-400 ml-1";

export default function AccountManagement() {
    const [accounts, setAccounts] = useState([]);
    const [summary, setSummary] = useState({ free_count: 0, has_premium: false });
    const [loading, setLoading] = useState(true);
    const [alert, setAlert] = useState({ isOpen: false, type: 'info', title: '', message: '' });
    const [confirm, setConfirm] = useState({ isOpen: false, account: null });
    const [testing, setTesting] = useState(null);

    // Alta por login interactivo
    const [showLogin, setShowLogin] = useState(false);
    const [step, setStep] = useState(1);
    const [loginForm, setLoginForm] = useState({
        api_id: '', api_hash: '', phone: '', code: '', password: '',
        label: '', role: 'free', priority: 30,
    });
    const [loginToken, setLoginToken] = useState(null);
    const [verified, setVerified] = useState(null);
    const [busy, setBusy] = useState(false);

    // Modo de alta: 'paste' (pegar session_string, el fiable) o 'login'.
    const [mode, setMode] = useState('paste');
    const [pasteForm, setPasteForm] = useState({
        label: '', session_string: '', role: 'free', priority: 30,
    });

    useEffect(() => { loadAccounts(); }, []);

    const authHeaders = () => ({
        'Authorization': `Bearer ${localStorage.getItem('token')}`,
        'Content-Type': 'application/json',
    });

    const loadAccounts = async () => {
        setLoading(true);
        try {
            const res = await fetch(getApiUrl('/api/admin/accounts'), { headers: authHeaders() });
            if (res.ok) {
                const data = await res.json();
                setAccounts(data.accounts || []);
                setSummary({
                    free_count: data.free_count || 0,
                    has_premium: !!data.has_premium,
                });
            }
        } catch {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo cargar', message: ERRORES_RED.sinConexion });
        } finally { setLoading(false); }
    };

    const handleTest = async (account) => {
        setTesting(account.id);
        try {
            const res = await fetch(getApiUrl(`/api/admin/accounts/${account.id}/test`), {
                method: 'POST', headers: authHeaders(),
            });
            const data = await res.json();
            if (data.ok) {
                const who = data.name || data.username || data.phone || 'cuenta';
                setAlert({ isOpen: true, type: 'success', title: 'Cuenta activa', message: `La sesión responde como ${who}.` });
            } else {
                setAlert({ isOpen: true, type: 'error', title: 'La sesión no responde', message: data.error || 'No se pudo verificar la cuenta.' });
            }
            loadAccounts();
        } catch {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo probar', message: ERRORES_RED.sinConexion });
        } finally { setTesting(null); }
    };

    const handleRoleChange = async (account, role) => {
        try {
            const res = await fetch(getApiUrl(`/api/admin/accounts/${account.id}`), {
                method: 'PUT', headers: authHeaders(), body: JSON.stringify({ role }),
            });
            if (!res.ok) throw new Error();
            loadAccounts();
        } catch {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo actualizar', message: ERRORES_RED.sinConexion });
        }
    };

    const handleToggle = async (account) => {
        try {
            const res = await fetch(getApiUrl(`/api/admin/accounts/${account.id}`), {
                method: 'PUT', headers: authHeaders(),
                body: JSON.stringify({ enabled: !account.enabled }),
            });
            if (!res.ok) throw new Error();
            loadAccounts();
        } catch {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo actualizar', message: ERRORES_RED.sinConexion });
        }
    };

    const handleDelete = async () => {
        if (!confirm.account) return;
        try {
            const res = await fetch(getApiUrl(`/api/admin/accounts/${confirm.account.id}`), {
                method: 'DELETE', headers: authHeaders(),
            });
            if (!res.ok) throw new Error();
            setConfirm({ isOpen: false, account: null });
            loadAccounts();
        } catch {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo eliminar', message: ERRORES_RED.sinConexion });
        }
    };

    // ── Alta interactiva ─────────────────────────────────────────────────
    const resetLogin = () => {
        setStep(1); setLoginToken(null); setVerified(null); setBusy(false);
        setLoginForm({ api_id: '', api_hash: '', phone: '', code: '', password: '', label: '', role: 'free', priority: 30 });
        setPasteForm({ label: '', session_string: '', role: 'free', priority: 30 });
    };

    const savePasted = async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
            const res = await fetch(getApiUrl('/api/admin/accounts/paste'), {
                method: 'POST', headers: authHeaders(),
                body: JSON.stringify({
                    label: pasteForm.label.trim() || 'Cuenta nueva',
                    session_string: pasteForm.session_string.trim(),
                    role: pasteForm.role,
                    priority: Number(pasteForm.priority) || 30,
                }),
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || 'No se pudo guardar la cuenta');

            if (data.test?.ok) {
                const who = data.test.name || data.test.username || data.test.phone || 'la cuenta';
                setAlert({ isOpen: true, type: 'success', title: 'Cuenta añadida y verificada', message: `La sesión responde como ${who}.` });
            } else {
                setAlert({
                    isOpen: true, type: 'error', title: 'Guardada, pero la sesión no responde',
                    message: data.test?.error || 'La cuenta quedó registrada pero Telegram no la autorizó. Revisa el session_string.',
                });
            }
            setShowLogin(false);
            resetLogin();
            loadAccounts();
        } catch (err) {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo guardar', message: err.message || ERRORES_RED.sinConexion });
        } finally { setBusy(false); }
    };

    const startLogin = async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
            const res = await fetch(getApiUrl('/api/admin/accounts/login/start'), {
                method: 'POST', headers: authHeaders(),
                body: JSON.stringify({
                    api_id: Number(loginForm.api_id),
                    api_hash: loginForm.api_hash.trim(),
                    phone: loginForm.phone.trim(),
                }),
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || 'No se pudo enviar el código');
            setLoginToken(data.login_token);
            setStep(2);
        } catch (err) {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo enviar el código', message: err.message || ERRORES_RED.sinConexion });
        } finally { setBusy(false); }
    };

    const verifyLogin = async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
            const res = await fetch(getApiUrl('/api/admin/accounts/login/verify'), {
                method: 'POST', headers: authHeaders(),
                body: JSON.stringify({
                    login_token: loginToken,
                    code: loginForm.code.trim(),
                    password: loginForm.password.trim() || null,
                }),
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || 'No se pudo verificar el código');
            setVerified(data);
            setLoginForm(f => ({
                ...f,
                label: f.label || data.name || data.username || `Cuenta ${data.phone || ''}`.trim(),
            }));
            setStep(3);
        } catch (err) {
            setAlert({ isOpen: true, type: 'error', title: 'Código no aceptado', message: err.message || ERRORES_RED.sinConexion });
        } finally { setBusy(false); }
    };

    const saveLogin = async (e) => {
        e.preventDefault();
        if (!verified) return;
        setBusy(true);
        try {
            const res = await fetch(getApiUrl('/api/admin/accounts/login/save'), {
                method: 'POST', headers: authHeaders(),
                body: JSON.stringify({
                    label: loginForm.label.trim() || 'Cuenta nueva',
                    api_id: verified.api_id,
                    api_hash: verified.api_hash,
                    session_string: verified.session_string,
                    role: loginForm.role,
                    priority: Number(loginForm.priority) || 30,
                }),
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || 'No se pudo guardar la cuenta');
            setAlert({ isOpen: true, type: 'success', title: 'Cuenta añadida', message: 'La cuenta ya está disponible para las consultas.' });
            setShowLogin(false);
            resetLogin();
            loadAccounts();
        } catch (err) {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo guardar', message: err.message || ERRORES_RED.sinConexion });
        } finally { setBusy(false); }
    };

    return (
        <div className="space-y-6 w-full">
            <AlertModal isOpen={alert.isOpen} onClose={() => setAlert({ ...alert, isOpen: false })} title={alert.title} message={alert.message} type={alert.type} />
            <ConfirmationModal
                isOpen={confirm.isOpen}
                onClose={() => setConfirm({ isOpen: false, account: null })}
                onConfirm={handleDelete}
                title="Eliminar cuenta"
                message={`¿Eliminar la cuenta ${confirm.account?.label}? Las consultas que hacía pasarán a las demás cuentas.`}
                type="danger"
            />

            {/* Header */}
            <div className="flex flex-col lg:flex-row justify-between items-start lg:items-center gap-4">
                <div>
                    <h2 className="text-[20px] font-medium tracking-[-0.02em] text-slate-900 dark:text-white">Cuentas de Telegram</h2>
                    <p className="text-slate-500 dark:text-slate-400 mt-1 text-xs md:text-sm font-medium">
                        Decide qué cuenta hace las consultas gratis y cuál las premium.
                    </p>
                </div>
                <div className="flex flex-row items-center gap-2 w-full lg:w-auto mt-2 lg:mt-0">
                    <button onClick={loadAccounts} aria-label="Recargar cuentas" className={`w-[46px] h-[46px] shrink-0 flex items-center justify-center rounded-xl bg-white dark:bg-slate-900 border border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-700 transition shadow-sm active:scale-90 ${loading ? 'animate-spin' : ''}`}>
                        <span className="material-icons-round text-slate-400">refresh</span>
                    </button>
                    <button onClick={() => { setShowLogin(v => !v); if (showLogin) resetLogin(); }}
                        className={`flex-1 lg:min-w-[200px] h-[46px] flex items-center justify-center gap-2 ${showLogin ? 'bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-white' : 'bg-slate-900 text-white shadow-lg shadow-slate-900/10'} rounded-xl font-semibold text-[11px] md:text-xs transition active:scale-95`}>
                        <span className="material-icons-round text-[18px] md:text-[20px]">{showLogin ? 'close' : 'person_add'}</span>
                        <span>{showLogin ? 'Cancelar' : 'Añadir cuenta'}</span>
                    </button>
                </div>
            </div>

            {/* Resumen */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="rounded-xl border border-slate-100 dark:border-slate-800 bg-white dark:bg-slate-900 p-4">
                    <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-400">Cuentas para consultas gratis</p>
                    <p className={`mt-1 text-2xl font-semibold ${summary.free_count > 0 ? 'text-emerald-600' : 'text-red-500'}`}>
                        {summary.free_count}
                    </p>
                    <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                        {summary.free_count > 0
                            ? 'Los bots gratis reparten las consultas entre ellas.'
                            : 'Sin cuentas gratis: las consultas gratuitas van a fallar.'}
                    </p>
                </div>
                <div className="rounded-xl border border-slate-100 dark:border-slate-800 bg-white dark:bg-slate-900 p-4">
                    <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-400">Cuenta premium</p>
                    <p className={`mt-1 text-2xl font-semibold ${summary.has_premium ? 'text-emerald-600' : 'text-red-500'}`}>
                        {summary.has_premium ? 'Activa' : 'Falta'}
                    </p>
                    <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                        {summary.has_premium
                            ? 'Las consultas de pago tienen cuenta asignada.'
                            : 'Ninguna cuenta tiene rol premium: las consultas de pago fallarán.'}
                    </p>
                </div>
            </div>

            {/* Alta interactiva */}
            <AnimatePresence>
                {showLogin && (
                    <motion.div initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }}
                        className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl p-6 space-y-5 shadow-sm">
                        <div className="flex items-center gap-3 border-b border-slate-100 dark:border-slate-700 pb-4">
                            <div className="w-10 h-10 rounded-full bg-slate-900/10 dark:bg-slate-800 text-slate-900 dark:text-white flex items-center justify-center">
                                <span className="material-icons-round text-[22px]">login</span>
                            </div>
                            <div>
                                <h3 className="font-semibold text-slate-900 dark:text-white tracking-tight">Añadir una cuenta</h3>
                                <p className="text-[11px] text-slate-500 dark:text-slate-400">
                                    {mode === 'paste'
                                        ? 'Pega el session_string que generaste con el script.'
                                        : `Paso ${step} de 3 · ${step === 1 ? 'credenciales de la app' : step === 2 ? 'código de Telegram' : 'guardar la cuenta'}`}
                                </p>
                            </div>
                        </div>

                        {/* Selector de modo */}
                        <div className="flex gap-2">
                            <button type="button" onClick={() => setMode('paste')}
                                className={`flex-1 px-3 py-2 rounded-lg text-[11px] font-semibold border transition ${mode === 'paste'
                                    ? 'bg-slate-900 text-white border-slate-900'
                                    : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-500'}`}>
                                Pegar sesión (recomendado)
                            </button>
                            <button type="button" onClick={() => setMode('login')}
                                className={`flex-1 px-3 py-2 rounded-lg text-[11px] font-semibold border transition ${mode === 'login'
                                    ? 'bg-slate-900 text-white border-slate-900'
                                    : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-500'}`}>
                                Iniciar sesión aquí
                            </button>
                        </div>

                        {mode === 'paste' && (
                            <form onSubmit={savePasted} className="space-y-4">
                                <div className="rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-100 dark:border-slate-700 p-3">
                                    <p className="text-[11px] text-slate-600 dark:text-slate-300 leading-relaxed">
                                        Ejecuta <code className="font-mono font-bold">python auth_nueva_cuenta.py</code> en la carpeta
                                        <code className="font-mono font-bold"> backend</code>. Te dará un session_string.
                                        Pégalo aquí abajo.
                                    </p>
                                </div>
                                <div className="space-y-1.5">
                                    <label className={labelCls}>Session string</label>
                                    <textarea value={pasteForm.session_string} onChange={e => setPasteForm(f => ({ ...f, session_string: e.target.value }))}
                                        placeholder="1AZWar..." rows={4} required
                                        className={`${inputCls} font-mono text-[11px] resize-y`} />
                                </div>
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                    <div className="space-y-1.5">
                                        <label className={labelCls}>Nombre de la cuenta</label>
                                        <input value={pasteForm.label} onChange={e => setPasteForm(f => ({ ...f, label: e.target.value }))}
                                            placeholder="Cuenta 3" className={inputCls} required />
                                    </div>
                                    <div className="space-y-1.5">
                                        <label className={labelCls}>Para qué sirve</label>
                                        <select value={pasteForm.role} onChange={e => setPasteForm(f => ({ ...f, role: e.target.value }))}
                                            className={`${inputCls} appearance-none cursor-pointer`}>
                                            {ROLES.map(r => <option key={r.value} value={r.value}>{r.label}</option>)}
                                        </select>
                                    </div>
                                </div>
                                <div className="space-y-1.5">
                                    <label className={labelCls}>Prioridad (menor = se usa primero)</label>
                                    <input type="number" value={pasteForm.priority} onChange={e => setPasteForm(f => ({ ...f, priority: e.target.value }))}
                                        className={inputCls} />
                                </div>
                                <div className="flex justify-end">
                                    <button type="submit" disabled={busy} className="px-8 py-3 bg-slate-900 hover:bg-slate-700 text-white font-semibold rounded-xl text-[11px] shadow-lg shadow-slate-900/10 transition active:scale-95 disabled:opacity-50">
                                        {busy ? 'Guardando y verificando…' : 'Guardar cuenta'}
                                    </button>
                                </div>
                            </form>
                        )}

                        {mode === 'login' && step === 1 && (
                            <form onSubmit={startLogin} className="space-y-4">
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                    <div className="space-y-1.5">
                                        <label className={labelCls}>API ID</label>
                                        <input type="number" value={loginForm.api_id} onChange={e => setLoginForm(f => ({ ...f, api_id: e.target.value }))}
                                            placeholder="12345678" className={inputCls} required />
                                    </div>
                                    <div className="space-y-1.5">
                                        <label className={labelCls}>API HASH</label>
                                        <input value={loginForm.api_hash} onChange={e => setLoginForm(f => ({ ...f, api_hash: e.target.value }))}
                                            placeholder="0123456789abcdef0123456789abcdef" className={inputCls} required />
                                    </div>
                                </div>
                                <div className="space-y-1.5">
                                    <label className={labelCls}>Número de teléfono (con código de país)</label>
                                    <input value={loginForm.phone} onChange={e => setLoginForm(f => ({ ...f, phone: e.target.value }))}
                                        placeholder="+51987654321" className={inputCls} required />
                                </div>
                                <p className="text-[11px] text-slate-500 dark:text-slate-400">
                                    Telegram enviará un código a esa cuenta. El API ID y el HASH son los de my.telegram.org.
                                </p>
                                <div className="flex justify-end">
                                    <button type="submit" disabled={busy} className="px-8 py-3 bg-slate-900 hover:bg-slate-700 text-white font-semibold rounded-xl text-[11px] shadow-lg shadow-slate-900/10 transition active:scale-95 disabled:opacity-50">
                                        {busy ? 'Enviando…' : 'Enviar código'}
                                    </button>
                                </div>
                            </form>
                        )}

                        {step === 2 && (
                            <form onSubmit={verifyLogin} className="space-y-4">
                                <div className="space-y-1.5">
                                    <label className={labelCls}>Código que llegó a Telegram</label>
                                    <input value={loginForm.code} onChange={e => setLoginForm(f => ({ ...f, code: e.target.value }))}
                                        placeholder="12345" className={inputCls} required autoFocus />
                                </div>
                                <div className="space-y-1.5">
                                    <label className={labelCls}>Contraseña de verificación en dos pasos (si la tiene)</label>
                                    <input type="password" value={loginForm.password} onChange={e => setLoginForm(f => ({ ...f, password: e.target.value }))}
                                        placeholder="Déjalo vacío si no usas 2FA" className={inputCls} />
                                </div>
                                <div className="flex justify-between items-center pt-1">
                                    <button type="button" onClick={() => { setStep(1); setLoginToken(null); }} className="text-[11px] font-semibold text-slate-500 hover:text-slate-900 dark:hover:text-white transition">
                                        Volver
                                    </button>
                                    <button type="submit" disabled={busy} className="px-8 py-3 bg-slate-900 hover:bg-slate-700 text-white font-semibold rounded-xl text-[11px] shadow-lg shadow-slate-900/10 transition active:scale-95 disabled:opacity-50">
                                        {busy ? 'Verificando…' : 'Verificar código'}
                                    </button>
                                </div>
                            </form>
                        )}

                        {step === 3 && verified && (
                            <form onSubmit={saveLogin} className="space-y-4">
                                <div className="rounded-xl bg-emerald-50 dark:bg-emerald-900/20 border border-emerald-100 dark:border-emerald-900/40 p-3">
                                    <p className="text-[11px] font-semibold text-emerald-700 dark:text-emerald-400">
                                        Sesión verificada{verified.name ? `: ${verified.name}` : verified.username ? `: @${verified.username}` : ''}
                                    </p>
                                </div>
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                    <div className="space-y-1.5">
                                        <label className={labelCls}>Nombre de la cuenta</label>
                                        <input value={loginForm.label} onChange={e => setLoginForm(f => ({ ...f, label: e.target.value }))}
                                            placeholder="Cuenta 3" className={inputCls} required />
                                    </div>
                                    <div className="space-y-1.5">
                                        <label className={labelCls}>Para qué sirve</label>
                                        <select value={loginForm.role} onChange={e => setLoginForm(f => ({ ...f, role: e.target.value }))}
                                            className={`${inputCls} appearance-none cursor-pointer`}>
                                            {ROLES.map(r => <option key={r.value} value={r.value}>{r.label}</option>)}
                                        </select>
                                    </div>
                                </div>
                                <div className="space-y-1.5">
                                    <label className={labelCls}>Prioridad (menor = se usa primero)</label>
                                    <input type="number" value={loginForm.priority} onChange={e => setLoginForm(f => ({ ...f, priority: e.target.value }))}
                                        className={inputCls} />
                                </div>
                                <div className="flex justify-between items-center pt-1">
                                    <button type="button" onClick={() => setStep(2)} className="text-[11px] font-semibold text-slate-500 hover:text-slate-900 dark:hover:text-white transition">
                                        Volver
                                    </button>
                                    <button type="submit" disabled={busy} className="px-8 py-3 bg-slate-900 hover:bg-slate-700 text-white font-semibold rounded-xl text-[11px] shadow-lg shadow-slate-900/10 transition active:scale-95 disabled:opacity-50">
                                        {busy ? 'Guardando…' : 'Guardar cuenta'}
                                    </button>
                                </div>
                            </form>
                        )}
                    </motion.div>
                )}
            </AnimatePresence>

            {/* Lista */}
            {loading ? <AccountSkeleton /> : (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                    {accounts.length === 0 && (
                        <div className="col-span-full py-20 flex flex-col items-center justify-center text-slate-400 border border-dashed border-slate-100 dark:border-slate-800 rounded-xl gap-3">
                            <span className="material-icons-round text-4xl opacity-20">switch_account</span>
                            <p className="text-xs font-semibold">No hay cuentas registradas</p>
                            <p className="text-[11px] max-w-xs text-center">Añade una cuenta para que las consultas tengan por dónde salir.</p>
                        </div>
                    )}
                    {accounts.map(account => {
                        const info = roleInfo(account.role);
                        const activa = account.enabled && account.connected;
                        return (
                            <motion.div key={account.id} layout initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }}
                                className={`bg-white dark:bg-slate-900 p-5 rounded-xl border shadow-sm flex flex-col gap-4 transition hover:shadow-md
                                    ${activa ? 'border-slate-100 dark:border-slate-700/50' : 'border-amber-100 dark:border-amber-900/30'}`}>

                                <div className="flex items-start justify-between gap-2">
                                    <div className="flex items-center gap-3 min-w-0">
                                        <div className={`w-12 h-12 rounded-xl ${info.color} flex items-center justify-center shrink-0`}>
                                            <span className="material-icons-round text-2xl">{info.icon}</span>
                                        </div>
                                        <div className="min-w-0">
                                            <p className="font-semibold text-sm truncate text-slate-900 dark:text-white tracking-tight">{account.label}</p>
                                            <div className="flex items-center gap-1.5 mt-1">
                                                <div className={`w-2 h-2 rounded-full ${activa ? 'bg-emerald-600 shadow-[0_0_8px_rgba(16,185,129,0.4)]' : 'bg-amber-600'}`} />
                                                <span className={`text-[10px] font-semibold ${activa ? 'text-emerald-600' : 'text-amber-600'}`}>
                                                    {!account.enabled ? 'Desactivada' : account.connected ? 'Conectada' : 'Sin conexión'}
                                                </span>
                                            </div>
                                        </div>
                                    </div>
                                    <button onClick={() => setConfirm({ isOpen: true, account })} aria-label={`Eliminar ${account.label}`}
                                        className="w-9 h-9 flex items-center justify-center shrink-0 rounded-xl hover:bg-red-50 dark:hover:bg-red-900/20 text-red-400 transition active:scale-90">
                                        <span className="material-icons-round text-[18px]">delete</span>
                                    </button>
                                </div>

                                <div className="space-y-2">
                                    <label className="text-[10px] font-semibold text-slate-400">Para qué sirve</label>
                                    <select value={account.role} onChange={e => handleRoleChange(account, e.target.value)}
                                        className="w-full h-10 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 text-xs font-bold dark:text-white outline-none focus:border-slate-300 appearance-none cursor-pointer">
                                        {ROLES.map(r => <option key={r.value} value={r.value}>{r.label}</option>)}
                                    </select>
                                </div>

                                {account.last_status && (
                                    <p className={`text-[10px] font-medium truncate ${account.last_status.startsWith('OK') ? 'text-emerald-600' : 'text-red-500'}`}
                                        title={account.last_status}>
                                        Última prueba: {account.last_status}
                                    </p>
                                )}

                                <div className="mt-auto pt-2 flex items-center gap-2 border-t border-slate-50 dark:border-slate-700/50">
                                    <button onClick={() => handleTest(account)} disabled={testing === account.id}
                                        className="flex-1 h-9 rounded-lg bg-slate-100 dark:bg-slate-800 text-[10px] font-semibold text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700 transition active:scale-95 disabled:opacity-50">
                                        {testing === account.id ? 'Probando…' : 'Probar'}
                                    </button>
                                    <button onClick={() => handleToggle(account)}
                                        className="flex-1 h-9 rounded-lg bg-slate-100 dark:bg-slate-800 text-[10px] font-semibold text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700 transition active:scale-95">
                                        {account.enabled ? 'Desactivar' : 'Activar'}
                                    </button>
                                </div>
                            </motion.div>
                        );
                    })}
                </div>
            )}
        </div>
    );
}
