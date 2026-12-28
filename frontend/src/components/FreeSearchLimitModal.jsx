import { useEffect, useMemo, useRef, useState } from 'react';
import Modal from './ui/Modal';
import { ModalButton, ModalCloseButton, ModalHeader, ModalSection } from './ui/ModalElements';

/**
 * Modal informativo cuando el usuario no tiene búsquedas gratuitas disponibles.
 *
 * El servidor es la autoridad: recibe el estado real de la cuota (restantes,
 * límite y próxima disponibilidad). Aquí solo se muestra y se actualiza una
 * cuenta regresiva usando la hora del servidor como referencia, para que un
 * cambio en el reloj del dispositivo no altere el tiempo restante mostrado.
 */
function formatearRestante(ms) {
    if (!Number.isFinite(ms) || ms <= 0) return '00:00';
    const total = Math.ceil(ms / 1000);
    const horas = Math.floor(total / 3600);
    const minutos = Math.floor((total % 3600) / 60);
    const segundos = total % 60;
    const dd = (n) => String(n).padStart(2, '0');
    return horas > 0 ? `${dd(horas)}:${dd(minutos)}:${dd(segundos)}` : `${dd(minutos)}:${dd(segundos)}`;
}

function fechaHoraLima(ms) {
    if (!Number.isFinite(ms)) return null;
    try {
        return new Date(ms).toLocaleString('es-PE', {
            timeZone: 'America/Lima',
            day: '2-digit', month: 'long', hour: '2-digit', minute: '2-digit',
        });
    } catch {
        return null;
    }
}

export default function FreeSearchLimitModal({
    open,
    detalle,
    user,
    onClose,
    onRegister,
    onBuy,
    onRefresh,
}) {
    const quota = detalle?.quota || {};
    const esRegistrado = Boolean(user) || quota.kind === 'registered';
    const limit = Number.isFinite(Number(quota.limit)) ? Number(quota.limit) : null;
    const remaining = Number.isFinite(Number(quota.remaining)) ? Math.max(0, Number(quota.remaining)) : 0;

    const nextMs = useMemo(() => {
        const raw = quota.next_available_at;
        return raw ? Date.parse(raw) : NaN;
    }, [quota.next_available_at]);

    const [ahora, setAhora] = useState(() => Date.now());
    const [serverOffset, setServerOffset] = useState(0);
    const refrescadoRef = useRef(false);

    useEffect(() => {
        if (!open) return undefined;
        // La hora local se lee dentro del efecto (nunca durante el render).
        const sync = setTimeout(() => {
            const raw = detalle?.server_time;
            const parsed = raw ? Date.parse(raw) : NaN;
            setServerOffset(Number.isFinite(parsed) ? parsed - Date.now() : 0);
            setAhora(Date.now());
            refrescadoRef.current = false;
        }, 0);
        const id = setInterval(() => setAhora(Date.now()), 1000);
        return () => {
            clearTimeout(sync);
            clearInterval(id);
        };
    }, [open, detalle]);

    const servidorAhora = ahora + serverOffset;
    const restanteMs = Number.isFinite(nextMs) ? Math.max(0, nextMs - servidorAhora) : 0;
    const yaDisponible = Number.isFinite(nextMs) && restanteMs <= 0;

    useEffect(() => {
        if (!open || !yaDisponible || refrescadoRef.current || !onRefresh) return undefined;
        refrescadoRef.current = true;
        const t = setTimeout(() => { onRefresh?.(); }, 600);
        return () => clearTimeout(t);
    }, [open, yaDisponible, onRefresh]);

    const titulo = esRegistrado
        ? 'Usaste tus búsquedas gratuitas por ahora'
        : 'Has usado tus búsquedas gratuitas de hoy';
    const descripcion = esRegistrado
        ? 'Podrás volver a consultar gratis cuando termine la cuenta regresiva, o comprar un paquete premium para continuar ahora mismo.'
        : 'Crea una cuenta gratis y recibe 4 búsquedas adicionales para seguir consultando. También puedes esperar a que se renueve tu cupo diario.';
    const mensajeServidor = typeof detalle?.message === 'string' && detalle.message.trim()
        ? detalle.message.trim()
        : '';
    const cuando = fechaHoraLima(nextMs);

    const irARegistro = () => {
        onClose?.();
        onRegister?.();
    };
    const irAPremium = () => {
        onClose?.();
        onBuy?.();
    };

    return (
        <Modal
            isOpen={open}
            onClose={onClose}
            size="sm"
            ariaLabel="Búsquedas gratuitas agotadas"
            zIndex={9999}
            panelClassName="overflow-hidden"
        >
            <ModalCloseButton onClick={onClose} />

            <div className="space-y-5 p-5 pt-6">
                <ModalHeader title={titulo} icon="hourglass_top" tone="warning" />

                <p className="text-sm leading-relaxed text-slate-700 dark:text-slate-200">
                    {descripcion}
                </p>

                <ModalSection>
                    <div className="flex items-baseline justify-between gap-3">
                        <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
                            Búsquedas gratuitas disponibles
                        </span>
                        <span className="text-lg font-semibold tabular-nums text-slate-900 dark:text-white">
                            {remaining}{limit !== null ? ` de ${limit}` : ''}
                        </span>
                    </div>
                    {mensajeServidor && (
                        <p className="mt-2 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                            {mensajeServidor}
                        </p>
                    )}
                </ModalSection>

                {Number.isFinite(nextMs) && (
                    <ModalSection>
                        <p className="text-xs font-medium text-slate-500 dark:text-slate-400">
                            {yaDisponible ? 'Tu cupo ya está disponible' : 'Podrás volver a consultar en'}
                        </p>
                        <p
                            className="mt-1 text-2xl font-semibold tabular-nums tracking-tight text-slate-900 dark:text-white"
                            aria-live="polite"
                        >
                            {yaDisponible ? 'Ahora mismo' : formatearRestante(restanteMs)}
                        </p>
                        {cuando && (
                            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                                {yaDisponible ? 'Actualiza la página o vuelve a intentarlo.' : `Hora prevista: ${cuando} (hora de Perú).`}
                            </p>
                        )}
                    </ModalSection>
                )}

                <div className="flex flex-col gap-2">
                    {!esRegistrado ? (
                        <ModalButton onClick={irARegistro} variant="info" className="w-full">
                            <span className="material-icons-round text-[18px]" aria-hidden="true">person_add</span>
                            Crear cuenta gratis
                        </ModalButton>
                    ) : null}
                    <ModalButton onClick={irAPremium} variant={esRegistrado ? 'info' : 'secondary'} className="w-full">
                        <span className="material-icons-round text-[18px]" aria-hidden="true">workspace_premium</span>
                        Ver búsquedas premium
                    </ModalButton>
                    <ModalButton onClick={onClose} variant="ghost" className="w-full">
                        Cerrar
                    </ModalButton>
                </div>
            </div>
        </Modal>
    );
}
