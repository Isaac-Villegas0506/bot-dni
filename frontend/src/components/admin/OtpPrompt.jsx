import { useState, useRef, useEffect } from 'react';

/**
 * Modal de verificación en dos pasos para operaciones que mueven créditos.
 *
 * POR QUÉ UN MODAL Y NO UN CAMPO INLINE
 * ─────────────────────────────────────
 * La verificación es responsabilidad del servidor: este componente SÓLO
 * recoge el código y lo envía. Nunca marca nada como «verificado» por su
 * cuenta; si el backend responde 401/429 se muestra el error y no se ejecuta
 * la operación. Aun así, la autoridad es el backend: aunque alguien llame a la
 * API sin pasar por aquí, recibe exactamente la misma validación.
 *
 * Props:
 *   abierto     — controla la visibilidad
 *   titulo      — p. ej. «Otorgar 100 créditos a María»
 *   onCancelar  — cierra sin ejecutar
 *   onVerificar — recibe (codigo) y devuelve {ok:true} o {error:'texto'}
 */
export default function OtpPrompt({ abierto, titulo, detalle, onCancelar, onVerificar }) {
    const [codigo, setCodigo] = useState('');
    const [error, setError] = useState('');
    const [enviando, setEnviando] = useState(false);
    const inputRef = useRef(null);

    useEffect(() => {
        if (!abierto) {
            setCodigo('');
            setError('');
            setEnviando(false);
            return;
        }
        // Foco al campo: en móvil se abre el teclado numérico directamente.
        const t = setTimeout(() => inputRef.current?.focus(), 50);
        return () => clearTimeout(t);
    }, [abierto]);

    if (!abierto) return null;

    const enviar = async (e) => {
        e?.preventDefault?.();
        const limpio = codigo.replace(/\D/g, '');
        if (limpio.length !== 6) {
            setError('El código tiene 6 dígitos.');
            return;
        }
        setEnviando(true);
        setError('');
        try {
            const res = await onVerificar(limpio);
            if (res?.error) setError(res.error);
        } catch (err) {
            setError(err?.message || 'No se pudo verificar el código.');
        } finally {
            setEnviando(false);
        }
    };

    return (
        <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="otp-titulo"
            className="fixed inset-0 z-[9999] flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
            onClick={(e) => { if (e.target === e.currentTarget) onCancelar(); }}
        >
            <form
                onSubmit={enviar}
                className="w-full max-w-sm rounded-2xl border border-white/10 bg-[#0f172a] p-6 shadow-2xl"
            >
                <div className="mb-1 flex items-center gap-2 text-cyan-300">
                    <span className="material-symbols-outlined text-[22px]">verified_user</span>
                    <h2 id="otp-titulo" className="text-base font-semibold">Verificación en dos pasos</h2>
                </div>
                <p className="mb-4 text-sm text-slate-400">
                    {titulo || 'Esta operación requiere el código de tu aplicación autenticadora.'}
                </p>
                {detalle && (
                    <p className="mb-4 rounded-lg bg-white/5 px-3 py-2 text-sm text-slate-300">{detalle}</p>
                )}

                <label htmlFor="otp-input" className="mb-1 block text-xs font-medium text-slate-400">
                    Código de 6 dígitos
                </label>
                <input
                    id="otp-input"
                    ref={inputRef}
                    value={codigo}
                    onChange={(e) => setCodigo(e.target.value.replace(/\D/g, '').slice(0, 6))}
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    placeholder="000000"
                    aria-invalid={Boolean(error)}
                    aria-describedby={error ? 'otp-error' : undefined}
                    className="w-full rounded-xl border border-white/15 bg-black/40 px-4 py-3 text-center text-2xl tracking-[0.4em] text-white outline-none focus:border-cyan-400 focus-ring"
                />

                {error && (
                    <p id="otp-error" role="alert" className="mt-2 text-sm text-rose-400">{error}</p>
                )}

                <div className="mt-5 flex gap-2">
                    <button
                        type="button"
                        onClick={onCancelar}
                        className="flex-1 rounded-xl border border-white/15 px-4 py-2.5 text-sm font-medium text-slate-300 transition-colors hover:bg-white/5 focus-ring"
                    >
                        Cancelar
                    </button>
                    <button
                        type="submit"
                        disabled={enviando || codigo.length !== 6}
                        className="flex-1 rounded-xl bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition-colors hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-50 focus-ring"
                    >
                        {enviando ? 'Verificando…' : 'Confirmar'}
                    </button>
                </div>
            </form>
        </div>
    );
}
