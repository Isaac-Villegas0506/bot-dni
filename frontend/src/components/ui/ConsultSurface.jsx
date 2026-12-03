// ─── Primitivas de superficie compartidas por las páginas de servicio ────────
// Todas usan los tokens de index.css: una sola rampa neutra, un solo acento.

export function OptionCard({
 option,
 onSelect,
 onHelp,
 creditsLabel,
 actionLabel = 'Consultar',
 badge,
}) {
 // La tarjeta es una superficie, no un botón: el control que cubre toda
 // el área es un botón hermano. Así el botón de ayuda no queda anidado
 // dentro de otro control interactivo.
 return (
 <article className="group relative flex min-h-[148px] flex-col justify-between rounded-xl border border-slate-200 bg-white p-4 text-left transition-[border-color,background-color] duration-150 hover:border-slate-300 hover:bg-slate-50/80 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-slate-700 dark:hover:bg-slate-800/60">
 <div className="flex items-start justify-between gap-2">
 <div className={`flex size-10 shrink-0 items-center justify-center rounded-lg ${option.logo ? 'border border-slate-200 bg-white p-1 dark:border-slate-700' : 'bg-slate-800 text-white dark:bg-slate-700'}`}>
 {option.logo ? (
 <img src={option.logo} alt={`Logo de ${option.title}`} className="size-full object-contain" />
 ) : (
 <span className="material-icons-round text-[20px]" aria-hidden="true">{option.icon}</span>
 )}
 </div>
 <div className="flex items-center gap-1">
 {(badge || option.isNew) && (
 <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium leading-4 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300">
 {badge || 'Nuevo'}
 </span>
 )}
 {onHelp && (
 <button
 type="button"
 onClick={(event) => { event.stopPropagation(); onHelp(event, option); }}
 className="relative z-20 -mr-1 flex size-7 items-center justify-center rounded-md text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-700 dark:hover:text-slate-200 focus-ring"
 aria-label={`Información sobre ${option.title}`}
 >
 <span className="material-icons-round text-[16px]" aria-hidden="true">help_outline</span>
 </button>
 )}
 </div>
 </div>

 <div className="mt-3 min-w-0">
 <h2 className="break-words text-[15px] font-medium leading-snug text-slate-900 dark:text-white">{option.title}</h2>
 {option.desc && (
 <p className="mt-1 line-clamp-2 break-words text-[13px] leading-relaxed text-slate-500 dark:text-slate-400">{option.desc}</p>
 )}
 </div>

 <div className="mt-3 flex items-center justify-between gap-2 border-t border-slate-100 pt-2.5 text-[13px] dark:border-slate-800">
 <span className="min-w-0 truncate font-medium text-slate-900 dark:text-slate-200">{creditsLabel}</span>
 <span className="flex shrink-0 items-center gap-0.5 text-slate-500 transition-colors group-hover:text-slate-900 dark:text-slate-400 dark:group-hover:text-white">
 <span className="text-[12px]">{actionLabel}</span>
 <span className="material-icons-round text-[14px] transition-transform duration-150 group-hover:translate-x-0.5" aria-hidden="true">chevron_right</span>
 </span>
 </div>

 <button
 type="button"
 onClick={() => onSelect(option)}
 aria-label={`${actionLabel}: ${option.title}. ${creditsLabel}`}
 className="absolute inset-0 z-10 cursor-pointer rounded-xl focus-ring"
 />
 </article>
 );
}

export function ResultPanel({ children, className = '' }) {
    return (
        <div className={`rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900 ${className}`}>
            {children}
        </div>
    );
}

export function BackButton({ onClick, label = 'Regresar', className = '' }) {
    return (
        <button
            type="button"
            onClick={onClick}
            className={`flex min-h-9 items-center gap-1.5 rounded-lg pl-1.5 pr-2.5 text-[13px] text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white focus-ring ${className}`}
        >
            <span className="material-icons-round text-[18px]" aria-hidden="true">arrow_back</span>
            {label && <span>{label}</span>}
        </button>
    );
}

export function ResultActionButton({ children, onClick, disabled = false, variant = 'primary', className = '' }) {
    const variants = {
        primary: 'bg-slate-900 text-white hover:bg-slate-700 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200',
        dark: 'bg-slate-900 text-white hover:bg-slate-700 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200',
        secondary: 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-transparent dark:text-slate-200 dark:hover:bg-slate-800/60',
        danger: 'bg-red-600 text-white hover:bg-red-700',
    };

    return (
        <button
            type="button"
            onClick={onClick}
            disabled={disabled}
            className={`flex min-h-10 w-full items-center justify-center gap-2 rounded-xl px-4 text-[14px] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${variants[variant] || variants.primary} focus-ring ${className}`}
        >
            {children}
        </button>
    );
}

// Un registro se lee como una ficha: etiqueta a la izquierda, valor a la
// derecha, con filete entre filas. Sin cajas por campo.
export function FieldList({ items, onCopy }) {
    return (
        <dl className="w-full divide-y divide-slate-100 dark:divide-slate-800">
            {items.map((item, idx) => (
                <div key={`${item.label}-${idx}`} className="grid grid-cols-[minmax(5.5rem,8.5rem)_1fr] items-start gap-4 py-2.5 text-[13px]">
                    <dt className="break-words text-slate-500 dark:text-slate-400">{item.label}</dt>
                    <dd className="group flex min-w-0 items-start gap-1.5 font-medium text-slate-900 dark:text-white">
                        <span className="min-w-0 break-words">{item.value || '—'}</span>
                        {onCopy && item.copyValue && (
                            <button
                                type="button"
                                onClick={() => onCopy(item.copyValue)}
                                className="flex size-6 shrink-0 items-center justify-center rounded text-slate-400 opacity-0 transition-opacity hover:text-slate-700 focus-visible:opacity-100 group-hover:opacity-100 dark:hover:text-slate-200 focus-ring"
                                aria-label={`Copiar ${item.label}`}
                            >
                                <span className="material-icons-round text-[14px]" aria-hidden="true">content_copy</span>
                            </button>
                        )}
                    </dd>
                </div>
            ))}
        </dl>
    );
}

// Composición de escritorio para resultados. En móvil renderiza exactamente
// el mismo flujo vertical de siempre; desde lg añade una columna lateral
// pegajosa con resumen y acciones. La barra móvil de acciones permanece en
// el componente del servicio.
export function ResultDesktopLayout({ children, aside, result, onBack, className = '' }) {
  const identifier = result?.queryTarget || result?.dni || result?.numero || result?.placa || result?.documento || '';
  const docsCount = Array.isArray(result?.archivos) ? result.archivos.length : 0;
  const registros = ['familiares', 'resultados', 'registros', 'denuncias', 'contratos', 'numeros', 'lineas', 'documentos']
    .reduce((total, key) => total + (Array.isArray(result?.[key]) ? result[key].length : 0), 0);
  const asideContent = aside ?? (onBack ? (
    <div className="space-y-3">
      <ResultAsideCard title="Resumen de la consulta" icon="fact_check">
        {identifier && <ResultAsideRow label="Documento" value={identifier} mono />}
        {docsCount > 0 && <ResultAsideRow label="Documentos" value={docsCount} />}
        {registros > 0 && <ResultAsideRow label="Registros" value={registros} />}
        <ResultAsideRow label="Estado" value="Listo" />
      </ResultAsideCard>
      <ResultActionButton variant="secondary" onClick={onBack}>
        <span className="material-icons-round text-[18px]" aria-hidden="true">refresh</span>
        Nueva consulta
      </ResultActionButton>
    </div>
  ) : null);

  return (
    <div className={`mx-auto grid w-full max-w-3xl grid-cols-1 gap-0 lg:max-w-6xl lg:grid-cols-[minmax(0,1fr)_19rem] lg:items-start lg:gap-6 ${className}`}>
      <div className="min-w-0">{children}</div>
      {asideContent && (
        <aside className="mt-4 hidden min-w-0 lg:sticky lg:top-24 lg:mt-0 lg:block" aria-label="Resumen y acciones de la consulta">
          {asideContent}
        </aside>
      )}
    </div>
  );
}

export function ResultAsideCard({ title = 'Resumen', icon = 'summarize', children, className = '' }) {
  return (
    <section className={`rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 ${className}`}>
      <div className="mb-3 flex items-center gap-2 border-b border-slate-100 pb-2.5 dark:border-slate-800">
        <span className="material-icons-round text-[17px] text-slate-400" aria-hidden="true">{icon}</span>
        <h2 className="text-[11px] font-bold uppercase tracking-[0.12em] text-slate-400 dark:text-slate-500">{title}</h2>
      </div>
      {children}
    </section>
  );
}

export function ResultAsideRow({ label, value, mono = false }) {
  return (
    <div className="flex items-start justify-between gap-3 py-1.5 text-[12px]">
      <span className="shrink-0 text-slate-500 dark:text-slate-400">{label}</span>
      <span className={`min-w-0 break-words text-right font-semibold text-slate-900 dark:text-white ${mono ? 'font-mono tabular-nums' : ''}`}>
        {value || '—'}
      </span>
    </div>
  );
}
