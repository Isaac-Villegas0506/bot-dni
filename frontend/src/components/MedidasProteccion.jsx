import { motion } from 'framer-motion';

/**
 * Resultado de la consulta SIDPOL MEDIDAS.
 *
 * Diseño compacto: cada medida es una fila que se puede abrir para ver sus
 * agresores. Antes se mostraban todas las tarjetas expandidas y con el mismo
 * blanco y negro de datos en cada una, lo que hacía el modal larguísimo.
 */
export default function MedidasProteccion({ datos, onBack }) {
    const medidas = datos?.medidas || [];
    const total = datos?.total || medidas.length;
    const dni = datos?.dni_consultado || '';

    const victima = medidas
        .flatMap((m) => m.victimas || [])
        .find((v) => v?.nombre);

    const agresoresUnicos = (() => {
        const mapa = new Map();
        medidas.forEach((m) => (m.agresores || []).forEach((a) => {
            const clave = a.dni || a.nombre;
            if (clave && !mapa.has(clave)) mapa.set(clave, a);
        }));
        return [...mapa.values()];
    })();

    return (
        <motion.div
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.2 }}
            className="flex w-full max-w-3xl flex-col"
        >
            {/* Volver + título en una sola línea para ahorrar altura */}
            <div className="mb-4 flex items-center gap-3">
                <button
                    onClick={onBack}
                    aria-label="Volver"
                    className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700"
                >
                    <span className="material-icons-round text-[20px]">arrow_back</span>
                </button>
                <div className="min-w-0 flex-1">
                    <h3 className="text-base font-bold leading-tight text-slate-900 dark:text-white">
                        Medidas de Protección
                    </h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                        SIDPOL · DNI {dni}
                    </p>
                </div>
                <span className="shrink-0 rounded-full bg-violet-100 px-2.5 py-1 text-[11px] font-bold text-violet-700 tabular-nums dark:bg-violet-900/30 dark:text-violet-400">
                    {medidas.length} de {total}
                </span>
            </div>

            {/* Resumen en una sola tarjeta compacta */}
            <div className="mb-4 flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 dark:border-slate-700 dark:bg-slate-800/50">
                <div className="min-w-0">
                    <p className="text-[10px] font-bold uppercase tracking-wide text-slate-400">
                        Protegida
                    </p>
                    <p className="truncate text-sm font-bold text-slate-900 dark:text-white">
                        {victima?.nombre || 'No especificada'}
                    </p>
                </div>
                <div className="shrink-0 border-l border-slate-200 pl-6 dark:border-slate-700">
                    <p className="text-[10px] font-bold uppercase tracking-wide text-slate-400">
                        Agresores
                    </p>
                    <p className="text-sm font-bold text-slate-900 tabular-nums dark:text-white">
                        {agresoresUnicos.length}
                    </p>
                </div>
            </div>

            {/* Medidas: cada una colapsable */}
            <div className="space-y-2">
                {medidas.map((medida) => (
                    <details
                        key={`${medida.numero}-${medida.numero_expediente}`}
                        className="group overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800"
                    >
                        <summary className="flex cursor-pointer list-none items-center gap-2.5 px-4 py-3 marker:hidden">
                            <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-violet-100 text-[11px] font-bold text-violet-700 tabular-nums dark:bg-violet-900/30 dark:text-violet-400">
                                {medida.numero}
                            </span>
                            <div className="min-w-0 flex-1">
                                <p className="truncate text-sm font-bold leading-tight text-slate-900 dark:text-white">
                                    Exp. {medida.numero_expediente || '—'}
                                </p>
                                <p className="truncate text-[11px] text-slate-500 dark:text-slate-400">
                                    {medida.autoridad || 'Sin autoridad'} · {medida.agresores?.length || 0} agresor{(medida.agresores?.length || 0) === 1 ? '' : 'es'}
                                </p>
                            </div>
                            <span className="material-icons-round shrink-0 text-[20px] text-slate-400 transition-transform group-open:rotate-180">
                                expand_more
                            </span>
                        </summary>

                        <div className="border-t border-slate-100 px-4 py-3 dark:border-slate-700">
                            {/* Datos clave en dos columnas */}
                            <div className="mb-3 grid grid-cols-1 gap-x-4 gap-y-1.5 text-xs sm:grid-cols-2">
                                <div>
                                    <span className="font-semibold text-slate-400">Comisaría: </span>
                                    <span className="font-semibold text-slate-800 dark:text-slate-200">
                                        {medida.comisaria || '—'}
                                    </span>
                                </div>
                                {medida.estado && (
                                    <div>
                                        <span className="font-semibold text-slate-400">Estado: </span>
                                        <span className="font-semibold text-emerald-600 dark:text-emerald-400">
                                            {medida.estado}
                                        </span>
                                    </div>
                                )}
                            </div>

                            {/* Agresores */}
                            {medida.agresores?.length > 0 && (
                                <div className="space-y-1.5">
                                    {medida.agresores.map((ag, i) => (
                                        <div
                                            key={i}
                                            className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 rounded-lg bg-red-50/70 px-3 py-2 dark:bg-red-950/20"
                                        >
                                            <span className="text-[10px] font-bold uppercase text-red-600 dark:text-red-400">
                                                Agresor
                                            </span>
                                            <span className="min-w-0 flex-1 truncate text-xs font-bold text-slate-900 dark:text-white">
                                                {ag.nombre || 'Sin nombre'}
                                            </span>
                                            <span className="shrink-0 text-[11px] text-slate-500 tabular-nums dark:text-slate-400">
                                                {ag.dni && `DNI ${ag.dni}`}
                                                {ag.nacimiento && ` · ${ag.nacimiento}`}
                                                {ag.genero && ` · ${ag.genero}`}
                                            </span>
                                        </div>
                                    ))}
                                </div>
                            )}
                        </div>
                    </details>
                ))}
            </div>

            <button onClick={onBack} className="btn-secondary-minimal mt-5 w-full px-4 text-sm">
                Volver
            </button>
        </motion.div>
    );
}
