const SAMPLE_FIELDS = [
    { label: 'Nombres completos', value: 'María Fernanda Quispe Rojas' },
    { label: 'Fecha de nacimiento', value: '14 de marzo de 1992' },
    { label: 'Estado civil', value: 'Soltera' },
    { label: 'Domicilio', value: 'Lima, Perú' },
];

/**
 * Vista de ejemplo de una ficha. Existe para que la consulta se entienda
 * antes de ejecutarla: no es un anuncio ni un panel decorativo, sino la
 * forma real que toma el resultado. Se oculta por debajo de lg.
 */
export default function RecordPreview() {
    return (
        <aside aria-label="Vista de ejemplo de una ficha consultada" className="relative hidden select-none lg:block">
            {/* Hoja inferior: la ficha forma parte de un archivo, no flota sola. */}
            <div
                aria-hidden="true"
                className="absolute inset-0 translate-x-3 translate-y-3 rounded-2xl border border-slate-200/80 bg-white dark:border-slate-800 dark:bg-slate-900/40"
            />

            <div className="relative rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <div className="flex items-center justify-between gap-3">
                    <p className="text-[11px] font-medium text-slate-500 dark:text-slate-400">Ficha de ejemplo</p>
                    <span className="font-mono text-[10px] tracking-[0.08em] text-slate-400 dark:text-slate-500">BD-2025-0148</span>
                </div>

                <div className="mt-5 flex items-center gap-3">
                    <div className="flex size-11 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[15px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                        MQ
                    </div>
                    <div className="min-w-0">
                        <p className="truncate text-[15px] font-medium leading-tight text-slate-900 dark:text-white">María Fernanda Quispe</p>
                        <p className="mt-1 font-mono text-[11px] tracking-[0.06em] text-slate-500 dark:text-slate-400">DNI 4•• ••• 821</p>
                    </div>
                </div>

                <dl className="mt-5 divide-y divide-slate-100 border-t border-slate-100 dark:divide-slate-800 dark:border-slate-800">
                    {SAMPLE_FIELDS.map((field, index) => (
                        <div key={field.label} className="grid grid-cols-[1.4rem_1fr] gap-3 py-2.5">
                            <dt className="pt-0.5 font-mono text-[10px] text-slate-400 dark:text-slate-500" aria-hidden="true">
                                {String(index + 1).padStart(2, '0')}
                            </dt>
                            <dd className="min-w-0">
                                <p className="text-[10px] leading-tight text-slate-500 dark:text-slate-400">{field.label}</p>
                                <p className="mt-0.5 truncate text-[13px] font-medium leading-snug text-slate-900 dark:text-slate-100">{field.value}</p>
                            </dd>
                        </div>
                    ))}
                </dl>

                <div className="mt-3 flex items-center justify-between gap-3 border-t border-slate-100 pt-3 dark:border-slate-800">
                    <span className="flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                        <span className="material-icons-round text-[13px]" aria-hidden="true">verified_user</span>
                        Verificado con RENIEC
                    </span>
                    <span className="text-[11px] text-slate-400 dark:text-slate-500">Datos de demostración</span>
                </div>
            </div>
        </aside>
    );
}
