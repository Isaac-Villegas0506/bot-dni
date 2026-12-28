import { useCallback, useEffect, useMemo, useState } from 'react';
import { getApiUrl } from '../../utils/api';
import Modal from '../ui/Modal';
import { ERRORES_RED } from '../../utils/mensajes';

/**
 * Registro de auditoría administrativa.
 *
 * Consume la bitácora append-only de PostgreSQL con filtros y paginación
 * resueltos en el backend. No modifica ni elimina registros: la interfaz es
 * estrictamente de consulta.
 */

const ACTION_LABELS = {
    login_administrativo: 'Inicio de sesión administrativo',
    login_fallido: 'Intento de inicio de sesión fallido',
    logout: 'Cierre de sesión',
    sesion_revocada: 'Sesión revocada',
    sesiones_cerradas_todas: 'Sesiones cerradas',
    sesiones_admin_invalidadas: 'Sesiones administrativas invalidadas',
    acceso_administrativo_denegado: 'Acceso administrativo denegado',
    creditos_otorgados: 'Créditos otorgados',
    creditos_retirados: 'Créditos retirados',
    saldo_ajustado: 'Saldo ajustado',
    premium_cambiado: 'Membresía modificada',
    ilimitado_otorgado: 'Plan ilimitado otorgado',
    ilimitado_revocado: 'Plan ilimitado revocado',
    usuario_bloqueado: 'Usuario suspendido',
    usuario_baneado: 'Usuario baneado',
    usuario_desbaneado: 'Usuario desbaneado',
    cuenta_activada: 'Cuenta activada',
    cuenta_desactivada: 'Cuenta desactivada',
    ip_baneada: 'IP baneada',
    ip_desbaneada: 'IP desbaneada',
    rol_cambiado: 'Rol modificado',
    permisos_cambiados: 'Permisos modificados',
    configuracion_cambiada: 'Configuración modificada',
    bot_creado: 'Bot creado',
    bot_modificado: 'Bot modificado',
    bot_eliminado: 'Bot eliminado',
    bot_probado: 'Bot probado',
    cuenta_telegram_modificada: 'Cuenta de Telegram modificada',
    credenciales_modificadas: 'Credenciales modificadas',
    otp_verificado: 'OTP verificado',
    otp_fallido: 'OTP fallido',
    otp_bloqueado: 'OTP bloqueado',
    otp_configurado: 'OTP configurado',
    otp_desactivado: 'OTP desactivado',
    otp_recuperacion_usada: 'Código de recuperación usado',
    otp_recuperacion_generada: 'Códigos de recuperación generados',
    admin_autorizado: 'Administrador autorizado',
    admin_revocado: 'Administrador revocado',
    compra_aprobada: 'Compra aprobada',
    compra_rechazada: 'Compra rechazada',
    promo_rechazada: 'Promoción rechazada',
    operacion_administrativa: 'Operación administrativa',
    archivos_limpiados: 'Archivos temporales limpiados',
    campana_email: 'Campaña de correo',
    test_dni_usado: 'DNI de prueba utilizado',
    test_dni_agregado: 'DNI de prueba agregado',
    test_dni_eliminado: 'DNI de prueba eliminado',
    test_dni_proteccion_activada: 'Protección DNI de prueba activada',
    test_dni_proteccion_desactivada: 'Protección DNI de prueba desactivada',
    cuenta_prueba_autorizada: 'Cuenta de prueba autorizada',
    cuenta_prueba_retirada: 'Cuenta de prueba retirada',
    auto_ban: 'Baneo automático',
    consulta_baneado_repetida: 'Consulta de usuario baneado repetida',
};

const CATEGORIAS = [
    { id: 'todos', label: 'Todos', icon: 'list_alt', acciones: '' },
    { id: 'creditos', label: 'Créditos', icon: 'toll', acciones: 'creditos_otorgados,creditos_retirados,saldo_ajustado,premium_cambiado,ilimitado_otorgado,ilimitado_revocado,compra_aprobada,compra_rechazada' },
    { id: 'usuarios', label: 'Baneos y cuentas', icon: 'block', acciones: 'usuario_baneado,usuario_desbaneado,usuario_bloqueado,cuenta_activada,cuenta_desactivada,ip_baneada,ip_desbaneada,auto_ban,consulta_baneado_repetida,test_dni_usado,rol_cambiado,permisos_cambiados' },
    { id: 'sesiones', label: 'Sesiones', icon: 'devices', acciones: 'login_administrativo,logout,login_fallido,sesion_revocada,sesiones_cerradas_todas,sesiones_admin_invalidadas' },
    { id: 'seguridad', label: 'Seguridad', icon: 'shield', acciones: 'acceso_administrativo_denegado,otp_verificado,otp_fallido,otp_bloqueado,otp_configurado,otp_desactivado,otp_recuperacion_usada,configuracion_cambiada,test_dni_proteccion_activada,test_dni_proteccion_desactivada,test_dni_agregado,test_dni_eliminado,cuenta_prueba_autorizada,cuenta_prueba_retirada' },
    { id: 'compras', label: 'Pagos', icon: 'point_of_sale', acciones: 'compra_aprobada,compra_rechazada,promo_rechazada,ilimitado_otorgado' },
];

const RESULT_LABELS = {
    ok: { label: 'Correcto', cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300' },
    fallido: { label: 'Fallido', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300' },
    denegado: { label: 'Denegado', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' },
    bloqueado: { label: 'Bloqueado', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' },
};

function fechaLima(iso) {
    if (!iso) return '—';
    try {
        return new Date(iso).toLocaleString('es-PE', {
            day: '2-digit', month: 'short', year: 'numeric',
            hour: '2-digit', minute: '2-digit', timeZone: 'America/Lima',
        });
    } catch {
        return iso;
    }
}

function ResultBadge({ resultado }) {
    const info = RESULT_LABELS[resultado] || { label: resultado || '—', cls: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300' };
    return <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${info.cls}`}>{info.label}</span>;
}

function resumenDetalle(detalle) {
    if (!detalle || typeof detalle !== 'object') return '';
    const partes = [];
    if (detalle.saldo_anterior !== undefined || detalle.saldo_posterior !== undefined) {
        partes.push(`Saldo ${detalle.saldo_anterior ?? '—'} → ${detalle.saldo_posterior ?? '—'}`);
    }
    if (detalle.cantidad !== undefined) partes.push(`Cantidad: ${detalle.cantidad}`);
    if (detalle.motivo) partes.push(detalle.motivo);
    if (detalle.clave) partes.push(`Clave: ${detalle.clave}`);
    if (detalle.estado_anterior || detalle.estado_nuevo) partes.push(`Estado ${detalle.estado_anterior ?? '—'} → ${detalle.estado_nuevo ?? '—'}`);
    if (detalle.operacion) partes.push(`Operación: ${detalle.operacion}`);
    if (detalle.compra_id) partes.push(`Compra #${detalle.compra_id}`);
    if (detalle.req_id) partes.push(`Promo #${detalle.req_id}`);
    if (detalle.cuenta_id) partes.push(`Cuenta #${detalle.cuenta_id}`);
    if (detalle.ruta && !partes.length) partes.push(`${detalle.metodo || ''} ${detalle.ruta}`);
    return partes.join(' · ').slice(0, 180);
}

function DetalleEvento({ evento, onClose }) {
    if (!evento) return null;
    const detalle = evento.detalle && typeof evento.detalle === 'object' ? evento.detalle : {};
    return (
        <Modal isOpen onClose={onClose} size="xl" panelClassName="overflow-hidden">
            <div className="flex max-h-[85dvh] flex-col">
                <div className="flex items-start justify-between gap-4 border-b border-slate-100 p-5 dark:border-slate-800">
                    <div>
                        <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">Evento #{evento.id}</p>
                        <h3 className="mt-1 text-lg font-semibold text-slate-900 dark:text-white">{ACTION_LABELS[evento.accion] || evento.accion}</h3>
                        <p className="mt-1 font-mono text-[11px] text-slate-400">{evento.accion}</p>
                    </div>
                    <button onClick={onClose} aria-label="Cerrar detalle" className="flex size-10 shrink-0 items-center justify-center rounded-xl text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800">
                        <span className="material-icons-round">close</span>
                    </button>
                </div>
                <div className="space-y-5 overflow-y-auto p-5">
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        {[
                            ['Fecha y hora (Perú)', fechaLima(evento.creado_at)],
                            ['Resultado', <ResultBadge key="r" resultado={evento.resultado} />],
                            ['Administrador', evento.actor_email || 'Sistema / no autenticado'],
                            ['Usuario afectado', evento.objetivo_email || (evento.objetivo_user_id ? `ID ${evento.objetivo_user_id}` : '—')],
                            ['ID actor', evento.actor_user_id ?? '—'],
                            ['ID afectado', evento.objetivo_user_id ?? '—'],
                            ['Dirección IP', evento.ip || 'No disponible'],
                            ['ID de petición', evento.request_id || '—'],
                        ].map(([label, value]) => (
                            <div key={label} className="rounded-xl border border-slate-100 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-800/40">
                                <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">{label}</p>
                                <div className="mt-1 break-words text-sm font-medium text-slate-800 dark:text-slate-200">{value}</div>
                            </div>
                        ))}
                    </div>

                    <div>
                        <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">Cambios y contexto</p>
                        {Object.keys(detalle).length === 0 ? (
                            <p className="text-sm text-slate-400">Sin detalle adicional.</p>
                        ) : (
                            <dl className="divide-y divide-slate-100 rounded-xl border border-slate-100 dark:divide-slate-800 dark:border-slate-800">
                                {Object.entries(detalle).map(([k, v]) => (
                                    <div key={k} className="grid grid-cols-1 gap-1 p-3 sm:grid-cols-3">
                                        <dt className="font-mono text-[11px] text-slate-400">{k}</dt>
                                        <dd className="break-words text-sm text-slate-800 dark:text-slate-200 sm:col-span-2">
                                            {v === null || v === undefined
                                                ? '—'
                                                : typeof v === 'object'
                                                    ? <pre className="max-h-52 overflow-auto whitespace-pre-wrap rounded-lg bg-slate-900 p-2 font-mono text-[11px] text-slate-200">{JSON.stringify(v, null, 2)}</pre>
                                                    : String(v)}
                                        </dd>
                                    </div>
                                ))}
                            </dl>
                        )}
                    </div>

                    {evento.user_agent && (
                        <div>
                            <p className="mb-1 text-xs font-semibold uppercase tracking-wider text-slate-400">Dispositivo / navegador</p>
                            <p className="break-all rounded-xl bg-slate-900 p-3 font-mono text-[11px] text-slate-300">{evento.user_agent}</p>
                        </div>
                    )}
                </div>
            </div>
        </Modal>
    );
}

export default function AuditoriaPanel() {
    const [tab, setTab] = useState('eventos');
    const [items, setItems] = useState([]);
    const [total, setTotal] = useState(0);
    const [page, setPage] = useState(1);
    const [limit] = useState(25);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);
    const [meta, setMeta] = useState({ acciones: [], actores: [] });
    const [categoria, setCategoria] = useState('todos');
    const [accion, setAccion] = useState('');
    const [actor, setActor] = useState('');
    const [objetivo, setObjetivo] = useState('');
    const [resultado, setResultado] = useState('');
    const [desde, setDesde] = useState('');
    const [hasta, setHasta] = useState('');
    const [seleccionado, setSeleccionado] = useState(null);

    // Sesiones
    const [sesiones, setSesiones] = useState({ items: [], total: 0, total_pages: 1, intentos_fallidos: [] });
    const [sesionEmail, setSesionEmail] = useState('');
    const [sesionDesde, setSesionDesde] = useState('');
    const [sesionHasta, setSesionHasta] = useState('');
    const [sesionPage, setSesionPage] = useState(1);

    const token = () => localStorage.getItem('token');

    const cargarEventos = useCallback(async (pagina = page) => {
        setLoading(true);
        setError(null);
        try {
            const cat = CATEGORIAS.find(c => c.id === categoria);
            const params = new URLSearchParams({ limit: String(limit), page: String(pagina) });
            if (cat?.acciones) params.set('acciones', cat.acciones);
            if (accion) params.set('accion', accion);
            if (actor) params.set('actor_email', actor);
            if (objetivo.trim()) params.set('objetivo', objetivo.trim());
            if (resultado) params.set('resultado', resultado);
            if (desde) params.set('desde', desde);
            if (hasta) params.set('hasta', hasta);
            const res = await fetch(getApiUrl(`/api/admin/audit?${params}`), { headers: { Authorization: `Bearer ${token()}` } });
            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                throw new Error(data.detail || 'No se pudo cargar el registro de auditoría.');
            }
            const data = await res.json();
            setItems(Array.isArray(data.eventos) ? data.eventos : (data.items || []));
            setTotal(Number(data.total || 0));
        } catch (e) {
            setError(e.message || ERRORES_RED.sinConexion);
        } finally {
            setLoading(false);
        }
    }, [page, limit, categoria, accion, actor, objetivo, resultado, desde, hasta]);

    useEffect(() => {
        fetch(getApiUrl('/api/admin/audit/meta'), { headers: { Authorization: `Bearer ${token()}` } })
            .then(r => (r.ok ? r.json() : null))
            .then(d => { if (d) setMeta(d); })
            .catch(() => {});
    }, []);

    useEffect(() => {
        if (tab === 'eventos') cargarEventos(page);
    }, [tab, page, cargarEventos]);

    const cargarSesiones = useCallback(async () => {
        setLoading(true);
        setError(null);
        try {
            const params = new URLSearchParams({ limit: '25', page: String(sesionPage) });
            if (sesionEmail.trim()) params.set('email', sesionEmail.trim());
            if (sesionDesde) params.set('desde', sesionDesde);
            if (sesionHasta) params.set('hasta', sesionHasta);
            const res = await fetch(getApiUrl(`/api/admin/security/sessions/history?${params}`), { headers: { Authorization: `Bearer ${token()}` } });
            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                throw new Error(data.detail || 'No se pudo cargar el historial de sesiones.');
            }
            setSesiones(await res.json());
        } catch (e) {
            setError(e.message || ERRORES_RED.sinConexion);
        } finally {
            setLoading(false);
        }
    }, [sesionPage, sesionEmail, sesionDesde, sesionHasta]);

    useEffect(() => {
        if (tab === 'sesiones') cargarSesiones();
    }, [tab, cargarSesiones]);

    const totalPaginas = Math.max(1, Math.ceil(total / limit));

    const aplicarFiltros = (e) => {
        e?.preventDefault?.();
        setPage(1);
        if (page === 1) cargarEventos(1);
    };

    const limpiar = () => {
        setCategoria('todos');
        setAccion('');
        setActor('');
        setObjetivo('');
        setResultado('');
        setDesde('');
        setHasta('');
        setPage(1);
    };

    const accionesDisponibles = useMemo(() => meta.acciones || [], [meta]);
    const actoresDisponibles = useMemo(() => meta.actores || [], [meta]);

    return (
        <div className="space-y-5">
            <div className="flex flex-col gap-1">
                <h2 className="text-[20px] font-medium tracking-[-0.02em] text-slate-900 dark:text-white">Registro de auditoría</h2>
                <p className="text-xs font-medium text-slate-500 dark:text-slate-400 md:text-sm">
                    Bitácora append-only de PostgreSQL. Cada evento identifica quién, qué cambió, cuándo y con qué resultado.
                </p>
            </div>

            <div className="flex w-full gap-1 overflow-x-auto rounded-xl bg-slate-100 p-1 dark:bg-slate-800" role="tablist" aria-label="Vistas de auditoría">
                {[
                    { id: 'eventos', label: 'Todos los registros', icon: 'list_alt' },
                    { id: 'sesiones', label: 'Sesiones administrativas', icon: 'devices' },
                ].map(t => (
                    <button
                        key={t.id}
                        role="tab"
                        aria-selected={tab === t.id}
                        onClick={() => setTab(t.id)}
                        className={`flex min-h-[40px] items-center gap-1.5 whitespace-nowrap rounded-lg px-3 text-xs font-semibold transition ${tab === t.id ? 'bg-white text-slate-900 shadow-sm dark:bg-slate-900 dark:text-white' : 'text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200'}`}
                    >
                        <span className="material-icons-round text-[16px]" aria-hidden="true">{t.icon}</span>
                        {t.label}
                    </button>
                ))}
            </div>

            {error && (
                <div className="flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700 dark:border-rose-900/50 dark:bg-rose-950/20 dark:text-rose-300">
                    <span>{error}</span>
                    <button onClick={() => (tab === 'eventos' ? cargarEventos(page) : cargarSesiones())} className="shrink-0 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white">Reintentar</button>
                </div>
            )}

            {tab === 'eventos' && (
                <>
                    <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Categorías de auditoría">
                        {CATEGORIAS.map(c => (
                            <button
                                key={c.id}
                                role="tab"
                                aria-selected={categoria === c.id}
                                onClick={() => { setCategoria(c.id); setAccion(''); setPage(1); }}
                                className={`flex min-h-[34px] items-center gap-1.5 rounded-full px-3 text-[11px] font-semibold transition ${categoria === c.id ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900' : 'border border-slate-200 text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800'}`}
                            >
                                <span className="material-icons-round text-[14px]" aria-hidden="true">{c.icon}</span>
                                {c.label}
                            </button>
                        ))}
                    </div>

                    <form onSubmit={aplicarFiltros} className="grid grid-cols-1 gap-3 rounded-2xl border border-slate-200/80 bg-white p-4 dark:border-slate-800 dark:bg-slate-900 sm:grid-cols-2 lg:grid-cols-4">
                        <label className="flex flex-col gap-1 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                            Tipo de acción
                            <select value={accion} onChange={e => setAccion(e.target.value)} className="h-10 rounded-xl border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200">
                                <option value="">Todas las acciones</option>
                                {accionesDisponibles.map(a => (
                                    <option key={a.accion} value={a.accion}>{ACTION_LABELS[a.accion] || a.accion} ({a.total})</option>
                                ))}
                            </select>
                        </label>
                        <label className="flex flex-col gap-1 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                            Administrador
                            <select value={actor} onChange={e => setActor(e.target.value)} className="h-10 rounded-xl border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200">
                                <option value="">Todos</option>
                                {actoresDisponibles.map(a => <option key={a} value={a}>{a}</option>)}
                                <option value="sistema:auto_ban">sistema:auto_ban</option>
                            </select>
                        </label>
                        <label className="flex flex-col gap-1 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                            Usuario afectado (correo o ID)
                            <input value={objetivo} onChange={e => setObjetivo(e.target.value)} placeholder="correo@ejemplo.com o 123" className="h-10 rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200" />
                        </label>
                        <label className="flex flex-col gap-1 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                            Resultado
                            <select value={resultado} onChange={e => setResultado(e.target.value)} className="h-10 rounded-xl border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200">
                                <option value="">Todos</option>
                                <option value="ok">Correcto</option>
                                <option value="fallido">Fallido</option>
                                <option value="denegado">Denegado / rechazado</option>
                                <option value="bloqueado">Bloqueado</option>
                            </select>
                        </label>
                        <label className="flex flex-col gap-1 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                            Desde
                            <input type="date" value={desde} onChange={e => setDesde(e.target.value)} className="h-10 rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200" />
                        </label>
                        <label className="flex flex-col gap-1 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                            Hasta
                            <input type="date" value={hasta} onChange={e => setHasta(e.target.value)} className="h-10 rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200" />
                        </label>
                        <div className="flex items-end gap-2 lg:col-span-2">
                            <button type="submit" className="inline-flex h-10 items-center gap-1.5 rounded-xl bg-slate-900 px-4 text-xs font-semibold text-white hover:bg-slate-700 dark:bg-white dark:text-slate-900">
                                <span className="material-icons-round text-[16px]">filter_alt</span> Aplicar filtros
                            </button>
                            <button type="button" onClick={limpiar} className="inline-flex h-10 items-center gap-1.5 rounded-xl border border-slate-200 px-4 text-xs font-semibold text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800">
                                Limpiar
                            </button>
                            <button type="button" onClick={() => cargarEventos(page)} className="ml-auto inline-flex h-10 items-center gap-1.5 rounded-xl border border-slate-200 px-3 text-xs font-semibold text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800" aria-label="Actualizar">
                                <span className={`material-icons-round text-[18px] ${loading ? 'animate-spin' : ''}`}>refresh</span>
                            </button>
                        </div>
                    </form>

                    <div className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white dark:border-slate-800 dark:bg-slate-900">
                        <div className="overflow-x-auto">
                            <table className="w-full min-w-[900px] text-left text-sm">
                                <thead>
                                    <tr className="border-b border-slate-100 bg-slate-50/70 text-[10px] font-semibold uppercase tracking-wider text-slate-400 dark:border-slate-800 dark:bg-slate-800/30">
                                        <th className="px-4 py-3">Fecha (Perú)</th>
                                        <th className="px-4 py-3">Acción</th>
                                        <th className="px-4 py-3">Resultado</th>
                                        <th className="px-4 py-3">Administrador</th>
                                        <th className="px-4 py-3">Afectado</th>
                                        <th className="px-4 py-3">Resumen</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                                    {loading ? (
                                        <tr><td colSpan={6} className="px-4 py-12 text-center text-xs text-slate-400">Cargando registros…</td></tr>
                                    ) : items.length === 0 ? (
                                        <tr><td colSpan={6} className="px-4 py-12 text-center text-xs text-slate-400">No hay registros para estos filtros.</td></tr>
                                    ) : items.map(ev => (
                                        <tr key={ev.id} onClick={() => setSeleccionado(ev)} className="cursor-pointer transition hover:bg-slate-50/80 dark:hover:bg-slate-800/40">
                                            <td className="whitespace-nowrap px-4 py-3 text-[11px] text-slate-500 dark:text-slate-400">{fechaLima(ev.creado_at)}</td>
                                            <td className="px-4 py-3">
                                                <p className="text-xs font-semibold text-slate-800 dark:text-slate-200">{ACTION_LABELS[ev.accion] || ev.accion}</p>
                                                <p className="font-mono text-[10px] text-slate-400">{ev.accion}</p>
                                            </td>
                                            <td className="px-4 py-3"><ResultBadge resultado={ev.resultado} /></td>
                                            <td className="max-w-[190px] truncate px-4 py-3 text-[11px] text-slate-600 dark:text-slate-300">{ev.actor_email || '—'}</td>
                                            <td className="max-w-[190px] truncate px-4 py-3 text-[11px] text-slate-600 dark:text-slate-300">{ev.objetivo_email || (ev.objetivo_user_id ? `ID ${ev.objetivo_user_id}` : '—')}</td>
                                            <td className="max-w-[260px] truncate px-4 py-3 text-[11px] text-slate-500 dark:text-slate-400">{resumenDetalle(ev.detalle) || '—'}</td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                        <div className="flex flex-col items-center justify-between gap-2 border-t border-slate-100 px-4 py-3 dark:border-slate-800 sm:flex-row">
                            <p className="text-[11px] text-slate-500 dark:text-slate-400">
                                {total.toLocaleString('es-PE')} registro{total === 1 ? '' : 's'} · página {page} de {totalPaginas}
                            </p>
                            <div className="flex items-center gap-2">
                                <button onClick={() => setPage(p => Math.max(1, p - 1))} disabled={page <= 1 || loading} className="h-8 rounded-lg border border-slate-200 px-3 text-[11px] font-semibold text-slate-600 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300">Anterior</button>
                                <button onClick={() => setPage(p => Math.min(totalPaginas, p + 1))} disabled={page >= totalPaginas || loading} className="h-8 rounded-lg border border-slate-200 px-3 text-[11px] font-semibold text-slate-600 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300">Siguiente</button>
                            </div>
                        </div>
                    </div>
                </>
            )}

            {tab === 'sesiones' && (
                <>
                    <div className="grid grid-cols-1 gap-3 rounded-2xl border border-slate-200/80 bg-white p-4 dark:border-slate-800 dark:bg-slate-900 sm:grid-cols-2 lg:grid-cols-4">
                        <label className="flex flex-col gap-1 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                            Correo
                            <input value={sesionEmail} onChange={e => setSesionEmail(e.target.value)} placeholder="correo@ejemplo.com" className="h-10 rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200" />
                        </label>
                        <label className="flex flex-col gap-1 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                            Desde
                            <input type="date" value={sesionDesde} onChange={e => setSesionDesde(e.target.value)} className="h-10 rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200" />
                        </label>
                        <label className="flex flex-col gap-1 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                            Hasta
                            <input type="date" value={sesionHasta} onChange={e => setSesionHasta(e.target.value)} className="h-10 rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200" />
                        </label>
                        <div className="flex items-end">
                            <button onClick={() => { setSesionPage(1); cargarSesiones(); }} className="inline-flex h-10 items-center gap-1.5 rounded-xl bg-slate-900 px-4 text-xs font-semibold text-white dark:bg-white dark:text-slate-900">
                                <span className="material-icons-round text-[16px]">filter_alt</span> Filtrar sesiones
                            </button>
                        </div>
                    </div>

                    <div className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white dark:border-slate-800 dark:bg-slate-900">
                        <div className="overflow-x-auto">
                            <table className="w-full min-w-[900px] text-left text-sm">
                                <thead>
                                    <tr className="border-b border-slate-100 bg-slate-50/70 text-[10px] font-semibold uppercase tracking-wider text-slate-400 dark:border-slate-800 dark:bg-slate-800/30">
                                        <th className="px-4 py-3">Inicio (Perú)</th>
                                        <th className="px-4 py-3">Cuenta</th>
                                        <th className="px-4 py-3">Estado</th>
                                        <th className="px-4 py-3">IP / dispositivo</th>
                                        <th className="px-4 py-3">ID de sesión</th>
                                        <th className="px-4 py-3">Fin / motivo</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                                    {loading ? (
                                        <tr><td colSpan={6} className="px-4 py-12 text-center text-xs text-slate-400">Cargando sesiones…</td></tr>
                                    ) : (sesiones.items || []).length === 0 ? (
                                        <tr><td colSpan={6} className="px-4 py-12 text-center text-xs text-slate-400">Sin sesiones para estos filtros.</td></tr>
                                    ) : sesiones.items.map(s => (
                                        <tr key={s.jti || s.id} className="align-top">
                                            <td className="whitespace-nowrap px-4 py-3 text-[11px] text-slate-500 dark:text-slate-400">{fechaLima(s.creada_at)}</td>
                                            <td className="px-4 py-3 text-[11px] font-medium text-slate-700 dark:text-slate-200">{s.email}</td>
                                            <td className="px-4 py-3">
                                                <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${s.estado === 'activa' ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300' : s.estado === 'revocada' ? 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}>
                                                    {s.estado}
                                                </span>
                                            </td>
                                            <td className="max-w-[280px] px-4 py-3">
                                                <p className="font-mono text-[11px] text-slate-600 dark:text-slate-300">{s.ip || '—'}</p>
                                                <p className="mt-1 line-clamp-2 break-all text-[10px] text-slate-400" title={s.user_agent || ''}>{s.user_agent || 'Sin agente'}</p>
                                            </td>
                                            <td className="px-4 py-3 font-mono text-[10px] text-slate-500 dark:text-slate-400">{s.jti ? `${s.jti.slice(0, 12)}…` : '—'}</td>
                                            <td className="px-4 py-3 text-[11px] text-slate-500 dark:text-slate-400">
                                                <p>{s.revocada_at ? fechaLima(s.revocada_at) : `Expira ${fechaLima(s.expira_at)}`}</p>
                                                <p className="text-[10px] text-slate-400">{s.motivo || s.revocada_por || ''}</p>
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                        <div className="flex items-center justify-between border-t border-slate-100 px-4 py-3 dark:border-slate-800">
                            <p className="text-[11px] text-slate-500 dark:text-slate-400">{sesiones.total || 0} sesiones · página {sesionPage} de {sesiones.total_pages || 1}</p>
                            <div className="flex gap-2">
                                <button onClick={() => setSesionPage(p => Math.max(1, p - 1))} disabled={sesionPage <= 1 || loading} className="h-8 rounded-lg border border-slate-200 px-3 text-[11px] font-semibold text-slate-600 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300">Anterior</button>
                                <button onClick={() => setSesionPage(p => Math.min(sesiones.total_pages || 1, p + 1))} disabled={sesionPage >= (sesiones.total_pages || 1) || loading} className="h-8 rounded-lg border border-slate-200 px-3 text-[11px] font-semibold text-slate-600 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300">Siguiente</button>
                            </div>
                        </div>
                    </div>

                    <div className="rounded-2xl border border-slate-200/80 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
                        <h3 className="mb-2 text-sm font-semibold text-slate-800 dark:text-slate-200">Intentos fallidos recientes</h3>
                        {(sesiones.intentos_fallidos || []).length === 0 ? (
                            <p className="text-xs text-slate-400">Sin intentos fallidos en el rango consultado.</p>
                        ) : (
                            <ul className="space-y-1.5">
                                {sesiones.intentos_fallidos.map(e => (
                                    <li key={e.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-[11px] dark:bg-slate-800/40">
                                        <span className="text-slate-600 dark:text-slate-300">{fechaLima(e.creado_at)} · {e.actor_email || 'sin correo'} · {e.ip || 'IP desconocida'}</span>
                                        <ResultBadge resultado={e.resultado} />
                                    </li>
                                ))}
                            </ul>
                        )}
                    </div>
                </>
            )}

            {seleccionado && <DetalleEvento evento={seleccionado} onClose={() => setSeleccionado(null)} />}
        </div>
    );
}
