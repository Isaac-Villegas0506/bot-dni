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
                        className="absolute inset-0 bg-slate-950/60"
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
                        className="relative z-10 w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-6 shadow-none dark:border-slate-800 dark:bg-slate-900"
                    >
                        <div className="mb-4 flex items-center gap-3">
                            <div className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 dark:bg-slate-800">
                                <span className="material-icons-round text-[19px] text-slate-500 dark:text-slate-400" aria-hidden="true">warning</span>
                            </div>
                            <h2 id="exit-without-download-title" className="text-[15px] font-medium text-slate-900 dark:text-white">
                                ¿Salir sin descargar?
                            </h2>
                        </div>
                        <p className="mb-6 text-[12px] leading-relaxed text-slate-500 dark:text-slate-400">
                            Si sales, perderás el resultado y <strong>no se reembolsarán los créditos</strong>.
                        </p>
                        <div className="flex gap-3">
                            <button
                                type="button"
                                onClick={onStay}
                                className="min-h-10 flex-1 rounded-lg border border-slate-200 text-[12px] font-medium text-slate-600 transition-colors hover:bg-slate-50 focus-ring dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                            >
                                Quedarse
                            </button>
                            <button
                                type="button"
                                onClick={onExit}
                                disabled={countdown > 0}
                                className={`min-h-10 flex-1 rounded-lg text-[12px] font-medium text-white transition-colors ${countdown > 0 ? 'cursor-not-allowed bg-slate-400 dark:bg-slate-700' : 'bg-red-600 hover:bg-red-700'}`}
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
