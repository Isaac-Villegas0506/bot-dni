export default function RouteFallback() {
    return (
        <div className="flex w-full flex-col gap-4 py-10" role="status" aria-live="polite">
            <span className="sr-only">Cargando contenido</span>
            <div className="mx-auto h-8 w-56 animate-pulse rounded-lg bg-slate-200/70 dark:bg-slate-800" />
            <div className="mx-auto h-4 w-72 animate-pulse rounded bg-slate-200/60 dark:bg-slate-800/70" />
            <div className="mx-auto mt-6 h-14 w-full max-w-xl animate-pulse rounded-2xl bg-slate-200/50 dark:bg-slate-800/60" />
            <div className="mx-auto mt-4 grid w-full max-w-xl grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="h-24 animate-pulse rounded-xl bg-slate-200/40 dark:bg-slate-800/50" />
                <div className="h-24 animate-pulse rounded-xl bg-slate-200/40 dark:bg-slate-800/50" />
            </div>
        </div>
    );
}
