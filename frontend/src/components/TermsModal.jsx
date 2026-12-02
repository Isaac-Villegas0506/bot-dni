import { useState, useEffect } from 'react';
import { useAuth } from '../context/AuthContext';
import { Link } from 'react-router-dom';
import Modal from './ui/Modal';

export default function TermsModal() {
    const { isLoggedIn } = useAuth();
    const [isOpen, setIsOpen] = useState(false);
    const [accepted, setAccepted] = useState(false);
    const [checked, setChecked] = useState(false);

    useEffect(() => {
        if (!isLoggedIn) return;
        if (localStorage.getItem('terms_accepted')) return;
        const openTimer = setTimeout(() => setIsOpen(true), 0);
        return () => clearTimeout(openTimer);
    }, [isLoggedIn]);

    const handleAccept = () => {
        if (!checked) return;
        localStorage.setItem('terms_accepted', 'true');
        setAccepted(true);
        setTimeout(() => setIsOpen(false), 500);
    };

    return (
        <Modal isOpen={isOpen} onClose={() => {}} closeOnOverlay={false} showCloseButton={false} size="sm" ariaLabel="Términos de uso">
            <div className="p-6 pt-7 sm:p-7">
                <div className="flex flex-col items-center text-center">
                    <div className="mb-4 flex size-11 items-center justify-center rounded-2xl bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                        <span className="material-icons-round text-[22px]" aria-hidden="true">gavel</span>
                    </div>
                    <h2 className="text-[19px] font-semibold tracking-[-0.01em] text-slate-900 dark:text-white">
                        Términos de uso
                    </h2>
                    <p className="mt-1 text-[13px] text-slate-500 dark:text-slate-400">
                        Un último paso antes de continuar.
                    </p>
                </div>

                <label className="mt-6 flex cursor-pointer items-start gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-800/40">
                    <span className="relative mt-0.5 flex shrink-0 items-center">
                        <input
                            type="checkbox"
                            checked={checked}
                            onChange={(event) => setChecked(event.target.checked)}
                            className="peer size-5 cursor-pointer appearance-none rounded-md border border-slate-300 bg-white transition-colors checked:border-slate-900 checked:bg-slate-900 focus-ring dark:border-slate-600 dark:bg-slate-900 dark:checked:border-white dark:checked:bg-white"
                        />
                        <span className="material-icons-round pointer-events-none absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 text-[16px] text-white opacity-0 transition-opacity peer-checked:opacity-100 dark:text-slate-900" aria-hidden="true">check</span>
                    </span>
                    <span className="text-[13px] leading-relaxed text-slate-600 dark:text-slate-300">
                        He leído y acepto los{' '}
                        <Link
                            to="/terminos"
                            onClick={() => setIsOpen(false)}
                            className="font-medium text-slate-900 underline decoration-slate-300 underline-offset-2 transition-colors hover:decoration-slate-900 dark:text-white dark:decoration-slate-600 dark:hover:decoration-white"
                        >
                            términos y condiciones
                        </Link>
                        .
                    </span>
                </label>

                <button
                    onClick={handleAccept}
                    disabled={!checked || accepted}
                    className="mt-5 flex min-h-11 w-full items-center justify-center rounded-xl bg-slate-900 px-4 text-[13px] font-medium text-white transition-colors hover:bg-slate-700 disabled:cursor-not-allowed disabled:bg-slate-100 disabled:text-slate-400 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200 dark:disabled:bg-slate-800 dark:disabled:text-slate-500"
                >
                    {accepted ? 'Aceptado' : 'Continuar'}
                </button>

                <p className="mt-4 flex items-center justify-center gap-1.5 text-[11px] text-slate-400 dark:text-slate-500">
                    <span className="material-icons-round text-[13px]" aria-hidden="true">lock</span>
                    Tus datos se tratan de forma privada
                </p>
            </div>
        </Modal>
    );
}
