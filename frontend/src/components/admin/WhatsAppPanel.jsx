import { useCallback, useEffect, useState } from 'react';
import { getApiUrl } from '../../utils/api';
import { ERRORES_RED } from '../../utils/mensajes';

/**
 * Estado y vinculación del microservicio whatsapp-alerts.
 *
 * La interfaz nunca afirma que WhatsApp está conectado por su cuenta: muestra
 * exactamente lo que informa /health del servicio. El QR se obtiene del
 * backend autenticado y solo existe mientras Baileys está esperando escaneo.
 */

const ESTADOS = {
    connected: { label: 'Conectado', cls: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300', icon: 'check_circle' },
    connecting: { label: 'Conectando…', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300', icon: 'sync' },
    qr: { label: 'Esperando escaneo del QR', cls: 'bg-blue-50 text-blue-700 dark:bg-blue-500/10 dark:text-blue-300', icon: 'qr_code_2' },
    disconnected: { label: 'Desconectado', cls: 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300', icon: 'link_off' },
    dry_run: { label: 'Modo prueba local (sin WhatsApp)', cls: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300', icon: 'science' },
    unknown: { label: 'Sin datos', cls: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300', icon: 'help' },
};

const OUTBOX_ESTADO = {
    pending: 'Pendiente',
    sending: 'Enviando',
    sent: 'Enviado',
    failed: 'Fallido',
    skipped: 'Omitido',
};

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

export default function WhatsAppPanel() {
    const [estado, setEstado] = useState(null);
    const [qr, setQr] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);
    const [aviso, setAviso] = useState(null);
    const [enviandoPrueba, setEnviandoPrueba] = useState(false);

    const token = () => localStorage.getItem('token');

    const cargarEstado = useCallback(async ({ silencioso = false } = {}) => {
        if (!silencioso) setLoading(true);
        try {
            const res = await fetch(getApiUrl('/api/admin/whatsapp/status'), {
                headers: { Authorization: `Bearer ${token()}` },
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(data.detail || 'No se pudo consultar el servicio de WhatsApp.');
            setEstado(data);
            setError(null);
            if (data?.service?.qr_available) {
                const rq = await fetch(getApiUrl('/api/admin/whatsapp/qr'), {
                    headers: { Authorization: `Bearer ${token()}` },
                });
                if (rq.ok) {
                    const q = await rq.json().catch(() => null);
                    if (q?.qr_data_url) setQr(q);
                }
            } else {
                setQr(null);
            }
        } catch (e) {
            setError(e.message || ERRORES_RED.sinConexion);
        } finally {
            if (!silencioso) setLoading(false);
        }
    }, []);

    useEffect(() => { cargarEstado(); }, [cargarEstado]);

    useEffect(() => {
        if (!estado) return undefined;
        const conectado = estado?.service?.connected;
        if (conectado) return undefined;
        const timer = setInterval(() => cargarEstado({ silencioso: true }), 5000);
        return () => clearInterval(timer);
    }, [estado, cargarEstado]);

    const enviarPrueba = async () => {
        setEnviandoPrueba(true);
        setAviso(null);
        try {
            const res = await fetch(getApiUrl('/api/admin/whatsapp/test'), {
                method: 'POST',
                headers: { Authorization: `Bearer ${token()}` },
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(data.detail || 'No se pudo encolar el mensaje de prueba.');
            setAviso({ tipo: 'ok', texto: data.message || 'Mensaje de prueba encolado.' });
            await cargarEstado({ silencioso: true });
        } catch (e) {
            setAviso({ tipo: 'error', texto: e.message || ERRORES_RED.sinConexion });
        } finally {
            setEnviandoPrueba(false);
        }
    };

    if (loading && !estado) {
        return (
            <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-400">
                <span className="material-icons-round animate-spin text-[20px]">progress_activity</span>
                Consultando servicio de WhatsApp…
            </div>
        );
    }

    const configured = estado?.configured;
    const reachable = estado?.reachable;
    const svc = estado?.service || {};
    const connState = svc.connection || svc.status || 'unknown';
    const info = ESTADOS[connState] || ESTADOS.unknown;
    const outbox = estado?.outbox || {};
    const eventos = estado?.recent_events || [];

    return (
        <div className="space-y-5">
            <div className="flex flex-col gap-1 sm:flex-row sm:items-end sm:justify-between">
                <div>
                    <h2 className="text-[20px] font-medium tracking-[-0.02em] text-slate-900 dark:text-white">Alertas por WhatsApp</h2>
                    <p className="mt-1 text-xs font-medium text-slate-500 dark:text-slate-400 md:text-sm">
                        Microservicio Baileys con sesión cifrada en PostgreSQL. El destinatario está fijado en ADMIN_PHONE.
                    </p>
                </div>
                <button onClick={() => cargarEstado()} className="inline-flex h-9 items-center gap-1.5 self-start rounded-lg border border-slate-200 px-3 text-xs font-semibold text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800">
                    <span className={`material-icons-round text-[16px] ${loading ? 'animate-spin' : ''}`}>refresh</span>
                    Actualizar
                </button>
            </div>

            {error && (
                <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700 dark:border-rose-900/50 dark:bg-rose-950/20 dark:text-rose-300">
                    {error}
                </div>
            )}
            {aviso && (
                <div role="status" className={`rounded-xl border p-3 text-sm ${aviso.tipo === 'error' ? 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900/50 dark:bg-rose-950/20 dark:text-rose-300' : 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900/50 dark:bg-emerald-950/20 dark:text-emerald-300'}`}>
                    {aviso.texto}
                </div>
            )}

            {!configured && (
                <div className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4 text-sm leading-relaxed text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/20 dark:text-amber-300">
                    <p className="font-semibold">El backend aún no tiene configurada la conexión con el microservicio.</p>
                    <p className="mt-1 text-xs">
                        Faltan las variables <code className="font-mono">WHATSAPP_ALERTS_URL</code> y <code className="font-mono">WHATSAPP_ALERTS_TOKEN</code> en Render.
                        Las alertas quedarán en cola local cuando se configuren.
                    </p>
                </div>
            )}

            {configured && !reachable && (
                <div className="rounded-2xl border border-rose-200 bg-rose-50/70 p-4 text-sm leading-relaxed text-rose-800 dark:border-rose-900/50 dark:bg-rose-950/20 dark:text-rose-300">
                    <p className="font-semibold">El microservicio no responde.</p>
                    <p className="mt-1 text-xs">
                        Puede estar arrancando (Render Free tarda unos segundos) o caído. Las operaciones de la web siguen funcionando y las alertas quedan en cola para reintento.
                        {estado?.error ? ` Detalle: ${estado.error}` : ''}
                    </p>
                </div>
            )}

            <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
                <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 lg:col-span-2">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                            <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Estado de la conexión</p>
                            <span className={`mt-2 inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${info.cls}`}>
                                <span className={`material-icons-round text-[16px] ${connState === 'connecting' ? 'animate-spin' : ''}`}>{info.icon}</span>
                                {info.label}
                            </span>
                        </div>
                        <div className="text-right text-[11px] text-slate-400">
                            {svc.version && <p>Servicio v{svc.version}</p>}
                            {svc.uptime_seconds !== undefined && <p>Activo {Math.floor(svc.uptime_seconds / 60)} min</p>}
                        </div>
                    </div>
                    <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
                        <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/50">
                            <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Destinatario</p>
                            <p className="mt-1 font-mono text-xs font-semibold text-slate-700 dark:text-slate-200">{svc.admin_phone_masked || 'Configurado en el servicio'}</p>
                        </div>
                        <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/50">
                            <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Última conexión</p>
                            <p className="mt-1 text-xs font-semibold text-slate-700 dark:text-slate-200">{fechaLima(svc.last_connected_at)}</p>
                        </div>
                        <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/50">
                            <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Base de datos</p>
                            <p className="mt-1 text-xs font-semibold text-slate-700 dark:text-slate-200">{svc.database?.ok ? 'Conectada' : (svc.database?.status || 'Sin datos')}</p>
                        </div>
                    </div>
                    <div className="mt-4 flex flex-wrap items-center gap-2">
                        <button
                            onClick={enviarPrueba}
                            disabled={enviandoPrueba || !configured}
                            className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 text-xs font-semibold text-white transition hover:bg-slate-700 disabled:opacity-40 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
                        >
                            <span className="material-icons-round text-[16px]">send</span>
                            {enviandoPrueba ? 'Encolando…' : 'Enviar mensaje de prueba'}
                        </button>
                        <span className="text-[11px] text-slate-400">
                            El mensaje de prueba solo se envía al número configurado. Requiere escanear el QR primero.
                        </span>
                    </div>
                </section>

                <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                    <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Cola de alertas (backend)</p>
                    <div className="mt-3 grid grid-cols-2 gap-2">
                        {[
                            ['pending', 'Pendientes', 'text-amber-600 dark:text-amber-300'],
                            ['sending', 'Enviando', 'text-blue-600 dark:text-blue-300'],
                            ['sent', 'Enviadas', 'text-emerald-600 dark:text-emerald-300'],
                            ['failed', 'Fallidas', 'text-rose-600 dark:text-rose-300'],
                        ].map(([k, label, cls]) => (
                            <div key={k} className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/50">
                                <p className={`text-xl font-semibold tabular-nums ${cls}`}>{Number(outbox[k] || 0)}</p>
                                <p className="mt-0.5 text-[10px] text-slate-500 dark:text-slate-400">{label}</p>
                            </div>
                        ))}
                    </div>
                </section>
            </div>

            <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-200">Vinculación de WhatsApp</h3>
                {svc.connected ? (
                    <p className="mt-2 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
                        La sesión está abierta y guardada cifrada en PostgreSQL. No hace falta escanear nada.
                        Para revocar la vinculación, hazlo desde WhatsApp del teléfono (Dispositivos vinculados) y el servicio pedirá un QR nuevo.
                    </p>
                ) : qr?.qr_data_url ? (
                    <div className="mt-3 flex flex-col items-start gap-4 sm:flex-row">
                        <div className="rounded-2xl border border-slate-200 bg-white p-3 shadow-sm dark:border-slate-700">
                            <img src={qr.qr_data_url} alt="Código QR para vincular WhatsApp" className="h-52 w-52 object-contain" />
                        </div>
                        <div className="space-y-2 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                            <p className="font-semibold text-slate-800 dark:text-slate-100">Escanea este código con el teléfono del administrador:</p>
                            <ol className="list-decimal space-y-1 pl-4">
                                <li>Abre WhatsApp en el teléfono.</li>
                                <li>Entra en <strong>Ajustes → Dispositivos vinculados → Vincular un dispositivo</strong>.</li>
                                <li>Escanea el QR que aparece arriba. El código se renueva automáticamente; esta pantalla se actualiza cada 5 s.</li>
                            </ol>
                            {qr.expires_in_seconds !== undefined && (
                                <p className="text-[11px] text-slate-400">Caduca en ~{qr.expires_in_seconds} s. No compartas este código.</p>
                            )}
                        </div>
                    </div>
                ) : connState === 'connecting' ? (
                    <p className="mt-2 flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                        <span className="material-icons-round animate-spin text-[16px]">progress_activity</span>
                        Preparando la sesión de WhatsApp… El QR aparecerá aquí en unos segundos.
                    </p>
                ) : (
                    <p className="mt-2 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
                        {connState === 'disconnected' || !reachable
                            ? 'El servicio no está conectado a WhatsApp. Si está arrancando, espera unos segundos; si persiste, revisa los logs del servicio en Render y actualiza esta pantalla.'
                            : 'No hay un QR pendiente en este momento. Actualiza el estado para comprobarlo.'}
                    </p>
                )}
            </section>

            <section className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white dark:border-slate-800 dark:bg-slate-900">
                <div className="border-b border-slate-100 p-4 dark:border-slate-800">
                    <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-200">Últimos eventos de alerta</h3>
                    <p className="mt-0.5 text-[11px] text-slate-400">Cola del backend hacia el microservicio. El estado final de envío lo confirma el servicio.</p>
                </div>
                <div className="overflow-x-auto">
                    <table className="w-full min-w-[760px] text-left text-sm">
                        <thead>
                            <tr className="border-b border-slate-100 bg-slate-50/70 text-[10px] font-semibold uppercase tracking-wider text-slate-400 dark:border-slate-800 dark:bg-slate-800/30">
                                <th className="px-4 py-3">Evento</th>
                                <th className="px-4 py-3">Creado (Perú)</th>
                                <th className="px-4 py-3">Estado</th>
                                <th className="px-4 py-3">Intentos</th>
                                <th className="px-4 py-3">Detalle</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                            {eventos.length === 0 ? (
                                <tr><td colSpan={5} className="px-4 py-10 text-center text-xs text-slate-400">Todavía no hay alertas encoladas.</td></tr>
                            ) : eventos.map(ev => (
                                <tr key={ev.id}>
                                    <td className="px-4 py-3">
                                        <p className="text-xs font-semibold text-slate-800 dark:text-slate-200">{ev.event_type}</p>
                                        <p className="font-mono text-[10px] text-slate-400">{String(ev.event_id || '').slice(0, 28)}…</p>
                                    </td>
                                    <td className="whitespace-nowrap px-4 py-3 text-[11px] text-slate-500 dark:text-slate-400">{fechaLima(ev.created_at)}</td>
                                    <td className="px-4 py-3">
                                        <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${ev.status === 'sent' ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300' : ev.status === 'failed' ? 'bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-300' : 'bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300'}`}>
                                            {OUTBOX_ESTADO[ev.status] || ev.status}
                                        </span>
                                    </td>
                                    <td className="px-4 py-3 text-[11px] tabular-nums text-slate-500 dark:text-slate-400">{ev.attempts}</td>
                                    <td className="max-w-[300px] truncate px-4 py-3 text-[11px] text-slate-500 dark:text-slate-400" title={ev.last_error || ''}>{ev.last_error || '—'}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            </section>

            <section className="rounded-2xl border border-slate-200/80 bg-slate-50/60 p-4 text-[11px] leading-relaxed text-slate-500 dark:border-slate-800 dark:bg-slate-900/40 dark:text-slate-400">
                <p className="font-semibold text-slate-700 dark:text-slate-300">Cómo funciona</p>
                <ul className="mt-1.5 list-disc space-y-1 pl-4">
                    <li>El backend solo escribe alertas en PostgreSQL; nunca bloquea consultas, pagos ni cambios de créditos si WhatsApp está caído.</li>
                    <li>El microservicio envía únicamente a <code className="font-mono">ADMIN_PHONE</code>; no atiende chats ni envía a clientes o grupos.</li>
                    <li>La sesión de Baileys se cifra con AES-256-GCM y se guarda en PostgreSQL, sobreviviendo a reinicios y despliegues.</li>
                    <li>Render Free duerme el servicio tras inactividad; el primer arranque puede tardar. Un servicio caído no puede avisar de su propia caída.</li>
                </ul>
            </section>
        </div>
    );
}
