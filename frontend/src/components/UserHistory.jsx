import { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { useAuth } from '../context/AuthContext';
import { useSearchParamState } from '../hooks/useSearchParamState';

const TYPE_INFO = {
    // RENIEC
    dni: { icon: 'badge', label: 'DNI Básico', color: 'text-blue-600 dark:text-blue-400', bg: 'bg-blue-100/50 dark:bg-blue-900/30', border: 'border-blue-500', category: 'reniec' },
    dni_premium: { icon: 'verified_user', label: 'DNI Premium', color: 'text-amber-600 dark:text-amber-400', bg: 'bg-amber-100/50 dark:bg-amber-900/30', border: 'border-amber-600 dark:border-amber-400', category: 'reniec' },
    name: { icon: 'person_search', label: 'Búsqueda Nombre', color: 'text-purple-600 dark:text-purple-400', bg: 'bg-purple-100/50 dark:bg-purple-900/30', border: 'border-purple-500', category: 'reniec' },
    // GENERADOR
    reniec_c4_azul: { icon: 'article', label: 'C4 Azul', color: 'text-cyan-600 dark:text-cyan-400', bg: 'bg-cyan-100/50 dark:bg-cyan-900/30', border: 'border-cyan-500', category: 'generador' },
    reniec_inscripcion: { icon: 'assignment', label: 'Inscripción', color: 'text-cyan-600 dark:text-cyan-400', bg: 'bg-cyan-100/50 dark:bg-cyan-900/30', border: 'border-cyan-500', category: 'generador' },
    reniec_dni_electronico: { icon: 'contact_page', label: 'DNI Electrónico', color: 'text-cyan-600 dark:text-cyan-400', bg: 'bg-cyan-100/50 dark:bg-cyan-900/30', border: 'border-cyan-500', category: 'generador' },
    reniec_dni_azul: { icon: 'credit_card', label: 'DNI Azul Virtual', color: 'text-sky-600 dark:text-sky-400', bg: 'bg-sky-100/50 dark:bg-sky-900/30', border: 'border-sky-500', category: 'generador' },
    reniec_dni_amarillo: { icon: 'child_care', label: 'DNI Amarillo', color: 'text-yellow-600 dark:text-yellow-400', bg: 'bg-yellow-100/50 dark:bg-yellow-900/30', border: 'border-yellow-500', category: 'generador' },
    // FAMILIARES
    familiares_pdf: { icon: 'family_restroom', label: 'Familiares PDF', color: 'text-green-600 dark:text-green-400', bg: 'bg-green-100/50 dark:bg-green-900/30', border: 'border-green-500', category: 'familiares' },
    familiares_texto: { icon: 'family_restroom', label: 'Familiares Texto', color: 'text-emerald-600 dark:text-emerald-400', bg: 'bg-emerald-100/50 dark:bg-emerald-900/30', border: 'border-emerald-600 dark:border-emerald-400', category: 'familiares' },
    familiares_arbol_visual: { icon: 'account_tree', label: 'Árbol Familiar', color: 'text-emerald-600 dark:text-emerald-400', bg: 'bg-emerald-100/50 dark:bg-emerald-900/30', border: 'border-emerald-600 dark:border-emerald-400', category: 'familiares' },
    // TELEFONOS
    telefono_numeros_dni: { icon: 'phone_in_talk', label: 'Números x DNI', color: 'text-violet-600 dark:text-violet-400', bg: 'bg-violet-100/50 dark:bg-violet-900/30', border: 'border-violet-500', category: 'telefonos' },
    telefono_info_linea: { icon: 'sim_card', label: 'Info de Línea', color: 'text-indigo-600 dark:text-indigo-400', bg: 'bg-indigo-100/50 dark:bg-indigo-900/30', border: 'border-indigo-500', category: 'telefonos' },
    telefono_verificador: { icon: 'wifi_calling', label: 'Operadora', color: 'text-slate-600 dark:text-slate-400', bg: 'bg-slate-100 dark:bg-slate-800', border: 'border-slate-500', category: 'telefonos' },
    telefono_titular: { icon: 'contact_phone', label: 'Titular Número', color: 'text-fuchsia-600 dark:text-fuchsia-400', bg: 'bg-fuchsia-100/50 dark:bg-fuchsia-900/30', border: 'border-fuchsia-500', category: 'telefonos' },
    // DELITOS
    penales_antpen: { icon: 'gavel', label: 'Penales', color: 'text-red-600 dark:text-red-400', bg: 'bg-red-100/50 dark:bg-red-900/30', border: 'border-red-600 dark:border-red-400', category: 'delitos' },
    judiciales_antjud: { icon: 'gavel', label: 'Judiciales', color: 'text-red-600 dark:text-red-400', bg: 'bg-red-100/50 dark:bg-red-900/30', border: 'border-red-600 dark:border-red-400', category: 'delitos' },
    policiales_antpol: { icon: 'local_police', label: 'Policiales', color: 'text-red-600 dark:text-red-400', bg: 'bg-red-100/50 dark:bg-red-900/30', border: 'border-red-600 dark:border-red-400', category: 'delitos' },
    delitos_nombres: { icon: 'person_search', label: 'Denuncias Nombres', color: 'text-red-600 dark:text-red-400', bg: 'bg-red-100/50 dark:bg-red-900/30', border: 'border-red-600 dark:border-red-400', category: 'delitos' },
    delitos_dni: { icon: 'badge', label: 'Denuncias DNI', color: 'text-red-600 dark:text-red-400', bg: 'bg-red-100/50 dark:bg-red-900/30', border: 'border-red-600 dark:border-red-400', category: 'delitos' },
    // VEHICULOS
    record_vehicular: { icon: 'directions_car', label: 'Récord Vehicular', color: 'text-orange-600 dark:text-orange-400', bg: 'bg-orange-100/50 dark:bg-orange-900/30', border: 'border-orange-500', category: 'vehiculos' },
    // FACIAL
    busqueda_facial: { icon: 'face_retouching_natural', label: 'Búsqueda Facial', color: 'text-pink-600 dark:text-pink-400', bg: 'bg-pink-100/50 dark:bg-pink-900/30', border: 'border-pink-500', category: 'facial' },
};

const CATEGORY_CLASSES = {
    todos: 'bg-blue-600 border-blue-600 text-white shadow-xl shadow-blue-500/20',
    reniec: 'bg-amber-600 border-amber-600 text-white shadow-xl shadow-amber-500/20',
    generador: 'bg-cyan-600 border-cyan-600 text-white shadow-xl shadow-cyan-500/20',
    familiares: 'bg-green-600 border-green-600 text-white shadow-xl shadow-green-500/20',
    telefonos: 'bg-violet-600 border-violet-600 text-white shadow-xl shadow-violet-500/20',
    delitos: 'bg-red-600 border-red-600 text-white shadow-xl shadow-red-500/20',
    vehiculos: 'bg-orange-600 border-orange-600 text-white shadow-xl shadow-orange-500/20',
    facial: 'bg-pink-600 border-pink-600 text-white shadow-xl shadow-pink-500/20',
};

function getTypeInfo(type) {
    // Para capturar variantes dinámicas de delitos (ej. delitos_...)
    if (type && type.startsWith('delitos_') && !TYPE_INFO[type]) {
         return { icon: 'gavel', label: 'Denuncias ' + type.replace('delitos_', ''), color: 'text-red-600 dark:text-red-400', bg: 'bg-red-100/50 dark:bg-red-900/30', border: 'border-red-600 dark:border-red-400', category: 'delitos' };
    }
    return TYPE_INFO[type] || { icon: 'search', label: type, color: 'text-slate-600', bg: 'bg-slate-100', border: 'border-slate-500', category: 'otros' };
}

const FILTERS = [
    { id: 'todos', label: 'Todos', icon: 'grid_view' },
    { id: 'reniec', label: 'RENIEC', icon: 'badge' },
    { id: 'generador', label: 'Generador', icon: 'article' },
    { id: 'familiares', label: 'Familiares', icon: 'family_restroom' },
    { id: 'telefonos', label: 'Teléfonos', icon: 'phone_in_talk' },
    { id: 'delitos', label: 'Delitos', icon: 'gavel' },
    { id: 'vehiculos', label: 'Vehículos', icon: 'directions_car' },
    { id: 'facial', label: 'Facial', icon: 'face_retouching_natural' },
];

function historyTypesByCategory(categoria) {
    if (!categoria || categoria === 'todos') return [];
    const base = Object.entries(TYPE_INFO)
        .filter(([, info]) => info.category === categoria)
        .map(([key]) => key);
    if (categoria === 'delitos') {
        for (const t of ['delitos_placa', 'delitos_medidas', 'delitos_requisitorias', 'delitos_antper',
            'fiscalia_dni', 'fiscalia_nombre', 'fiscalia_ruc', 'caso_fiscal']) {
            if (!base.includes(t)) base.push(t);
        }
    }
    if (categoria === 'reniec') {
        for (const t of ['dni', 'dni_premium', 'name']) if (!base.includes(t)) base.push(t);
    }
    return base;
}

function HistoryList() {
    const navigate = useNavigate();
    const { isLoggedIn, authLoading, openLoginModal } = useAuth();
    const [history, setHistory] = useState([]);
    const [loading, setLoading] = useState(true);
    const [search, setSearch] = useSearchParamState('q', '');
    const [activeFilter, setActiveFilter] = useSearchParamState('cat', 'todos');
    const [statusFilter, setStatusFilter] = useState('all');
    const [page, setPage] = useState(1);
    const [total, setTotal] = useState(0);
    const [errorCarga, setErrorCarga] = useState(null);

    useEffect(() => {
        if (authLoading) return;
        if (!isLoggedIn) {
            setLoading(false);
            return undefined;
        }
        const t = setTimeout(() => fetchHistory(), search ? 350 : 0);
        return () => clearTimeout(t);
    }, [isLoggedIn, authLoading, activeFilter, search, statusFilter, page]); // eslint-disable-line react-hooks/exhaustive-deps

    const fetchHistory = async () => {
        setLoading(true);
        setErrorCarga(null);
        try {
            const token = localStorage.getItem('token');
            const params = new URLSearchParams({ paged: 'true', page: String(page), limit: '20' });
            if (search.trim()) params.set('q', search.trim());
            if (statusFilter !== 'all') params.set('status', statusFilter);
            const tipos = [...new Set(
                historyTypesByCategory(activeFilter)
            )];
            if (activeFilter !== 'todos' && tipos.length) params.set('search_types', tipos.join(','));
            const res = await fetch(`/api/user/history?${params}`, { headers: { 'Authorization': `Bearer ${token}` } });
            if (!res.ok) throw new Error('No se pudo cargar tu historial.');
            const data = await res.json();
            setHistory(Array.isArray(data) ? data : (data.items || []));
            setTotal(Array.isArray(data) ? data.length : Number(data.total || 0));
        } catch (e) {
            console.error(e);
            setErrorCarga('No se pudo cargar tu historial. Desliza para reintentar.');
        } finally { setLoading(false); }
    };

    const filtered = history;
    const totalPages = Math.max(1, Math.ceil(total / 20));
    const statusInfo = (status) => {
        switch (status) {
            case 'failed': return { label: 'Fallida', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' };
            case 'no_results': return { label: 'Sin resultados', cls: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300' };
            case 'rejected': return { label: 'Rechazada', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300' };
            case 'denied': return { label: 'Denegada', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300' };
            case 'blocked': return { label: 'Bloqueada', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' };
            default: return { label: 'Completada', cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300' };
        }
    };

    const hasActiveFilters = activeFilter !== 'todos' || search.trim() !== '';
    const isEmptyByFilter = filtered.length === 0 && hasActiveFilters;
    const isEmptyTotal = filtered.length === 0 && history.length === 0;

    const clearFilters = () => {
        setSearch('');
        setActiveFilter('todos');
        setStatusFilter('all');
        setPage(1);
    };

    // Empty state para usuarios no autenticados: UI completa visible, CTA suave a login.
    if (!authLoading && !isLoggedIn) {
        return (
            <div className="text-center py-12 sm:py-16 px-5 bg-slate-50/50 dark:bg-slate-800/30 rounded-3xl border border-dashed border-slate-200 dark:border-slate-700">
                <div className="w-20 h-20 rounded-full bg-blue-100 dark:bg-blue-900/40 flex items-center justify-center mx-auto mb-5">
                    <span className="material-icons-round text-4xl text-blue-600 dark:text-blue-400" aria-hidden="true">lock_person</span>
                </div>
                <h3 className="text-xl font-semibold text-slate-900 dark:text-white mb-2 tracking-tight">Inicia sesión para ver tu historial</h3>
                <p className="text-slate-500 dark:text-slate-400 text-sm max-w-sm mx-auto leading-relaxed mb-6">
                    Cuando inicias sesión, guardamos automáticamente cada consulta para que puedas repetirla con un clic.
                </p>
                <button
                    onClick={openLoginModal}
                    className="inline-flex items-center gap-2 min-h-[44px] px-6 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-bold text-sm transition-colors"
                >
                    <span className="material-icons-round text-base" aria-hidden="true">login</span>
                    Iniciar sesión
                </button>
            </div>
        );
    }

    return (
        <div className="space-y-5 md:space-y-6">
            {/* Search Bar */}
            <div className="relative">
                <div className="pointer-events-none absolute inset-y-0 left-3.5 flex items-center">
                    <span className="material-icons-round text-[19px] text-slate-400" aria-hidden="true">search</span>
                </div>
                <input
                    type="search"
                    aria-label="Buscar en historial"
                    value={search}
                    onChange={e => { setSearch(e.target.value); setPage(1); }}
                    placeholder="Busca por DNI, nombre o tipo de consulta"
                    className="field-input h-11 w-full rounded-xl border border-slate-200 bg-white pl-10 pr-10 text-[14px] text-slate-900 placeholder:text-slate-400 focus:border-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:text-white dark:placeholder:text-slate-500 dark:focus:border-slate-500"
                />
                {search && (
                    <button
                        onClick={() => setSearch('')}
                        aria-label="Limpiar búsqueda"
                        className="absolute right-1.5 top-1/2 flex size-8 -translate-y-1/2 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                    >
                        <span className="material-icons-round text-lg" aria-hidden="true">close</span>
                    </button>
                )}
            </div>

            {/* Filter Buttons */}
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div
                    role="tablist"
                    aria-label="Filtrar por categoría"
                    className="-mx-1 flex min-w-0 flex-1 snap-x snap-mandatory gap-1 overflow-x-auto scrollbar-hide"
                >
                    {FILTERS.map(f => {
                        const isActive = activeFilter === f.id;
                        return (
                            <button
                                key={f.id}
                                role="tab"
                                aria-selected={isActive}
                                onClick={() => { setActiveFilter(f.id); setPage(1); }}
                                className={`flex min-h-9 shrink-0 snap-start items-center whitespace-nowrap rounded-full px-3 text-[12px] transition-colors ${isActive
                                        ? 'bg-slate-900 font-medium text-white dark:bg-white dark:text-slate-900'
                                        : 'text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white'
                                    }`}
                            >
                                {f.label}
                            </button>
                        );
                    })}
                </div>
                <span className="shrink-0 text-[11px] tabular-nums text-slate-400 dark:text-slate-500">
                    {total} {total === 1 ? 'registro' : 'registros'}
                </span>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="flex items-center gap-2 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                    Estado
                    <select
                        value={statusFilter}
                        onChange={e => { setStatusFilter(e.target.value); setPage(1); }}
                        className="h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-[12px] text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                    >
                        <option value="all">Todos</option>
                        <option value="completed">Completadas</option>
                        <option value="no_results">Sin resultados</option>
                        <option value="failed">Fallidas</option>
                        <option value="rejected">Rechazadas</option>
                        <option value="denied">Denegadas</option>
                        <option value="blocked">Bloqueadas</option>
                    </select>
                </label>
                {errorCarga && (
                    <button onClick={fetchHistory} className="text-[11px] font-semibold text-rose-600 underline dark:text-rose-300">
                        {errorCarga} Reintentar
                    </button>
                )}
            </div>

            {loading ? (
                <div className="flex flex-col items-center justify-center py-16 sm:py-20 gap-4">
                    <div className="size-8 animate-spin rounded-full border-2 border-slate-200 border-t-slate-900 dark:border-slate-700 dark:border-t-white" />
                    <p className="text-[12px] text-slate-500 dark:text-slate-400">Sincronizando historial…</p>
                </div>
            ) : (
                <div className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white dark:border-slate-800 dark:bg-slate-900">
                    <AnimatePresence mode="popLayout">
                        {isEmptyByFilter ? (
                            <motion.div
                                key="empty-filter"
                                initial={{ opacity: 0, scale: 0.95 }}
                                animate={{ opacity: 1, scale: 1 }}
                                className="text-center py-12 sm:py-16 px-5 bg-slate-50/50 dark:bg-slate-800/30 rounded-3xl border border-dashed border-slate-200 dark:border-slate-700"
                            >
                                <div className="mx-auto mb-3 flex size-12 items-center justify-center rounded-full bg-slate-100 dark:bg-slate-800">
                                    <span className="material-icons-round text-3xl sm:text-4xl text-slate-300 dark:text-slate-600" aria-hidden="true">filter_alt_off</span>
                                </div>
                                <h3 className="text-[15px] font-medium text-slate-900 dark:text-white">Sin coincidencias</h3>
                                <p className="mx-auto mb-5 mt-1 max-w-xs text-[13px] leading-relaxed text-slate-500 dark:text-slate-400">
                                    Ningún registro coincide con los filtros que aplicaste.
                                </p>
                                <button
                                    onClick={clearFilters}
                                    className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-200 px-3 text-[12px] font-medium text-slate-700 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
                                >
                                    <span className="material-icons-round text-base" aria-hidden="true">refresh</span>
                                    Limpiar filtros
                                </button>
                            </motion.div>
                        ) : isEmptyTotal ? (
                            <motion.div
                                key="empty-total"
                                initial={{ opacity: 0, scale: 0.95 }}
                                animate={{ opacity: 1, scale: 1 }}
                                className="text-center py-12 sm:py-16 px-5 bg-slate-50/50 dark:bg-slate-800/30 rounded-3xl border border-dashed border-slate-200 dark:border-slate-700"
                            >
                                <div className="mx-auto mb-3 flex size-12 items-center justify-center rounded-full bg-slate-100 dark:bg-slate-800">
                                    <span className="material-icons-round text-[24px] text-slate-500 dark:text-slate-400" aria-hidden="true">manage_search</span>
                                </div>
                                <h2 className="text-[15px] font-medium text-slate-900 dark:text-white">Aún no hay consultas</h2>
                                <p className="mx-auto mt-1 max-w-xs text-[13px] leading-relaxed text-slate-500 dark:text-slate-400">
                                    Cuando hagas tu primera búsqueda aparecerá aquí para que puedas repetirla en un clic.
                                </p>
                            </motion.div>
                        ) : (
                            filtered.map((item, i) => {
                                const info = getTypeInfo(item.search_type);
                                return (
                                    <motion.div
                                        key={item.id || i}
                                        layout
                                        initial={{ opacity: 0, y: 10 }}
                                        animate={{ opacity: 1, y: 0 }}
                                        exit={{ opacity: 0, scale: 0.98 }}
                                        transition={{ duration: 0.2, delay: Math.min(i * 0.02, 0.2) }}
                                        className="group relative border-b border-slate-100 p-4 transition-colors last:border-b-0 hover:bg-slate-50/70 dark:border-slate-800 dark:hover:bg-slate-800/40"
                                    >
                                        <div className="flex items-center gap-3 sm:gap-4">
                                            <div className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                                <span className="material-icons-round text-xl sm:text-2xl" aria-hidden="true">{info.icon}</span>
                                            </div>
                                            <div className="min-w-0 flex-1">
                                                <p className="mb-0.5 truncate text-[15px] font-medium leading-tight text-slate-900 dark:text-white">
                                                    {item.search_term}
                                                </p>
                                                <div className="flex items-center gap-2 flex-wrap">
                                                    <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                                                        {info.label}
                                                    </span>
                                                    <span className={`inline-flex rounded-full px-2 py-0.5 text-[9px] font-semibold ${statusInfo(item.status).cls}`}>
                                                        {statusInfo(item.status).label}
                                                    </span>
                                                    <span className="hidden sm:inline w-1 h-1 rounded-full bg-slate-300 dark:bg-slate-700" aria-hidden="true"></span>
                                                    <div className="flex items-center gap-1 text-[11px] text-slate-400 dark:text-slate-500">
                                                        <span className="material-icons-round text-[13px]" aria-hidden="true">calendar_today</span>
                                                        {item.created_at ? new Date(item.created_at).toLocaleDateString('es-PE', { timeZone: 'America/Lima' }) : '—'}
                                                        <span className="w-1 h-1 rounded-full bg-slate-200 dark:bg-slate-800 mx-1" aria-hidden="true"></span>
                                                        <span className="material-icons-round text-[13px]" aria-hidden="true">schedule</span>
                                                        {item.created_at ? new Date(item.created_at).toLocaleTimeString('es-PE', { hour: '2-digit', minute: '2-digit', timeZone: 'America/Lima' }) : ''}
                                                    </div>
                                                </div>
                                            </div>
                                            <button
                                                onClick={() => {
                                                    toast.info('Redirigiendo a la consulta...');
                                                    let path = `/${info.category}`;
                                                    if (info.category === 'reniec') path = '/';
                                                    if (info.category === 'telefonos') path = '/telefono';

                                                    let mappedOption = item.search_type;
                                                    
                                                    // Mapping for Generador Reniec
                                                    if (mappedOption === 'reniec_c4_azul') mappedOption = 'c4_azul';
                                                    if (mappedOption === 'reniec_inscripcion') mappedOption = 'inscripcion';
                                                    if (mappedOption === 'reniec_dni_electronico') mappedOption = 'virtual_electronico';
                                                    if (mappedOption === 'reniec_dni_azul') mappedOption = 'virtual_azul';
                                                    if (mappedOption === 'reniec_dni_amarillo') mappedOption = 'amarillo';
                                                    
                                                    // Mapping for Familiares
                                                    if (mappedOption === 'familiares_pdf') mappedOption = 'pdf';
                                                    if (mappedOption === 'familiares_texto') mappedOption = 'texto';
                                                    if (mappedOption === 'familiares_arbol_visual') mappedOption = 'arbol';
                                                    
                                                    // Mapping for Telefonos
                                                    if (mappedOption === 'telefono_numeros_dni') mappedOption = 'numeros_dni';
                                                    if (mappedOption === 'telefono_info_linea') mappedOption = 'info_linea';
                                                    if (mappedOption === 'telefono_verificador') mappedOption = 'verificador_op';
                                                    if (mappedOption === 'telefono_titular') mappedOption = 'titular_numero';
                                                    
                                                    // Mapping for Delitos/Fiscalia
                                                    if (mappedOption === 'delitos_dni') mappedOption = 'dni';
                                                    if (mappedOption === 'delitos_placa') mappedOption = 'placa';
                                                    if (mappedOption === 'delitos_antper') mappedOption = 'antper';
                                                    if (mappedOption === 'fiscalia_dni') mappedOption = 'dni';
                                                    if (mappedOption === 'fiscalia_nombre') mappedOption = 'nombre';
                                                    
                                                    // Mapping for Policiales
                                                    if (mappedOption === 'policiales_antpol' || mappedOption === 'policiales_antpo') mappedOption = 'antecedentes_policiales';
                                                    if (mappedOption === 'penales_antpen') mappedOption = 'antecedentes_penales';
                                                    if (mappedOption === 'judiciales_antjud') mappedOption = 'antecedentes_judiciales';
                                                    
                                                    // Mapping for Vehiculos
                                                    if (mappedOption === 'record_vehicular') mappedOption = 'record';

                                                    let searchState = { autoDni: item.search_term, autoOption: mappedOption };
                                                    if (info.category === 'reniec') {
                                                        searchState = { autoSearch: item.search_term, type: item.search_type };
                                                    } else if (info.category === 'facial') {
                                                        searchState = { showUploadAlert: true };
                                                    }
                                                    
                                                    navigate(path, { state: searchState });
                                                }}
                                                aria-label={`Repetir consulta ${item.search_term}`}
                                                className="inline-flex size-9 shrink-0 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-slate-900 hover:text-white focus-ring dark:text-slate-500 dark:hover:bg-white dark:hover:text-slate-900"
                                            >
                                                
                                                <span className="material-icons-round text-lg" aria-hidden="true">arrow_forward</span>
                                            </button>
                                        </div>
                                    </motion.div>
                                );
                            })
                        )}
                    </AnimatePresence>
                </div>
            )}

            {total > 0 && (
                <div className="flex flex-col items-center justify-between gap-2 rounded-xl border border-slate-200/80 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900 sm:flex-row">
                    <p className="text-[11px] text-slate-500 dark:text-slate-400">
                        {total} consulta{total === 1 ? '' : 's'} · página {page} de {totalPages}
                    </p>
                    <div className="flex items-center gap-2">
                        <button onClick={() => setPage(p => Math.max(1, p - 1))} disabled={page <= 1 || loading} className="h-9 rounded-lg border border-slate-200 px-3 text-xs font-semibold text-slate-600 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300">Anterior</button>
                        <button onClick={() => setPage(p => Math.min(totalPages, p + 1))} disabled={page >= totalPages || loading} className="h-9 rounded-lg border border-slate-200 px-3 text-xs font-semibold text-slate-600 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300">Siguiente</button>
                    </div>
                </div>
            )}
        </div>
    );
}

export default function UserHistory() {
    return (
        <div className="mx-auto w-full max-w-5xl pb-16">
            <header className="flex flex-col gap-1 border-b border-slate-200/80 pb-5 dark:border-slate-800">
                <h1 className="text-[28px] font-medium tracking-[-0.025em] text-slate-900 dark:text-white">Historial</h1>
                <p className="text-[13px] text-slate-500 dark:text-slate-400">Revisa y repite tus consultas anteriores.</p>
            </header>

            <div className="pt-6">
                <HistoryList />
            </div>

            <footer className="mt-8 flex flex-col gap-2 border-t border-slate-200/80 pt-4 text-[11px] text-slate-400 dark:border-slate-800 dark:text-slate-500 sm:flex-row sm:items-center sm:justify-between">
                <p className="flex items-center gap-1.5">
                    <span className="material-icons-round text-[13px]" aria-hidden="true">lock</span>
                    Tus búsquedas están seguras y solo tú puedes verlas
                </p>
                <span>Bot DNI v2.0.2</span>
            </footer>
        </div>
    );
}
