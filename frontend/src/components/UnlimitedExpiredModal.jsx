import { useEffect, useState } from 'react';
import { getApiUrl } from '../utils/api';
import Modal from './ui/Modal';
import { ModalButton } from './ui/ModalElements';

/**
 * Modal que avisa al usuario de que su paquete de días ilimitados terminó.
 *
 * El backend devuelve {avisar, vencido_el, dias} una sola vez: en esa misma
 * llamada envía el correo y marca el aviso, así que aquí solo hay que
 * mostrarlo. Si el usuario ya fue avisado, la respuesta es {avisar: false}.
 */
export default function UnlimitedExpiredModal({ isLoggedIn }) {
    const [aviso, setAviso] = useState(null);

    useEffect(() => {
        if (!isLoggedIn) return;
        let cancelado = false;
        const token = localStorage.getItem('token');
        if (!token) return;

        fetch(getApiUrl('/api/user/unlimited-expired'), {
            headers: { Authorization: `Bearer ${token}` },
        })
            .then((r) => (r.ok ? r.json() : null))
            .then((data) => {
                if (!cancelado && data?.avisar) setAviso(data);
            })
            .catch(() => { /* silencioso: es un aviso, no debe romper la app */ });

        return () => { cancelado = true; };
    }, [isLoggedIn]);

    if (!aviso) return null;

    const fecha = (() => {
        try {
            return new Date(aviso.vencido_el).toLocaleDateString('es-PE', {
                day: '2-digit', month: 'long', year: 'numeric',
            });
        } catch {
            return aviso.vencido_el?.slice(0, 10) || '';
        }
    })();

    return (
        <Modal isOpen onClose={() => setAviso(null)} size="sm" ariaLabel="Tu paquete ilimitado terminó">
            <div className="p-6 text-center">
                <div className="mx-auto mb-4 flex size-11 items-center justify-center rounded-full bg-slate-100 dark:bg-slate-800">
                    <span className="material-icons-round text-[22px] text-slate-500 dark:text-slate-400">
                        hourglass_disabled
                    </span>
                </div>

                <h2 className="text-[16px] font-medium text-slate-900 dark:text-white">
                    Tu paquete ilimitado terminó
                </h2>

                <p className="mt-2 text-[12px] leading-relaxed text-slate-500 dark:text-slate-400">
                    Estuvo activo hasta el <strong className="text-slate-800 dark:text-slate-200">{fecha}</strong>.
                    Tus búsquedas anteriores siguen en tu historial.
                </p>

                <div className="mt-4 rounded-xl border border-slate-200 px-4 py-3 text-[12px] leading-relaxed text-slate-500 dark:border-slate-700 dark:text-slate-400">
                    Puedes seguir consultando con tus créditos o activar un paquete nuevo cuando quieras.
                </div>

                <div className="mt-5 flex flex-col gap-2">
                    <ModalButton
                        onClick={() => { window.location.href = '/creditos'; }}
                        className="w-full"
                    >
                        Ver paquetes
                    </ModalButton>
                    <ModalButton variant="secondary" onClick={() => setAviso(null)} className="w-full">
                        Ahora no
                    </ModalButton>
                </div>

                <p className="mt-3 text-[11px] text-slate-400">
                    También te enviamos este aviso por correo.
                </p>
            </div>
        </Modal>
    );
}
