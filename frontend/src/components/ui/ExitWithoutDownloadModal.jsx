import { createPortal } from 'react-dom';
import { AnimatePresence, motion } from 'framer-motion';

/**
 * Aviso único para todas las consultas: si el usuario vuelve antes de
 * descargar el resultado, se le advierte que perderá la consulta y los
 * créditos. Se usa igual en todas las páginas para que el flujo no cambie
 * de una pestaña a otra.
 *
 * Props
 * -----
 * isOpen     boolean
 * countdown  segundos que faltan para poder salir (botón deshabilitado)
 * onStay     function — cerrar el aviso y quedarse en el resultado
 * onExit     function — confirmar la salida definitiva
 */
export default function ExitWithoutDownloadModal({ isOpen, countdown = 0, onStay, onExit }) {
    return createPortal(
        <AnimatePresence>
            {isOpen && (
                <div className="fixed inset-0 z-[110] flex items-center justify-center px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))]">
                    <motion.div
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        exit={{ opacity: 0 }}
                        className="absolute inset-0 bg-slate-900/60 backdrop-blur-sm"
                        onClick={onStay}
                        aria-hidden="true"
                    />
                    <motion.div
                        initial={{ scale: 0.95, opacity: 0 }}
                        animate={{ scale: 1, opacity: 1 }}
                        exit={{ scale: 0.95, opacity: 0 }}
                        role="dialog"
                        aria-modal="true"
                        aria-labelledby="exit-without-download-title"
                        className="relative z-10 w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-700 dark:bg-slate-900"
                    >
                        <div className="mb-4 flex items-center gap-3">
                            <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-amber-100 dark:bg-amber-900/30">
                                <span className="material-icons-round text-amber-600 dark:text-amber-400" aria-hidden="true">warning</span>
                            </div>
                            <h2 id="exit-without-download-title" className="text-base font-bold text-slate-900 dark:text-white">
                                ¿Salir sin descargar?
                            </h2>
                        </div>
                        <p className="mb-6 text-sm leading-relaxed text-slate-600 dark:text-slate-400">
                            Si sales, perderás el resultado y <strong>no se reembolsarán los créditos</strong>.
                        </p>
                        <div className="flex gap-3">
                            <button
                                type="button"
                                onClick={onStay}
                                className="flex-1 rounded-xl border border-slate-200 py-3 text-sm font-bold text-slate-600 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                            >
                                Quedarse
                            </button>
                            <button
                                type="button"
                                onClick={onExit}
                                disabled={countdown > 0}
                                className={`flex-1 rounded-xl py-3 text-sm font-bold text-white transition-colors ${countdown > 0 ? 'cursor-not-allowed bg-slate-400' : 'bg-red-500 hover:bg-red-600'}`}
                            >
                                {countdown > 0 ? `Salir (${countdown}s)` : 'Sí, salir'}
                            </button>
                        </div>
                    </motion.div>
                </div>
            )}
        </AnimatePresence>,
        document.body,
    );
}
