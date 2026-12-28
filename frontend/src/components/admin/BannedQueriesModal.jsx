import { useEffect, useMemo, useState } from 'react';
import Modal from '../ui/Modal';
import { ModalButton, ModalHeader } from '../ui/ModalElements';
import { getApiUrl } from '../../utils/api';
import { ERRORES_RED } from '../../utils/mensajes';

/**
 * Historial de consultas de cuentas baneadas + alertas de reincidencia.
 *
 * La lista de términos vigilados vive en el backend. Este modal solo muestra
 * la evidencia para administradores: consultas de cada cuenta baneada y los
 * incidentes `banned_query_repeat` recientes. Los términos completos nunca
 * salen por WhatsApp (allí se envían enmascarados).
 */

const ESTADO_CONSULTA = {
    completed: { label: 'Con resultado', cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300' },
    no_results: { label: 'Sin resultados', cls: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300' },
    failed: { label: 'Error', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' },
    blocked: { label: 'Bloqueada', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300' },
    denied: { label: 'Denegada', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300' },
    rejected: { label: 'Rechazada', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300' },
};

const TIPO_CONSULTA = {
    dni: 'DNI',
    dni_premium: 'DNI premium',
    name: 'Nombre',
    busqueda_facial: 'Búsqueda facial',
    telefono_titular: 'Teléfono titular',
    telefono_numeros_dni: 'Teléfonos por DNI',
    telefono_info_linea: 'Info de línea',
    telefono_verificador: 'Verificador',
    vehiculo_placa: 'Placa',
    vehiculo_soat: 'SOAT',
    vehiculo_revitec: 'Revitec',
    vehiculo_tiveg: 'TIVEG',
    vehiculo_record: 'Récord vehicular',
    metadata: 'Metadatos',
    sunat_pdf: 'SUNAT PDF',
    sunat_ruc_dni: 'SUNAT RUC por DNI',
    sunat_razon_social: 'SUNAT razón social',
    familiares_pdf: 'Familiares PDF',
    familiares_texto: 'Familiares texto',
    record_vehicular: 'Récord vehicular',
    acta_nacimiento: 'Acta de nacimiento',
    acta_defuncion: 'Acta de defunción',
    acta_matrimonio: 'Acta de matrimonio',
    reniec_c4_azul: 'C4 azul',
    reniec_inscripcion: 'Inscripción',
    reniec_dni_azul: 'DNI azul',
    reniec_dni_amarillo: 'DNI amarillo',
};

const TIPO_INCIDENTE = {
    banned_query_repeat: 'Consulta de usuario baneado repetida',
    test_dni_used: 'Uso de DNI de prueba',
    repeated_dni: 'Repetición del mismo DNI',
    dni_pattern: 'Patrones/variaciones de DNI',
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

function normalizarBusqueda(valor) {
    return String(valor || '')
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .toLowerCase()
        .trim();
}

function etiquetaTipo(tipo) {
    const clave = String(tipo || '');
    if (TIPO_CONSULTA[clave]) return TIPO_CONSULTA[clave];
    return clave.replaceAll('_', ' ') || 'Consulta';
}

export default function BannedQueriesModal({
    isOpen,
    onClose,
    ruleEnabled = false,
    ruleConfigured = false,
}) {
    const [usuarios, setUsuarios] = useState([]);
    const [incidentes, setIncidentes] = useState([]);
    const [cargando, setCargando] = useState(false);
    const [error, setError] = useState(null);
    const [busqueda, setBusqueda] = useState('');
    const [abiertos, setAbiertos] = useState(() => new Set());
    const [recarga, setRecarga] = useState(0);

    useEffect(() => {
        if (!isOpen) return undefined;
        let vigente = true;
        const cargar = async () => {
            setCargando(true);
            setError(null);
            try {
                const headers = { Authorization: `Bearer ${localStorage.getItem('token')}` };
                const [resUsuarios, resIncidentes] = await Promise.all([
                    fetch(getApiUrl('/api/admin/users?filtro=banned&limit=500'), { headers }),
                    fetch(getApiUrl('/api/admin/test-dni/incidents?kind=banned_query_repeat&limit=8&page=1'), { headers }),
                ]);
                const dataUsuarios = await resUsuarios.json().catch(() => ({}));
                if (!resUsuarios.ok) {
                    throw new Error(dataUsuarios.detail || 'No se pudo cargar la lista de usuarios baneados.');
                }
                const banneados = (Array.isArray(dataUsuarios.users) ? dataUsuarios.users : [])
                    .filter(u => u.status === 'banned');

                const conHistorial = await Promise.all(banneados.map(async u => {
                    try {
                        const res = await fetch(
                            getApiUrl(`/api/admin/users/${u.id}/history?limit=200`),
                            { headers },
                        );
                        const historial = await res.json().catch(() => []);
                        if (!res.ok) throw new Error('historial');
                        return { ...u, consultas: Array.isArray(historial) ? historial : [], errorHistorial: false };
                    } catch {
                        return { ...u, consultas: [], errorHistorial: true };
                    }
                }));

                let recientes = [];
                if (resIncidentes.ok) {
                    const dataInc = await resIncidentes.json().catch(() => ({}));
                    recientes = Array.isArray(dataInc.items) ? dataInc.items : [];
                }

                if (vigente) {
                    setUsuarios(conHistorial);
                    setIncidentes(recientes);
                    setAbiertos(new Set(conHistorial.map(u => u.id)));
                }
            } catch (e) {
                if (vigente) setError(e.message || ERRORES_RED.sinConexion);
            } finally {
                if (vigente) setCargando(false);
            }
        };
        cargar();
        return () => { vigente = false; };
    }, [isOpen, recarga]);

    const filtrados = useMemo(() => {
        const q = normalizarBusqueda(busqueda);
        return usuarios.map(u => {
            const coincideCuenta = !q || [u.email, u.full_name, String(u.id)]
                .some(v => normalizarBusqueda(v).includes(q));
            const consultas = coincideCuenta
                ? u.consultas
                : u.consultas.filter(c => normalizarBusqueda([
                    c.search_term, c.search_type, c.status, c.error_code,
                ].filter(Boolean).join(' ')).includes(q));
            return { ...u, consultas, coincideCuenta };
        }).filter(u => !q || u.coincideCuenta || u.consultas.length > 0);
    }, [usuarios, busqueda]);

    const totalConsultas = useMemo(
        () => usuarios.reduce((total, u) => total + u.consultas.length, 0),
        [usuarios],
    );

    const consultasVisibles = useMemo(
        () => filtrados.reduce((total, u) => total + u.consultas.length, 0),
        [filtrados],
    );

    const alternar = (id) => {
        setAbiertos(prev => {
            const siguiente = new Set(prev);
            if (siguiente.has(id)) siguiente.delete(id);
            else siguiente.add(id);
            return siguiente;
        });
    };

    const cerrar = () => {
        setBusqueda('');
        onClose?.();
    };

    return (
        <Modal
            isOpen={isOpen}
            onClose={cerrar}
            size="xl"
            ariaLabel="Consultas vigiladas de usuarios baneados"
        >
            <div className="space-y-5 p-5 pt-6">
                <ModalHeader
                    title="Consultas de usuarios baneados"
                    description="Historial de búsquedas de las cuentas actualmente baneadas y alertas de reincidencia. Esta información es solo para administradores."
                    icon="manage_search"
                    tone="warning"
                />

                <div
                    className={`flex items-start gap-3 rounded-xl border p-3 text-xs leading-relaxed ${ruleEnabled
                        ? 'border-rose-200 bg-rose-50/70 text-rose-800 dark:border-rose-900/50 dark:bg-rose-950/20 dark:text-rose-200'
                        : 'border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-800/40 dark:text-slate-300'}`}
                    role="note"
                >
                    <span className="material-icons-round mt-0.5 shrink-0 text-[19px]" aria-hidden="true">
                        {ruleEnabled ? 'gpp_maybe' : 'info'}
                    </span>
                    <p>
                        <span className="font-semibold">
                            {ruleEnabled
                                ? 'Regla activa en producción.'
                                : ruleConfigured
                                    ? 'Regla configurada, pero sin efecto en este entorno.'
                                    : 'Regla desactivada.'}
                        </span>{' '}
                        {ruleEnabled
                            ? 'Si una cuenta no exenta repite una de estas consultas, la petición se bloquea antes de llamar al bot, se banea la cuenta y su IP y se registra una alerta. Las cuentas de prueba autorizadas y los administradores están exentos.'
                            : 'El historial queda disponible para revisión, pero repetir estas consultas no aplica el bloqueo automático mientras la regla no esté activa en producción.'}
                    </p>
                </div>

                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                    <div className="rounded-xl border border-slate-200/80 bg-slate-50 p-3 dark:border-slate-700/80 dark:bg-slate-800/40">
                        <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Cuentas baneadas</p>
                        <p className="mt-1 text-xl font-semibold tabular-nums text-slate-900 dark:text-white">{usuarios.length}</p>
                    </div>
                    <div className="rounded-xl border border-slate-200/80 bg-slate-50 p-3 dark:border-slate-700/80 dark:bg-slate-800/40">
                        <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Consultas registradas</p>
                        <p className="mt-1 text-xl font-semibold tabular-nums text-slate-900 dark:text-white">{totalConsultas}</p>
                    </div>
                    <div className="col-span-2 rounded-xl border border-slate-200/80 bg-slate-50 p-3 sm:col-span-1 dark:border-slate-700/80 dark:bg-slate-800/40">
                        <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Vigilancia</p>
                        <p className="mt-1 text-sm font-semibold text-slate-900 dark:text-white">
                            {ruleEnabled ? 'Activa' : ruleConfigured ? 'Inactiva en este entorno' : 'Desactivada'}
                        </p>
                    </div>
                </div>

                <div>
                    <label
                        htmlFor="banned-query-filter"
                        className="mb-1.5 block text-[11px] font-semibold text-slate-600 dark:text-slate-300"
                    >
                        Filtrar por cuenta o consulta
                    </label>
                    <div className="relative">
                        <span className="material-icons-round pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[18px] text-slate-400" aria-hidden="true">search</span>
                        <input
                            id="banned-query-filter"
                            type="search"
                            value={busqueda}
                            onChange={e => {
                                const valor = e.target.value;
                                setBusqueda(valor);
                                if (valor.trim()) setAbiertos(new Set(usuarios.map(u => u.id)));
                            }}
                            placeholder="Correo, ID, DNI, teléfono, placa o nombre"
                            className="h-11 w-full rounded-xl border border-slate-200 bg-white pl-10 pr-3 text-sm text-slate-800 outline-none transition focus:border-slate-400 focus-ring dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                        />
                    </div>
                    <p className="mt-2 text-[11px] text-slate-500 dark:text-slate-400" role="status">
                        {cargando
                            ? 'Cargando historial…'
                            : busqueda.trim()
                                ? `${consultasVisibles} consulta${consultasVisibles === 1 ? '' : 's'} en ${filtrados.length} cuenta${filtrados.length === 1 ? '' : 's'}`
                                : `${totalConsultas} consulta${totalConsultas === 1 ? '' : 's'} en ${usuarios.length} cuenta${usuarios.length === 1 ? '' : 's'} baneada${usuarios.length === 1 ? '' : 's'}`}
                    </p>
                </div>

                {error && (
                    <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700 dark:border-rose-900/50 dark:bg-rose-950/20 dark:text-rose-300">
                        <span>{error}</span>
                        <button
                            type="button"
                            onClick={() => setRecarga(v => v + 1)}
                            className="shrink-0 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white"
                        >
                            Reintentar
                        </button>
                    </div>
                )}

                {cargando && usuarios.length === 0 && !error && (
                    <div className="flex items-center justify-center gap-2 py-10 text-sm text-slate-400" role="status">
                        <span className="material-icons-round animate-spin text-[20px]" aria-hidden="true">sync</span>
                        Cargando consultas…
                    </div>
                )}

                {!cargando && !error && filtrados.length === 0 && (
                    <p className="rounded-xl border border-dashed border-slate-200 py-10 text-center text-sm text-slate-400 dark:border-slate-700">
                        {busqueda.trim()
                            ? 'No hay coincidencias para ese filtro.'
                            : 'No hay cuentas baneadas con consultas registradas.'}
                    </p>
                )}

                <div className="space-y-3">
                    {filtrados.map(u => {
                        const abierto = abiertos.has(u.id);
                        const panelId = `banned-query-panel-${u.id}`;
                        return (
                            <section
                                key={u.id}
                                className="overflow-hidden rounded-xl border border-slate-200/80 bg-white dark:border-slate-700/80 dark:bg-slate-900"
                            >
                                <button
                                    type="button"
                                    onClick={() => alternar(u.id)}
                                    aria-expanded={abierto}
                                    aria-controls={panelId}
                                    className="flex w-full flex-wrap items-center justify-between gap-3 px-4 py-3 text-left transition-colors hover:bg-slate-50 focus-ring dark:hover:bg-slate-800/40"
                                >
                                    <span className="flex min-w-0 items-center gap-3">
                                        <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-rose-50 text-rose-600 dark:bg-rose-500/10 dark:text-rose-300">
                                            <span className="material-icons-round text-[18px]" aria-hidden="true">person_off</span>
                                        </span>
                                        <span className="min-w-0">
                                            <span className="block truncate text-sm font-semibold text-slate-800 dark:text-slate-100">
                                                {u.email || `Cuenta ${u.id}`}
                                            </span>
                                            <span className="block truncate text-[11px] text-slate-400">
                                                ID {u.id}{u.full_name ? ` · ${u.full_name}` : ''}
                                            </span>
                                        </span>
                                    </span>
                                    <span className="flex shrink-0 items-center gap-3">
                                        <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-semibold tabular-nums text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                            {u.consultas.length} consulta{u.consultas.length === 1 ? '' : 's'}
                                        </span>
                                        <span
                                            className={`material-icons-round text-slate-400 transition-transform ${abierto ? 'rotate-180' : ''}`}
                                            aria-hidden="true"
                                        >
                                            expand_more
                                        </span>
                                    </span>
                                </button>

                                {abierto && (
                                    <div id={panelId} className="border-t border-slate-100 dark:border-slate-800">
                                        {u.errorHistorial ? (
                                            <p className="px-4 py-6 text-center text-xs text-rose-500 dark:text-rose-300" role="alert">
                                                No se pudo cargar el historial de esta cuenta.
                                            </p>
                                        ) : u.consultas.length === 0 ? (
                                            <p className="px-4 py-6 text-center text-xs text-slate-400">
                                                Sin consultas registradas.
                                            </p>
                                        ) : (
                                            <div
                                                className="overflow-x-auto"
                                                role="region"
                                                aria-label={`Consultas registradas de ${u.email || `la cuenta ${u.id}`}`}
                                                tabIndex={0}
                                            >
                                                <table className="w-full min-w-[640px] text-left text-sm">
                                                    <caption className="sr-only">
                                                        Consultas registradas de la cuenta {u.email || u.id}
                                                    </caption>
                                                    <thead>
                                                        <tr className="border-b border-slate-100 bg-slate-50/70 text-[10px] font-semibold uppercase tracking-wider text-slate-400 dark:border-slate-800 dark:bg-slate-800/30">
                                                            <th scope="col" className="px-4 py-2.5">Fecha (Perú)</th>
                                                            <th scope="col" className="px-4 py-2.5">Tipo</th>
                                                            <th scope="col" className="px-4 py-2.5">Consulta</th>
                                                            <th scope="col" className="px-4 py-2.5">Estado</th>
                                                        </tr>
                                                    </thead>
                                                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                                                        {u.consultas.map(c => {
                                                            const estado = ESTADO_CONSULTA[c.status] || {
                                                                label: c.status || '—',
                                                                cls: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
                                                            };
                                                            return (
                                                                <tr key={c.id}>
                                                                    <td className="whitespace-nowrap px-4 py-2.5 text-[11px] text-slate-500 dark:text-slate-400">
                                                                        {fechaLima(c.created_at)}
                                                                    </td>
                                                                    <td className="px-4 py-2.5 text-[11px] text-slate-600 dark:text-slate-300">
                                                                        {etiquetaTipo(c.search_type)}
                                                                    </td>
                                                                    <td className="max-w-[260px] break-words px-4 py-2.5 font-mono text-[11px] text-slate-800 dark:text-slate-100">
                                                                        {c.search_term || '—'}
                                                                    </td>
                                                                    <td className="px-4 py-2.5">
                                                                        <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${estado.cls}`}>
                                                                            {estado.label}
                                                                        </span>
                                                                        {(c.error_code || c.error_message) && (
                                                                            <span className="mt-1 block max-w-[220px] truncate text-[10px] text-slate-400">
                                                                                {c.error_code || c.error_message}
                                                                            </span>
                                                                        )}
                                                                    </td>
                                                                </tr>
                                                            );
                                                        })}
                                                    </tbody>
                                                </table>
                                            </div>
                                        )}
                                        {u.consultas.length >= 200 && (
                                            <p className="border-t border-slate-100 px-4 py-2 text-[10px] text-slate-400 dark:border-slate-800">
                                                Se muestran las 200 consultas más recientes de esta cuenta.
                                            </p>
                                        )}
                                    </div>
                                )}
                            </section>
                        );
                    })}
                </div>

                <section>
                    <div className="mb-2 flex items-center justify-between gap-3">
                        <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-200">
                            Alertas recientes por reincidencia
                        </h3>
                        <button
                            type="button"
                            onClick={() => setRecarga(v => v + 1)}
                            disabled={cargando}
                            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 text-[11px] font-semibold text-slate-600 transition-colors hover:bg-slate-50 disabled:opacity-50 focus-ring dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                        >
                            <span className="material-icons-round text-[15px]" aria-hidden="true">refresh</span>
                            {cargando ? 'Actualizando…' : 'Actualizar'}
                        </button>
                    </div>
                    {incidentes.length === 0 ? (
                        <p className="rounded-xl border border-dashed border-slate-200 px-4 py-5 text-center text-xs text-slate-400 dark:border-slate-700">
                            Todavía no hay alertas de consultas repetidas de usuarios baneados.
                        </p>
                    ) : (
                        <ul className="divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200/80 dark:divide-slate-800 dark:border-slate-700/80">
                            {incidentes.map(it => (
                                <li key={it.id} className="flex flex-wrap items-start justify-between gap-3 px-4 py-3">
                                    <div className="min-w-0">
                                        <p className="text-xs font-semibold text-slate-800 dark:text-slate-100">
                                            {TIPO_INCIDENTE[it.kind] || it.kind}
                                        </p>
                                        <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                                            {it.user_email || 'Visitante anónimo'}
                                            {it.details?.consulta_enmascarada
                                                ? ` · ${it.details.consulta_enmascarada}`
                                                : ''}
                                        </p>
                                        <p className="mt-0.5 text-[10px] text-slate-400">
                                            {fechaLima(it.detected_at)}
                                            {it.details?.ip ? ` · IP ${it.details.ip}` : ''}
                                        </p>
                                    </div>
                                    <span className="inline-flex rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                        {it.status}
                                    </span>
                                </li>
                            ))}
                        </ul>
                    )}
                </section>

                <div className="flex flex-wrap justify-end gap-2 border-t border-slate-100 pt-4 dark:border-slate-800">
                    <ModalButton variant="secondary" onClick={cerrar}>
                        Cerrar
                    </ModalButton>
                </div>
            </div>
        </Modal>
    );
}
