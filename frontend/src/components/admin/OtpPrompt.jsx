import { useEffect, useId, useRef, useState } from 'react';
import Modal from '../ui/Modal';
import { ModalButton, ModalHeader } from '../ui/ModalElements';
import { Z_INDEX } from '../../lib/zIndex';

/**
 * Verificación en dos pasos para operaciones sensibles.
 *
 * Se monta como un Modal con portal (Headless UI Dialog) para que funcione
 * aunque se abra desde una tarjeta, un modal de edición o una confirmación:
 * el overlay anterior quedaba dentro del contenedor de la página y podía
 * quedar inerte o tapado por otro modal.
 *
 * `modo="recuperacion"` acepta los códigos alfanuméricos de 10 caracteres;
 * el modo por defecto sólo acepta el código TOTP de 6 dígitos.
 */
export default function OtpPrompt({
    abierto,
    titulo,
    detalle,
    onCancelar,
    onVerificar,
    modo = 'totp',
}) {
    const [codigo, setCodigo] = useState('');
    const [error, setError] = useState('');
    const [enviando, setEnviando] = useState(false);
    const inputRef = useRef(null);
    const baseId = useId();
    const inputId = `${baseId}-otp`;
    const errorId = `${baseId}-otp-error`;
    const hintId = `${baseId}-otp-hint`;
    const esRecuperacion = modo === 'recuperacion';

    useEffect(() => {
        if (!abierto) {
            setCodigo('');
            setError('');
            setEnviando(false);
            return undefined;
        }
        // Foco al campo: en móvil se abre el teclado numérico directamente.
        const t = setTimeout(() => inputRef.current?.focus(), 80);
        return () => clearTimeout(t);
    }, [abierto]);

    const cerrar = () => {
        // Cerrar no cancela la petición si ya se envió, pero el modal siempre
        // debe poder cerrarse con X, Cancelar, Escape o clic fuera.
        onCancelar?.();
    };

    const cambiarCodigo = (e) => {
        const raw = e.target.value;
        if (esRecuperacion) {
            setCodigo(raw.toUpperCase().replace(/[^A-Z0-9-]/g, '').slice(0, 11));
        } else {
            setCodigo(raw.replace(/\D/g, '').slice(0, 6));
        }
        if (error) setError('');
    };

    const enviar = async (e) => {
        e?.preventDefault?.();
        if (enviando) return;
        const limpio = esRecuperacion
            ? codigo.toUpperCase().replace(/[^A-Z0-9]/g, '')
            : codigo.replace(/\D/g, '');
        if (esRecuperacion ? limpio.length !== 10 : limpio.length !== 6) {
            setError(esRecuperacion
                ? 'El código de recuperación tiene 10 caracteres.'
                : 'El código tiene 6 dígitos.');
            inputRef.current?.focus();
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
        <Modal
            isOpen={abierto}
            onClose={cerrar}
            size="sm"
            zIndex={Z_INDEX.otp}
            ariaLabel="Verificación en dos pasos"
            panelClassName="overflow-hidden"
        >
            <form onSubmit={enviar}>
                <div className="space-y-5 p-5 pt-6">
                    <ModalHeader
                        title="Verificación en dos pasos"
                        description={titulo || 'Esta operación requiere el código de tu aplicación autenticadora.'}
                        icon={esRecuperacion ? 'key' : 'verified_user'}
                        tone="info"
                    />

                    {detalle && (
                        <p className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-600 dark:border-slate-700/70 dark:bg-slate-800/50 dark:text-slate-300">
                            {detalle}
                        </p>
                    )}

                    <div>
                        <label
                            htmlFor={inputId}
                            className="mb-1.5 block text-xs font-semibold text-slate-600 dark:text-slate-300"
                        >
                            {esRecuperacion ? 'Código de recuperación' : 'Código de 6 dígitos'}
                        </label>
                        <input
                            id={inputId}
                            ref={inputRef}
                            name="codigo"
                            type="text"
                            value={codigo}
                            onChange={cambiarCodigo}
                            inputMode={esRecuperacion ? 'text' : 'numeric'}
                            autoComplete={esRecuperacion ? 'off' : 'one-time-code'}
                            autoCapitalize={esRecuperacion ? 'characters' : 'off'}
                            spellCheck={false}
                            maxLength={esRecuperacion ? 11 : 6}
                            placeholder={esRecuperacion ? 'XXXXX-XXXXX' : '000000'}
                            aria-invalid={Boolean(error)}
                            aria-describedby={error ? errorId : esRecuperacion ? hintId : undefined}
                            className={`w-full rounded-xl border border-slate-200 bg-white px-4 py-3 text-center font-mono font-semibold text-slate-900 outline-none transition placeholder:text-slate-300 focus:border-slate-400 focus-ring dark:border-slate-700 dark:bg-slate-950/40 dark:text-white dark:placeholder:text-slate-600 ${esRecuperacion
                                ? 'text-lg tracking-[0.18em]'
                                : 'text-2xl tracking-[0.35em]'}`}
                        />
                        {esRecuperacion && !error && (
                            <p id={hintId} className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                                10 caracteres. Puedes escribirlo con o sin guion.
                            </p>
                        )}
                    </div>

                    {error && (
                        <p id={errorId} role="alert" className="text-sm text-rose-600 dark:text-rose-400">
                            {error}
                        </p>
                    )}

                    <div className="flex flex-col-reverse gap-2 sm:flex-row">
                        <ModalButton
                            type="button"
                            variant="secondary"
                            className="w-full flex-1"
                            onClick={cerrar}
                        >
                            Cancelar
                        </ModalButton>
                        <ModalButton
                            type="submit"
                            variant="primary"
                            className="w-full flex-1"
                            disabled={enviando}
                        >
                            {enviando ? 'Verificando…' : 'Confirmar'}
                        </ModalButton>
                    </div>
                </div>
            </form>
        </Modal>
    );
}
