import { useState, useEffect, useCallback } from 'react';
import { getApiUrl } from '../../utils/api';
import OtpPrompt from './OtpPrompt';

/**
 * Panel de seguridad del administrador.
 *
 * QUÉ MUESTRA
 * ───────────
 *   * Si la sesión actual es la del propietario o un administrador ordinario.
 *   * Estado del segundo factor (TOTP) y códigos de recuperación restantes.
 *   * Sesiones abiertas, con la posibilidad de cerrar una o todas.
 *   * Botón de pánico (sólo propietario): invalida todas las sesiones admin.
 *   * Alertas de las últimas 24 h: accesos denegados, OTP fallidos, logins.
 *   * Bitácora administrativa y administradores autorizados.
 *
 * REGLA DE ORO: este componente no decide nada. Todo lo que se ve aquí lo
 * confirma el backend en cada petición; cerrar sesiones, por ejemplo, revoca
 * en el servidor, no en el navegador.
 */



// Todas las llamadas del panel de seguridad necesitan el Bearer del admin.
// Antes se hacían con `fetch()` sin cabecera Authorization, así que el backend
// respondía 401 y la activación del OTP nunca podía completarse.
function apiFetch(path, options = {}) {
    const token = localStorage.getItem('token');
    return fetch(getApiUrl(path), {
        ...options,
        headers: {
            ...(options.headers || {}),
            ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
    });
}

const TONO = {
    ok: 'text-emerald-400',
    alerta: 'text-amber-300',
    peligro: 'text-rose-400',
    neutro: 'text-slate-400',
};

function Tarjeta({ titulo, icono, children, accion }) {
    return (
        <section className="rounded-2xl border border-white/10 bg-white/[0.03] p-4 sm:p-5">
            <header className="mb-3 flex items-center justify-between gap-2">
                <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-200">
                    <span className="material-icons-round text-[18px] text-cyan-300">{icono}</span>
                    {titulo}
                </h3>
                {accion}
            </header>
            {children}
        </section>
    );
}

function Dato({ etiqueta, valor, tono = 'neutro' }) {
    return (
        <div className="flex items-baseline justify-between gap-3 py-1.5">
            <span className="text-xs text-slate-400">{etiqueta}</span>
            <span className={`text-sm font-medium ${TONO[tono] || TONO.neutro}`}>{valor}</span>
        </div>
    );
}

function Fecha({ iso }) {
    if (!iso) return '—';
    try {
        return new Date(iso).toLocaleString('es-PE', {
            day: '2-digit', month: '2-digit', year: 'numeric',
            hour: '2-digit', minute: '2-digit',
        });
    } catch {
        return iso;
    }
}

export default function SecurityPanel() {
    const [estado, setEstado] = useState(null);
    const [sesiones, setSesiones] = useState([]);
    const [auditoria, setAuditoria] = useState([]);
    const [admins, setAdmins] = useState(null);
    const [cargando, setCargando] = useState(true);
    const [aviso, setAviso] = useState(null);

    // Alta del segundo factor
    const [alta, setAlta] = useState(null);         // {secret, uri, qr_svg}
    const [mostrarAlta, setMostrarAlta] = useState(false);
    const [codigosRecuperacion, setCodigosRecuperacion] = useState(null);
    const [accionOtp, setAccionOtp] = useState(null); // 'activar' | 'desactivar' | 'recuperar'

    const cargar = useCallback(async () => {
        setCargando(true);
        try {
            const [rEstado, rSesiones, rAuditoria] = await Promise.all([
                apiFetch('/api/admin/security/status'),
                apiFetch('/api/admin/security/sessions'),
                apiFetch('/api/admin/security/audit?limit=50'),
            ]);
            if (rEstado.ok) setEstado(await rEstado.json());
            if (rSesiones.ok) setSesiones((await rSesiones.json()).sesiones || []);
            if (rAuditoria.ok) setAuditoria((await rAuditoria.json()).eventos || []);
            // El inventario de administradores es sólo del propietario.
            const rAdmins = await apiFetch('/api/admin/security/admins');
            if (rAdmins.ok) setAdmins(await rAdmins.json());
        } catch {
            setAviso({ tipo: 'error', texto: 'No se pudo cargar el estado de seguridad.' });
        } finally {
            setCargando(false);
        }
    }, []);

    useEffect(() => { cargar(); }, [cargar]);

    // ── Acciones ─────────────────────────────────────────────────────────

    const iniciarAltaOtp = async () => {
        const r = await apiFetch('/api/admin/security/otp/setup', { method: 'POST' });
        const datos = await r.json().catch(() => ({}));
        if (!r.ok) {
            setAviso({ tipo: 'error', texto: datos.detail || 'No se pudo generar el QR.' });
            return;
        }
        setAlta(datos);
        setMostrarAlta(true);
    };

    const confirmarAltaOtp = async (codigo) => {
        const r = await apiFetch('/api/admin/security/otp/activate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ codigo }),
        });
        const datos = await r.json().catch(() => ({}));
        if (!r.ok) return { error: datos.detail || 'Código incorrecto.' };
        setAccionOtp(null);
        setMostrarAlta(false);
        setAlta(null);
        setCodigosRecuperacion(datos.codigos_recuperacion || []);
        await cargar();
        return { ok: true };
    };

    const desactivarOtp = async (codigo) => {
        const r = await apiFetch('/api/admin/security/otp/disable', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ codigo }),
        });
        const datos = await r.json().catch(() => ({}));
        if (!r.ok) return { error: datos.detail || 'Código incorrecto.' };
        setAccionOtp(null);
        await cargar();
        setAviso({ tipo: 'ok', texto: 'Segundo factor desactivado. Vuelve a configurarlo cuanto antes.' });
        return { ok: true };
    };

    const usarRecuperacion = async (codigo) => {
        const r = await apiFetch('/api/admin/security/otp/recovery', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ codigo }),
        });
        const datos = await r.json().catch(() => ({}));
        if (!r.ok) return { error: datos.detail || 'Código no válido.' };
        setAccionOtp(null);
        await cargar();
        setAviso({ tipo: 'ok', texto: 'Código de recuperación aceptado. Reconfigura el segundo factor ahora.' });
        return { ok: true };
    };

    const cerrarTodasMisSesiones = async () => {
        if (!window.confirm('Se cerrarán TODAS tus sesiones, incluida esta. Tendrás que volver a iniciar sesión. ¿Continuar?')) return;
        const r = await apiFetch('/api/admin/security/sessions/revoke-all', { method: 'POST' });
        const datos = await r.json().catch(() => ({}));
        if (!r.ok) {
            setAviso({ tipo: 'error', texto: datos.detail || 'No se pudieron cerrar las sesiones.' });
            return;
        }
        // El backend ya las revocó: el token local deja de valer aunque exista.
        localStorage.removeItem('token');
        localStorage.removeItem('user');
        window.location.href = '/';
    };

    const revocarSesion = async (jti) => {
        if (!window.confirm('¿Cerrar esta sesión? El dispositivo tendrá que volver a entrar.')) return;
        const r = await apiFetch('/api/admin/security/sessions/revoke', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ jti }),
        });
        if (!r.ok) {
            const datos = await r.json().catch(() => ({}));
            setAviso({ tipo: 'error', texto: datos.detail || 'No se pudo cerrar la sesión.' });
            return;
        }
        await cargar();
    };

    const invalidarTodasAdministrativas = async () => {
        if (!window.confirm('Se cerrarán las sesiones de TODOS los administradores del sistema. ¿Continuar?')) return;
        const r = await apiFetch('/api/admin/security/sessions/invalidate-admin', { method: 'POST' });
        const datos = await r.json().catch(() => ({}));
        if (!r.ok) {
            setAviso({ tipo: 'error', texto: datos.detail || 'No se pudo invalidar.' });
            return;
        }
        setAviso({ tipo: 'ok', texto: `Se cerraron ${datos.cerradas} sesiones administrativas.` });
        await cargar();
    };

    // ── Render ───────────────────────────────────────────────────────────

    if (cargando && !estado) {
        return (
            <div className="flex items-center justify-center p-12 text-slate-400">
                <span className="material-icons-round mr-2 animate-spin">sync</span>
                Cargando estado de seguridad…
            </div>
        );
    }

    const otpOk = estado?.otp?.configurado;
    const esPropietario = estado?.propietario;
    const alertas = estado?.alertas || {};

    return (
        <div className="space-y-4 p-3 sm:p-4">
            {aviso && (
                <div
                    role="status"
                    className={`flex items-start gap-2 rounded-xl border px-3 py-2 text-sm ${
                        aviso.tipo === 'error'
                            ? 'border-rose-500/30 bg-rose-500/10 text-rose-300'
                            : 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                    }`}
                >
                    <span className="material-icons-round text-[18px]">
                        {aviso.tipo === 'error' ? 'error' : 'check_circle'}
                    </span>
                    <span className="flex-1">{aviso.texto}</span>
                    <button onClick={() => setAviso(null)} aria-label="Cerrar aviso" className="opacity-60 hover:opacity-100">
                        <span className="material-icons-round text-[16px]">close</span>
                    </button>
                </div>
            )}

            {/* Identidad */}
            <Tarjeta titulo="Tu cuenta" icono="badge">
                <Dato etiqueta="Correo" valor={estado?.email_actual || '—'} />
                <Dato
                    etiqueta="Rol"
                    valor={esPropietario ? 'Propietario principal' : 'Administrador'}
                    tono={esPropietario ? 'ok' : 'alerta'}
                />
                {esPropietario && estado?.email_propietario && (
                    <Dato etiqueta="Propietario" valor={estado.email_propietario} tono="ok" />
                )}
                <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
                    El acceso al panel exige rol <code>admin</code> en la base de datos
                    <strong> y</strong> estar en la lista de administradores del servidor.
                    Cambiar el rol en la base de datos no basta.
                </p>
            </Tarjeta>

            {/* Segundo factor */}
            <Tarjeta
                titulo="Verificación en dos pasos (OTP)"
                icono="verified_user"
                accion={
                    otpOk ? (
                        <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-semibold text-emerald-300">
                            Activo
                        </span>
                    ) : (
                        <span className="rounded-full bg-rose-500/15 px-2 py-0.5 text-[11px] font-semibold text-rose-300">
                            Sin configurar
                        </span>
                    )
                }
            >
                {!otpOk ? (
                    <>
                        <p className="text-sm leading-relaxed text-slate-300">
                            Mientras no configures el segundo factor, <strong>no podrás otorgar ni
                            descontar créditos</strong>. Es deliberado: una cuenta de administrador
                            comprometida sin OTP es exactamente el escenario del incidente.
                        </p>
                        <button
                            onClick={iniciarAltaOtp}
                            className="mt-3 w-full rounded-xl bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition-colors hover:bg-cyan-400 focus-ring sm:w-auto"
                        >
                            Configurar aplicación autenticadora
                        </button>
                    </>
                ) : (
                    <>
                        <Dato etiqueta="Códigos de recuperación disponibles"
                             valor={estado?.otp?.codigos_recuperacion_restantes ?? 0}
                             tono={(estado?.otp?.codigos_recuperacion_restantes ?? 0) > 0 ? 'ok' : 'peligro'} />
                        <Dato etiqueta="Activado" valor={<Fecha iso={estado?.otp?.activado_at} />} />
                        <div className="mt-3 flex flex-wrap gap-2">
                            <button
                                onClick={() => setAccionOtp('desactivar')}
                                className="rounded-xl border border-rose-500/40 px-3 py-2 text-xs font-medium text-rose-300 transition-colors hover:bg-rose-500/10 focus-ring"
                            >
                                Desactivar (pide código)
                            </button>
                            <button
                                onClick={() => setAccionOtp('recuperar')}
                                className="rounded-xl border border-white/15 px-3 py-2 text-xs font-medium text-slate-300 transition-colors hover:bg-white/5 focus-ring"
                            >
                                Usar código de recuperación
                            </button>
                        </div>
                    </>
                )}
            </Tarjeta>

            {/* Alertas 24 h */}
            <Tarjeta titulo="Alertas (últimas 24 h)" icono="notifications_active">
                <div className="grid grid-cols-3 gap-2">
                    {[
                        { clave: 'accesos_denegados_24h', etiqueta: 'Accesos denegados' },
                        { clave: 'otp_fallidos_24h', etiqueta: 'OTP fallidos' },
                        { clave: 'logins_fallidos_24h', etiqueta: 'Logins fallidos' },
                    ].map(({ clave, etiqueta }) => {
                        const valor = alertas[clave] ?? 0;
                        return (
                            <div
                                key={clave}
                                className={`rounded-xl border p-3 text-center ${
                                    valor > 0
                                        ? 'border-amber-400/30 bg-amber-400/10'
                                        : 'border-white/10 bg-white/[0.02]'
                                }`}
                            >
                                <div className={`text-xl font-semibold ${valor > 0 ? 'text-amber-300' : 'text-slate-300'}`}>
                                    {valor}
                                </div>
                                <div className="mt-1 text-[10px] uppercase tracking-wide text-slate-400">{etiqueta}</div>
                            </div>
                        );
                    })}
                </div>
            </Tarjeta>

            {/* Sesiones */}
            <Tarjeta
                titulo="Sesiones activas"
                icono="devices"
                accion={
                    <button
                        onClick={cerrarTodasMisSesiones}
                        className="rounded-xl bg-rose-500/90 px-3 py-1.5 text-[11px] font-semibold text-white transition-colors hover:bg-rose-500 focus-ring"
                    >
                        Cerrar todas mis sesiones
                    </button>
                }
            >
                {sesiones.length === 0 ? (
                    <p className="text-sm text-slate-400">No hay sesiones registradas.</p>
                ) : (
                    <ul className="space-y-2">
                        {sesiones.map((s) => (
                            <li
                                key={s.jti || `${s.user_id}-${s.creada_at}`}
                                className="flex flex-col gap-1 rounded-xl border border-white/10 bg-black/20 p-3 sm:flex-row sm:items-center sm:justify-between"
                            >
                                <div className="min-w-0">
                                    <div className="truncate text-sm font-medium text-slate-200">{s.email}</div>
                                    <div className="text-[11px] text-slate-500">
                                        {s.ip || 'IP desconocida'} · {s.user_agent ? s.user_agent.slice(0, 40) : 'sin agente'}
                                    </div>
                                    <div className="text-[11px] text-slate-500">Desde {<Fecha iso={s.creada_at} />}</div>
                                </div>
                                {s.jti && (
                                    <button
                                        onClick={() => revocarSesion(s.jti)}
                                        className="shrink-0 rounded-lg border border-white/15 px-2.5 py-1.5 text-[11px] font-medium text-slate-300 transition-colors hover:bg-white/5 focus-ring"
                                    >
                                        Cerrar
                                    </button>
                                )}
                            </li>
                        ))}
                    </ul>
                )}

                {esPropietario && (
                    <button
                        onClick={invalidarTodasAdministrativas}
                        className="mt-3 w-full rounded-xl border border-rose-500/40 px-3 py-2 text-xs font-semibold text-rose-300 transition-colors hover:bg-rose-500/10 focus-ring"
                    >
                        Invalidar TODAS las sesiones administrativas (botón de pánico)
                    </button>
                )}
            </Tarjeta>

            {/* Administradores */}
            {esPropietario && admins && (
                <Tarjeta titulo="Administradores" icono="admin_panel_settings">
                    <p className="mb-2 text-[11px] text-slate-500">
                        Autorizados por el servidor (<code>ADMIN_EMAILS</code>):
                    </p>
                    <ul className="mb-3 space-y-1">
                        {admins.autorizados.map((correo) => (
                            <li key={correo} className="flex items-center gap-2 text-sm text-slate-200">
                                <span className="material-icons-round text-[14px] text-emerald-400">check</span>
                                {correo}
                                {correo === admins.propietario && (
                                    <span className="rounded bg-cyan-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-cyan-300">
                                        propietario
                                    </span>
                                )}
                            </li>
                        ))}
                    </ul>

                    {(admins.no_autorizados || []).length > 0 && (
                        <>
                            <p className="mb-1 text-[11px] font-medium text-amber-300">
                                Cuentas con rol admin en la base de datos SIN autorización:
                            </p>
                            <ul className="space-y-1">
                                {admins.no_autorizados.map((u) => (
                                    <li key={u.id} className="flex items-center justify-between gap-2 rounded-lg bg-amber-400/10 px-2 py-1.5">
                                        <span className="truncate text-xs text-amber-200">{u.email}</span>
                                        <span className="shrink-0 text-[10px] text-amber-400/80">
                                            sin acceso al panel
                                        </span>
                                    </li>
                                ))}
                            </ul>
                            <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
                                Estas cuentas ya no pueden entrar al panel, aunque conserven el rol.
                                Rebajar el rol se hace desde Usuarios, con decisión explícita.
                            </p>
                        </>
                    )}
                </Tarjeta>
            )}

            {/* Bitácora */}
            <Tarjeta titulo="Historial administrativo" icono="history">
                {auditoria.length === 0 ? (
                    <p className="text-sm text-slate-400">Sin eventos registrados todavía.</p>
                ) : (
                    <ul className="max-h-80 space-y-1.5 overflow-y-auto pr-1">
                        {auditoria.map((e) => (
                            <li key={e.id} className="rounded-lg bg-black/25 px-2.5 py-2">
                                <div className="flex items-center justify-between gap-2">
                                    <span className="text-xs font-medium text-slate-200">{e.accion}</span>
                                    <span className={`text-[10px] font-semibold uppercase ${
                                        e.resultado === 'ok' ? 'text-emerald-400'
                                            : e.resultado === 'denegado' ? 'text-amber-300'
                                                : 'text-rose-400'
                                    }`}>
                                        {e.resultado}
                                    </span>
                                </div>
                                <div className="text-[11px] text-slate-500">
                                    {<Fecha iso={e.creado_at} />} · {e.actor_email || 'sistema'}
                                    {e.objetivo_email ? ` → ${e.objetivo_email}` : ''}
                                </div>
                            </li>
                        ))}
                    </ul>
                )}
            </Tarjeta>

            {/* Modales */}
            <OtpPrompt
                abierto={accionOtp === 'desactivar'}
                titulo="Introduce tu código actual para desactivar el segundo factor."
                onCancelar={() => setAccionOtp(null)}
                onVerificar={desactivarOtp}
            />
            <OtpPrompt
                abierto={accionOtp === 'recuperar'}
                titulo="Introduce uno de tus códigos de recuperación."
                detalle="Cada código sirve una sola vez."
                modo="recuperacion"
                onCancelar={() => setAccionOtp(null)}
                onVerificar={usarRecuperacion}
            />
            <OtpPrompt
                abierto={accionOtp === 'activar'}
                titulo="Escribe el código que muestra tu aplicación en este momento."
                onCancelar={() => setAccionOtp(null)}
                onVerificar={confirmarAltaOtp}
            />

            {/* Alta: QR */}
            {mostrarAlta && alta && (
                <div className="fixed inset-0 z-[9998] flex items-center justify-center bg-black/80 p-4">
                    <div className="w-full max-w-md rounded-2xl border border-white/10 bg-[#0f172a] p-5">
                        <h3 className="mb-1 text-base font-semibold text-slate-100">Configurar segundo factor</h3>
                        <p className="mb-3 text-xs leading-relaxed text-slate-400">
                            Escanea el código con Google Authenticator, Microsoft Authenticator o Aegis.
                            Después escribe el código de 6 dígitos para confirmar.
                        </p>
                        <div
                            className="mx-auto mb-3 w-48 rounded-xl bg-white p-2"
                            // El SVG lo genera el servidor; es contenido de confianza propio.
                            dangerouslySetInnerHTML={{ __html: alta.qr_svg }}
                        />
                        <details className="mb-3 text-xs text-slate-400">
                            <summary className="cursor-pointer">No puedo escanear el QR</summary>
                            <code className="mt-1 block break-all rounded bg-black/40 p-2 text-[11px] text-slate-300">
                                {alta.secret}
                            </code>
                        </details>
                        <div className="flex gap-2">
                            <button
                                onClick={() => { setMostrarAlta(false); setAlta(null); }}
                                className="flex-1 rounded-xl border border-white/15 px-3 py-2 text-sm text-slate-300 hover:bg-white/5 focus-ring"
                            >
                                Cancelar
                            </button>
                            <button
                                onClick={() => setAccionOtp('activar')}
                                className="flex-1 rounded-xl bg-cyan-500 px-3 py-2 text-sm font-semibold text-slate-950 hover:bg-cyan-400 focus-ring"
                            >
                                Ya lo escaneé
                            </button>
                        </div>
                    </div>
                </div>
            )}

            {/* Códigos de recuperación (se muestran UNA vez) */}
            {codigosRecuperacion && (
                <div className="fixed inset-0 z-[9998] flex items-center justify-center bg-black/80 p-4">
                    <div className="w-full max-w-md rounded-2xl border border-white/10 bg-[#0f172a] p-5">
                        <h3 className="mb-1 text-base font-semibold text-emerald-300">Segundo factor activado</h3>
                        <p className="mb-3 text-xs leading-relaxed text-slate-400">
                            Guarda estos códigos en un lugar seguro. <strong>No se volverán a mostrar</strong>
                            y cada uno sirve una sola vez, para desactivar el OTP si pierdes el teléfono.
                        </p>
                        <ul className="mb-4 grid grid-cols-2 gap-2">
                            {codigosRecuperacion.map((c) => (
                                <li key={c} className="rounded-lg bg-black/40 px-2 py-1.5 text-center font-mono text-xs text-slate-200">
                                    {c}
                                </li>
                            ))}
                        </ul>
                        <button
                            onClick={() => setCodigosRecuperacion(null)}
                            className="w-full rounded-xl bg-cyan-500 px-3 py-2 text-sm font-semibold text-slate-950 hover:bg-cyan-400 focus-ring"
                        >
                            Los guardé
                        </button>
                    </div>
                </div>
            )}
        </div>
    );
}
