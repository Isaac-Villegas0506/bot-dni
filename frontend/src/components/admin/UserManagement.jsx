import { useState, useEffect, useCallback } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import AlertModal from '../AlertModal';
import ConfirmationModal from './ConfirmationModal';
import { formatLimaDate, formatLimaTime } from './utils';
import UserDetailPanel from './UserDetailPanel';
import OtpPrompt from './OtpPrompt';
import { getApiUrl } from '../../utils/api';
import { ERRORES_RED } from '../../utils/mensajes';

// ─── Skeleton Component ───────────────────────────────────────────────────
function TableSkeleton() {
    return (
        <div className="space-y-4 animate-pulse">
            {[1, 2, 3, 4, 5].map(i => (
                <div key={i} className="h-16 bg-slate-100 dark:bg-slate-800/50 rounded-xl" />
            ))}
        </div>
    );
}

export default function UserManagement() {
    const [users, setUsers] = useState([]);
    const [loading, setLoading] = useState(false);
    const [selectedUserId, setSelectedUserId] = useState(null);
    const [searchQuery, setSearchQuery] = useState('');
    const [activeFilter, setActiveFilter] = useState('todos'); // 'todos', 'premium', 'admin', 'banned'
    const [modal, setModal] = useState({ isOpen: false, title: '', message: '', type: 'warning', action: null });
    const [alert, setAlert] = useState({ isOpen: false, type: 'info', title: '', message: '' });

    // ─── Paginación + búsqueda en servidor ───────────────────────────────────
    // Antes se pedía `limit=100` fijo y el filtro se aplicaba solo a los
    // usuarios ya cargados: buscar a alguien de otra página devolvía "sin
    // resultados". Ahora búsqueda, filtro y paginación van al backend.
    const POR_PAGINA = 50;
    const [pagina, setPagina] = useState(0);
    const [totalUsuarios, setTotalUsuarios] = useState(0);
    // Texto que se escribe y texto que se consulta (con retardo para no
    // lanzar una petición por tecla).
    const [busquedaAplicada, setBusquedaAplicada] = useState('');

    useEffect(() => {
        const t = setTimeout(() => {
            setBusquedaAplicada(searchQuery.trim());
            setPagina(0);   // una búsqueda nueva empieza por la primera página
        }, 350);
        return () => clearTimeout(t);
    }, [searchQuery]);

    const loadUsers = useCallback(async () => {
        setLoading(true);
        const token = localStorage.getItem('token');
        try {
            const params = new URLSearchParams({
                limit: String(POR_PAGINA),
                offset: String(pagina * POR_PAGINA),
                filtro: activeFilter,
            });
            if (busquedaAplicada) params.set('q', busquedaAplicada);

            const res = await fetch(getApiUrl(`/api/admin/users?${params}`), {
                headers: { 'Authorization': `Bearer ${token}` },
            });
            const data = await res.json();
            // El endpoint devuelve { users, total }; se acepta también el array
            // pelado por compatibilidad con versiones anteriores del backend.
            if (Array.isArray(data)) {
                setUsers(data);
                setTotalUsuarios(data.length);
            } else {
                setUsers(data.users || []);
                setTotalUsuarios(data.total ?? (data.users || []).length);
            }
        } catch {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo cargar', message: ERRORES_RED.sinConexion });
        } finally { setLoading(false); }
    }, [pagina, activeFilter, busquedaAplicada]);

    useEffect(() => { loadUsers(); }, [loadUsers]);

    const totalPaginas = Math.max(1, Math.ceil(totalUsuarios / POR_PAGINA));

    const confirmAction = (title, message, action, type = 'warning') => setModal({ isOpen: true, title, message, action, type });

    const [otpPendiente, setOtpPendiente] = useState(null);

    const handleToggleStatus = async (user, codigo = '') => {
        if (user.role === 'admin') {
            setAlert({ isOpen: true, type: 'warning', title: 'Acción Denegada', message: 'No puedes banear a un administrador.' });
            return { error: 'No puedes banear a un administrador.' };
        }
        const newStatus = user.status === 'active' ? 'banned' : 'active';
        const token = localStorage.getItem('token');
        try {
            const res = await fetch(getApiUrl(`/api/admin/users/${user.id}/status`), {
                method: 'PUT',
                headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    status: newStatus,
                    otp: codigo,
                    reason: newStatus === 'active' ? 'Desbaneo/activación desde el panel' : 'Baneo desde el panel',
                }),
            });
            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                return { error: data.detail || 'No se pudo cambiar el estado de la cuenta.' };
            }
            loadUsers();
            return { ok: true };
        } catch {
            return { error: ERRORES_RED.sinConexion };
        }
    };

    const handleTogglePremium = async (user, codigo = '') => {
        const token = localStorage.getItem('token');
        try {
            const res = await fetch(getApiUrl(`/api/admin/users/${user.id}/premium`), {
                method: 'PUT',
                headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    is_premium: !user.is_premium,
                    otp: codigo,
                    reason: !user.is_premium ? 'Premium otorgado desde el panel' : 'Premium retirado desde el panel',
                }),
            });
            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                return { error: data.detail || 'No se pudo cambiar la membresía.' };
            }
            loadUsers();
            return { ok: true };
        } catch {
            return { error: ERRORES_RED.sinConexion };
        }
    };

    // Banear no pide OTP; desbanear sí.
    const ejecutarCambioEstado = async (u) => {
        if (u.status !== 'active') {
            setOtpPendiente({ tipo: 'estado', user: u });
            return;
        }
        const res = await handleToggleStatus(u);
        if (res?.error) {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo banear', message: res.error });
        }
    };

    // El servidor ya devuelve solo los usuarios que coinciden con la
    // búsqueda y el filtro, así que no se vuelve a filtrar aquí.
    const filteredUsers = users;

    const FILTER_CHIPS = [
        { id: 'todos', label: 'Todos', icon: 'group' },
        { id: 'premium', label: 'Premium', icon: 'star' },
        { id: 'admin', label: 'Admins', icon: 'admin_panel_settings' },
        { id: 'banned', label: 'Baneados', icon: 'block' },
    ];

    return (
        <div className="space-y-6 w-full">
            <ConfirmationModal isOpen={modal.isOpen} onClose={() => setModal({ ...modal, isOpen: false })} onConfirm={modal.action} title={modal.title} message={modal.message} type={modal.type} />
            <AlertModal isOpen={alert.isOpen} onClose={() => setAlert({ ...alert, isOpen: false })} title={alert.title} message={alert.message} type={alert.type}
                errorCode={alert.errorCode || null}
                field={alert.field || null}
                retryable={Boolean(alert.retryable)}
            />

            {/* Header */}
            <div className="flex flex-col lg:flex-row justify-between items-start lg:items-center gap-4">
                <div className="flex items-center gap-4">
                    <div>
                        <h2 className="text-xl md:text-[20px] font-medium tracking-[-0.02em] text-slate-900 dark:text-white">Gestión de Usuarios</h2>
                        <p className="text-slate-500 dark:text-slate-400 mt-0.5 text-sm">Administra roles, estados y accesos.</p>
                    </div>
                    <div className="hidden sm:flex bg-slate-900/15 dark:bg-slate-800/20 text-slate-900 dark:text-white px-3 py-1 rounded-full font-semibold text-sm">
                        {users.length}
                    </div>
                </div>
                
                <div className="flex flex-row items-center gap-2 w-full lg:w-auto mt-2 lg:mt-0">
                    <div className="relative flex-1 lg:min-w-[320px] group w-full">
                        <span className="material-icons-round absolute left-4 top-1/2 -translate-y-1/2 text-slate-500 text-lg transition-colors group-focus-within:text-slate-900 dark:text-slate-300 dark:group-focus-within:text-white">search</span>
                        <input
                            type="text"
                            placeholder="Nombre o correo..."
                            value={searchQuery}
                            onChange={e => setSearchQuery(e.target.value)}
                            className="w-full pl-11 pr-4 h-[46px] bg-white dark:bg-slate-900 border border-slate-100 dark:border-slate-800 rounded-xl focus:border-slate-300 outline-none text-[13px] font-bold dark:text-white transition shadow-sm"
                        />
                    </div>
                    <button 
                        onClick={loadUsers} 
                        title="Actualizar" 
                        className={`w-[46px] h-[46px] shrink-0 flex items-center justify-center rounded-xl bg-white dark:bg-slate-900 border border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-700 transition shadow-sm active:scale-90 ${loading ? 'animate-spin' : ''}`}
                    >
                        <span className="material-icons-round text-slate-400">refresh</span>
                    </button>
                </div>
            </div>

            {/* Quick Filters */}
            <div
                role="tablist"
                aria-label="Filtrar usuarios"
                className="flex gap-2 overflow-x-auto snap-x snap-mandatory pb-2 scrollbar-hide -mx-3 px-3 md:mx-0 md:px-0"
            >
                {FILTER_CHIPS.map(chip => {
                    const isActive = activeFilter === chip.id;
                    return (
                        <button
                            key={chip.id}
                            role="tab"
                            aria-selected={isActive}
                            onClick={() => setActiveFilter(chip.id)}
                            className={`snap-start shrink-0 min-h-[44px] flex items-center gap-2 px-4 rounded-full text-xs md:text-sm font-bold transition border
                                ${isActive
                                    ? 'bg-slate-900 dark:bg-white text-white dark:text-slate-900 border-slate-900 dark:border-white shadow-md'
                                    : 'bg-white dark:bg-slate-900 text-slate-500 dark:text-slate-400 border-slate-200 dark:border-slate-700 hover:border-slate-400'}`}
                        >
                            <span className="material-icons-round text-[18px]" aria-hidden="true">{chip.icon}</span>
                            <span className="whitespace-nowrap">{chip.label}</span>
                        </button>
                    );
                })}
            </div>

            {/* ── Tabla (desktop) ─────────────────────────────────── */}
            <div className="hidden md:block bg-white dark:bg-slate-900 rounded-xl shadow-sm border border-slate-200 dark:border-slate-700 overflow-hidden relative">
                <div className="overflow-x-auto scrollbar-thin scrollbar-thumb-slate-300 dark:scrollbar-thumb-slate-600 scrollbar-track-transparent">
                    <table className="w-full text-left border-collapse min-w-[860px]">
                        <thead className="bg-slate-50 dark:bg-slate-900/50 text-slate-400 dark:text-slate-500 text-[10px] font-semibold ">
                            <tr>
                                <th className="px-5 py-4 flex items-center gap-2">
                                    <span className="material-icons-round text-[14px]">person</span>
                                    Usuario
                                </th>
                                <th className="px-5 py-4">
                                    <div className="flex items-center gap-2">
                                        <span className="material-icons-round text-[14px]">verified</span>
                                        Estado
                                    </div>
                                </th>
                                <th className="px-5 py-4">
                                    <div className="flex items-center gap-2">
                                        <span className="material-icons-round text-[14px]">stars</span>
                                        Membresía
                                    </div>
                                </th>
                                <th className="px-5 py-4">
                                    <div className="flex items-center gap-2">
                                        <span className="material-icons-round text-[14px]">history</span>
                                        Último Acceso
                                    </div>
                                </th>
                                <th className="px-5 py-4 text-right">Acciones</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-700/50">
                            {loading && !users.length ? (
                                <tr>
                                    <td colSpan="5" className="p-5">
                                        <TableSkeleton />
                                    </td>
                                </tr>
                            ) : filteredUsers.length === 0 ? (
                                <tr>
                                    <td colSpan="5" className="px-5 py-20">
                                        <div className="flex flex-col items-center justify-center text-slate-400 gap-3">
                                            <div className="w-16 h-16 bg-slate-50 dark:bg-slate-700/30 rounded-full flex items-center justify-center">
                                                <span className="material-icons-round text-3xl opacity-30">person_search</span>
                                            </div>
                                            <p className="font-bold text-sm">No se encontraron usuarios en esta lista</p>
                                        </div>
                                    </td>
                                </tr>
                            ) : filteredUsers.map(u => (
                                <tr key={u.id} className="group hover:bg-slate-50/80 dark:hover:bg-slate-700/30 transition-colors">
                                    <td className="px-5 py-4">
                                        <div className="flex items-center gap-3">
                                            <div className="w-10 h-10 rounded-full bg-slate-100 dark:bg-slate-700 flex items-center justify-center text-slate-600 dark:text-slate-100 font-bold text-sm shrink-0 border border-white dark:border-slate-800">
                                                {u.full_name ? u.full_name.charAt(0).toUpperCase() : '?'}
                                            </div>
                                            <div className="min-w-0">
                                                <div className="font-bold text-slate-900 dark:text-white text-sm truncate">{u.full_name || 'Sin nombre'}</div>
                                                <div className="text-[11px] text-slate-400 font-mono truncate">{u.email}</div>
                                            </div>
                                        </div>
                                    </td>
                                    <td className="px-5 py-4">
                                        <span className={`px-2.5 py-1 rounded-lg text-[10px] font-semibold ring-1 ring-inset transition-colors
                                            ${u.status === 'active' 
                                                ? 'bg-emerald-50 text-emerald-600 ring-emerald-600/20 dark:bg-emerald-500/10 dark:text-emerald-400 dark:ring-emerald-500/20' 
                                                : 'bg-red-50 text-red-600 ring-red-600/20 dark:bg-red-500/10 dark:text-red-400 dark:ring-red-500/20'}`}>
                                            {u.status === 'active' ? 'ACTIVO' : 'BANEADO'}
                                        </span>
                                    </td>
                                    <td className="px-5 py-4">
                                        <div className="flex flex-col gap-1 items-start">
                                            {u.role === 'admin' && (
                                                <span className="text-[10px] font-semibold bg-slate-900 text-white px-2 py-0.5 rounded tracking-tighter mb-1">
                                                    Administrador
                                                </span>
                                            )}
                                            {u.is_premium ? (
                                                <div className="flex items-center gap-1.5 text-xs font-bold text-amber-600 dark:text-amber-400 dark:text-amber-400">
                                                    <span className="material-icons-round text-[16px]">stars</span>
                                                    PREMIUM ∞
                                                </div>
                                            ) : u.unlimited_until ? (
                                                <div className="flex items-center gap-1.5 text-[10px] font-bold text-indigo-600 dark:text-indigo-400">
                                                    <span className="material-icons-round text-[14px]">timer</span>
                                                    HASTA {formatLimaDate(u.unlimited_until)}
                                                </div>
                                            ) : (
                                                <span className="text-xs text-slate-400 font-medium italic">Plan Estándar</span>
                                            )}
                                        </div>
                                    </td>
                                    <td className="px-5 py-4 text-[11px] text-slate-500 dark:text-slate-400 font-mono">
                                        <div className="font-bold text-slate-700 dark:text-slate-300">{formatLimaDate(u.last_login)}</div>
                                        <div className="opacity-70 mt-0.5">{formatLimaTime(u.last_login)} · {u.last_ip || 'Sin IP'}</div>
                                    </td>
                                    <td className="px-5 py-4 text-right">
                                        <div className="flex justify-end items-center gap-1">
                                            <button onClick={() => setSelectedUserId(u.id)} title="Gestionar" aria-label={`Gestionar ${u.full_name || u.email}`} className="w-9 h-9 flex items-center justify-center shrink-0 hover:bg-slate-100 dark:bg-slate-800 dark:hover:bg-slate-900-dark/15 text-slate-900 dark:text-white rounded-xl transition active:scale-90">
                                                <span className="material-icons-round text-[20px]">tune</span>
                                            </button>
                                            <button onClick={() => confirmAction('Membresía', `¿${u.is_premium ? 'Quitar' : 'Otorgar'} Premium a ${u.full_name}?`, () => setOtpPendiente({ tipo: 'premium', user: u }), 'info')} title="Membresía" aria-label={`${u.is_premium ? 'Quitar' : 'Otorgar'} Premium a ${u.full_name || u.email}`} className="w-9 h-9 flex items-center justify-center shrink-0 hover:bg-amber-50 dark:hover:bg-amber-900/20 text-amber-600 dark:text-amber-400 rounded-xl transition active:scale-90">
                                                <span className="material-icons-round text-[20px]">{u.is_premium ? 'star_border' : 'star'}</span>
                                            </button>
                                            <button onClick={() => confirmAction(u.status === 'active' ? 'Banear' : 'Activar', u.status === 'active' ? `¿Banear a ${u.full_name}? Se bloqueará la cuenta y su IP.` : `¿Activar a ${u.full_name}?`, () => ejecutarCambioEstado(u), u.status === 'active' ? 'danger' : 'warning')} title={u.status === 'active' ? 'Banear' : 'Reactivar'} aria-label={u.status === 'active' ? `Banear a ${u.full_name || u.email}` : `Reactivar a ${u.full_name || u.email}`} className={`w-9 h-9 flex items-center justify-center shrink-0 rounded-xl transition active:scale-90 ${u.status === 'active' ? 'hover:bg-red-50 dark:hover:bg-red-900/20 text-red-400' : 'hover:bg-emerald-50 dark:hover:bg-emerald-900/20 text-emerald-400'}`}>
                                                <span className="material-icons-round text-[20px]">{u.status === 'active' ? 'block' : 'check_circle'}</span>
                                            </button>
                                        </div>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            </div>

            {/* ── Vista Cards (móvil) ───────────────────────────────── */}
            <div className="md:hidden space-y-2">
                {loading && !users.length ? (
                    <TableSkeleton />
                ) : filteredUsers.length === 0 ? (
                    <div className="py-16 flex flex-col items-center gap-3 text-slate-400 border border-dashed border-slate-100 dark:border-slate-800 rounded-xl">
                        <span className="material-icons-round text-5xl opacity-20">person_search</span>
                        <p className="text-xs font-bold">Sin usuarios en esta lista</p>
                    </div>
                ) : filteredUsers.map(u => (
                    <motion.div
                        key={u.id}
                        initial={{ opacity: 0, y: 6 }}
                        animate={{ opacity: 1, y: 0 }}
                        className="bg-white dark:bg-slate-900 rounded-xl border border-slate-100 dark:border-slate-700 p-3 flex items-center gap-3"
                    >
                        {/* Avatar */}
                        <div className="w-10 h-10 rounded-full bg-slate-100 dark:bg-slate-700 flex items-center justify-center text-slate-600 dark:text-slate-100 font-bold shrink-0 border border-white dark:border-slate-600">
                            {u.full_name?.charAt(0)?.toUpperCase() || '?'}
                        </div>

                        {/* Info */}
                        <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2 flex-wrap">
                                <p className="font-bold text-sm text-slate-900 dark:text-white truncate">{u.full_name || 'Sin nombre'}</p>
                                <span className={`px-2 py-0.5 rounded text-[9px] font-semibold  
                                    ${u.status === 'active' 
                                        ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400' 
                                        : 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'}`}>
                                    {u.status === 'active' ? 'Activo' : 'Baneado'}
                                </span>
                                {u.is_premium && (
                                    <span className="px-2 py-0.5 rounded text-[9px] font-semibold bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400">
                                        Premium
                                    </span>
                                )}
                                {u.role === 'admin' && (
                                    <span className="px-2 py-0.5 rounded text-[9px] font-semibold bg-slate-900 text-white dark:bg-white dark:text-slate-900">
                                        Admin
                                    </span>
                                )}
                            </div>
                            <p className="text-[10px] text-slate-400 font-mono truncate mt-0.5">{u.email}</p>
                        </div>

                        {/* Actions */}
                        <div className="flex items-center gap-1.5 shrink-0">
                            <button
                                onClick={() => setSelectedUserId(u.id)}
                                aria-label={`Gestionar ${u.full_name || u.email}`}
                                className="w-11 h-11 flex items-center justify-center rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-900 dark:text-white active:scale-90 transition"
                            >
                                <span className="material-icons-round text-[20px]" aria-hidden="true">tune</span>
                            </button>
                            <button
                                onClick={() => confirmAction(u.status === 'active' ? 'Banear' : 'Activar', u.status === 'active' ? `¿Banear a ${u.full_name}? Se bloqueará la cuenta y su IP.` : `¿Activar a ${u.full_name}?`, () => ejecutarCambioEstado(u), u.status === 'active' ? 'danger' : 'warning')}
                                aria-label={u.status === 'active' ? `Banear a ${u.full_name || u.email}` : `Reactivar a ${u.full_name || u.email}`}
                                className={`w-11 h-11 flex items-center justify-center rounded-xl active:scale-90 transition ${u.status === 'active' ? 'bg-red-50 dark:bg-red-900/20 text-red-400' : 'bg-emerald-50 dark:bg-emerald-900/20 text-emerald-600 dark:text-emerald-400'}`}
                            >
                                <span className="material-icons-round text-[20px]" aria-hidden="true">{u.status === 'active' ? 'block' : 'check_circle'}</span>
                            </button>
                        </div>
                    </motion.div>
                ))}
            </div>

            {/* Paginación: la lista se carga por páginas para no quedarse en
                las primeras 100 (antes el resto de usuarios era invisible). */}
            {totalPaginas > 1 && (
                <div className="flex flex-col items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white dark:bg-slate-900 px-4 py-3 dark:border-slate-700 dark:bg-slate-800 sm:flex-row">
                    <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                        Mostrando <strong className="text-slate-900 dark:text-white">{pagina * POR_PAGINA + 1}</strong>
                        {' – '}
                        <strong className="text-slate-900 dark:text-white">
                            {Math.min((pagina + 1) * POR_PAGINA, totalUsuarios)}
                        </strong>
                        {' de '}
                        <strong className="text-slate-900 dark:text-white">{totalUsuarios}</strong> usuarios
                    </p>
                    <div className="flex items-center gap-1.5">
                        <button
                            onClick={() => setPagina(0)}
                            disabled={pagina === 0 || loading}
                            aria-label="Primera página"
                            className="flex h-9 w-9 items-center justify-center rounded-lg border border-slate-200 text-slate-600 transition-colors hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-700"
                        >
                            <span className="material-icons-round text-[18px]">first_page</span>
                        </button>
                        <button
                            onClick={() => setPagina((p) => Math.max(0, p - 1))}
                            disabled={pagina === 0 || loading}
                            className="flex min-h-[36px] items-center gap-1 rounded-lg border border-slate-200 px-3 text-xs font-bold text-slate-600 transition-colors hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-700"
                        >
                            Anterior
                        </button>
                        <span className="px-2 text-xs font-bold text-slate-700 dark:text-slate-200">
                            {pagina + 1} / {totalPaginas}
                        </span>
                        <button
                            onClick={() => setPagina((p) => Math.min(totalPaginas - 1, p + 1))}
                            disabled={pagina >= totalPaginas - 1 || loading}
                            className="flex min-h-[36px] items-center gap-1 rounded-lg border border-slate-200 px-3 text-xs font-bold text-slate-600 transition-colors hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-700"
                        >
                            Siguiente
                        </button>
                        <button
                            onClick={() => setPagina(totalPaginas - 1)}
                            disabled={pagina >= totalPaginas - 1 || loading}
                            aria-label="Última página"
                            className="flex h-9 w-9 items-center justify-center rounded-lg border border-slate-200 text-slate-600 transition-colors hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-700"
                        >
                            <span className="material-icons-round text-[18px]">last_page</span>
                        </button>
                    </div>
                </div>
            )}

            <AnimatePresence>
                {selectedUserId && <UserDetailPanel userId={selectedUserId} onClose={() => setSelectedUserId(null)} onUpdate={loadUsers} />}
            </AnimatePresence>

            <OtpPrompt
                abierto={Boolean(otpPendiente)}
                titulo={otpPendiente
                    ? (otpPendiente.tipo === 'premium'
                        ? `${otpPendiente.user.is_premium ? 'Quitar' : 'Otorgar'} Premium a ${otpPendiente.user.email}`
                        : `Desbanear a ${otpPendiente.user.email}`)
                    : 'Confirma la operación'}
                detalle={otpPendiente?.tipo === 'estado'
                    ? 'Desbanear/reactivar una cuenta exige tu código de autenticación. Banear no lo requiere.'
                    : 'Esta acción modifica la membresía de la cuenta y exige tu código de autenticación.'}
                onCancelar={() => setOtpPendiente(null)}
                onVerificar={async (codigo) => {
                    if (!otpPendiente) return { error: 'Operación cancelada.' };
                    const res = otpPendiente.tipo === 'premium'
                        ? await handleTogglePremium(otpPendiente.user, codigo)
                        : await handleToggleStatus(otpPendiente.user, codigo);
                    if (res?.ok) setOtpPendiente(null);
                    return res;
                }}
            />
        </div>
    );
}
