export default function ErrorBanner({ mensaje, onReintentar }) {
    if (!mensaje) return null;
    return (
        <div
            role="alert"
            className="mb-4 flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-3.5 dark:border-slate-800 dark:bg-slate-900"
        >
            <span className="material-icons-round mt-0.5 shrink-0 text-[17px] text-slate-400" aria-hidden="true">
                error
            </span>
            <div className="min-w-0 flex-1">
                <p className="text-[13px] font-medium text-slate-900 dark:text-white">No se pudo cargar la información</p>
                <p className="mt-0.5 text-[12px] leading-relaxed text-slate-500 dark:text-slate-400">{mensaje}</p>
            </div>
            {onReintentar && (
                <button
                    type="button"
                    onClick={onReintentar}
                    className="h-8 shrink-0 rounded-lg border border-slate-200 px-2.5 text-[11px] font-medium text-slate-600 transition-colors hover:bg-slate-50 focus-ring dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                >
                    Reintentar
                </button>
            )}
        </div>
    );
}
