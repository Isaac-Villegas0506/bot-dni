import { motion } from 'framer-motion';
import { useEffect, useRef } from 'react';
import { useSettings } from '../context/settingsContextValue';
import { useSlidingIndicator } from '../hooks/useMotion';

export default function SearchBar({ searchMode, setSearchMode, searchDni, searchName, loading, freeQuota }) {
    const { isFeatureEnabled } = useSettings();
    const autoSearchTriggered = useRef(false);
    // Destructure to keep effect deps stable (searchDni is a fresh object each parent render).
    const { value: dniValue, handleSubmit: handleDniSubmit } = searchDni;
    const tabsRef = useSlidingIndicator(searchMode);

    // Auto-search when DNI reaches 8 digits
    useEffect(() => {
        if (searchMode === 'dni' && dniValue?.length === 8 && !loading && !autoSearchTriggered.current) {
            autoSearchTriggered.current = true;
            handleDniSubmit(null);
        }
        // Reset the flag when DNI changes (so user can search again after clearing/modifying)
        if (dniValue?.length !== 8) {
            autoSearchTriggered.current = false;
        }
    }, [dniValue, searchMode, loading, handleDniSubmit]);

    // Ensure valid search mode if features are disabled
    useEffect(() => {
        if (searchMode === 'name' && !isFeatureEnabled('option_busqueda_nombres')) {
            setSearchMode('dni');
        }
        if (searchMode === 'dni' && searchDni.searchType === 'basic' && !isFeatureEnabled('option_dni_gratis')) {
            searchDni.setSearchType('premium');
        }
        if (searchMode === 'dni' && searchDni.searchType === 'premium' && !isFeatureEnabled('option_dni_premium')) {
            searchDni.setSearchType('basic');
        }
    }, [isFeatureEnabled, searchMode, searchDni, setSearchMode]);

    const handleSubmit = (e) => {
        if (e) e.preventDefault();
        if (loading) return;
        if (searchMode === 'dni') searchDni.handleSubmit(e);
        else searchName.handleSubmit(e);
    };

    const tabs = [
        { mode: 'dni', label: 'Por DNI' },
        { mode: 'name', label: 'Por nombre' },
    ].filter((tab) => {
        // Si Por Nombre está desactivado, no lo mostramos.
        if (tab.mode === 'name' && !isFeatureEnabled('option_busqueda_nombres')) return false;
        // Si ambos dni están desactivados, ocultamos Por DNI (raro, pero bueno)
        if (tab.mode === 'dni' && !isFeatureEnabled('option_dni_gratis') && !isFeatureEnabled('option_dni_premium')) return false;
        return true;
    });

  // Roving tabindex: las flechas mueven el foco entre las pestañas y activan el modo.
  const handleTabsKeyDown = (event) => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    const items = [...event.currentTarget.querySelectorAll('[role="tab"]')];
    const current = items.indexOf(document.activeElement);
    if (current < 0) return;
    event.preventDefault();
    let next = current;
    if (event.key === 'ArrowRight') next = (current + 1) % items.length;
    if (event.key === 'ArrowLeft') next = (current - 1 + items.length) % items.length;
    if (event.key === 'Home') next = 0;
    if (event.key === 'End') next = items.length - 1;
    setSearchMode(tabs[next].mode);
    items[next].focus();
  };

    return (
        <div className="flex w-full flex-col items-center lg:items-start">
            {/* Titular: una sola voz, tamaño moderado, sin efectos. */}
            <div className="flex flex-wrap items-center justify-center gap-2 lg:justify-start">
 <h1 className="text-balance text-center text-[clamp(1.9rem,5vw,2.75rem)] font-medium leading-[1.08] tracking-[-0.025em] text-slate-900 dark:text-white lg:text-left">
 Consulta de datos del DNI
 </h1>
 <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300">
 Gratis
 </span>
 </div>
            <p className="mt-3 max-w-md text-balance text-center text-[15px] leading-relaxed text-slate-500 dark:text-slate-400 lg:text-left">
                Verifica la identidad de una persona con su número de documento o por nombre completo.
  La búsqueda por DNI básica y la búsqueda por nombre son gratis; no necesitas cuenta.
            </p>
            {freeQuota?.enabled && !freeQuota?.exempt && Number(freeQuota.limit) > 0 && (
                <p className="mt-2 text-center text-[12px] leading-relaxed text-slate-500 dark:text-slate-400 lg:text-left" aria-live="polite">
                    {Number(freeQuota.remaining) > 0
                        ? `Te quedan ${freeQuota.remaining} de ${freeQuota.limit} búsquedas gratuitas${freeQuota.kind === 'anonymous' ? ' para hoy' : ' en este periodo'}.`
                        : 'No te quedan búsquedas gratuitas por ahora. Registra una cuenta gratis o espera la renovación.'}
                </p>
            )}

            <div className="mt-8 flex w-full max-w-xl flex-col items-center lg:items-stretch">
                {/* Selector de modo: el indicador se desliza entre opciones. */}
                {tabs.length > 1 && (
                    <div
                        ref={tabsRef}
                        role="tablist"
      onKeyDown={handleTabsKeyDown}
                        aria-label="Modo de búsqueda"
                        className="relative mb-6 flex w-full max-w-xs rounded-full bg-slate-100/80 p-1 dark:bg-slate-800/60 lg:self-start"
                    >
                        <span
                            data-indicator
                            aria-hidden="true"
                            className="pointer-events-none absolute inset-y-1 left-0 rounded-full bg-white shadow-[0_1px_2px_rgba(0,0,0,0.08)] dark:bg-slate-700"
                        />
                        {tabs.map(({ mode, label }) => {
                            const active = searchMode === mode;
                            return (
                                <button
                                    key={mode}
        id={`search-tab-${mode}`}
        aria-controls="search-panel"
        tabIndex={active ? 0 : -1}
                                    role="tab"
                                    data-active={active}
                                    aria-selected={active}
                                    onClick={() => setSearchMode(mode)}
                                    className={`relative z-10 flex min-h-9 flex-1 items-center justify-center rounded-full px-4 text-[13px] transition-colors duration-150 focus-ring ${active
                                        ? 'font-medium text-slate-900 dark:text-white'
                                        : 'font-normal text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200'}`}
                                >
                                    {label}
                                </button>
                            );
                        })}
                    </div>
                )}

                {/* Entrada principal y acción primaria en una sola pieza. */}
      <div id="search-panel" role="tabpanel" aria-labelledby={`search-tab-${searchMode}`} className="w-full">
                <form
                    onSubmit={handleSubmit}
                    className="group flex w-full items-center gap-1.5 rounded-2xl border border-slate-200 bg-white p-1.5 shadow-[0_1px_2px_rgba(0,0,0,0.04)] transition-[border-color,box-shadow] duration-150 focus-within:border-slate-400 dark:border-slate-700 dark:bg-slate-900 dark:focus-within:border-slate-500"
                >
                    <span className="material-icons-round ml-3 hidden shrink-0 text-[20px] text-slate-400 sm:block" aria-hidden="true">search</span>
                    {searchMode === 'dni' ? (
                        <input
                            className="field-input h-11 min-w-0 flex-1 rounded-xl bg-transparent px-2 text-[17px] tabular-nums tracking-[0.06em] text-slate-900 placeholder:tracking-normal placeholder:text-slate-400 focus:outline-none focus-visible:outline-none dark:text-white dark:placeholder:text-slate-500 sm:text-lg"
                            inputMode="numeric"
                            maxLength={8}
                            placeholder="Número de DNI"
                            aria-label="Número de DNI"
                            value={searchDni.value}
                            onChange={searchDni.onChange}
                            autoFocus
                        />
                    ) : (
                        <input
                            className="field-input h-11 min-w-0 flex-1 rounded-xl bg-transparent px-2 text-[17px] text-slate-900 placeholder:text-slate-400 focus:outline-none focus-visible:outline-none dark:text-white dark:placeholder:text-slate-500"
                            placeholder="Nombres y apellidos"
                            aria-label="Nombres y apellidos"
                            value={searchName.nombres}
                            onChange={(e) => searchName.setNombres(e.target.value.toUpperCase())}
                        />
                    )}

                    <button
                        type="submit"
                        disabled={loading}
                        className="flex h-11 shrink-0 items-center gap-1.5 rounded-xl bg-slate-900 px-4 text-[14px] font-medium text-white transition-colors duration-150 hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200 focus-ring"
                        aria-label="Buscar"
                    >
                        {loading ? (
                            <span className="block size-4 animate-spin rounded-full border-2 border-white/30 border-t-white dark:border-slate-300/40 dark:border-t-slate-700" />
                        ) : (
                            <>
                                <span className="hidden sm:inline">Buscar</span>
                                <span className="material-icons-round text-[18px]" aria-hidden="true">arrow_forward</span>
                            </>
                        )}
                    </button>
                </form>

                {/* Tipo de consulta (solo modo DNI) */}
                {searchMode === 'dni' && (
                    <motion.div
                        initial={{ opacity: 0, y: 4 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -4 }}
                        transition={{ duration: 0.15 }}
                        className="mx-auto mt-4 flex w-fit max-w-full gap-1 rounded-full border border-slate-200/70 bg-slate-100/80 p-1 shadow-[0_8px_20px_-16px_rgba(15,23,42,0.5)] dark:border-slate-700/60 dark:bg-slate-900/70 dark:shadow-[0_10px_28px_-20px_rgba(0,0,0,0.85)]"
                    >
                        {[
                            { value: 'basic', label: 'Datos básicos · Gratis', feature: 'option_dni_gratis' },
                            { value: 'premium', label: 'Datos premium · Con créditos', feature: 'option_dni_premium' },
                        ].filter((opt) => isFeatureEnabled(opt.feature)).map(({ value, label }) => {
                            const isActive = searchDni.searchType === value;
                            return (
                                <label
                                    key={value}
                                    className={`flex min-h-9 cursor-pointer select-none items-center gap-2 rounded-full px-3.5 text-[13px] transition-colors focus-within:ring-2 focus-within:ring-primary/25 ${isActive
                                        ? 'bg-white font-medium text-slate-900 shadow-[0_1px_2px_rgba(0,0,0,0.06)] dark:bg-slate-700 dark:text-white'
                                        : 'font-normal text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200'}`}
                                >
                                    <input
                                        type="radio"
                                        name="searchType"
                                        value={value}
                                        checked={isActive}
                                        onChange={() => searchDni.setSearchType(value)}
                                        className="sr-only"
                                    />
                                    <span
                                        aria-hidden="true"
                                        className={`size-1.5 rounded-full transition-colors ${isActive ? 'bg-primary dark:bg-primary-dark' : 'bg-slate-300 dark:bg-slate-600'}`}
                                    />
                                    {label}
                                </label>
                            );
                        })}
                    </motion.div>
                )}
      </div>
            </div>
        </div>
    );
}
