import { useState, useEffect, useCallback } from 'react';
import { motion } from 'framer-motion';
import { getApiUrl } from '../../utils/api';
import Modal from '../ui/Modal';
import { ERRORES_RED } from '../../utils/mensajes';

const HIST_TYPE_INFO = {
    dni: { icon: 'badge', label: 'DNI Básico', color: 'bg-slate-900/15 text-slate-900 dark:text-white dark:bg-slate-800/25 dark:text-white' },
    dni_premium: { icon: 'verified_user', label: 'DNI Premium', color: 'bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300' },
    name: { icon: 'person_search', label: 'Búsq. Nombre', color: 'bg-purple-100 text-purple-700 dark:bg-purple-900/40 dark:text-purple-300' },
    reniec_c4_azul: { icon: 'article', label: 'C4 Azul Onyx', color: 'bg-cyan-100 text-cyan-700 dark:bg-cyan-900/40 dark:text-cyan-300' },
    reniec_inscripcion: { icon: 'assignment', label: 'Inscripción', color: 'bg-cyan-100 text-cyan-700 dark:bg-cyan-900/40 dark:text-cyan-300' },
    reniec_dni_azul: { icon: 'credit_card', label: 'DNI Azul', color: 'bg-sky-100 text-sky-700 dark:bg-sky-900/40 dark:text-sky-300' },
    reniec_dni_amarillo: { icon: 'credit_card', label: 'DNI Amarillo', color: 'bg-yellow-100 text-yellow-700 dark:bg-yellow-900/40 dark:text-yellow-300' },
    familiares_pdf: { icon: 'family_restroom', label: 'Familiares PDF', color: 'bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300' },
    familiares_texto: { icon: 'family_restroom', label: 'Familiares Texto',color: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300' },
    telefono_numeros_dni:{ icon: 'phone_in_talk', label: 'Números x DNI', color: 'bg-violet-100 text-violet-700 dark:bg-violet-900/40 dark:text-violet-300' },
    telefono_info_linea: { icon: 'sim_card', label: 'Info Línea', color: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300' },
    telefono_verificador:{ icon: 'wifi_calling', label: 'Operadora', color: 'bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300' },
    telefono_titular: { icon: 'contact_phone', label: 'Titular', color: 'bg-fuchsia-100 text-fuchsia-700 dark:bg-fuchsia-900/40 dark:text-fuchsia-300' },
    busqueda_facial: { icon: 'face', label: 'Búsq. Facial', color: 'bg-pink-100 text-pink-700 dark:bg-pink-900/40 dark:text-pink-300' },
    delitos_dni: { icon: 'gavel', label: 'Delitos (DNI)', color: 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300' },
    delitos_placa: { icon: 'directions_car', label: 'Delitos (Placa)', color: 'bg-rose-100 text-rose-700 dark:bg-rose-900/40 dark:text-rose-300' },
    fiscalia_dni: { icon: 'badge', label: 'Fiscalía (DNI)', color: 'bg-slate-900/15 text-slate-900 dark:text-white dark:bg-slate-800/25 dark:text-white' },
    fiscalia_nombre: { icon: 'person_search', label: 'Fiscalía (Nom)', color: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300' },
    fiscalia_ruc: { icon: 'domain', label: 'Fiscalía (RUC)', color: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300' },
    caso_fiscal: { icon: 'gavel', label: 'Caso Fiscal', color: 'bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300' },
    policiales_antpo: { icon: 'local_police', label: 'Antecedentes Pol.',color: 'bg-orange-100 text-orange-700 dark:bg-orange-900/40 dark:text-orange-300' },
    policiales_antpol: { icon: 'local_police', label: 'Antecedentes Pol.',color: 'bg-orange-100 text-orange-700 dark:bg-orange-900/40 dark:text-orange-300' },
    penales_antpen: { icon: 'policy', label: 'Antecedentes Pen.',color: 'bg-stone-100 text-stone-700 dark:bg-stone-900/40 dark:text-stone-300' },
    judiciales_antjud: { icon: 'balance', label: 'Antecedentes Jud.',color: 'bg-lime-100 text-lime-700 dark:bg-lime-900/40 dark:text-lime-300' },
    reniec_dni_electronico: { icon: 'credit_card', label: 'DNI Electrónico', color: 'bg-teal-100 text-teal-700 dark:bg-teal-900/40 dark:text-teal-300' },
    familiares_arbol_visual:{ icon: 'account_tree', label: 'Árbol Familiar', color: 'bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300' },
    record_vehicular: { icon: 'directions_car', label: 'Récord Vehicular',color: 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300' },
};

const HIST_FILTERS = [
    { id: 'todos', label: 'Todos', icon: 'all_inclusive' },
    { id: 'RENIEC', label: 'RENIEC', icon: 'badge', types: ['dni', 'dni_premium', 'name'] },
    { id: 'Generador', label: 'Generador', icon: 'description', types: ['reniec_c4_azul', 'reniec_inscripcion', 'reniec_dni_azul', 'reniec_dni_amarillo', 'reniec_dni_electronico'] },
    { id: 'Familiares', label: 'Familiares', icon: 'group', types: ['familiares_pdf', 'familiares_texto', 'familiares_arbol_visual'] },
    { id: 'Telefonos', label: 'Teléfonos', icon: 'sensors', types: ['telefono_numeros_dni', 'telefono_info_linea', 'telefono_verificador', 'telefono_titular'] },
    { id: 'Facial', label: 'Facial', icon: 'face', types: ['busqueda_facial'] },
    { id: 'Delitos', label: 'Delitos', icon: 'gavel', types: ['delitos_dni', 'delitos_placa', 'antper', 'record_vehicular'] },
    { id: 'Fiscalía', label: 'Fiscalía', icon: 'balance', types: ['fiscalia_dni', 'fiscalia_nombre', 'fiscalia_ruc', 'caso_fiscal'] },
    { id: 'Policiales', label: 'Policiales', icon: 'local_police', types: ['policiales_antpo', 'policiales_antpol', 'penales_antpen', 'judiciales_antjud'] },
];

// En estas consultas el bot sale del pool gratuito y debe quedar en
// `bot_username` cuando realmente se ejecutó. El `provider` antiguo era un
// valor por defecto (p. ej. SINGDATA_BOT) y no debe mostrarse como si fuera
// el bot que atendió una consulta que nunca llegó a un bot.
const TIPOS_BOT_GRATUITO = new Set([
    'dni', 'name', 'telefono_verificador',
    'fiscalia_dni', 'fiscalia_nombre', 'fiscalia_ruc', 'caso_fiscal',
    'record_vehicular',
]);

function botUsado(h) {
    if (h?.bot_username) return h.bot_username;
    if (TIPOS_BOT_GRATUITO.has(h?.search_type)) return '';
    return h?.provider || '';
}

function estadoDetallado(h) {
    const st = String(h?.status || '').toLowerCase();
    const code = String(h?.error_code || '').toLowerCase();
    if (st === 'completed') {
        return { label: 'EXITOSA', cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300' };
    }
    if (st === 'no_results') {
        return { label: 'SIN RESULTADOS', cls: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300' };
    }
    if (st === 'blocked') {
        if (code.includes('free_search') || code.includes('free_quota')) {
            return { label: 'LÍMITE DE BÚSQUEDAS', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300' };
        }
        return { label: 'BLOQUEADA POR SEGURIDAD', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' };
    }
    if (st === 'denied') {
        return { label: 'DENEGADA', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300' };
    }
    if (st === 'rejected') {
        return { label: 'NO COMPLETADA', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300' };
    }
    if (st === 'failed') {
        if (code.includes('connection') || code === 'service_unavailable') {
            return { label: 'ERROR DE CONEXIÓN', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' };
        }
        if (code === 'bot_error' || code === 'bot_busy' || code === 'bot_timeout') {
            return { label: 'ERROR DEL BOT', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' };
        }
        if (code.includes('server') || code.startsWith('http_5')) {
            return { label: 'ERROR DEL SERVIDOR', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' };
        }
        return { label: 'ERROR', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' };
    }
    return { label: (h?.status || '—').toString().toUpperCase(), cls: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300' };
}

function textoJson(valor) {
    if (valor === null || valor === undefined || valor === '') return null;
    if (typeof valor === 'string') {
        try {
            const parsed = JSON.parse(valor);
            if (typeof parsed === 'object' && parsed !== null) return JSON.stringify(parsed, null, 2);
        } catch { /* texto plano */ }
        return valor;
    }
    try {
        return JSON.stringify(valor, null, 2);
    } catch {
        return String(valor);
    }
}

function duracionTexto(ms) {
    if (ms === null || ms === undefined || ms === '') return 'No registrada';
    const n = Number(ms);
    if (!Number.isFinite(n)) return String(ms);
    return n >= 1000 ? `${(n / 1000).toFixed(2)} s (${n} ms)` : `${n} ms`;
}

function JsonBloque({ titulo, valor, icono = 'data_object', abierto = false }) {
    const texto = textoJson(valor);
    if (!texto) return null;
    return (
        <details open={abierto} className="rounded-xl border border-slate-200/80 bg-white dark:border-slate-700/80 dark:bg-slate-900">
            <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-xs font-semibold text-slate-700 dark:text-slate-200">
                <span className="material-icons-round text-[16px] text-slate-400" aria-hidden="true">{icono}</span>
                {titulo}
            </summary>
            <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words border-t border-slate-100 bg-slate-50/70 px-4 py-3 font-mono text-[11px] leading-relaxed text-slate-700 dark:border-slate-800 dark:bg-slate-950/50 dark:text-slate-300">
                {texto}
            </pre>
        </details>
    );
}

// ─── Skeleton Component ───────────────────────────────────────────────────
function HistoryModal({ h, onClose }) {
    const info = HIST_TYPE_INFO[h.search_type] || { icon: 'search', label: h.search_type, color: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300' };
    const estado = estadoDetallado(h);
    const libre = h.free_search_kind
        ? (h.free_search_consumed ? 'Sí, se consumió' : 'No se consumió')
        : 'No aplica o cuenta exenta';
    const geoBool = (v) => (v === true ? 'Sí' : v === false ? 'No' : 'No disponible');

    return (
        <Modal showCloseButton={false} isOpen onClose={onClose} size="xl" panelClassName="p-0 overflow-hidden" ariaLabel="Detalles del registro">
            <div className="flex max-h-[85dvh] flex-col">
                {/* Modal Header */}
                <div className="flex items-center justify-between p-5 sm:p-6 border-b border-slate-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-800/30 shrink-0">
                    <div className="flex items-center gap-4 min-w-0">
                        <div className={`w-12 h-12 rounded-xl flex items-center justify-center shrink-0 ${info.color.split(' ')[0]} ${info.color.split(' ')[2] || ''}`}>
                            <span className="material-icons-round text-2xl">{info.icon}</span>
                        </div>
                        <div className="min-w-0">
                            <h3 className="text-xl font-semibold text-slate-900 dark:text-white tracking-tight">Detalles del Registro</h3>
                            <p className="text-sm font-medium text-slate-500 dark:text-slate-400">ID de búsqueda: {h.id || 'N/A'}</p>
                        </div>
                    </div>
                    <button onClick={onClose} className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-slate-500 transition-colors hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700" aria-label="Cerrar">
                        <span className="material-icons-round">close</span>
                    </button>
                </div>

                {/* Modal Body */}
                <div className="p-5 sm:p-6 overflow-y-auto overscroll-contain space-y-8">
                    
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                        {/* Grupo 1: Búsqueda y Usuario */}
                        <div className="space-y-4">
                            <h4 className="text-xs font-semibold text-slate-400 flex items-center gap-2">
                                <span className="material-icons-round text-[16px]">person_search</span>
                                Búsqueda y Usuario
                            </h4>
                            <div className="bg-slate-50 dark:bg-slate-800/50 rounded-xl p-4 border border-slate-100 dark:border-slate-700/50 space-y-3">
                                <DetailItem label="Dato buscado" value={h.search_term || '—'} highlight />
                                <DetailItem label="Tipo de consulta" value={info.label} />
                                <DetailItem label="Estado" value={estado.label} />
                                {h.error_code && <DetailItem label="Código de error" value={h.error_code} />}
                                <DetailItem label="ID de operación" value={h.operation_id || 'No disponible'} />
                                <DetailItem label="Usuario" value={h.user_email || (h.user_id ? `ID ${h.user_id}` : 'Visitante no registrado')} />
                                <DetailItem label="Nombre" value={h.user_name || 'No registrado'} />
                                <DetailItem label="Fecha de Acceso" value={new Date(h.created_at).toLocaleDateString('es-PE', { day: '2-digit', month: 'long', year: 'numeric', timeZone: 'America/Lima' })} />
                                <DetailItem label="Hora de Acceso" value={new Date(h.created_at).toLocaleTimeString('es-PE', { timeZone: 'America/Lima' })} />
                            </div>
                        </div>

                        {/* Grupo 2: Red y Ubicación */}
                        <div className="space-y-4">
                            <h4 className="text-xs font-semibold text-slate-400 flex items-center gap-2">
                                <span className="material-icons-round text-[16px]">public</span>
                                Red y Ubicación
                            </h4>
                            <div className="bg-slate-50 dark:bg-slate-800/50 rounded-xl p-4 border border-slate-100 dark:border-slate-700/50 space-y-3">
                                <DetailItem label="Dirección IP" value={h.ip_address || 'Desconocida'} highlight />
                                <DetailItem label="País detectado" value={h.geo_country || 'No disponible'} />
                                <DetailItem label="Proxy / VPN (proveedor)" value={geoBool(h.geo_proxy)} />
                                <DetailItem label="Hosting / datacenter" value={geoBool(h.geo_hosting)} />
                                <DetailItem label="Proveedor de geolocalización" value={h.geo_provider || 'No disponible'} />
                                <DetailItem label="Nota de geolocalización" value={h.geo_note || '—'} />
                            </div>
                        </div>

                        {/* Grupo 3: Dispositivo y Navegador */}
                        <div className="space-y-4">
                            <h4 className="text-xs font-semibold text-slate-400 flex items-center gap-2">
                                <span className="material-icons-round text-[16px]">devices</span>
                                Dispositivo y Navegador
                            </h4>
                            <div className="bg-slate-50 dark:bg-slate-800/50 rounded-xl p-4 border border-slate-100 dark:border-slate-700/50 space-y-3">
                                <DetailItem label="Tipo de Dispositivo" value={h.device || 'Desconocido'} />
                                <DetailItem label="Sistema Operativo" value={h.os || 'Desconocido'} />
                                <DetailItem label="Navegador y Versión" value={h.browser || 'Desconocido'} />
                            </div>
                        </div>

                        {/* Grupo 4: Ejecución de la operación */}
                        <div className="space-y-4">
                            <h4 className="text-xs font-semibold text-slate-400 flex items-center gap-2">
                                <span className="material-icons-round text-[16px]">settings_suggest</span>
                                Operación y ejecución
                            </h4>
                            <div className="bg-slate-50 dark:bg-slate-800/50 rounded-xl p-4 border border-slate-100 dark:border-slate-700/50 space-y-3">
                                <DetailItem label="Bot utilizado" value={botUsado(h) || 'No registrado'} />
                                <DetailItem label="Cuenta utilizada" value={h.account_label || (h.account_id ? `ID ${h.account_id}` : 'No registrada')} />
                                <DetailItem label="Duración" value={duracionTexto(h.duration_ms)} />
                                <DetailItem label="Se intentó ejecutar" value={h.attempted === true ? 'Sí' : h.attempted === false ? 'No' : 'No disponible'} />
                                <DetailItem label="Búsqueda gratuita" value={libre} />
                                {h.free_search_limit !== null && h.free_search_limit !== undefined && (
                                    <DetailItem label="Cupo gratuito" value={`${h.free_search_remaining ?? '—'} restantes de ${h.free_search_limit} (${h.free_search_kind || '—'})`} />
                                )}
                            </div>
                        </div>
                    </div>

                    {/* Datos consultados y respuesta real del servicio */}
                    <div className="space-y-3">
                        <h4 className="text-xs font-semibold text-slate-400 flex items-center gap-2">
                            <span className="material-icons-round text-[16px]">storage</span>
                            Datos consultados y respuesta real del servicio
                        </h4>
                        <JsonBloque titulo="Entrada exacta de la consulta (query_payload)" valor={h.query_payload} icono="list_alt" abierto />
                        <JsonBloque titulo="Resultado estructurado devuelto por el servicio" valor={h.result} icono="storage" abierto />
                        {h.error_message && (
                            <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 dark:border-rose-900/60 dark:bg-rose-950/20">
                                <p className="text-xs font-semibold text-rose-800 dark:text-rose-300">Error original o descripción</p>
                                <p className="mt-1 whitespace-pre-wrap break-words text-xs leading-relaxed text-rose-800 dark:text-rose-200">{h.error_message}</p>
                            </div>
                        )}
                        <JsonBloque titulo="Respuesta original del servicio (response_raw)" valor={h.response_raw} icono="code" />
                        {!h.query_payload && !h.result && !h.response_raw && !h.error_message && (
                            <p className="text-xs text-slate-500 dark:text-slate-400">
                                Este registro no contiene contenido adicional guardado.
                            </p>
                        )}
                    </div>

                    {/* User Agent Raw */}
                    {h.user_agent && (
                        <div className="space-y-2 mt-4">
                            <h4 className="text-xs font-semibold text-slate-400">User Agent Raw</h4>
                            <div className="bg-slate-900 rounded-xl p-3 border border-slate-800">
                                <p className="text-[11px] font-mono text-slate-400 break-all">{h.user_agent}</p>
                            </div>
                        </div>
                    )}

                </div>
            </div>
        </Modal>
    );
}

function DetailItem({ label, value, highlight }) {
    return (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between py-1 gap-1 sm:gap-4 border-b border-slate-200/50 dark:border-slate-700/50 last:border-0">
            <span className="text-xs font-bold text-slate-500 dark:text-slate-400">{label}</span>
            <span className={`text-sm ${highlight ? 'font-semibold text-slate-900 dark:text-white font-mono' : 'font-medium text-slate-900 dark:text-slate-200'} text-right truncate max-w-[200px] sm:max-w-[300px]`} title={value}>
                {value}
            </span>
        </div>
    );
}

function HistorySkeleton() {
    return (
        <div className="space-y-2 animate-pulse">
            {[1, 2, 3, 4, 5, 6, 7, 8].map(i => (
                <div key={i} className="h-12 bg-slate-100 dark:bg-slate-800/50 rounded-xl" />
            ))}
        </div>
    );
}

export default function HistorialAdmin() {
    const [history, setHistory] = useState([]);
    const [loading, setLoading] = useState(true);
    const [search, setSearch] = useState('');
    const [activeFilter, setActiveFilter] = useState('todos');
    const [dateFilter, setDateFilter] = useState('all');
    const [userFilter, setUserFilter] = useState('all');
    const [statusFilter, setStatusFilter] = useState('all');
    const [page, setPage] = useState(1);
    const [total, setTotal] = useState(0);
    const [selectedHistory, setSelectedHistory] = useState(null);
    const [errorCarga, setErrorCarga] = useState(null);

    const loadHistory = useCallback(async (pagina = page) => {
        setLoading(true);
        setErrorCarga(null);
        const token = localStorage.getItem('token');
        try {
            const cat = HIST_FILTERS.find(f => f.id === activeFilter);
            const params = new URLSearchParams({ limit: '25', offset: String((pagina - 1) * 25) });
            if (cat?.types?.length) params.set('search_types', cat.types.join(','));
            if (search.trim()) params.set('q', search.trim());
            if (userFilter === 'registered') params.set('tipo_usuario', 'registered');
            if (userFilter === 'guest') params.set('tipo_usuario', 'guest');
            if (statusFilter !== 'all') params.set('status', statusFilter);
            if (dateFilter !== 'all') {
                const d = new Date();
                if (dateFilter === 'today') { d.setHours(0, 0, 0, 0); }
                else if (dateFilter === '7d') d.setDate(d.getDate() - 7);
                else if (dateFilter === '30d') d.setDate(d.getDate() - 30);
                const yyyy = d.getFullYear();
                const mm = String(d.getMonth() + 1).padStart(2, '0');
                const dd = String(d.getDate()).padStart(2, '0');
                params.set('desde', `${yyyy}-${mm}-${dd}`);
            }
            const res = await fetch(getApiUrl(`/api/admin/history?${params}`), { headers: { 'Authorization': `Bearer ${token}` } });
            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                throw new Error(data.detail || 'No se pudo cargar el historial.');
            }
            const data = await res.json();
            const items = Array.isArray(data) ? data : (data.items || []);
            setHistory(items);
            setTotal(Array.isArray(data) ? items.length : Number(data.total || 0));
        } catch {
            setErrorCarga(ERRORES_RED.sinConexion);
            setHistory([]);
        } finally { setLoading(false); }
    }, [page, activeFilter, dateFilter, userFilter, search, statusFilter]);

    useEffect(() => {
        const t = setTimeout(() => loadHistory(page), search ? 350 : 0);
        return () => clearTimeout(t);
    }, [loadHistory, page, search]);

    useEffect(() => { setPage(1); }, [activeFilter, dateFilter, userFilter, statusFilter, search]);

    const filtered = history;
    const totalPages = Math.max(1, Math.ceil(total / 25));
    const estadoChip = (registro) => {
        const info = estadoDetallado(typeof registro === 'string' ? { status: registro } : registro);
        return <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${info.cls}`}>{info.label}</span>;
    };

    return (
        <div className="space-y-6 w-full">
            {/* Header */}
            <div className="flex flex-col gap-3 md:gap-4">
                <div>
            {errorCarga && (
                <div className="mb-4 flex items-start gap-3 rounded-xl border border-red-200 bg-red-50 p-4 dark:border-red-800/50 dark:bg-red-950/20">
                    <span className="material-icons-round shrink-0 text-red-600 dark:text-red-400">error</span>
                    <div className="min-w-0 flex-1">
                        <p className="text-sm font-semibold text-red-900 dark:text-red-200">No se pudo cargar el historial</p>
                        <p className="mt-0.5 text-sm text-red-800 dark:text-red-300">{errorCarga}</p>
                    </div>
                    <button
                        onClick={() => { setErrorCarga(null); loadHistory(); }}
                        className="shrink-0 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-bold text-white transition-colors hover:bg-red-700"
                    >
                        Reintentar
                    </button>
                </div>
            )}
                    <h2 className="text-[20px] font-medium tracking-[-0.02em] text-slate-900 dark:text-white">Registro de Auditoría</h2>
                    <p className="text-slate-500 dark:text-slate-400 mt-1 text-xs md:text-sm font-medium">Historial real de consultas con estado, bot, cuenta, respuesta del servicio y datos consultados. Paginación desde el servidor.</p>
                </div>
                <div className="flex items-center gap-2 w-full">
                    <div className="relative flex-1 group">
                        <span className="material-icons-round absolute left-3 md:left-4 top-1/2 -translate-y-1/2 text-slate-500 text-base md:text-lg transition-colors group-focus-within:text-slate-900 dark:text-slate-300 dark:group-focus-within:text-white">search</span>
                        <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Buscar..."
                            className="w-full pl-10 md:pl-11 pr-3 md:pr-4 h-[42px] md:h-[46px] rounded-xl md:rounded-xl border border-slate-100 dark:border-slate-800 bg-white dark:bg-slate-900 outline-none focus:border-slate-300 text-xs md:text-[13px] font-bold dark:text-white transition shadow-sm" />
                    </div>
                    <button onClick={() => loadHistory(page)} className={`w-[42px] h-[42px] md:w-[46px] md:h-[46px] shrink-0 flex items-center justify-center rounded-xl md:rounded-xl bg-white dark:bg-slate-900 border border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-700 transition shadow-sm active:scale-90 ${loading ? 'animate-spin' : ''}`}>
                        <span className="material-icons-round text-slate-400 text-lg md:text-xl">refresh</span>
                    </button>
                </div>
            </div>

            {/* Filtros Dropdown */}
            <div className="flex flex-col sm:flex-row items-center gap-3 w-full bg-slate-50 dark:bg-slate-800/50 p-3 rounded-xl border border-slate-100 dark:border-slate-700/50">
                <div className="flex-1 w-full flex flex-col sm:flex-row gap-3">
                    <div className="flex-1 relative">
                        <span className="material-icons-round absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 text-sm">filter_alt</span>
                        <select 
                            value={activeFilter} onChange={(e) => setActiveFilter(e.target.value)}
                            className="w-full pl-9 pr-8 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-bold text-slate-700 dark:text-slate-300 outline-none focus:border-slate-300 appearance-none cursor-pointer"
                        >
                            {HIST_FILTERS.map(f => (
                                <option key={f.id} value={f.id}>{f.label}</option>
                            ))}
                        </select>
                        <span className="material-icons-round absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 text-sm pointer-events-none">expand_more</span>
                    </div>

                    <div className="flex-1 relative">
                        <span className="material-icons-round absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 text-sm">calendar_today</span>
                        <select 
                            value={dateFilter} onChange={(e) => setDateFilter(e.target.value)}
                            className="w-full pl-9 pr-8 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-bold text-slate-700 dark:text-slate-300 outline-none focus:border-slate-300 appearance-none cursor-pointer"
                        >
                            <option value="all">Cualquier Fecha</option>
                            <option value="today">Hoy</option>
                            <option value="7d">Últimos 7 días</option>
                            <option value="30d">Últimos 30 días</option>
                        </select>
                        <span className="material-icons-round absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 text-sm pointer-events-none">expand_more</span>
                    </div>

                    <div className="flex-1 relative">
                        <span className="material-icons-round absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 text-sm">person</span>
                        <select 
                            value={userFilter} onChange={(e) => setUserFilter(e.target.value)}
                            className="w-full pl-9 pr-8 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-bold text-slate-700 dark:text-slate-300 outline-none focus:border-slate-300 appearance-none cursor-pointer"
                        >
                            <option value="all">Todos los usuarios</option>
                            <option value="registered">Registrados</option>
                              <option value="guest">Invitados (Sin registro)</option>
                          </select>
                          <span className="material-icons-round absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 text-sm pointer-events-none">expand_more</span>
                      </div>
                      <div className="flex-1 relative">
                          <span className="material-icons-round absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 text-sm">task_alt</span>
                          <select
                              value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}
                              aria-label="Filtrar por estado"
                              className="w-full pl-9 pr-8 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-bold text-slate-700 dark:text-slate-300 outline-none focus:border-slate-300 appearance-none cursor-pointer"
                          >
                              <option value="all">Todos los estados</option>
                              <option value="completed">Completadas</option>
                              <option value="no_results">Sin resultados</option>
                              <option value="failed">Fallidas</option>
                              <option value="rejected">Rechazadas</option>
                              <option value="denied">Denegadas</option>
                              <option value="blocked">Bloqueadas</option>
                          </select>
                          <span className="material-icons-round absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 text-sm pointer-events-none">expand_more</span>
                      </div>
                  </div>
                
                <div className="shrink-0 flex items-center justify-center px-4 py-2.5 rounded-xl bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 dark:border-slate-700/30 text-xs font-semibold text-slate-900 dark:text-white min-w-[120px]">
                    <span className="material-icons-round text-sm mr-1">list_alt</span>
                    {total.toLocaleString('es-PE')} reg.
                </div>
            </div>

            {/* ── Tabla (desktop) ───────────────────────────────────── */}
            <div className="hidden md:block bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-700 shadow-sm overflow-hidden">
                <div className="overflow-x-auto max-h-[85dvh] scrollbar-thin scrollbar-thumb-slate-300 dark:scrollbar-thumb-slate-600 scrollbar-track-transparent">
                    <table className="w-full text-left border-collapse min-w-[900px]">
                        <thead>
                            <tr className="bg-slate-50/50 dark:bg-slate-800/30 border-b border-slate-100 dark:border-slate-800">
                                <th className="px-6 py-5 text-[10px] font-semibold text-slate-400 dark:text-slate-500">Servicio</th>
                                <th className="px-6 py-5 text-[10px] font-semibold text-slate-400 dark:text-slate-500">Búsqueda</th>
                                <th className="px-6 py-5 text-[10px] font-semibold text-slate-400 dark:text-slate-500">Usuario</th>
                                <th className="px-6 py-5 text-[10px] font-semibold text-slate-400 dark:text-slate-500">Red / Dispositivo</th>
                                <th className="px-6 py-5 text-[10px] font-semibold text-slate-400 dark:text-slate-500">Estado</th>
                                <th className="px-6 py-5 text-[10px] font-semibold text-slate-400 dark:text-slate-500 text-right">Fecha y Hora</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-50 dark:divide-slate-800/50">
                            {loading ? (
                                <tr>
                                    <td colSpan={6} className="px-6 py-10"><HistorySkeleton /></td>
                                </tr>
                            ) : filtered.length === 0 ? (
                                <tr>
                                    <td colSpan={6} className="px-6 py-24 text-center">
                                        <div className="flex flex-col items-center opacity-20">
                                            <span className="material-icons-round text-6xl">cloud_off</span>
                                            <p className="text-sm font-semibold mt-4">Sin registros</p>
                                        </div>
                                    </td>
                                </tr>
                            ) : filtered.map((h, i) => {
                                const info = HIST_TYPE_INFO[h.search_type] || { icon: 'search', label: h.search_type, color: 'bg-slate-100 text-slate-600' };
                                return (
                                    <motion.tr 
                                        initial={{ opacity: 0, y: 10 }} 
                                        animate={{ opacity: 1, y: 0 }} 
                                        transition={{ delay: i < 20 ? i * 0.01 : 0 }}
                                        key={h.id || i} 
                                        onClick={() => setSelectedHistory(h)}
                                        className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition group cursor-pointer"
                                    >
                                        <td className="px-6 py-4">
                                            <div className="flex items-center gap-3">
                                                <div className={`w-8 h-8 rounded-xl flex items-center justify-center ${info.color.split(' ')[0]} ${info.color.split(' ')[2] || ''} group-hover:scale-110 transition-transform`}>
                                                    <span className="material-icons-round text-sm">{info.icon}</span>
                                                </div>
                                                <span className="text-[11px] font-bold text-slate-700 dark:text-slate-300 tracking-tighter">
                                                    {info.label}
                                                </span>
                                            </div>
                                        </td>
                                        <td className="px-6 py-4">
                                            <span className="font-mono text-[13px] font-bold text-slate-900 dark:text-white tracking-tighter">
                                                {h.search_term}
                                            </span>
                                        </td>
                                        <td className="px-6 py-4">
                                            <div className="flex items-center gap-3">
                                                <div className={`w-8 h-8 rounded-lg flex items-center justify-center text-[11px] font-semibold border ${h.user_email ? 'bg-slate-100 dark:bg-slate-800 text-slate-900 dark:text-white border-slate-300/20 dark:bg-slate-800/20 dark:border-slate-700/30' : 'bg-slate-100 text-slate-500 border-slate-200 dark:bg-slate-800 dark:border-slate-700'}`}>
                                                    {h.user_email ? h.user_email.charAt(0).toUpperCase() : '?'}
                                                </div>
                                                <div className="flex flex-col min-w-0">
                                                    <span className="text-xs font-bold text-slate-700 dark:text-slate-200 truncate">{h.user_name || (h.user_email ? 'Sin nombre' : 'No registrado')}</span>
                                                    <span className="text-[10px] text-slate-400 font-medium truncate">{h.user_email || 'Visitante anónimo'}</span>
                                                </div>
                                            </div>
                                        </td>
                                        <td className="px-6 py-4">
                                            <div className="flex flex-col gap-1.5">
                                                <span className="text-[11px] font-mono font-bold text-slate-400 bg-slate-50 dark:bg-slate-800/50 px-2.5 py-1 rounded-lg border border-slate-100 dark:border-slate-700/50 w-fit">
                                                    {h.ip_address || '—'}
                                                </span>
                                                {(h.device || h.browser || h.os) && (
                                                    <div className="flex items-center gap-1.5 text-[10px] font-medium text-slate-500 dark:text-slate-400">
                                                        {h.device && (
                                                            <span className="flex items-center gap-0.5 bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 rounded" title="Dispositivo">
                                                                <span className="material-icons-round text-[12px]">{h.device === 'Mobile' ? 'smartphone' : h.device === 'Tablet' ? 'tablet_mac' : 'computer'}</span>
                                                                {h.device}
                                                            </span>
                                                        )}
                                                        {h.os && (
                                                            <span className="flex items-center gap-0.5 bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 rounded" title="Sistema">
                                                                {h.os}
                                                            </span>
                                                        )}
                                                        {h.browser && (
                                                            <span className="flex items-center gap-0.5 bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 rounded" title="Navegador">
                                                                <span className="material-icons-round text-[12px]">language</span>
                                                                {h.browser}
                                                            </span>
                                                        )}
                                                    </div>
                                                )}
                                            </div>
                                        </td>
                                        <td className="px-6 py-4">
                                            {estadoChip(h)}
                                            {h.error_code && <p className="mt-1 font-mono text-[10px] text-slate-400">{h.error_code}</p>}
                                        </td>
                                        <td className="px-6 py-4 text-right">
                                            <div className="flex flex-col items-end">
                                                <span className="text-[11px] font-semibold text-slate-600 dark:text-slate-300 tracking-tighter">
                                                    {new Date(h.created_at).toLocaleDateString('es-PE', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'America/Lima' })}
                                                </span>
                                                <span className="text-[10px] text-slate-400 font-mono opacity-70">
                                                    {new Date(h.created_at).toLocaleTimeString('es-PE', { hour: '2-digit', minute: '2-digit', timeZone: 'America/Lima' })}
                                                </span>
                                            </div>
                                        </td>
                                    </motion.tr>
                                );
                            })}
                        </tbody>
                    </table>
                </div>
            </div>

            {/* ── Vista Cards (móvil) ───────────────────────────────── */}
            <div className="md:hidden space-y-2">
                {loading ? (
                    <HistorySkeleton />
                ) : filtered.length === 0 ? (
                    <div className="py-16 flex flex-col items-center gap-3 text-slate-400 border border-dashed border-slate-100 dark:border-slate-800 rounded-xl">
                        <span className="material-icons-round text-5xl opacity-20">cloud_off</span>
                        <p className="text-xs font-semibold ">Sin registros</p>
                    </div>
                ) : filtered.map((h, i) => {
                    const info = HIST_TYPE_INFO[h.search_type] || { icon: 'search', label: h.search_type, color: 'bg-slate-100 text-slate-600' };
                    const colorParts = info.color.split(' ');
                    const bgCls = colorParts[0] || 'bg-slate-100';
                    const textCls = colorParts[1] || 'text-slate-600';
                    const darkBgCls = colorParts[2] || '';
                    const darkTextCls = colorParts[3] || '';
                    return (
                        <motion.div
                            key={h.id || i}
                            initial={{ opacity: 0, y: 6 }}
                            animate={{ opacity: 1, y: 0 }}
                            transition={{ delay: i < 30 ? i * 0.015 : 0 }}
                            onClick={() => setSelectedHistory(h)}
                            className="bg-white dark:bg-slate-900 rounded-xl border border-slate-100 dark:border-slate-700 p-3 flex items-start gap-3 cursor-pointer hover:border-slate-300/50 transition-colors"
                        >
                            {/* Icono de tipo */}
                            <div className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 ${bgCls} ${darkBgCls}`}>
                                <span className={`material-icons-round text-[18px] ${textCls} ${darkTextCls}`}>{info.icon}</span>
                            </div>

                            {/* Contenido */}
                            <div className="flex-1 min-w-0">
                                <div className="flex items-start justify-between gap-2">
                                    <div className="min-w-0">
                                        <p className="font-mono text-sm font-bold text-slate-900 dark:text-white truncate">{h.search_term}</p>
                                        <p className={`text-[9px] font-semibold mt-0.5 ${textCls} ${darkTextCls}`}>{info.label}</p>
                                    </div>
                                    <span className="text-[9px] font-mono text-slate-400 shrink-0 whitespace-nowrap">
                                        {new Date(h.created_at).toLocaleDateString('es-PE', { day: '2-digit', month: 'short', timeZone: 'America/Lima' })}
                                        {' '}{new Date(h.created_at).toLocaleTimeString('es-PE', { hour: '2-digit', minute: '2-digit', timeZone: 'America/Lima' })}
                                    </span>
                                </div>
                                <div className="flex items-center gap-2 mt-1.5 flex-wrap">
                                    <span className="text-[10px] font-bold text-slate-500 dark:text-slate-400 truncate max-w-[140px]">{h.user_email || 'No registrado'}</span>
                                    {h.ip_address && (
                                        <span className="text-[9px] font-mono text-slate-400 bg-slate-50 dark:bg-slate-900/50 px-1.5 py-0.5 rounded border border-slate-100 dark:border-slate-700 shrink-0">{h.ip_address}</span>
                                    )}
{h.device && (
<span className="text-[9px] font-medium text-slate-400 bg-slate-50 dark:bg-slate-900/50 px-1.5 py-0.5 rounded border border-slate-100 dark:border-slate-700 shrink-0 flex items-center gap-0.5">
<span className="material-icons-round text-[10px]">{h.device === 'Mobile' ? 'smartphone' : 'computer'}</span> {h.os || h.device}
</span>
)}
</div>
<div className="mt-1.5 flex items-center gap-2">
{estadoChip(h)}
{botUsado(h) && <span className="text-[9px] text-slate-400">{botUsado(h)}</span>}
</div>
</div>
                        </motion.div>
                    );
                })}
</div>

<div className="flex flex-col items-center justify-between gap-2 rounded-xl border border-slate-100 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900 sm:flex-row">
<p className="text-[11px] text-slate-500 dark:text-slate-400">
{total.toLocaleString('es-PE')} consulta{total === 1 ? '' : 's'} · página {page} de {totalPages}
</p>
<div className="flex items-center gap-2">
<button onClick={() => setPage(p => Math.max(1, p - 1))} disabled={page <= 1 || loading} className="h-9 rounded-lg border border-slate-200 px-3 text-xs font-semibold text-slate-600 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300">Anterior</button>
<button onClick={() => setPage(p => Math.min(totalPages, p + 1))} disabled={page >= totalPages || loading} className="h-9 rounded-lg border border-slate-200 px-3 text-xs font-semibold text-slate-600 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300">Siguiente</button>
</div>
</div>

{/* Modal de Detalles (usa el Modal compartido: focus trap, ESC, scroll-lock) */}
            {selectedHistory && (
                <HistoryModal h={selectedHistory} onClose={() => setSelectedHistory(null)} />
            )}
        </div>
    );
}
