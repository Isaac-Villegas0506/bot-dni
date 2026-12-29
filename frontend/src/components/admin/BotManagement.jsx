import { useState, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import AlertModal from '../AlertModal';
import ConfirmationModal from './ConfirmationModal';
import { getApiUrl } from '../../utils/api';
import { ERRORES_RED } from '../../utils/mensajes';
import BotTest from './BotTest';

const BOT_TYPES = [
    { value: 'dni', label: 'Búsqueda DNI', icon: 'badge', color: 'text-slate-900 dark:text-white bg-slate-100 dark:bg-slate-800' },
    { value: 'nombre', label: 'Búsqueda Nombre', icon: 'person_search', color: 'text-purple-600 bg-purple-50 dark:bg-purple-900/20' },
    { value: 'operadora',label: 'Verificar Operadora',icon: 'wifi_calling', color: 'text-cyan-600 bg-cyan-50 dark:bg-cyan-900/20' },
    { value: 'todas', label: 'Todas las opciones', icon: 'hub', color: 'text-emerald-600 bg-emerald-50 dark:bg-emerald-900/20' },
];

// Datos de prueba que pidió el administrador. Solo se usan al pulsar
// "Probar" en una tarjeta y nunca descuentan créditos.
const PRUEBA_POR_TIPO = {
    dni: { kind: 'dni', dni: '48814362' },
    nombre: { kind: 'nombre', nombres: 'YESICA BEATRIZ', ap_paterno: 'TIMOTEO', ap_materno: 'MENDOZA' },
    operadora: { kind: 'operadora', phone: '928669585' },
};

const ESTADO_UI = {
    available: { label: 'Disponible', dot: 'bg-emerald-600 shadow-[0_0_8px_rgba(16,185,129,0.4)]', text: 'text-emerald-600' },
    busy: { label: 'Procesando', dot: 'bg-amber-500 animate-pulse', text: 'text-amber-600' },
    cooldown: { label: 'Cooldown', dot: 'bg-amber-600 animate-pulse', text: 'text-amber-600' },
    error: { label: 'Error de conexión', dot: 'bg-red-500', text: 'text-red-500' },
};

const ROLE_LABEL = {
    free: 'Solo gratis',
    premium: 'Solo premium',
    both: 'Gratis y premium',
};

/** Selector múltiple de cuentas autorizadas para un bot. */
function AccountChecklist({ accounts, selected, onChange, idPrefix }) {
    const habilitadas = (accounts || []).filter((a) => a.enabled).map((a) => a.id);
    const todasSeleccionadas = habilitadas.length > 0
        && habilitadas.every((id) => selected.includes(id));
    const toggle = (id) => {
        onChange(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]);
    };
    return (
        <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
                <span className="text-[10px] font-semibold text-slate-400">
                    Cuentas autorizadas {selected.length > 0 ? `(${selected.length})` : ''}
                </span>
                {habilitadas.length > 0 && (
                    <button
                        type="button"
                        onClick={() => onChange(todasSeleccionadas ? [] : habilitadas)}
                        className="text-[11px] font-semibold text-blue-600 hover:underline dark:text-blue-400"
                    >
                        {todasSeleccionadas ? 'Quitar todas' : 'Seleccionar todas las habilitadas'}
                    </button>
                )}
            </div>
            {(!accounts || accounts.length === 0) ? (
                <p className="rounded-xl border border-dashed border-slate-200 px-3 py-2 text-[11px] text-slate-500 dark:border-slate-700 dark:text-slate-400">
                    No hay cuentas registradas. Añade una cuenta en «Cuentas de Telegram» antes de registrar un bot.
                </p>
            ) : (
                <div className="grid max-h-48 grid-cols-1 gap-2 overflow-y-auto pr-1 sm:grid-cols-2">
                    {accounts.map((a) => {
                        const checked = selected.includes(a.id);
                        const ultimoError = typeof a.last_status === 'string'
                            && a.last_status && !a.last_status.startsWith('OK');
                        const estado = !a.enabled
                            ? 'Desactivada'
                            : a.connected ? 'Conectada' : 'Sin conexión';
                        return (
                            <label
                                key={a.id}
                                htmlFor={`${idPrefix}-acc-${a.id}`}
                                className={`flex cursor-pointer items-start gap-2 rounded-xl border px-3 py-2 transition-colors ${checked
                                    ? 'border-slate-400 bg-slate-50 dark:border-slate-500 dark:bg-slate-800/60'
                                    : 'border-slate-200 hover:border-slate-300 dark:border-slate-700 dark:hover:border-slate-600'}`}
                            >
                                <input
                                    id={`${idPrefix}-acc-${a.id}`}
                                    type="checkbox"
                                    checked={checked}
                                    onChange={() => toggle(a.id)}
                                    className="mt-0.5 size-4 shrink-0 accent-slate-900 dark:accent-white"
                                />
                                <span className="min-w-0">
                                    <span className="block truncate text-xs font-semibold text-slate-900 dark:text-white">
                                        {a.label || `Cuenta ${a.id}`}
                                    </span>
                                    <span className={`mt-0.5 block text-[10px] leading-snug ${ultimoError || !a.enabled ? 'text-rose-600 dark:text-rose-400' : a.connected ? 'text-emerald-700 dark:text-emerald-400' : 'text-amber-700 dark:text-amber-400'}`}>
                                        ID {a.id} · {ROLE_LABEL[a.role] || a.role || 'Cuenta'} · {estado}{ultimoError ? ' · Error' : ''}
                                    </span>
                                </span>
                            </label>
                        );
                    })}
                </div>
            )}
            <p className="text-[10px] leading-snug text-slate-500 dark:text-slate-400">
                El bot solo usará las cuentas marcadas aquí. Las desactivadas, baneadas o sin conexión no se utilizan.
            </p>
        </div>
    );
}

// ─── Skeleton Component ───────────────────────────────────────────────────
function BotSkeleton() {
    return (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 animate-pulse">
            {[1, 2, 3, 4, 5, 6].map(i => (
                <div key={i} className="h-32 bg-slate-100 dark:bg-slate-800/50 rounded-xl border border-slate-200 dark:border-slate-700" />
            ))}
        </div>
    );
}

export default function BotManagement() {
    const [bots, setBots] = useState([]);
    const [loading, setLoading] = useState(true);
    const [newUsername, setNewUsername] = useState('');
    const [newType, setNewType] = useState('dni');
    const [adding, setAdding] = useState(false);
    const [showForm, setShowForm] = useState(false);
    const [editingBot, setEditingBot] = useState(null);
    const [filterType, setFilterType] = useState('all');
    const [modal, setModal] = useState({ isOpen: false, bot: null });
    const [alert, setAlert] = useState({ isOpen: false, type: 'info', title: '', message: '' });
    const [testing, setTesting] = useState(false);
    const [pruebas, setPruebas] = useState({});   // username -> { cargando, ok, mensaje, ms }
    const [ahora, setAhora] = useState(Date.now());
    const offsetServidor = useRef(0);             // servidor_ms - Date.now()
    const [accounts, setAccounts] = useState([]);
    const [newAccountIds, setNewAccountIds] = useState([]);
    const [editAccountIds, setEditAccountIds] = useState([]);
    const [editType, setEditType] = useState('dni');
    // Comandos configurables por bot (tabla bot_commands): comando y prioridad.
    const [comandos, setComandos] = useState({});
    const [comandoEdit, setComandoEdit] = useState(null);
    const [comandoPlantilla, setComandoPlantilla] = useState('');
    const [comandoPrioridad, setComandoPrioridad] = useState(100);
    const [guardandoComando, setGuardandoComando] = useState(false);

    useEffect(() => { loadBots(); loadAccounts(); loadComandos(); }, []);

    const loadComandos = async () => {
        try {
            const token = localStorage.getItem('token');
            const res = await fetch(getApiUrl('/api/admin/bots/commands?kind=dni'), {
                headers: { Authorization: `Bearer ${token}` },
            });
            if (!res.ok) return;
            const data = await res.json();
            const mapa = {};
            (data.commands || []).forEach((c) => {
                mapa[c.bot_username.replace(/^@/, '').toLowerCase()] = c;
            });
            setComandos(mapa);
        } catch { /* la tarjeta muestra el comando histórico si no hay configuración */ }
    };

    const abrirComando = (bot) => {
        const clave = bot.username.replace(/^@/, '').toLowerCase();
        const actual = comandos[clave];
        setComandoEdit(bot.username);
        setComandoPlantilla(actual?.command_template || (clave === 'infernal_node_bot' ? '/dnix {dni}' : '/dni {dni}'));
        setComandoPrioridad(actual?.priority ?? 100);
    };

    const guardarComando = async (bot) => {
        setGuardandoComando(true);
        try {
            const token = localStorage.getItem('token');
            const res = await fetch(
                getApiUrl(`/api/admin/bots/commands/${encodeURIComponent(bot.username.replace(/^@/, ''))}`),
                {
                    method: 'PUT',
                    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        kind: 'dni',
                        command_template: comandoPlantilla.trim(),
                        priority: Number(comandoPrioridad),
                        enabled: true,
                    }),
                },
            );
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                setAlert({
                    isOpen: true, type: 'error', title: 'No se pudo guardar el comando',
                    message: typeof data.detail === 'string' ? data.detail : `Error ${res.status}.`,
                });
                return;
            }
            setComandoEdit(null);
            await loadComandos();
            setAlert({ isOpen: true, type: 'success', title: 'Comando guardado', message: data.message || 'Aplicado al pool.' });
        } catch {
            setAlert({ isOpen: true, type: 'error', title: 'Sin conexión', message: ERRORES_RED.sinConexion });
        } finally {
            setGuardandoComando(false);
        }
    };

    // Sondeo periódico: el estado y el cooldown los manda el servidor.
    useEffect(() => {
        if (testing) return;
        const id = setInterval(() => loadBots(true), 5000);
        return () => clearInterval(id);
    }, [testing]);

    // Solo para repintar el contador; el valor real sale de `cooldown_until`.
    useEffect(() => {
        const id = setInterval(() => setAhora(Date.now()), 1000);
        return () => clearInterval(id);
    }, []);

    if (testing) return <BotTest onBack={() => setTesting(false)} />;

    const loadBots = async (silencioso = false) => {
        const token = localStorage.getItem('token');
        try {
            const res = await fetch(getApiUrl('/api/admin/bots'), { headers: { 'Authorization': `Bearer ${token}` } });
            if (!res.ok) throw new Error();
            const data = await res.json();
            if (data.servidor_ms) offsetServidor.current = data.servidor_ms - Date.now();
            setBots(data.bots || []);
        } catch {
            // El sondeo automático no debe abrir un modal cada 5 segundos.
            if (!silencioso) {
                setAlert({ isOpen: true, type: 'error', title: 'No se pudo cargar', message: ERRORES_RED.sinConexion });
            }
        } finally { setLoading(false); }
    };

    const loadAccounts = async () => {
        try {
            const token = localStorage.getItem('token');
            const res = await fetch(getApiUrl('/api/admin/accounts'), { headers: { Authorization: `Bearer ${token}` } });
            if (!res.ok) return;
            const data = await res.json();
            setAccounts(data.accounts || []);
        } catch { /* el formulario mostrará que no hay cuentas disponibles */ }
    };

    const seleccionPorDefecto = () => accounts.filter((a) => a.enabled).map((a) => a.id);

    const iniciarEdicion = (bot) => {
        setEditingBot(bot.username);
        setEditType(bot.bot_type || 'dni');
        setEditAccountIds(
            bot.account_ids_explicit && Array.isArray(bot.account_ids)
                ? [...bot.account_ids]
                : seleccionPorDefecto()
        );
    };

    const handleAdd = async (e) => {
        e.preventDefault();
        if (!newUsername.trim()) return;
        if (newAccountIds.length === 0) {
            setAlert({ isOpen: true, type: 'error', title: 'Falta seleccionar cuentas', message: 'Selecciona al menos una cuenta autorizada para el bot.' });
            return;
        }
        setAdding(true);
        const token = localStorage.getItem('token');
        try {
            const res = await fetch(getApiUrl('/api/admin/bots'), { method: 'POST', headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ username: newUsername.trim(), bot_type: newType, account_ids: newAccountIds }) });
            if (res.ok) {
                setAlert({ isOpen: true, type: 'success', title: '¡Bot registrado!', message: `Bot ${newUsername} añadido.` });
                setNewUsername('');
                setShowForm(false);
                // Las siguientes altas empiezan sin cuentas marcadas: el
                // administrador debe elegir explícitamente, nunca por defecto.
                setNewAccountIds([]);
                loadBots();
            }
            else { const err = await res.json().catch(() => ({})); setAlert({ isOpen: true, type: 'error', title: 'Error', message: err.detail || 'No se pudo registrar.' }); }
        } catch { setAlert({ isOpen: true, type: 'error', title: 'No se pudo registrar', message: ERRORES_RED.sinConexion }); } finally { setAdding(false); }
    };

    const handleUpdateBot = async (bot) => {
        if (editAccountIds.length === 0) {
            setAlert({ isOpen: true, type: 'error', title: 'Falta seleccionar cuentas', message: 'Selecciona al menos una cuenta autorizada para el bot.' });
            return;
        }
        const token = localStorage.getItem('token');
        try {
            const res = await fetch(getApiUrl(`/api/admin/bots/${encodeURIComponent(bot.username)}`), { method: 'PUT', headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ bot_type: editType, account_ids: editAccountIds }) });
            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                const detalle = typeof data.detail === 'string' ? data.detail : `Error ${res.status} al guardar.`;
                setAlert({ isOpen: true, type: 'error', title: 'No se pudo actualizar', message: detalle });
                return;
            }
            const data = await res.json().catch(() => ({}));
            setEditingBot(null);
            setEditAccountIds([]);
            setAlert({ isOpen: true, type: 'success', title: 'Guardado', message: data.message || 'Bot actualizado.' });
            loadBots();
        } catch {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo actualizar', message: ERRORES_RED.sinConexion });
        }
    };

    const handleDelete = async () => {
        if (!modal.bot) return;
        const token = localStorage.getItem('token');
        try {
            const res = await fetch(getApiUrl(`/api/admin/bots/${encodeURIComponent(modal.bot.username)}`), { method: 'DELETE', headers: { 'Authorization': `Bearer ${token}` } });
            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                throw new Error(typeof data.detail === 'string' ? data.detail : `Error ${res.status} al eliminar.`);
            }
            setModal({ isOpen: false, bot: null }); loadBots();
        } catch (err) {
            setAlert({ isOpen: true, type: 'error', title: 'No se pudo eliminar', message: err.message || ERRORES_RED.sinConexion });
        }
    };

    // Prueba individual: SOLO el bot de la tarjeta.
    const handleTest = async (bot) => {
        const datos = PRUEBA_POR_TIPO[bot.bot_type] || PRUEBA_POR_TIPO.dni;
        setPruebas(p => ({ ...p, [bot.username]: { cargando: true } }));
        const token = localStorage.getItem('token');
        try {
            const res = await fetch(getApiUrl(`/api/admin/bots/${encodeURIComponent(bot.username)}/test`), {
                method: 'POST',
                headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' },
                body: JSON.stringify(datos),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Error ${res.status}`);
            setPruebas(p => ({
                ...p,
                [bot.username]: {
                    cargando: false,
                    ok: !!data.ok,
                    ms: data.ms,
                    mensaje: data.ok
                        ? (data.resumen?.sin_resultados ? 'Respondió correctamente (sin datos para la prueba).' : 'Funcionando correctamente.')
                        : (data.error || 'El bot no respondió.'),
                },
            }));
        } catch (err) {
            setPruebas(p => ({ ...p, [bot.username]: { cargando: false, ok: false, mensaje: err.message || 'Error de conexión.' } }));
        } finally {
            loadBots();
        }
    };

    const copyToClipboard = (text) => {
        navigator.clipboard.writeText(text)
            .then(() => setAlert({ isOpen: true, type: 'info', title: 'Copiado', message: 'Username copiado al portapapeles.' }))
            .catch(() => setAlert({ isOpen: true, type: 'error', title: 'Error', message: 'No se pudo copiar al portapapeles.' }));
    };

    const restante = (bot) => {
        if (!bot.cooldown_until) return 0;
        const ms = bot.cooldown_until - (ahora + offsetServidor.current);
        return Math.max(0, Math.ceil(ms / 1000));
    };

    const estadoDe = (bot) => {
        const prueba = pruebas[bot.username];
        if (prueba?.cargando) return { status: 'busy', label: 'Probando...', dot: 'bg-amber-500 animate-pulse', text: 'text-amber-600' };
        if (bot.status === 'error') return ESTADO_UI.error;
        if (bot.status === 'cooldown' || restante(bot) > 0) return { ...ESTADO_UI.cooldown, label: `Cooldown · ${restante(bot)}s` };
        return ESTADO_UI[bot.status] || ESTADO_UI.available;
    };

    const filtered = filterType === 'all' ? bots : bots.filter(b => b.bot_type === filterType);
    const botsActivos = bots.filter(b => String(b.status || '').toLowerCase() !== 'disabled');
    const asignacionConsulta = ['dni', 'nombre', 'operadora'].map(tipo => {
        const especificos = botsActivos.filter(b => String(b.bot_type || '').toLowerCase() === tipo);
        const comodines = botsActivos.filter(b => String(b.bot_type || '').toLowerCase() === 'todas');
        return {
            tipo,
            label: BOT_TYPES.find(t => t.value === tipo)?.label || tipo,
            usados: especificos.length ? especificos : comodines,
            esRespaldo: !especificos.length && comodines.length > 0,
        };
    });

    return (
        <div className="space-y-6 w-full">
            <AlertModal isOpen={alert.isOpen} onClose={() => setAlert({ ...alert, isOpen: false })} title={alert.title} message={alert.message} type={alert.type}
                errorCode={alert.errorCode || null}
                field={alert.field || null}
                retryable={Boolean(alert.retryable)}
            />
            <ConfirmationModal isOpen={modal.isOpen} onClose={() => setModal({ isOpen: false, bot: null })} onConfirm={handleDelete} title="Eliminar Bot" message={`¿Eliminar el bot ${modal.bot?.username}?`} type="danger" />

            {/* Header */}
            <div className="flex flex-col lg:flex-row justify-between items-start lg:items-center gap-4">
                <div>
                    <h2 className="text-[20px] font-medium tracking-[-0.02em] text-slate-900 dark:text-white">Gestión de Bots</h2>
                    <p className="text-slate-500 dark:text-slate-400 mt-1 text-xs md:text-sm font-medium">Rotación automática con 60 s de espera por bot tras cada consulta gratis.</p>
                </div>
                <div className="flex flex-row items-center gap-2 w-full lg:w-auto mt-2 lg:mt-0">
                    <button onClick={loadBots} className={`w-[46px] h-[46px] shrink-0 flex items-center justify-center rounded-xl bg-white dark:bg-slate-900 border border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-700 transition shadow-sm active:scale-90 ${loading ? 'animate-spin' : ''}`}>
                        <span className="material-icons-round text-slate-400">refresh</span>
                    </button>
                    <button onClick={() => setTesting(true)} className="h-[46px] px-4 shrink-0 flex items-center justify-center gap-2 rounded-xl bg-white dark:bg-slate-900 border border-slate-100 dark:border-slate-800 text-xs font-semibold text-slate-700 dark:text-white shadow-sm transition active:scale-95">
                        <span className="material-icons-round text-[18px]">science</span>
                        <span>Probar consultas</span>
                    </button>
                    <button onClick={() => setShowForm(v => !v)} className={`flex-1 lg:min-w-[200px] h-[46px] flex items-center justify-center gap-2 ${showForm ? 'bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-white' : 'bg-slate-900 text-white shadow-lg shadow-slate-900/10'} rounded-xl font-semibold text-[11px] md:text-xs transition active:scale-95`}>
                        <span className="material-icons-round text-[18px] md:text-[20px]">{showForm ? 'close' : 'add'}</span>
                        <span className="hidden xs:inline">{showForm ? 'Cancelar' : 'Añadir Bot'}</span>
                        <span className="xs:hidden">{showForm ? 'Cerrar' : 'Añadir'}</span>
                    </button>
                </div>
            </div>

            <section
                aria-label="Cobertura actual de consultas gratuitas"
                className="rounded-xl border border-slate-200/80 bg-white p-4 dark:border-slate-700/80 dark:bg-slate-900"
            >
                <div className="flex items-center gap-2">
                    <span className="material-icons-round text-[17px] text-slate-400" aria-hidden="true">hub</span>
                    <h3 className="text-xs font-semibold text-slate-700 dark:text-slate-200">
                        Cobertura actual de consultas gratuitas
                    </h3>
                </div>
                <dl className="mt-3 grid gap-2 sm:grid-cols-3">
                    {asignacionConsulta.map(a => (
                        <div key={a.tipo} className="rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/40">
                            <dt className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                                {a.label}
                            </dt>
                            <dd className={`mt-0.5 text-[11px] font-semibold ${a.usados.length
                                ? 'text-slate-700 dark:text-slate-200'
                                : 'text-amber-700 dark:text-amber-300'}`}
                            >
                                {a.usados.length
                                    ? `${a.usados.map(b => b.username).join(', ')}${a.esRespaldo ? ' (respaldo: Todas)' : ''}`
                                    : 'Sin bot asignado'}
                            </dd>
                        </div>
                    ))}
                </dl>
                <p className="mt-2 text-[10px] leading-relaxed text-slate-500 dark:text-slate-400">
                    Los bots de un tipo específico tienen prioridad. «Todas las opciones» solo se usa
                    como respaldo cuando no hay un bot asignado a ese tipo.
                </p>
            </section>

            <AnimatePresence>
                {showForm && (
                    <motion.form onSubmit={handleAdd} initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }}
                        className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 dark:border-slate-700/20 rounded-xl p-6 space-y-5 shadow-sm">
                        <div className="flex items-center gap-3 border-b border-slate-100 dark:border-slate-700 pb-4">
                            <div className="w-10 h-10 rounded-full bg-slate-900/15 dark:bg-slate-800/20 text-slate-900 dark:text-white flex items-center justify-center">
                                <span className="material-icons-round text-[22px]">smart_toy</span>
                            </div>
                            <h3 className="font-semibold text-slate-900 dark:text-white tracking-tight">Configurar Nuevo Agente</h3>
                        </div>
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                            <div className="space-y-1.5">
                                <label className="text-[10px] font-semibold text-slate-400 ml-1">Username en Telegram</label>
                                <div className="relative">
                                    <span className="absolute left-4 top-1/2 -translate-y-1/2 text-slate-400 font-bold">@</span>
                                    <input value={newUsername} onChange={e => setNewUsername(e.target.value)} placeholder="username_bot"
                                        className="w-full pl-8 pr-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 focus:border-slate-300 outline-none text-sm font-bold dark:text-white transition" required />
                                </div>
                            </div>
                            <div className="space-y-1.5">
                                <label className="text-[10px] font-semibold text-slate-400 ml-1">Tipo de Especialidad</label>
                                <select value={newType} onChange={e => setNewType(e.target.value)}
                                    className="w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 focus:border-slate-300 outline-none text-sm font-bold dark:text-white transition appearance-none cursor-pointer">
                                    {BOT_TYPES.map(t => <option key={t.value} value={t.value}>{t.label}</option>)}
                                </select>
                            </div>
                        </div>
                        <AccountChecklist
                            accounts={accounts}
                            selected={newAccountIds}
                            onChange={setNewAccountIds}
                            idPrefix="nuevo"
                        />
                        <div className="flex justify-end pt-2">
                            <button type="submit" disabled={adding || newAccountIds.length === 0} className="px-8 py-3 bg-slate-900 hover:bg-slate-700 text-white font-semibold rounded-xl text-[11px] shadow-lg shadow-slate-900/10 transition active:scale-95 disabled:opacity-50">
                                {adding ? 'Registrando...' : 'Confirmar Registro'}
                            </button>
                        </div>
                    </motion.form>
                )}
            </AnimatePresence>

            {/* Category Filter Chips */}
            <div className="flex gap-2 overflow-x-auto pb-2 scrollbar-hide -mx-3 px-3 md:mx-0 md:px-0">
                {[{ value: 'all', label: 'Todos los Bots', icon: 'apps' }, ...BOT_TYPES].map(t => (
                    <button key={t.value} onClick={() => setFilterType(t.value)}
                        className={`flex items-center gap-2 px-3 md:px-4 py-2 rounded-full text-[10px] md:text-[10px] font-semibold border transition shrink-0
                            ${filterType === t.value 
                                ? 'bg-slate-900 dark:bg-white text-white dark:text-slate-900 border-slate-900 dark:border-white shadow-md' 
                                : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-500 dark:text-slate-400 hover:border-slate-400'}`}>
                        <span className="material-icons-round text-[16px]">{t.icon || 'smart_toy'}</span>
                        <span className="whitespace-nowrap">{t.label}</span>
                    </button>
                ))}
            </div>

            {/* Bots Grid */}
            {loading ? (
                <BotSkeleton />
            ) : (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                    {filtered.length === 0 && (
                        <div className="col-span-full py-20 flex flex-col items-center justify-center text-slate-400 border border-dashed border-slate-100 dark:border-slate-800 rounded-xl gap-3">
                            <span className="material-icons-round text-4xl opacity-20">smart_toy</span>
                            <p className="text-xs font-semibold ">No hay bots en esta categoría</p>
                        </div>
                    )}
                    {filtered.map((bot) => {
                        const typeInfo = BOT_TYPES.find(t => t.value === bot.bot_type) || BOT_TYPES[0];
                        const isEditing = editingBot === bot.username;
                        const estado = estadoDe(bot);
                        const prueba = pruebas[bot.username];
                        return (
                            <motion.div key={bot.username} layout initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }}
                                className={`bg-white dark:bg-slate-900 p-5 rounded-xl border shadow-sm flex flex-col gap-4 relative group transition hover:shadow-md
                                    ${bot.status === 'cooldown' ? 'border-amber-100 dark:border-amber-900/30'
                                        : bot.status === 'error' ? 'border-red-100 dark:border-red-900/30'
                                        : 'border-slate-100 dark:border-slate-700/50'}`}>
                                
                                <div className="flex items-start justify-between gap-2">
                                    <div className="flex items-center gap-3 min-w-0">
                                        <div className={`w-12 h-12 rounded-xl ${typeInfo.color} flex items-center justify-center shrink-0`}>
                                            <span className="material-icons-round text-2xl">{typeInfo.icon}</span>
                                        </div>
                                        <div className="min-w-0">
                                            <div className="flex items-center gap-1">
                                                <p className="font-semibold text-sm truncate text-slate-900 dark:text-white tracking-tight">@{bot.username.replace(/^@/, '')}</p>
                                                <button onClick={() => copyToClipboard(bot.username)} className="flex size-6 items-center justify-center text-slate-300 opacity-0 transition-opacity hover:text-slate-900 dark:text-white group-hover:opacity-100">
                                                    <span className="material-icons-round text-[14px]">content_copy</span>
                                                </button>
                                            </div>
                                            <div className="flex items-center gap-1.5 mt-1" aria-live="polite">
                                                <div className={`w-2 h-2 rounded-full ${estado.dot}`} />
                                                <span className={`text-[10px] font-semibold ${estado.text}`}>{estado.label}</span>
                                            </div>
                                        </div>
                                    </div>
                                    
                                    {!isEditing && (
                                        <div className="flex flex-col gap-1 shrink-0 ml-2">
                                            <button onClick={() => iniciarEdicion(bot)} className="w-9 h-9 flex items-center justify-center shrink-0 rounded-xl hover:bg-slate-100 dark:bg-slate-800 dark:hover:bg-slate-900-dark/15 text-slate-900 dark:text-white transition active:scale-90" title="Gestionar tipo y cuentas">
                                                <span className="material-icons-round text-[20px]">tune</span>
                                            </button>
                                            <button onClick={() => setModal({ isOpen: true, bot })} className="w-9 h-9 flex items-center justify-center shrink-0 rounded-xl hover:bg-red-50 dark:hover:bg-red-900/20 text-red-400 transition active:scale-90" title="Eliminar">
                                                <span className="material-icons-round text-[18px]">delete</span>
                                            </button>
                                        </div>
                                    )}
                                </div>

                                {isEditing ? (
                                    <motion.div initial={{ opacity: 0, y: 5 }} animate={{ opacity: 1, y: 0 }} className="space-y-3 pt-2">
                                        <div className="space-y-1.5">
                                            <label htmlFor={`type-${bot.username}`} className="text-[10px] font-semibold text-slate-400">
                                                Tipo de especialidad
                                            </label>
                                            <select value={editType} onChange={e => setEditType(e.target.value)} id={`type-${bot.username}`}
                                                className="w-full h-10 px-3 rounded-xl border border-slate-200 dark:border-slate-700 dark:border-slate-700/20 bg-slate-50 dark:bg-slate-900 text-xs font-bold dark:text-white outline-none focus:border-slate-300">
                                                {BOT_TYPES.map(t => <option key={t.value} value={t.value}>{t.label}</option>)}
                                            </select>
                                        </div>
                                        <AccountChecklist
                                            accounts={accounts}
                                            selected={editAccountIds}
                                            onChange={setEditAccountIds}
                                            idPrefix={`editar-${bot.username}`}
                                        />
                                        {/* Comando de DNI gratuito (tabla bot_commands) */}
                                        <div className="space-y-1.5 border-t border-slate-100 pt-3 dark:border-slate-700/50">
                                            <label htmlFor={`cmd-${bot.username}`} className="text-[10px] font-semibold text-slate-400">
                                                Comando de DNI gratuito (usa {'{dni}'})
                                            </label>
                                            {comandoEdit === bot.username ? (
                                                <>
                                                    <input
                                                        id={`cmd-${bot.username}`}
                                                        type="text"
                                                        value={comandoPlantilla}
                                                        onChange={(e) => setComandoPlantilla(e.target.value)}
                                                        placeholder="/dnix {dni}"
                                                        maxLength={120}
                                                        className="w-full h-10 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 text-xs font-mono font-bold dark:text-white outline-none focus:border-slate-300"
                                                    />
                                                    <label htmlFor={`prio-${bot.username}`} className="block text-[10px] font-semibold text-slate-400">
                                                        Prioridad (menor se intenta primero)
                                                    </label>
                                                    <input
                                                        id={`prio-${bot.username}`}
                                                        type="number"
                                                        min="0"
                                                        max="10000"
                                                        value={comandoPrioridad}
                                                        onChange={(e) => setComandoPrioridad(e.target.value)}
                                                        className="w-full h-10 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 text-xs font-bold dark:text-white outline-none focus:border-slate-300"
                                                    />
                                                    <div className="flex items-center gap-2">
                                                        <button
                                                            type="button"
                                                            onClick={() => guardarComando(bot)}
                                                            disabled={guardandoComando || !comandoPlantilla.trim()}
                                                            className="h-9 flex-1 bg-slate-900 text-white rounded-xl text-xs font-semibold disabled:opacity-40"
                                                        >
                                                            {guardandoComando ? 'Guardando…' : 'Guardar comando'}
                                                        </button>
                                                        <button
                                                            type="button"
                                                            onClick={() => setComandoEdit(null)}
                                                            className="h-9 px-3 bg-slate-100 dark:bg-slate-700 rounded-xl text-xs font-semibold text-slate-600 dark:text-white"
                                                        >
                                                            Cancelar
                                                        </button>
                                                    </div>
                                                </>
                                            ) : (
                                                <div className="flex items-center justify-between gap-2">
                                                    <span className="text-[11px] font-mono font-bold text-slate-600 dark:text-slate-300">
                                                        {comandos[bot.username.replace(/^@/, '').toLowerCase()]?.command_template
                                                            || (bot.username.replace(/^@/, '').toLowerCase() === 'infernal_node_bot' ? '/dnix {dni}' : '/dni {dni}')}
                                                        <span className="ml-2 font-sans font-normal text-slate-400">
                                                            prioridad {comandos[bot.username.replace(/^@/, '').toLowerCase()]?.priority ?? 100}
                                                        </span>
                                                    </span>
                                                    <button
                                                        type="button"
                                                        onClick={() => abrirComando(bot)}
                                                        className="h-8 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 text-[10px] font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800"
                                                    >
                                                        Editar
                                                    </button>
                                                </div>
                                            )}
                                        </div>
                                        <div className="flex items-center gap-2">
                                            <button
                                                type="button"
                                                onClick={() => handleUpdateBot(bot)}
                                                disabled={editAccountIds.length === 0}
                                                className="h-10 flex-1 shrink-0 bg-slate-900 text-white rounded-xl text-xs font-semibold shadow-lg shadow-slate-900/10 active:scale-95 whitespace-nowrap disabled:opacity-40"
                                            >
                                                Guardar cambios
                                            </button>
                                            <button
                                                type="button"
                                                onClick={() => { setEditingBot(null); setEditAccountIds([]); }}
                                                className="h-10 px-3 shrink-0 flex items-center justify-center bg-slate-100 dark:bg-slate-700 rounded-xl text-xs font-semibold text-slate-600 dark:text-white hover:bg-slate-200 dark:hover:bg-slate-600 transition-colors"
                                            >
                                                Cancelar
                                            </button>
                                        </div>
                                    </motion.div>
                                ) : (
                                    <>
                                        <div className="mt-auto pt-2 flex items-center justify-between gap-2 border-t border-slate-50 dark:border-slate-700/50">
                                            <span className={`text-[9px] font-semibold px-3 py-1 rounded-lg ${typeInfo.color}`}>
                                                {typeInfo.label}
                                            </span>
                                            <button
                                                onClick={() => handleTest(bot)}
                                                disabled={prueba?.cargando}
                                                className="h-8 px-3 shrink-0 flex items-center gap-1.5 rounded-lg bg-slate-900 text-white text-[10px] font-semibold shadow-sm transition active:scale-95 disabled:opacity-50"
                                                title={`Probar solo @${bot.username.replace(/^@/, '')}`}
                                            >
                                                <span className={`material-icons-round text-[14px] ${prueba?.cargando ? 'animate-spin' : ''}`}>
                                                    {prueba?.cargando ? 'autorenew' : 'science'}
                                                </span>
                                                {prueba?.cargando ? 'Probando' : 'Probar'}
                                            </button>
                                        </div>
                                        <div className="space-y-1.5">
                                            <p className="text-[10px] font-semibold text-slate-400">Cuentas autorizadas</p>
                                            {bot.account_ids_explicit ? (
                                                (bot.account_ids || []).length > 0 ? (
                                                    <div className="flex flex-wrap gap-1.5">
                                                        {bot.account_ids.map((id) => {
                                                            const acc = accounts.find((a) => a.id === id);
                                                            const activa = acc?.enabled && acc?.connected;
                                                            return (
                                                                <span
                                                                    key={id}
                                                                    title={acc?.last_status || ''}
                                                                    className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[10px] font-semibold ${!acc || !acc.enabled
                                                                        ? 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/30 dark:text-rose-300'
                                                                        : activa
                                                                            ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900/60 dark:bg-emerald-950/30 dark:text-emerald-300'
                                                                            : 'border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-300'}`}
                                                                >
                                                                    <span className={`size-1.5 rounded-full ${!acc || !acc.enabled ? 'bg-rose-500' : activa ? 'bg-emerald-500' : 'bg-amber-500'}`} />
                                                                    {acc?.label || `Cuenta ${id}`}
                                                                    {acc && !acc.enabled ? ' · desactivada' : (!acc ? ' · no disponible' : '')}
                                                                </span>
                                                            );
                                                        })}
                                                    </div>
                                                ) : (
                                                    <p className="text-[10px] font-semibold text-rose-600 dark:text-rose-400">
                                                        Ninguna cuenta autorizada: este bot no realizará consultas.
                                                    </p>
                                                )
                                            ) : (
                                                <p className="text-[10px] text-slate-500 dark:text-slate-400">
                                                    Todas las cuentas gratuitas habilitadas (sin selección guardada todavía).
                                                </p>
                                            )}
                                        </div>
                                    </>
                                )}

                                {prueba && !prueba.cargando && (
                                    <div className={`rounded-lg px-3 py-2 text-[10px] font-semibold leading-snug
                                        ${prueba.ok ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-900/20 dark:text-emerald-300'
                                                    : 'bg-red-50 text-red-700 dark:bg-red-900/20 dark:text-red-300'}`}>
                                        {prueba.mensaje}{prueba.ms ? ` (${prueba.ms} ms)` : ''}
                                    </div>
                                )}

                                {bot.last_error && bot.status === 'error' && (
                                    <p className="text-[10px] text-red-500 leading-snug line-clamp-2" title={bot.last_error}>
                                        {bot.last_error}
                                    </p>
                                )}
                            </motion.div>
                        );
                    })}
                </div>
            )}
        </div>
    );
}
