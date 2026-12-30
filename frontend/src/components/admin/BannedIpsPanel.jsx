import { useState, useEffect, useCallback, useMemo } from 'react';
import { getApiUrl } from '../../utils/api';
import OtpPrompt from './OtpPrompt';

function apiFetch(path, options = {}) {
    const token = localStorage.getItem('token');
    return fetch(getApiUrl(path), {
        ...options,
        headers: {
            ...(options.body ? { 'Content-Type': 'application/json' } : {}),
            ...(options.headers || {}),
            ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
    });
}

function fechaLima(iso) {
    if (!iso) return '—';
    try {
        return new Date(iso).toLocaleString('es-PE', {
            timeZone: 'America/Lima',
            day: '2-digit',
            month: '2-digit',
            year: 'numeric',
            hour: '2-digit',
            minute: '2-digit',
        });
    } catch {
        return iso;
    }
}

export default function BannedIpsPanel() {
    const [ipsBaneadas, setIpsBaneadas] = useState([]);
    const [multiCuenta, setMultiCuenta] = useState([]);
    const [minCuentasFiltro, setMinCuentasFiltro] = useState(2);
    const [busquedaIp, setBusquedaIp] = useState('');
    const [cargando, setCargando] = useState(true);
    const [aviso, setAviso] = useState(null);

    // Formulario de baneo manual
    const [nuevaIp, setNuevaIp] = useState('');
    const [nuevoMotivo, setNuevoMotivo] = useState('');

    // Reglas de auto-baneo
    const [reglas, setReglas] = useState({
        admin_fail_autoban_enabled: true,
        admin_fail_ban_threshold: 2,
        admin_fail_window_minutes: 15,
        admin_fail_daily_max: 5,
        multi_account_ban_enabled: true,
        multi_account_max_per_ip: 3,
        multi_account_window_hours: 24,
    });

    // Acción pendiente de OTP
    const [otpPendiente, setOtpPendiente] = useState(null);

    const cargar = useCallback(async (minCuentas = minCuentasFiltro) => {
        setCargando(true);
        try {
            const [rIps, rReglas, rMulti] = await Promise.all([
                apiFetch('/api/admin/security/ips'),
                apiFetch('/api/admin/security/ip-rules'),
                apiFetch(`/api/admin/security/ips/multi-accounts?min_accounts=${encodeURIComponent(minCuentas)}`),
            ]);
            if (rIps.ok) setIpsBaneadas((await rIps.json()).items || []);
            if (rReglas.ok) setReglas(await rReglas.json());
            if (rMulti.ok) setMultiCuenta((await rMulti.json()).items || []);
        } catch {
            setAviso({ tipo: 'error', texto: 'No se pudo cargar la información de IPs.' });
        } finally {
            setCargando(false);
        }
    }, [minCuentasFiltro]);

    useEffect(() => {
        cargar();
    }, [cargar]);

    const ipsFiltradas = useMemo(() => {
        const q = busquedaIp.trim().toLowerCase();
        if (!q) return ipsBaneadas;
        return ipsBaneadas.filter(
            (i) =>
                (i.ip_address || '').toLowerCase().includes(q) ||
                (i.reason || '').toLowerCase().includes(q)
        );
    }, [ipsBaneadas, busquedaIp]);

    const manejarSubmitManual = async (e) => {
        e.preventDefault();
        const ip = nuevaIp.trim();
        if (!ip) {
            setAviso({ tipo: 'error', texto: 'Ingresa una dirección IP válida.' });
            return;
        }
        // Banear no pide OTP (desbanear sí).
        try {
            const res = await apiFetch('/api/admin/ban_ip', {
                method: 'POST',
                body: JSON.stringify({
                    ip_address: ip,
                    reason: nuevoMotivo.trim() || 'Bloqueo manual permanente desde el panel',
                }),
            });
            const datos = await res.json().catch(() => ({}));
            if (!res.ok) {
                setAviso({ tipo: 'error', texto: datos.detail || datos.error || 'No se pudo banear la IP.' });
                return;
            }
            setNuevaIp('');
            setNuevoMotivo('');
            setAviso({ tipo: 'ok', texto: `IP ${datos.ip || ip} baneada permanentemente.` });
            await cargar();
        } catch {
            setAviso({ tipo: 'error', texto: 'Error de red al banear la IP.' });
        }
    };

    const confirmarOtp = async (codigo) => {
        if (!otpPendiente) return { error: 'Sin operación pendiente.' };
        try {
            let res;
            if (otpPendiente.tipo === 'ban_ip') {
                res = await apiFetch('/api/admin/ban_ip', {
                    method: 'POST',
                    body: JSON.stringify({
                        ip_address: otpPendiente.ip,
                        reason: otpPendiente.reason,
                        otp: codigo,
                    }),
                });
            } else if (otpPendiente.tipo === 'unban_ip') {
                res = await apiFetch(`/api/admin/security/ips/${otpPendiente.banId}`, {
                    method: 'DELETE',
                    body: JSON.stringify({
                        otp: codigo,
                        reason: 'Desbaneo desde el apartado IPs baneadas',
                    }),
                });
            } else if (otpPendiente.tipo === 'save_rules') {
                res = await apiFetch('/api/admin/security/ip-rules', {
                    method: 'PUT',
                    body: JSON.stringify({
                        ...reglas,
                        admin_fail_ban_threshold: Number(reglas.admin_fail_ban_threshold),
                        admin_fail_window_minutes: Number(reglas.admin_fail_window_minutes),
                        admin_fail_daily_max: Number(reglas.admin_fail_daily_max),
                        multi_account_max_per_ip: Number(reglas.multi_account_max_per_ip),
                        multi_account_window_hours: Number(reglas.multi_account_window_hours),
                        otp: codigo,
                    }),
                });
            } else if (otpPendiente.tipo === 'ban_multi_one') {
                res = await apiFetch('/api/admin/security/ips/ban-multi-accounts', {
                    method: 'POST',
                    body: JSON.stringify({
                        ip_address: otpPendiente.ip,
                        reason: `Demasiadas cuentas creadas desde la misma IP (${otpPendiente.ip})`,
                        ban_ip: true,
                        otp: codigo,
                    }),
                });
            } else if (otpPendiente.tipo === 'ban_multi_all') {
                res = await apiFetch('/api/admin/security/ips/ban-multi-accounts', {
                    method: 'POST',
                    body: JSON.stringify({
                        min_accounts: Number(minCuentasFiltro),
                        reason: 'Limpieza automática de IPs con demasiadas cuentas (excepto admins)',
                        ban_ip: true,
                        otp: codigo,
                    }),
                });
            }

            const datos = await res.json().catch(() => ({}));
            if (!res.ok) {
                return { error: datos.detail || datos.error || 'No se pudo completar la operación.' };
            }

            if (otpPendiente.tipo === 'ban_ip') {
                setNuevaIp('');
                setNuevoMotivo('');
                setAviso({ tipo: 'ok', texto: `IP ${datos.ip || otpPendiente.ip} baneada permanentemente.` });
            } else if (otpPendiente.tipo === 'unban_ip') {
                setAviso({ tipo: 'ok', texto: `IP ${datos.ip || ''} desbaneada.` });
            } else if (otpPendiente.tipo === 'save_rules') {
                setAviso({ tipo: 'ok', texto: 'Reglas de baneo por IP guardadas correctamente.' });
            } else if (otpPendiente.tipo === 'ban_multi_one' || otpPendiente.tipo === 'ban_multi_all') {
                setAviso({
                    tipo: 'ok',
                    texto: `Listo: ${datos.cuentas_baneadas || 0} cuenta(s) no administradora(s) baneada(s) y ${datos.ips_baneadas || 0} IP(s) bloqueada(s).`,
                });
            }

            setOtpPendiente(null);
            await cargar();
            return { ok: true };
        } catch {
            return { error: 'Error de red al ejecutar la operación.' };
        }
    };

    const tituloOtp = () => {
        if (!otpPendiente) return '';
        if (otpPendiente.tipo === 'ban_ip') return `Banear permanentemente la IP ${otpPendiente.ip}`;
        if (otpPendiente.tipo === 'unban_ip') return `Desbanear la IP ${otpPendiente.ip || ''}`;
        if (otpPendiente.tipo === 'save_rules') return 'Guardar reglas de baneo automático por IP';
        if (otpPendiente.tipo === 'ban_multi_one') return `Banear cuentas no-admin de la IP ${otpPendiente.ip}`;
        if (otpPendiente.tipo === 'ban_multi_all') return `Banear todas las IPs con ${minCuentasFiltro}+ cuentas (excepto admins)`;
        return 'Confirmar operación';
    };

    return (
        <div className="space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                    <h2 className="text-lg font-semibold text-slate-900 dark:text-white">IPs baneadas y control anti-abuso</h2>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                        Bloqueo permanente de IPs, baneo automático ante intentos repetidos en administración y control de múltiples cuentas (excluye administradores).
                    </p>
                </div>
                <button
                    onClick={() => cargar()}
                    disabled={cargando}
                    className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                    <span className={`material-icons-round text-[16px] ${cargando ? 'animate-spin' : ''}`}>refresh</span>
                    Actualizar
                </button>
            </div>

            {aviso && (
                <div
                    role="status"
                    className={`flex items-start gap-2 rounded-xl border px-3 py-2 text-sm ${
                        aviso.tipo === 'error'
                            ? 'border-rose-300 bg-rose-50 text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-300'
                            : 'border-emerald-300 bg-emerald-50 text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300'
                    }`}
                >
                    <span className="material-icons-round text-[18px]">
                        {aviso.tipo === 'error' ? 'error' : 'check_circle'}
                    </span>
                    <span className="flex-1">{aviso.texto}</span>
                    <button onClick={() => setAviso(null)} aria-label="Cerrar aviso" className="opacity-70 hover:opacity-100">
                        <span className="material-icons-round text-[16px]">close</span>
                    </button>
                </div>
            )}

            {/* Banear IP manualmente */}
            <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800 dark:text-slate-200">
                    <span className="material-icons-round text-[18px] text-rose-500">block</span>
                    Banear IP permanentemente
                </h3>
                <p className="mt-0.5 text-[11px] text-slate-400">
                    La IP quedará bloqueada en rutas administrativas y creación de cuentas hasta que la desbanees con OTP.
                </p>
                <form onSubmit={manejarSubmitManual} className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-12">
                    <input
                        type="text"
                        value={nuevaIp}
                        onChange={(e) => setNuevaIp(e.target.value)}
                        placeholder="Ej: 132.255.236.1"
                        className="h-10 rounded-xl border border-slate-200 bg-slate-50 px-3 font-mono text-xs text-slate-900 outline-none focus:border-primary dark:border-slate-700 dark:bg-slate-800 dark:text-white sm:col-span-4"
                    />
                    <input
                        type="text"
                        value={nuevoMotivo}
                        onChange={(e) => setNuevoMotivo(e.target.value)}
                        placeholder="Motivo (ej: Intento de acceso no autorizado a admin)"
                        className="h-10 rounded-xl border border-slate-200 bg-slate-50 px-3 text-xs text-slate-900 outline-none focus:border-primary dark:border-slate-700 dark:bg-slate-800 dark:text-white sm:col-span-5"
                    />
                    <button
                        type="submit"
                        className="inline-flex h-10 items-center justify-center gap-1.5 rounded-xl bg-rose-600 px-4 text-xs font-semibold text-white transition-colors hover:bg-rose-500 sm:col-span-3"
                    >
                        <span className="material-icons-round text-[16px]">gavel</span>
                        Banear IP (OTP)
                    </button>
                </form>
            </section>

            {/* Reglas automáticas */}
            <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800 dark:text-slate-200">
                    <span className="material-icons-round text-[18px] text-amber-500">policy</span>
                    Reglas de baneo automático
                </h3>
                <p className="mt-0.5 text-[11px] text-slate-400">
                    En accesos sospechosos a administración: el 1.er intento notifica por WhatsApp; si vuelve a intentar el mismo día (hora Perú) dentro del rango de minutos, se banea permanentemente (y si fue desbaneada y repite, se vuelve a banear).
                </p>

                <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
                    <div className="space-y-3 rounded-xl border border-slate-200/70 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-800/30">
                        <label className="flex cursor-pointer items-center justify-between gap-2 text-xs font-semibold text-slate-700 dark:text-slate-200">
                            <span>Auto-ban por accesos denegados a admin</span>
                            <input
                                type="checkbox"
                                checked={reglas.admin_fail_autoban_enabled}
                                onChange={(e) => setReglas((r) => ({ ...r, admin_fail_autoban_enabled: e.target.checked }))}
                                className="h-4 w-4 accent-primary"
                            />
                        </label>
                        <div className="grid grid-cols-3 gap-2">
                            <label className="block text-[11px] text-slate-500 dark:text-slate-400">
                                Intentos p/ ban
                                <input
                                    type="number"
                                    min={2}
                                    max={100}
                                    value={reglas.admin_fail_ban_threshold}
                                    onChange={(e) => setReglas((r) => ({ ...r, admin_fail_ban_threshold: e.target.value }))}
                                    className="mt-1 h-9 w-full rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                                />
                            </label>
                            <label className="block text-[11px] text-slate-500 dark:text-slate-400">
                                Rango (min)
                                <input
                                    type="number"
                                    min={1}
                                    max={1440}
                                    value={reglas.admin_fail_window_minutes}
                                    onChange={(e) => setReglas((r) => ({ ...r, admin_fail_window_minutes: e.target.value }))}
                                    className="mt-1 h-9 w-full rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                                />
                            </label>
                            <label className="block text-[11px] text-slate-500 dark:text-slate-400">
                                Máx. por día
                                <input
                                    type="number"
                                    min={2}
                                    max={1000}
                                    value={reglas.admin_fail_daily_max}
                                    onChange={(e) => setReglas((r) => ({ ...r, admin_fail_daily_max: e.target.value }))}
                                    className="mt-1 h-9 w-full rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                                />
                            </label>
                        </div>
                    </div>

                    <div className="space-y-3 rounded-xl border border-slate-200/70 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-800/30">
                        <label className="flex cursor-pointer items-center justify-between gap-2 text-xs font-semibold text-slate-700 dark:text-slate-200">
                            <span>Auto-ban por múltiples cuentas (excepto admins)</span>
                            <input
                                type="checkbox"
                                checked={reglas.multi_account_ban_enabled}
                                onChange={(e) => setReglas((r) => ({ ...r, multi_account_ban_enabled: e.target.checked }))}
                                className="h-4 w-4 accent-primary"
                            />
                        </label>
                        <div className="grid grid-cols-2 gap-2">
                            <label className="block text-[11px] text-slate-500 dark:text-slate-400">
                                Máx. cuentas por IP
                                <input
                                    type="number"
                                    min={2}
                                    max={100}
                                    value={reglas.multi_account_max_per_ip}
                                    onChange={(e) => setReglas((r) => ({ ...r, multi_account_max_per_ip: e.target.value }))}
                                    className="mt-1 h-9 w-full rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                                />
                            </label>
                            <label className="block text-[11px] text-slate-500 dark:text-slate-400">
                                Ventana (horas)
                                <input
                                    type="number"
                                    min={1}
                                    max={720}
                                    value={reglas.multi_account_window_hours}
                                    onChange={(e) => setReglas((r) => ({ ...r, multi_account_window_hours: e.target.value }))}
                                    className="mt-1 h-9 w-full rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                                />
                            </label>
                        </div>
                    </div>
                </div>

                <div className="mt-3 flex justify-end">
                    <button
                        onClick={() => setOtpPendiente({ tipo: 'save_rules' })}
                        className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-primary px-4 text-xs font-semibold text-white hover:opacity-90"
                    >
                        <span className="material-icons-round text-[16px]">save</span>
                        Guardar reglas (OTP)
                    </button>
                </div>
            </section>

            {/* Detección multi-cuenta por IP */}
            <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                        <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800 dark:text-slate-200">
                            <span className="material-icons-round text-[18px] text-cyan-500">group_off</span>
                            IPs con múltiples cuentas (excluye administradores)
                        </h3>
                        <p className="mt-0.5 text-[11px] text-slate-400">
                            Nunca se banea a cuentas con rol administrador ni a correos autorizados en ADMIN_EMAILS. Si un admin comparte la IP, la IP se protege.
                        </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                        <label className="flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                            Mín. cuentas:
                            <select
                                value={minCuentasFiltro}
                                onChange={(e) => setMinCuentasFiltro(Number(e.target.value))}
                                className="h-8 rounded-lg border border-slate-200 bg-slate-50 px-2 text-xs text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                            >
                                {[2, 3, 4, 5, 10].map((n) => (
                                    <option key={n} value={n}>{n}+</option>
                                ))}
                            </select>
                        </label>
                        {multiCuenta.some((g) => g.no_admin_activas > 0) && (
                            <button
                                onClick={() => setOtpPendiente({ tipo: 'ban_multi_all' })}
                                className="inline-flex h-8 items-center gap-1 rounded-lg bg-rose-600 px-3 text-[11px] font-semibold text-white hover:bg-rose-500"
                            >
                                <span className="material-icons-round text-[14px]">gavel</span>
                                Banear todas ({multiCuenta.filter((g) => g.no_admin_activas > 0).length} IPs)
                            </button>
                        )}
                    </div>
                </div>

                {multiCuenta.length === 0 ? (
                    <p className="mt-3 text-xs text-slate-400">No hay IPs con {minCuentasFiltro}+ cuentas no administradoras.</p>
                ) : (
                    <ul className="mt-3 divide-y divide-slate-100 dark:divide-slate-800">
                        {multiCuenta.map((g) => (
                            <li key={g.ip_address} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
                                <div className="min-w-0">
                                    <div className="flex flex-wrap items-center gap-2">
                                        <span className="font-mono text-xs font-semibold text-slate-800 dark:text-slate-100">{g.ip_address}</span>
                                        <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">
                                            {g.no_admin_activas} activa(s) / {g.no_admin_total} no-admin
                                        </span>
                                        {g.tiene_admin && (
                                            <span className="rounded-full bg-cyan-100 px-2 py-0.5 text-[10px] font-semibold text-cyan-800 dark:bg-cyan-500/15 dark:text-cyan-300">
                                                Admin en esta IP (protegida)
                                            </span>
                                        )}
                                        {g.ip_baneada && (
                                            <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-semibold text-rose-700 dark:bg-rose-500/15 dark:text-rose-300">
                                                IP baneada
                                            </span>
                                        )}
                                    </div>
                                    <p className="mt-1 truncate text-[11px] text-slate-500 dark:text-slate-400">
                                        {g.cuentas.slice(0, 5).map((c) => `${c.email}${c.es_admin ? ' [ADMIN]' : c.status === 'banned' ? ' [BANEADA]' : ''}`).join(' · ')}
                                        {g.cuentas.length > 5 ? ` · +${g.cuentas.length - 5} más` : ''}
                                    </p>
                                </div>
                                {g.no_admin_activas > 0 && (
                                    <button
                                        onClick={() => setOtpPendiente({ tipo: 'ban_multi_one', ip: g.ip_address })}
                                        className="inline-flex h-8 shrink-0 items-center gap-1 rounded-lg border border-rose-300 px-2.5 text-[11px] font-semibold text-rose-600 hover:bg-rose-50 dark:border-rose-500/40 dark:text-rose-300 dark:hover:bg-rose-500/10"
                                    >
                                        <span className="material-icons-round text-[14px]">block</span>
                                        Banear cuentas (OTP)
                                    </button>
                                )}
                            </li>
                        ))}
                    </ul>
                )}
            </section>

            {/* Lista de IPs baneadas */}
            <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                        <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-200">
                            IPs baneadas permanentemente ({ipsBaneadas.length})
                        </h3>
                        <p className="mt-0.5 text-[11px] text-slate-400">
                            Incluye bloqueos manuales, accesos administrativos repetidos, DNI de prueba, reincidencia y multi-cuenta.
                        </p>
                    </div>
                    <input
                        type="text"
                        value={busquedaIp}
                        onChange={(e) => setBusquedaIp(e.target.value)}
                        placeholder="Buscar IP o motivo…"
                        className="h-9 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 text-xs text-slate-900 outline-none focus:border-primary dark:border-slate-700 dark:bg-slate-800 dark:text-white sm:w-56"
                    />
                </div>

                {ipsFiltradas.length === 0 ? (
                    <p className="mt-3 text-xs text-slate-400">No hay IPs baneadas que coincidan.</p>
                ) : (
                    <ul className="mt-3 divide-y divide-slate-100 dark:divide-slate-800">
                        {ipsFiltradas.map((ip) => (
                            <li key={ip.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                                <div className="min-w-0">
                                    <p className="font-mono text-xs font-semibold text-slate-800 dark:text-slate-100">{ip.ip_address}</p>
                                    <p className="text-[11px] text-slate-500 dark:text-slate-400">
                                        {ip.reason || 'Sin motivo'} · {fechaLima(ip.banned_at)}
                                    </p>
                                </div>
                                <button
                                    onClick={() => setOtpPendiente({ tipo: 'unban_ip', banId: ip.id, ip: ip.ip_address })}
                                    className="inline-flex h-8 shrink-0 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-[11px] font-semibold text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                                >
                                    <span className="material-icons-round text-[14px]">lock_open</span>
                                    Desbanear (OTP)
                                </button>
                            </li>
                        ))}
                    </ul>
                )}
            </section>

            <OtpPrompt
                abierto={Boolean(otpPendiente)}
                titulo={tituloOtp()}
                detalle="Esta operación modifica bloqueos de seguridad por IP. Introduce el código de 6 dígitos de tu aplicación autenticadora."
                onCancelar={() => setOtpPendiente(null)}
                onVerificar={confirmarOtp}
            />
        </div>
    );
}
