import { useCallback, useEffect, useState } from 'react';
import { getApiUrl } from '../../utils/api';
import { ERRORES_RED } from '../../utils/mensajes';
import OtpPrompt from './OtpPrompt';
import BannedQueriesModal from './BannedQueriesModal';

/**
 * Protección mediante DNI de prueba.
 *
 * Reglas de OTP aplicadas también en la interfaz (el backend las impone igual):
 *  - ACTIVAR la protección: sin OTP.
 *  - DESACTIVAR la protección: OTP obligatorio.
 *  - Retirar DNIs o cuentas de prueba y cambiar umbrales: OTP.
 * Los DNI se muestran siempre enmascarados.
 */

function maskDni(dni) {
    const s = String(dni || '');
    return s.length === 8 ? `${s.slice(0, 2)}****${s.slice(-2)}` : s;
}

function fechaLima(iso) {
    if (!iso) return '—';
    try {
        return new Date(iso).toLocaleString('es-PE', {
            day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit',
            timeZone: 'America/Lima',
        });
    } catch {
        return iso;
    }
}

const TIPO_INCIDENTE = {
    test_dni_used: 'Uso de DNI de prueba',
    repeated_dni: 'Repetición del mismo DNI',
    dni_pattern: 'Patrones/variaciones de DNI',
    banned_query_repeat: 'Consulta de usuario baneado repetida',
};

const SEVERIDAD = {
    alta: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300',
    media: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300',
    baja: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
};

export default function TestDniPanel() {
    const [config, setConfig] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);
    const [aviso, setAviso] = useState(null);
    const [otpPendiente, setOtpPendiente] = useState(null);
    const [nuevoDni, setNuevoDni] = useState('');
    const [nuevaDesc, setNuevaDesc] = useState('');
    const [nuevoTestEmail, setNuevoTestEmail] = useState('');
    const [nuevoTestMotivo, setNuevoTestMotivo] = useState('');
    const [incidentes, setIncidentes] = useState({ items: [], total: 0, total_pages: 1 });
    const [incPage, setIncPage] = useState(1);
    const [incKind, setIncKind] = useState('');
    const [historial, setHistorial] = useState([]);
    const [ipsBaneadas, setIpsBaneadas] = useState([]);
    const [form, setForm] = useState(null);
    const [mostrarBaneados, setMostrarBaneados] = useState(false);

    const token = () => localStorage.getItem('token');

    const cargarConfig = useCallback(async () => {
        setLoading(true);
        try {
            const res = await fetch(getApiUrl('/api/admin/test-dni/config'), { headers: { Authorization: `Bearer ${token()}` } });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(data.detail || 'No se pudo cargar la protección.');
            setConfig(data);
            setForm(prev => prev || {
                abuse_enabled: Boolean(data.config?.abuse_enabled),
                auto_ban_enabled: Boolean(data.config?.auto_ban_enabled),
                banned_query_ban_enabled: Boolean(
                    data.config?.banned_query_ban_enabled
                    ?? data.banned_query_ban_enabled
                    ?? true,
                ),
                abuse_repeat_threshold: Number(data.config?.abuse_repeat_threshold ?? 3),
                abuse_repeat_window_minutes: Number(data.config?.abuse_repeat_window_minutes ?? 10),
                abuse_pattern_window_minutes: Number(data.config?.abuse_pattern_window_minutes ?? 10),
                abuse_pattern_min_distinct: Number(data.config?.abuse_pattern_min_distinct ?? 3),
                abuse_alert_cooldown_minutes: Number(data.config?.abuse_alert_cooldown_minutes ?? 30),
            });
            setError(null);
        } catch (e) {
            setError(e.message || ERRORES_RED.sinConexion);
        } finally {
            setLoading(false);
        }
    }, []);

    const cargarIncidentes = useCallback(async () => {
        try {
            const params = new URLSearchParams({ limit: '15', page: String(incPage) });
            if (incKind) params.set('kind', incKind);
            const res = await fetch(getApiUrl(`/api/admin/test-dni/incidents?${params}`), { headers: { Authorization: `Bearer ${token()}` } });
            if (res.ok) setIncidentes(await res.json());
        } catch {
            // El error principal ya se muestra en config; los incidentes son complementarios.
        }
    }, [incPage, incKind]);

    const cargarHistorial = useCallback(async () => {
        try {
            const params = new URLSearchParams({
                limit: '10',
                acciones: 'test_dni_proteccion_activada,test_dni_proteccion_desactivada,test_dni_agregado,test_dni_eliminado,cuenta_prueba_autorizada,cuenta_prueba_retirada',
                page: '1',
            });
            const res = await fetch(getApiUrl(`/api/admin/audit?${params}`), { headers: { Authorization: `Bearer ${token()}` } });
            if (res.ok) {
                const data = await res.json();
                setHistorial(Array.isArray(data.eventos) ? data.eventos : []);
            }
        } catch {
            // complementario
        }
    }, []);

    const cargarIps = useCallback(async () => {
        try {
            const res = await fetch(getApiUrl('/api/admin/security/ips'), { headers: { Authorization: `Bearer ${token()}` } });
            if (res.ok) {
                const data = await res.json();
                setIpsBaneadas(Array.isArray(data.items) ? data.items : []);
            }
        } catch {
            // complementario
        }
    }, []);

    useEffect(() => { cargarConfig(); }, [cargarConfig]);
    useEffect(() => { cargarIncidentes(); }, [cargarIncidentes]);
    useEffect(() => { cargarHistorial(); }, [cargarHistorial]);
    useEffect(() => { cargarIps(); }, [cargarIps]);

    const api = async (url, method = 'GET', body = null) => {
        try {
            const res = await fetch(getApiUrl(url), {
                method,
                headers: { Authorization: `Bearer ${token()}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
                body: body ? JSON.stringify(body) : undefined,
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) return { error: data.detail || 'No se pudo completar la operación.' };
            return { ok: true, data };
        } catch {
            return { error: ERRORES_RED.sinConexion };
        }
    };

    const cambiarProteccion = async (activar, codigo = '') => {
        if (!activar && !codigo) {
            setOtpPendiente({ tipo: 'desactivar' });
            return { abrioOtp: true };
        }
        const res = await api('/api/admin/test-dni/protection', 'POST', {
            enabled: activar,
            otp: codigo || null,
            reason: activar ? 'Activación desde el panel' : 'Desactivación con OTP desde el panel',
        });
        if (res.ok) {
            setOtpPendiente(null);
            setAviso({ tipo: 'ok', texto: activar ? 'Protección activada.' : 'Protección desactivada.' });
            await cargarConfig();
            await cargarHistorial();
        }
        return res;
    };

    const agregarDni = async (e) => {
        e.preventDefault();
        setAviso(null);
        const res = await api('/api/admin/test-dni/dnis', 'POST', { dni: nuevoDni.trim(), descripcion: nuevaDesc.trim() });
        if (res.ok) {
            setNuevoDni(''); setNuevaDesc('');
            setAviso({ tipo: 'ok', texto: 'DNI de prueba agregado.' });
            await cargarConfig(); await cargarHistorial();
        } else setAviso({ tipo: 'error', texto: res.error });
    };

    const eliminarDni = async (dni, codigo = '') => {
        if (!codigo) { setOtpPendiente({ tipo: 'dni', dni }); return { abrioOtp: true }; }
        const res = await api(`/api/admin/test-dni/dnis/${dni}?otp=${encodeURIComponent(codigo)}`, 'DELETE');
        if (res.ok) {
            setOtpPendiente(null);
            setAviso({ tipo: 'ok', texto: 'DNI de prueba eliminado.' });
            await cargarConfig(); await cargarHistorial();
        }
        return res;
    };

    const agregarCuenta = async (e) => {
        e.preventDefault();
        if (!nuevoTestEmail.trim()) return;
        setOtpPendiente({ tipo: 'add_account', email: nuevoTestEmail.trim(), motivo: nuevoTestMotivo.trim() });
    };

    const eliminarCuenta = async (userId, codigo = '') => {
        if (!codigo) { setOtpPendiente({ tipo: 'remove_account', userId }); return { abrioOtp: true }; }
        const res = await api(`/api/admin/test-dni/accounts/${userId}?otp=${encodeURIComponent(codigo)}`, 'DELETE');
        if (res.ok) {
            setOtpPendiente(null);
            setAviso({ tipo: 'ok', texto: 'Autorización de prueba retirada.' });
            await cargarConfig(); await cargarHistorial();
        }
        return res;
    };

    const guardarReglas = (e) => {
        e.preventDefault();
        setOtpPendiente({ tipo: 'reglas' });
    };

    const desbanearIp = async (banId, codigo = '') => {
        if (!codigo) { setOtpPendiente({ tipo: 'unban_ip', banId }); return { abrioOtp: true }; }
        const res = await api(`/api/admin/security/ips/${banId}`, 'DELETE', { otp: codigo, reason: 'Desbaneo desde el panel' });
        if (res.ok) {
            setOtpPendiente(null);
            setAviso({ tipo: 'ok', texto: 'IP desbaneada.' });
            await cargarIps(); await cargarHistorial();
        }
        return res;
    };

    const confirmarOtp = async (codigo) => {
        if (!otpPendiente) return { error: 'Operación cancelada.' };
        let res;
        if (otpPendiente.tipo === 'desactivar') {
            res = await cambiarProteccion(false, codigo);
        } else if (otpPendiente.tipo === 'dni') {
            res = await eliminarDni(otpPendiente.dni, codigo);
        } else if (otpPendiente.tipo === 'add_account') {
            const r = await api('/api/admin/test-dni/accounts', 'POST', {
                email: otpPendiente.email, motivo: otpPendiente.motivo, otp: codigo,
            });
            if (r.ok) {
                setOtpPendiente(null);
                setNuevoTestEmail(''); setNuevoTestMotivo('');
                setAviso({ tipo: 'ok', texto: 'Cuenta autorizada para pruebas.' });
                await cargarConfig(); await cargarHistorial();
            }
            res = r;
        } else if (otpPendiente.tipo === 'remove_account') {
            res = await eliminarCuenta(otpPendiente.userId, codigo);
        } else if (otpPendiente.tipo === 'reglas') {
            const r = await api('/api/admin/security/abuse-config', 'PUT', { ...form, otp: codigo });
            if (r.ok) {
                setOtpPendiente(null);
                setAviso({ tipo: 'ok', texto: 'Reglas de detección actualizadas.' });
                await cargarConfig(); await cargarHistorial();
            }
            res = r;
        } else if (otpPendiente.tipo === 'unban_ip') {
            res = await desbanearIp(otpPendiente.banId, codigo);
        } else {
            res = { error: 'Operación desconocida.' };
        }
        if (res?.ok) setOtpPendiente(null);
        return res;
    };

    if (loading && !config) {
        return (
            <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-400">
                <span className="material-icons-round animate-spin text-[20px]">sync</span>
                Cargando protección DNI de prueba…
            </div>
        );
    }

    const activa = Boolean(config?.enabled);
    const autoBanActivo = Boolean(config?.auto_ban_activo);
    const reincidenciaActiva = Boolean(config?.banned_query_ban_activa);
    const reincidenciaConfigurada = Boolean(
        config?.config?.banned_query_ban_enabled
        ?? config?.banned_query_ban_enabled
        ?? true,
    );
    const dnis = config?.dnis || [];
    const cuentas = config?.accounts || [];

    return (
        <div className="space-y-5">
            <div>
                <h2 className="text-[20px] font-medium tracking-[-0.02em] text-slate-900 dark:text-white">Protección mediante DNI de prueba</h2>
                <p className="mt-1 text-xs font-medium text-slate-500 dark:text-slate-400 md:text-sm">
                    Detecta el uso de documentos de prueba por cuentas no autorizadas y aplica baneo automático solo en producción.
                </p>
            </div>

            {error && (
                <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700 dark:border-rose-900/50 dark:bg-rose-950/20 dark:text-rose-300">
                    <span>{error}</span>
                    <button onClick={cargarConfig} className="shrink-0 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white">Reintentar</button>
                </div>
            )}
            {aviso && (
                <div role="status" className={`rounded-xl border p-3 text-sm ${aviso.tipo === 'error' ? 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900/50 dark:bg-rose-950/20 dark:text-rose-300' : 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900/50 dark:bg-emerald-950/20 dark:text-emerald-300'}`}>
                    {aviso.texto}
                </div>
            )}

            <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                    <div>
                        <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Estado actual</p>
                        <div className="mt-2 flex flex-wrap items-center gap-2">
                            <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${activa ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300' : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}>
                                <span className="material-icons-round text-[15px]">{activa ? 'verified_user' : 'shield'}</span>
                                {activa ? 'Protección activada' : 'Protección desactivada'}
                            </span>
                            <span className={`inline-flex rounded-full px-2.5 py-1 text-[11px] font-semibold ${config?.entorno_produccion ? 'bg-blue-50 text-blue-700 dark:bg-blue-500/10 dark:text-blue-300' : 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300'}`}>
                                {config?.entorno_produccion ? 'Entorno producción' : 'Entorno no productivo (sin auto-baneo)'}
                            </span>
                        </div>
                        <p className="mt-2 max-w-2xl text-xs leading-relaxed text-slate-500 dark:text-slate-400">
                            {activa && autoBanActivo
                                ? 'Una cuenta no exenta que consulte un DNI de la lista será bloqueada inmediatamente y se registrará el incidente.'
                                : activa
                                    ? 'La lista está activa, pero el baneo automático está desactivado o el entorno no es producción: solo se registrarán evidencias.'
                                    : 'Ningún DNI de la lista provoca baneo mientras la protección esté desactivada. Las reglas de repetición/patrones siguen activas si están habilitadas.'}
                        </p>
                    </div>
                    <button
                        onClick={() => cambiarProteccion(!activa)}
                        className={`inline-flex h-10 shrink-0 items-center gap-1.5 rounded-xl px-4 text-xs font-semibold transition ${activa ? 'border border-rose-300 text-rose-700 hover:bg-rose-50 dark:border-rose-800 dark:text-rose-300 dark:hover:bg-rose-950/20' : 'bg-slate-900 text-white hover:bg-slate-700 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200'}`}
                    >
                        <span className="material-icons-round text-[17px]">{activa ? 'lock' : 'play_arrow'}</span>
                        {activa ? 'Desactivar (pide OTP)' : 'Activar protección'}
                    </button>
                </div>
                <p className="mt-3 rounded-xl bg-slate-50 px-3 py-2 text-[11px] text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                    Activación: sin OTP · Desactivación: OTP obligatorio · La cuenta administradora y las cuentas de prueba autorizadas están exentas. La excepción nunca se basa en IP.
                </p>
            </section>

            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
                <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                    <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-200">DNI de prueba configurados</h3>
                    <p className="mt-0.5 text-[11px] text-slate-400">Guardados en PostgreSQL (tabla test_dni_list). Se muestran enmascarados.</p>
                    <form onSubmit={agregarDni} className="mt-3 flex flex-col gap-2 sm:flex-row">
                        <input value={nuevoDni} onChange={e => setNuevoDni(e.target.value.replace(/\D/g, '').slice(0, 8))} inputMode="numeric" placeholder="8 dígitos" aria-label="Nuevo DNI de prueba" className="h-10 w-full rounded-xl border border-slate-200 bg-white px-3 font-mono text-sm text-slate-800 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 sm:w-36" />
                        <input value={nuevaDesc} onChange={e => setNuevaDesc(e.target.value)} placeholder="Descripción (opcional)" aria-label="Descripción del DNI de prueba" className="h-10 flex-1 rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200" />
                        <button type="submit" disabled={nuevoDni.length !== 8} className="inline-flex h-10 items-center justify-center gap-1.5 rounded-xl bg-slate-900 px-4 text-xs font-semibold text-white disabled:opacity-40 dark:bg-white dark:text-slate-900">
                            <span className="material-icons-round text-[16px]">add</span> Agregar
                        </button>
                    </form>
                    <ul className="mt-3 divide-y divide-slate-100 dark:divide-slate-800">
                        {dnis.length === 0 ? (
                            <li className="py-5 text-center text-xs text-slate-400">No hay DNI de prueba configurados.</li>
                        ) : dnis.map(d => (
                            <li key={d.dni} className="flex items-center justify-between gap-3 py-2.5">
                                <div className="min-w-0">
                                    <p className="font-mono text-sm font-semibold text-slate-800 dark:text-slate-100">{maskDni(d.dni)}</p>
                                    <p className="truncate text-[11px] text-slate-400">{d.descripcion || 'Sin descripción'} · agregado {fechaLima(d.creado_at)}</p>
                                </div>
                                <button onClick={() => setOtpPendiente({ tipo: 'dni', dni: d.dni })} className="inline-flex h-8 shrink-0 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-[11px] font-semibold text-rose-600 hover:bg-rose-50 dark:border-slate-700 dark:text-rose-300 dark:hover:bg-rose-950/20">
                                    <span className="material-icons-round text-[14px]">delete</span> Eliminar
                                </button>
                            </li>
                        ))}
                    </ul>
                </section>

                <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                    <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-200">Cuentas autorizadas para pruebas</h3>
                    <p className="mt-0.5 text-[11px] text-slate-400">Excepción explícita por cuenta. La cuenta administradora ya está exenta automáticamente.</p>
                    <form onSubmit={agregarCuenta} className="mt-3 flex flex-col gap-2 sm:flex-row">
                        <input value={nuevoTestEmail} onChange={e => setNuevoTestEmail(e.target.value)} type="email" placeholder="correo de la cuenta" aria-label="Correo de cuenta de prueba" className="h-10 flex-1 rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200" />
                        <input value={nuevoTestMotivo} onChange={e => setNuevoTestMotivo(e.target.value)} placeholder="Motivo (opcional)" aria-label="Motivo de autorización de prueba" className="h-10 w-full rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 sm:w-44" />
                        <button type="submit" disabled={!nuevoTestEmail.trim()} className="inline-flex h-10 items-center justify-center gap-1.5 rounded-xl bg-slate-900 px-4 text-xs font-semibold text-white disabled:opacity-40 dark:bg-white dark:text-slate-900">
                            <span className="material-icons-round text-[16px]">person_add</span> Autorizar
                        </button>
                    </form>
                    <ul className="mt-3 divide-y divide-slate-100 dark:divide-slate-800">
                        {cuentas.length === 0 ? (
                            <li className="py-5 text-center text-xs text-slate-400">No hay cuentas de prueba adicionales.</li>
                        ) : cuentas.map(c => (
                            <li key={c.user_id} className="flex items-center justify-between gap-3 py-2.5">
                                <div className="min-w-0">
                                    <p className="truncate text-xs font-semibold text-slate-800 dark:text-slate-100">{c.email}</p>
                                    <p className="truncate text-[11px] text-slate-400">ID {c.user_id} · {c.motivo || 'Sin motivo'} · {fechaLima(c.creado_at)}</p>
                                </div>
                                <button onClick={() => setOtpPendiente({ tipo: 'remove_account', userId: c.user_id })} className="inline-flex h-8 shrink-0 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-[11px] font-semibold text-rose-600 hover:bg-rose-50 dark:border-slate-700 dark:text-rose-300 dark:hover:bg-rose-950/20">
                                    <span className="material-icons-round text-[14px]">person_remove</span> Retirar
                                </button>
                            </li>
                        ))}
                    </ul>
                </section>
            </div>

            <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                        <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-200">Reglas de detección</h3>
                        <p className="mt-0.5 text-[11px] text-slate-400">Umbrales y ventanas aplicados en el backend. Cambiarlos exige OTP.</p>
                    </div>
                    {config?.config_meta?.abuse_repeat_threshold && (
                        <p className="text-[10px] text-slate-400">
                            Última actualización: {fechaLima(config.config_meta.abuse_repeat_threshold.updated_at)} · {config.config_meta.abuse_repeat_threshold.updated_by || 'sistema'}
                        </p>
                    )}
                </div>
                <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200/80 bg-amber-50/60 px-3 py-3 dark:border-amber-900/50 dark:bg-amber-950/20">
                    <div className="flex min-w-0 items-start gap-2.5">
                        <span className="material-icons-round mt-0.5 text-[19px] text-amber-600 dark:text-amber-300" aria-hidden="true">manage_search</span>
                        <div className="min-w-0">
                            <p className="text-xs font-semibold text-slate-800 dark:text-slate-100">
                                Reincidencia de usuarios baneados
                                <span className={`ml-2 inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${reincidenciaActiva ? 'bg-rose-100 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300' : 'bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}>
                                    {reincidenciaActiva
                                        ? 'Regla activa'
                                        : reincidenciaConfigurada
                                            ? 'Sin efecto fuera de producción'
                                            : 'Regla desactivada'}
                                </span>
                            </p>
                            <p className="mt-0.5 text-[11px] leading-relaxed text-slate-500 dark:text-slate-400">
                                Si una cuenta no exenta repite una consulta registrada por un usuario baneado,
                                se bloquea antes de llamar al bot, se banea la cuenta y su IP y se registra la alerta.
                            </p>
                        </div>
                    </div>
                    <button
                        type="button"
                        onClick={() => setMostrarBaneados(true)}
                        className="inline-flex min-h-10 shrink-0 items-center gap-1.5 rounded-xl border border-amber-300 bg-white px-3 text-xs font-semibold text-amber-800 transition-colors hover:bg-amber-50 focus-ring dark:border-amber-800 dark:bg-slate-900 dark:text-amber-200 dark:hover:bg-amber-950/30"
                    >
                        <span className="material-icons-round text-[16px]" aria-hidden="true">visibility</span>
                        Ver consultas vigiladas
                    </button>
                </div>
                {form && (
                    <form onSubmit={guardarReglas} className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                        {[
                            ['abuse_repeat_threshold', 'Consultas del mismo DNI (umbral)', 1],
                            ['abuse_repeat_window_minutes', 'Ventana repetición (min)', 1],
                            ['abuse_pattern_window_minutes', 'Ventana patrones (min)', 1],
                            ['abuse_pattern_min_distinct', 'DNI distintos mínimos', 1],
                            ['abuse_alert_cooldown_minutes', 'Agrupación de alertas (min)', 1],
                        ].map(([key, label]) => (
                            <label key={key} className="flex flex-col gap-1 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                                {label}
                                <input type="number" min="1" value={form[key]} onChange={e => setForm({ ...form, [key]: Number(e.target.value) })} className="h-10 rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100" />
                            </label>
                        ))}
                        <label className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 text-xs font-semibold text-slate-600 dark:border-slate-700 dark:text-slate-300">
                            Detección de abuso
                            <input type="checkbox" checked={form.abuse_enabled} onChange={e => setForm({ ...form, abuse_enabled: e.target.checked })} className="h-4 w-4 accent-slate-900 dark:accent-white" />
                        </label>
                        <label className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 text-xs font-semibold text-slate-600 dark:border-slate-700 dark:text-slate-300">
                            Auto-baneo (DNI de prueba)
                            <input type="checkbox" checked={form.auto_ban_enabled} onChange={e => setForm({ ...form, auto_ban_enabled: e.target.checked })} className="h-4 w-4 accent-slate-900 dark:accent-white" />
                        </label>
                        <label className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 text-xs font-semibold text-slate-600 dark:border-slate-700 dark:text-slate-300">
                            Reincidencia de baneados
                            <input type="checkbox" checked={form.banned_query_ban_enabled} onChange={e => setForm({ ...form, banned_query_ban_enabled: e.target.checked })} className="h-4 w-4 accent-slate-900 dark:accent-white" />
                        </label>
                        <div className="flex items-end lg:col-span-4">
                            <button type="submit" className="inline-flex h-10 items-center gap-1.5 rounded-xl bg-slate-900 px-4 text-xs font-semibold text-white dark:bg-white dark:text-slate-900">
                                <span className="material-icons-round text-[16px]">verified_user</span> Guardar reglas (OTP)
                            </button>
                        </div>
                    </form>
                )}
            </section>

            <section className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white dark:border-slate-800 dark:bg-slate-900">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-4 dark:border-slate-800">
                    <div>
                        <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-200">Incidentes detectados</h3>
                        <p className="mt-0.5 text-[11px] text-slate-400">Evidencias de repeticiones, patrones, usos de DNI de prueba y reincidencia de consultas de baneados. Los documentos se muestran enmascarados.</p>
                    </div>
                    <select value={incKind} onChange={e => { setIncKind(e.target.value); setIncPage(1); }} className="h-9 rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200">
                        <option value="">Todos los tipos</option>
                        <option value="test_dni_used">DNI de prueba</option>
                        <option value="repeated_dni">Repetición</option>
                        <option value="dni_pattern">Patrones</option>
                        <option value="banned_query_repeat">Consulta de baneado</option>
                    </select>
                </div>
                <div
                    className="overflow-x-auto"
                    role="region"
                    aria-label="Tabla de incidentes detectados"
                    tabIndex={0}
                >
                    <table className="w-full min-w-[820px] text-left text-sm">
                        <thead>
                            <tr className="border-b border-slate-100 bg-slate-50/70 text-[10px] font-semibold uppercase tracking-wider text-slate-400 dark:border-slate-800 dark:bg-slate-800/30">
                                <th className="px-4 py-3">Detectado (Perú)</th>
                                <th className="px-4 py-3">Tipo</th>
                                <th className="px-4 py-3">Sospecha</th>
                                <th className="px-4 py-3">Cuenta</th>
                                <th className="px-4 py-3">Evidencia</th>
                                <th className="px-4 py-3">Estado</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                            {(incidentes.items || []).length === 0 ? (
                                <tr><td colSpan={6} className="px-4 py-12 text-center text-xs text-slate-400">Sin incidentes registrados.</td></tr>
                            ) : incidentes.items.map(it => (
                                <tr key={it.id} className="align-top">
                                    <td className="whitespace-nowrap px-4 py-3 text-[11px] text-slate-500 dark:text-slate-400">{fechaLima(it.detected_at)}</td>
                                    <td className="px-4 py-3 text-xs font-semibold text-slate-800 dark:text-slate-200">{TIPO_INCIDENTE[it.kind] || it.kind}</td>
                                    <td className="px-4 py-3">
                                        <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${SEVERIDAD[it.severity] || SEVERIDAD.baja}`}>{it.severity}</span>
                                    </td>
                                    <td className="max-w-[200px] px-4 py-3 text-[11px] text-slate-600 dark:text-slate-300">
                                        <p className="truncate">{it.user_email || '—'}</p>
                                        <p className="text-[10px] text-slate-400">ID {it.user_id ?? '—'}</p>
                                    </td>
                                    <td className="max-w-[340px] px-4 py-3 text-[11px] text-slate-500 dark:text-slate-400">
                                        <p>{it.query_count} consulta{it.query_count === 1 ? '' : 's'} · {it.dni_masked || (it.details?.dni_enmascarado || it.details?.consulta_enmascarada || '—')}</p>
                                        {it.details?.consulta_enmascarada
                                            && it.details.consulta_enmascarada !== it.dni_masked && (
                                            <p className="text-[10px] text-slate-400">Consulta: {it.details.consulta_enmascarada}</p>
                                        )}
                                        {it.details?.coincidencias_baneados !== undefined && (
                                            <p className="text-[10px] text-slate-400">Coincide con {it.details.coincidencias_baneados} cuenta(s) baneada(s)</p>
                                        )}
                                        {it.details?.ip && <p className="text-[10px] text-slate-400">IP: {it.details.ip}</p>}
                                        {it.window_start && <p className="text-[10px] text-slate-400">Ventana {fechaLima(it.window_start)} → {fechaLima(it.window_end)}</p>}
                                        {it.details?.patrones && <p className="text-[10px] text-slate-400">Patrones: {(it.details.patrones || []).map(p => p.tipo).join(', ')}</p>}
                                        {it.details?.motivo && <p className="text-[10px] text-slate-400">{it.details.motivo}</p>}
                                    </td>
                                    <td className="px-4 py-3">
                                        <span className="inline-flex rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">{it.status}</span>
                                        {it.alerted_at && <p className="mt-1 text-[10px] text-slate-400">Alerta {fechaLima(it.alerted_at)}</p>}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
                <div className="flex items-center justify-between border-t border-slate-100 px-4 py-3 dark:border-slate-800">
                    <p className="text-[11px] text-slate-500 dark:text-slate-400">{incidentes.total || 0} incidentes · página {incPage} de {incidentes.total_pages || 1}</p>
                    <div className="flex gap-2">
                        <button onClick={() => setIncPage(p => Math.max(1, p - 1))} disabled={incPage <= 1} className="h-8 rounded-lg border border-slate-200 px-3 text-[11px] font-semibold text-slate-600 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300">Anterior</button>
                        <button onClick={() => setIncPage(p => Math.min(incidentes.total_pages || 1, p + 1))} disabled={incPage >= (incidentes.total_pages || 1)} className="h-8 rounded-lg border border-slate-200 px-3 text-[11px] font-semibold text-slate-600 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300">Siguiente</button>
                    </div>
                </div>
            </section>

            <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-200">Historial de cambios de la protección</h3>
                {historial.length === 0 ? (
                    <p className="mt-2 text-xs text-slate-400">Aún no hay activaciones, desactivaciones o cambios en la lista.</p>
                ) : (
                    <ul className="mt-3 space-y-1.5">
                        {historial.map(h => (
                            <li key={h.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 px-3 py-2 text-[11px] dark:bg-slate-800/40">
                                <span className="text-slate-600 dark:text-slate-300">
                                    {fechaLima(h.creado_at)} · {h.accion} · {h.actor_email || 'sistema'}
                                    {h.detalle?.motivo ? ` · ${h.detalle.motivo}` : ''}
                                </span>
                                <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${h.resultado === 'ok' ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300' : 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300'}`}>{h.resultado}</span>
                            </li>
                        ))}
                    </ul>
                )}
            </section>

            <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-200">IPs baneadas</h3>
                <p className="mt-0.5 text-[11px] text-slate-400">Desbanear una IP exige OTP. La lista incluye bloqueos manuales y los aplicados automáticamente por DNI de prueba o por reincidencia de consultas de usuarios baneados.</p>
                {ipsBaneadas.length === 0 ? (
                    <p className="mt-3 text-xs text-slate-400">No hay IPs baneadas.</p>
                ) : (
                    <ul className="mt-3 divide-y divide-slate-100 dark:divide-slate-800">
                        {ipsBaneadas.map(ip => (
                            <li key={ip.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                                <div>
                                    <p className="font-mono text-xs font-semibold text-slate-800 dark:text-slate-100">{ip.ip_address}</p>
                                    <p className="text-[11px] text-slate-400">{ip.reason || 'Sin motivo'} · {fechaLima(ip.banned_at)}</p>
                                </div>
                                <button onClick={() => setOtpPendiente({ tipo: 'unban_ip', banId: ip.id })} className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-[11px] font-semibold text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800">
                                    <span className="material-icons-round text-[14px]">lock_open</span> Desbanear (OTP)
                                </button>
                            </li>
                        ))}
                    </ul>
                )}
            </section>

            <OtpPrompt
                abierto={Boolean(otpPendiente)}
                titulo={otpPendiente?.tipo === 'desactivar'
                    ? 'Desactivar la protección de DNI de prueba'
                    : otpPendiente?.tipo === 'dni'
                        ? `Eliminar el DNI de prueba ${maskDni(otpPendiente.dni)}`
                        : otpPendiente?.tipo === 'add_account'
                            ? `Autorizar a ${otpPendiente.email} para pruebas`
                            : otpPendiente?.tipo === 'remove_account'
                                ? 'Retirar autorización de cuenta de prueba'
                                : otpPendiente?.tipo === 'unban_ip'
                                    ? 'Desbanear IP'
                                : 'Guardar reglas de detección'}
                detalle="Esta operación modifica protecciones o excepciones de seguridad. Escribe el código de 6 dígitos de tu aplicación autenticadora."
                onCancelar={() => setOtpPendiente(null)}
                onVerificar={confirmarOtp}
            />
            <BannedQueriesModal
                isOpen={mostrarBaneados}
                onClose={() => setMostrarBaneados(false)}
                ruleEnabled={reincidenciaActiva}
                ruleConfigured={reincidenciaConfigurada}
            />
        </div>
    );
}
