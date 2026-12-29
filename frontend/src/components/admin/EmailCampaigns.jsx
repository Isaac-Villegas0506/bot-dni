import { useCallback, useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { getApiUrl } from '../../utils/api';
import { ERRORES_RED } from '../../utils/mensajes';
import AlertModal from '../AlertModal';

/**
 * Envío de campañas de correo desde el panel admin.
 *
 * El envío lo hace la web app de Google Apps Script (MailApp) desde
 * PromosInfodni@gmail.com; el backend delega en ella por HTTP firmado. Reanuda
 * solo si el proceso se reinicia: la tabla email_log marca lo ya entregado,
 * volver a pulsar "Iniciar" continúa donde quedó sin repetir a nadie.
 * El cupo diario es el real de MailApp (100 destinatarios/día, tope 90).
 */
export default function EmailCampaigns() {
    const [estado, setEstado] = useState(null);
    const [cargando, setCargando] = useState(true);
    const [trabajando, setTrabajando] = useState(false);
    const [plantilla, setPlantilla] = useState('visual');
    const [segmento, setSegmento] = useState('todos');
    const [pausa, setPausa] = useState(3);
    const [correoPrueba, setCorreoPrueba] = useState('');
    const [asunto, setAsunto] = useState('');
    const [contenido, setContenido] = useState('');
    const [destinatarios, setDestinatarios] = useState([]);
    const [listaCargada, setListaCargada] = useState([]);
    const [cargandoLista, setCargandoLista] = useState(false);
    const [alert, setAlert] = useState({ isOpen: false, type: 'info', title: '', message: '' });
    const sondeo = useRef(null);

    const avisar = (title, message, type = 'info') => setAlert({ isOpen: true, title, message, type });

    const cargarDestinatarios = useCallback(async (seg) => {
        setCargandoLista(true);
        try {
            const token = localStorage.getItem('token');
            const res = await fetch(
                getApiUrl(`/api/admin/email/campaign/recipients?segmento=${encodeURIComponent(seg)}&limit=200`),
                { headers: { Authorization: `Bearer ${token}` } },
            );
            if (res.ok) {
                const data = await res.json();
                setListaCargada(data.usuarios || []);
            }
        } catch {
            /* silencioso: la lista es opcional para enviar */
        } finally {
            setCargandoLista(false);
        }
    }, []);

    const alternarDestinatario = (email) => setDestinatarios((prev) => (
        prev.includes(email) ? prev.filter((e) => e !== email) : [...prev, email]
    ));

    const limpiarSeleccion = () => setDestinatarios([]);

    const cargarEstado = useCallback(async () => {
        try {
            const token = localStorage.getItem('token');
            const res = await fetch(getApiUrl('/api/admin/email/campaign/status'), {
                headers: { Authorization: `Bearer ${token}` },
            });
            if (res.ok) setEstado(await res.json());
        } catch {
            /* silencioso: el sondeo no debe llenar la pantalla de errores */
        } finally {
            setCargando(false);
        }
    }, []);

    useEffect(() => {
        cargarEstado();
    }, [cargarEstado]);

    useEffect(() => {
        cargarDestinatarios(segmento);
        setDestinatarios([]);
    }, [cargarDestinatarios, segmento]);

    // Sondeo mientras hay un envío en curso.
    useEffect(() => {
        const activo = estado?.corriendo;
        if (!activo) {
            if (sondeo.current) { clearInterval(sondeo.current); sondeo.current = null; }
            return;
        }
        if (!sondeo.current) {
            sondeo.current = setInterval(cargarEstado, 2000);
        }
        return () => {
            if (sondeo.current) { clearInterval(sondeo.current); sondeo.current = null; }
        };
    }, [estado?.corriendo, cargarEstado]);

    const iniciar = async () => {
        setTrabajando(true);
        try {
            const token = localStorage.getItem('token');
            const res = await fetch(getApiUrl('/api/admin/email/campaign/start'), {
                method: 'POST',
                headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    plantilla,
                    segmento,
                    pausa: Number(pausa) || 3,
                    emails: destinatarios.length ? destinatarios : undefined,
                    asunto: asunto.trim() ? asunto.trim() : undefined,
                    contenido: contenido.trim() ? contenido.trim() : undefined,
                }),
            });
            const data = await res.json();
            avisar(
                data.ok ? 'Envío iniciado' : 'No se pudo iniciar',
                data.mensaje || ERRORES_RED.generico,
                data.ok ? 'success' : 'warning',
            );
            await cargarEstado();
        } catch {
            avisar('Sin conexión', ERRORES_RED.sinConexion, 'error');
        } finally {
            setTrabajando(false);
        }
    };

    const detener = async () => {
        setTrabajando(true);
        try {
            const token = localStorage.getItem('token');
            await fetch(getApiUrl('/api/admin/email/campaign/stop'), {
                method: 'POST',
                headers: { Authorization: `Bearer ${token}` },
            });
            await cargarEstado();
        } catch {
            avisar('Sin conexión', ERRORES_RED.sinConexion, 'error');
        } finally {
            setTrabajando(false);
        }
    };

    const enviarPrueba = async () => {
        if (!correoPrueba.includes('@')) {
            avisar('Falta el correo', 'Escribe una dirección válida para la prueba.', 'warning');
            return;
        }
        setTrabajando(true);
        try {
            const token = localStorage.getItem('token');
            const res = await fetch(getApiUrl('/api/admin/email/campaign/test'), {
                method: 'POST',
                headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    email: correoPrueba.trim(),
                    plantilla,
                    asunto: asunto.trim() ? asunto.trim() : undefined,
                    contenido: contenido.trim() ? contenido.trim() : undefined,
                }),
            });
            const data = await res.json();
            avisar(
                data.ok ? 'Prueba enviada' : 'La prueba falló',
                data.mensaje || ERRORES_RED.generico,
                data.ok ? 'success' : 'error',
            );
        } catch {
            avisar('Sin conexión', ERRORES_RED.sinConexion, 'error');
        } finally {
            setTrabajando(false);
        }
    };

    if (cargando) {
        return (
            <div className="space-y-4">
                <div className="h-32 animate-pulse rounded-xl bg-slate-100 dark:bg-slate-800" />
                <div className="h-48 animate-pulse rounded-xl bg-slate-100 dark:bg-slate-800" />
            </div>
        );
    }

    const plantillas = estado?.plantillas || { visual: 'Consultas y novedades' };
    const segmentos = estado?.segmentos || { todos: 'Todos los usuarios con correo' };
    const enviados = estado?.enviados ?? 0;
    const total = estado?.total ?? 0;
    const pendientes = estado?.pendientes ?? 0;
    const porcentaje = total > 0 ? Math.min(100, Math.round((enviados / total) * 100)) : 0;
    const restantesHoy = estado?.restantes_hoy ?? 0;
    const limiteDia = estado?.limite_dia ?? 90;
    const sinCupo = restantesHoy < pendientes && pendientes > 0;

    return (
        <div className="space-y-5">
            {/* Cabecera */}
            <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                    <h2 className="text-lg font-bold text-slate-900 dark:text-white">Campañas de correo</h2>
                    <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
                        Envía a tus usuarios y sigue el progreso en vivo.
                    </p>
                </div>
                <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-100 px-3 py-1 text-xs font-bold text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400">
                    <span className="size-1.5 rounded-full bg-emerald-600" />
                    {estado?.transporte || 'Google Apps Script (MailApp)'}
                </span>
            </div>

            {/* Cupo diario */}
            <div className="rounded-xl border border-slate-200 bg-white dark:bg-slate-900 p-4 dark:border-slate-700 dark:bg-slate-800">
                <div className="flex items-baseline justify-between">
                    <span className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                        Cupo de hoy
                    </span>
                    <span className="text-sm font-bold text-slate-900 tabular-nums dark:text-white">
                        {restantesHoy} / {limiteDia}
                    </span>
                </div>
                <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-700">
                    <div
                        className={`h-full rounded-full transition-all ${sinCupo ? 'bg-amber-600' : 'bg-emerald-600'}`}
                        style={{ width: `${limiteDia ? (restantesHoy / limiteDia) * 100 : 0}%` }}
                    />
                </div>
                {sinCupo && (
                    <p className="mt-2 text-xs text-amber-600 dark:text-amber-400">
                        El cupo diario no alcanza para los {pendientes} pendientes. El envío se detendrá solo y
                        continúa mañana con el mismo botón.
                    </p>
                )}
            </div>

            {/* Configuración */}
            <div className="rounded-xl border border-slate-200 bg-white dark:bg-slate-900 p-4 dark:border-slate-700 dark:bg-slate-800">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                    <label className="block">
                        <span className="mb-1.5 block text-xs font-bold text-slate-600 dark:text-slate-300">
                            Plantilla
                        </span>
                        <select
                            value={plantilla}
                            onChange={(e) => setPlantilla(e.target.value)}
                            disabled={estado?.corriendo}
                            className="w-full rounded-lg border border-slate-200 bg-white dark:bg-slate-900 px-3 py-2 text-sm font-semibold text-slate-900 outline-none focus:border-slate-300 focus:ring-2 focus:ring-slate-400/15 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                        >
                            {Object.entries(plantillas).map(([clave, etiqueta]) => (
                                <option key={clave} value={clave}>{etiqueta}</option>
                            ))}
                        </select>
                    </label>

                    <label className="block">
                        <span className="mb-1.5 block text-xs font-bold text-slate-600 dark:text-slate-300">
                            Destinatarios
                        </span>
                        <select
                            value={segmento}
                            onChange={(e) => setSegmento(e.target.value)}
                            disabled={estado?.corriendo}
                            className="w-full rounded-lg border border-slate-200 bg-white dark:bg-slate-900 px-3 py-2 text-sm font-semibold text-slate-900 outline-none focus:border-slate-300 focus:ring-2 focus:ring-slate-400/15 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                        >
                            {Object.entries(segmentos).map(([clave, etiqueta]) => (
                                <option key={clave} value={clave}>{etiqueta}</option>
                            ))}
                        </select>
                    </label>

                    <label className="block">
                        <span className="mb-1.5 block text-xs font-bold text-slate-600 dark:text-slate-300">
                            Pausa entre envíos (s)
                        </span>
                        <input
                            type="number"
                            min="0.5"
                            max="10"
                            step="0.5"
                            value={pausa}
                            onChange={(e) => setPausa(e.target.value)}
                            disabled={estado?.corriendo}
                            className="w-full rounded-lg border border-slate-200 bg-white dark:bg-slate-900 px-3 py-2 text-sm font-semibold text-slate-900 outline-none focus:border-slate-300 focus:ring-2 focus:ring-slate-400/15 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                        />
                    </label>
                </div>

                {/* Redacción propia (opcional): si se rellenan, sustituyen la plantilla */}
                <div className="mt-4 grid grid-cols-1 gap-4">
                    <label className="block">
                        <span className="mb-1.5 block text-xs font-bold text-slate-600 dark:text-slate-300">
                            Asunto propio (opcional)
                        </span>
                        <input
                            type="text"
                            value={asunto}
                            maxLength={200}
                            onChange={(e) => setAsunto(e.target.value)}
                            disabled={estado?.corriendo}
                            placeholder="Ej: Nuevas consultas disponibles en Info DNI"
                            className="w-full rounded-lg border border-slate-200 bg-white dark:bg-slate-900 px-3 py-2 text-sm font-semibold text-slate-900 outline-none focus:border-slate-300 focus:ring-2 focus:ring-slate-400/15 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                        />
                    </label>
                    <label className="block">
                        <span className="mb-1.5 block text-xs font-bold text-slate-600 dark:text-slate-300">
                            HTML del correo (opcional)
                        </span>
                        <textarea
                            value={contenido}
                            rows={7}
                            maxLength={20000}
                            onChange={(e) => setContenido(e.target.value)}
                            disabled={estado?.corriendo}
                            spellCheck={false}
                            placeholder={'<div style="...">\n  <h1>Hola {nombre}</h1>\n  <p>Te quedan {creditos} créditos.</p>\n  <a href="{baja_url}">Darme de baja</a>\n</div>'}
                            className="w-full rounded-lg border border-slate-200 bg-white dark:bg-slate-900 px-3 py-2 font-mono text-[12px] leading-relaxed text-slate-900 outline-none focus:border-slate-300 focus:ring-2 focus:ring-slate-400/15 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                        />
                    </label>
                    <p className="text-[11px] leading-relaxed text-slate-400">
                        Pega aquí tu HTML completo (acepta CSS en línea, tablas, imágenes por URL). Variables por destinatario:
                        {' '}<code className="rounded bg-slate-100 px-1 dark:bg-slate-800">{'{nombre}'}</code>,
                        {' '}<code className="rounded bg-slate-100 px-1 dark:bg-slate-800">{'{primer_nombre}'}</code>,
                        {' '}<code className="rounded bg-slate-100 px-1 dark:bg-slate-800">{'{email}'}</code>,
                        {' '}<code className="rounded bg-slate-100 px-1 dark:bg-slate-800">{'{creditos}'}</code>,
                        {' '}<code className="rounded bg-slate-100 px-1 dark:bg-slate-800">{'{premium_texto}'}</code>,
                        {' '}<code className="rounded bg-slate-100 px-1 dark:bg-slate-800">{'{baja_url}'}</code>,
                        {' '}<code className="rounded bg-slate-100 px-1 dark:bg-slate-800">{'{app_url}'}</code>,
                        {' '}<code className="rounded bg-slate-100 px-1 dark:bg-slate-800">{'{anio}'}</code>.
                        Si dejas asunto y HTML vacíos se usa la plantilla elegida arriba.
                    </p>
                </div>

                {/* Destinatarios concretos (opcional): si no se marca ninguno se usa el segmento */}
                <div className="mt-4">
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs font-bold text-slate-600 dark:text-slate-300">
                            Destinatarios concretos (opcional)
                            {destinatarios.length > 0 && (
                                <span className="ml-2 rounded-full bg-slate-900 px-2 py-0.5 text-[10px] font-bold text-white dark:bg-white dark:text-slate-900">
                                    {destinatarios.length} elegidos
                                </span>
                            )}
                        </span>
                        {destinatarios.length > 0 && (
                            <button
                                type="button"
                                onClick={limpiarSeleccion}
                                className="text-[11px] font-bold text-slate-500 underline hover:text-slate-700 dark:text-slate-400"
                            >
                                Limpiar selección
                            </button>
                        )}
                    </div>
                    {cargandoLista ? (
                        <div className="h-16 animate-pulse rounded-lg bg-slate-100 dark:bg-slate-800" />
                    ) : listaCargada.length === 0 ? (
                        <p className="text-[11px] text-slate-400">
                            No hay usuarios registrados con correo en este segmento.
                        </p>
                    ) : (
                        <div className="max-h-44 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-700">
                            {listaCargada.map((u) => (
                                <label
                                    key={u.email}
                                    className="flex cursor-pointer items-center gap-2 border-b border-slate-100 px-3 py-2 text-xs last:border-b-0 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/60"
                                >
                                    <input
                                        type="checkbox"
                                        checked={destinatarios.includes(u.email)}
                                        onChange={() => alternarDestinatario(u.email)}
                                        disabled={estado?.corriendo}
                                        className="size-3.5"
                                    />
                                    <span className="min-w-0 flex-1 truncate font-semibold text-slate-700 dark:text-slate-200">
                                        {u.email}
                                    </span>
                                    <span className="shrink-0 text-[10px] text-slate-400">
                                        {u.nombre || '—'}
                                    </span>
                                </label>
                            ))}
                        </div>
                    )}
                    <p className="mt-1.5 text-[11px] text-slate-400">
                        Si no marcas ninguno se envían al segmento seleccionado arriba.
                    </p>
                </div>

                <div className="mt-4 flex flex-wrap gap-2">
                    <button
                        onClick={iniciar}
                        disabled={trabajando || estado?.corriendo || pendientes === 0}
                        className="flex min-h-[44px] flex-1 items-center justify-center gap-2 rounded-lg bg-slate-900 px-4 text-sm font-bold text-white transition-colors hover:bg-slate-900-hover disabled:opacity-50"
                    >
                        <span className="material-icons-round text-[18px]">
                            {estado?.corriendo ? 'hourglass_top' : 'send'}
                        </span>
                        {estado?.corriendo ? 'Enviando…' : pendientes === 0 ? 'Nada pendiente' : `Iniciar (${pendientes})`}
                    </button>
                    <button
                        onClick={detener}
                        disabled={trabajando || !estado?.corriendo}
                        className="flex min-h-[44px] items-center justify-center gap-2 rounded-lg border border-slate-200 px-4 text-sm font-bold text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-700"
                    >
                        <span className="material-icons-round text-[18px]">stop_circle</span>
                        Detener
                    </button>
                </div>
            </div>

            {/* Progreso */}
            <div className="rounded-xl border border-slate-200 bg-white dark:bg-slate-900 p-4 dark:border-slate-700 dark:bg-slate-800">
                <div className="flex items-baseline justify-between">
                    <span className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                        Progreso
                    </span>
                    <span className="text-sm font-bold text-slate-900 tabular-nums dark:text-white">
                        {enviados} / {total}
                    </span>
                </div>
                <div className="mt-2 h-2.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-700">
                    <motion.div
                        className="h-full rounded-full bg-slate-900"
                        initial={false}
                        animate={{ width: `${porcentaje}%` }}
                        transition={{ duration: 0.3 }}
                    />
                </div>

                <div className="mt-3 grid grid-cols-3 gap-2 text-center">
                    <div>
                        <p className="text-lg font-bold text-slate-900 tabular-nums dark:text-white">{enviados}</p>
                        <p className="text-[10px] font-bold uppercase text-slate-400">Enviados</p>
                    </div>
                    <div>
                        <p className="text-lg font-bold text-slate-900 tabular-nums dark:text-white">{estado?.fallidos ?? 0}</p>
                        <p className="text-[10px] font-bold uppercase text-slate-400">Fallidos</p>
                    </div>
                    <div>
                        <p className="text-lg font-bold text-slate-900 tabular-nums dark:text-white">{pendientes}</p>
                        <p className="text-[10px] font-bold uppercase text-slate-400">Pendientes</p>
                    </div>
                </div>

                {estado?.ultimo && (
                    <p className="mt-3 truncate text-[11px] text-slate-400">
                        Último: {estado.ultimo}
                    </p>
                )}
                {estado?.motivo_parada && (
                    <p className={`mt-2 rounded-lg px-3 py-2 text-xs font-semibold ${
                        estado.corriendo
                            ? 'bg-sky-50 text-sky-700 dark:bg-sky-900/20 dark:text-sky-400'
                            : 'bg-slate-50 text-slate-600 dark:bg-slate-900/40 dark:text-slate-300'
                    }`}>
                        {estado.motivo_parada}
                    </p>
                )}
            </div>

            {/* Últimos errores registrados (diagnóstico) */}
            {((estado?.errores?.length ?? 0) > 0 || (estado?.suprimidos ?? 0) > 0) && (
                <div className="rounded-xl border border-slate-200 bg-white dark:bg-slate-900 p-4 dark:border-slate-700 dark:bg-slate-800">
                    <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
                        <span className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                            Últimos errores
                        </span>
                        {estado?.suprimidos > 0 && (
                            <span className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                                {estado.suprimidos} direcciones suprimidas (bajas/rebotes)
                            </span>
                        )}
                    </div>
                    {estado?.errores?.length ? (
                        <div className="space-y-1.5">
                            {estado.errores.map((e, i) => (
                                <div
                                    key={`${e.email}-${i}`}
                                    className="rounded-lg bg-red-50 px-3 py-2 text-[11px] text-red-700 dark:bg-red-950/30 dark:text-red-300"
                                >
                                    <p className="font-bold break-all">{e.email}</p>
                                    <p className="break-words">{e.error}</p>
                                </div>
                            ))}
                        </div>
                    ) : (
                        <p className="text-[11px] text-slate-400">Sin errores registrados.</p>
                    )}
                </div>
            )}

            {/* Prueba */}
            <div className="rounded-xl border border-slate-200 bg-white dark:bg-slate-900 p-4 dark:border-slate-700 dark:bg-slate-800">
                <p className="mb-3 text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                    Enviar prueba
                </p>
                <div className="flex flex-col gap-2 sm:flex-row">
                    <input
                        type="email"
                        value={correoPrueba}
                        onChange={(e) => setCorreoPrueba(e.target.value)}
                        placeholder="tu@correo.com"
                        className="min-h-[44px] flex-1 rounded-lg border border-slate-200 bg-white dark:bg-slate-900 px-3 text-sm font-semibold text-slate-900 outline-none focus:border-slate-300 focus:ring-2 focus:ring-slate-400/15 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                    />
                    <button
                        onClick={enviarPrueba}
                        disabled={trabajando}
                        className="flex min-h-[44px] items-center justify-center gap-2 rounded-lg border border-slate-200 px-4 text-sm font-bold text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-700"
                    >
                        <span className="material-icons-round text-[18px]">science</span>
                        Probar
                    </button>
                </div>
                <p className="mt-2 text-[11px] text-slate-400">
                    Se envía un solo correo. Si rellenaste asunto y HTML propios, la prueba usa tu HTML con tus datos; si no, la plantilla elegida. No cuenta como campaña.
                </p>
            </div>

            <AlertModal
                isOpen={alert.isOpen}
                onClose={() => setAlert((a) => ({ ...a, isOpen: false }))}
                title={alert.title}
                message={alert.message}
                type={alert.type}
                errorCode={alert.errorCode || null}
                field={alert.field || null}
                retryable={Boolean(alert.retryable)}
            />
        </div>
    );
}
