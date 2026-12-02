import { useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { AnimatePresence, motion } from 'framer-motion';

/**
 * Modal de búsqueda compartido por todas las consultas.
 *
 * Antes cada pestaña (Delitos, Vehículos, Actas, SUNAT, Teléfonos, Fiscalía,
 * Certificados, Generador) tenía su propio modal con diferencias de diseño,
 * z-index y botones. Este es el único, configurable por props.
 *
 * Props
 * -----
 * isOpen        boolean
 * onClose       function
 * onSubmit      function — se llama con el valor o con el objeto de campos
 * loading       boolean — deshabilita los botones mientras consulta
 * option        {title, icon, color, placeholder, desc} de la tarjeta pulsada
 * fields        Array de campos. Por defecto uno solo.
 *               { key, label, placeholder, maxLength, inputMode, numeric,
 *                 uppercase, mask, autoSearch }
 * submitLabel   Texto del botón principal ("Buscar" por defecto)
 * autoSearch    Se dispara el submit al completarse un campo con autoSearch
 *               (una función que recibe el valor y devuelve true/false).
 *               Si es null, nunca se busca automáticamente: solo con el botón.
 * hint          Nota opcional bajo los campos.
 * zIndex        Para casos donde hay algo encima (por defecto 100).
 */
export default function SearchInputModal({
    isOpen,
    onClose,
    onSubmit,
    loading = false,
    option,
    fields,
    submitLabel = 'Buscar',
    submitIcon = 'search',
    hint,
    extra,
    maxWidth = 'max-w-sm',
    zIndex = 100,
}) {
    const primerCampo = useRef(null);
    const autoEnviadoRef = useRef('');
    const submitRef = useRef(onSubmit);

    // Un solo campo por defecto: el caso más común (DNI o placa).
    const listaCampos = fields?.length
        ? fields
        : [{ key: 'value', label: 'Documento', placeholder: option?.placeholder || '', autoSearch: (v) => v.length === 8 }];

    // Foco en el primer campo al abrir.
    useEffect(() => {
        if (!isOpen) return;
        const t = setTimeout(() => primerCampo.current?.focus(), 60);
        return () => clearTimeout(t);
    }, [isOpen]);

    // El onSubmit del padre cambia de identidad en cada render; se guarda en
    // un ref para que la auto-búsqueda no se dispare dos veces por eso.
    useEffect(() => {
        submitRef.current = onSubmit;
    }, [onSubmit]);

    // Auto-búsqueda: se dispara una sola vez cuando el campo declara
    // autoSearch(valor) y el valor ya está completo (p. ej. DNI de 8 dígitos).
    const campoAuto = listaCampos.find((campo) => typeof campo.autoSearch === 'function');
    const valorAuto = campoAuto ? String(campoAuto.value ?? '') : '';
    const autoCompleto = Boolean(isOpen && !loading && campoAuto && valorAuto && campoAuto.autoSearch(valorAuto));

    useEffect(() => {
        if (!isOpen) {
            autoEnviadoRef.current = '';
            return undefined;
        }
        if (!autoCompleto || autoEnviadoRef.current === valorAuto) return undefined;
        const t = setTimeout(() => {
            if (autoEnviadoRef.current === valorAuto) return;
            autoEnviadoRef.current = valorAuto;
            submitRef.current?.();
        }, 250);
        return () => clearTimeout(t);
    }, [autoCompleto, isOpen, valorAuto]);

    if (!isOpen || !option) return null;

    const contenido = (
        <AnimatePresence>
            {isOpen && (
                <div
                    className="fixed inset-0 flex items-center justify-center bg-slate-950/60 px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))]"
                    style={{ zIndex }}
                    role="dialog"
                    aria-modal="true"
                    aria-labelledby="search-modal-title"
                    onKeyDown={(e) => { if (e.key === 'Escape') onClose(); }}
                >
                    {/* Fondo: cierra el modal */}
                    <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />

                    <motion.div
                        initial={{ scale: 0.94, opacity: 0 }}
                        animate={{ scale: 1, opacity: 1 }}
                        exit={{ scale: 0.94, opacity: 0 }}
                        transition={{ duration: 0.16 }}
                        className={`relative z-10 w-full ${maxWidth} max-h-[calc(100dvh-2rem)] overflow-y-auto overscroll-contain rounded-2xl border border-slate-200 bg-white p-6 shadow-none dark:border-slate-800 dark:bg-slate-900`}
                    >
                        {/* Cabecera: icono de la tarjeta + título + cerrar */}
                        <div className="mb-5 flex items-start gap-3">
                            <div className={`flex size-10 shrink-0 items-center justify-center overflow-hidden rounded-lg ${option.logo ? 'border border-slate-200 bg-white dark:bg-slate-900 p-1 dark:border-slate-700' : `text-white ${option.color || 'bg-primary'}`}`}>
                                {option.logo ? (
                                    <img src={option.logo} alt="" className="size-full object-contain" />
                                ) : (
                                    <span className="material-icons-round text-[20px]" aria-hidden="true">{option.icon}</span>
                                )}
                            </div>
                            <div className="min-w-0 flex-1">
                                <h3 id="search-modal-title" className="text-[15px] font-medium leading-tight text-slate-900 dark:text-white">
                                    {option.title}
                                </h3>
                                <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                                    {option.desc || 'Completa los datos para consultar'}
                                </p>
                            </div>
                            <button
                                type="button"
                                onClick={onClose}
                                aria-label="Cerrar"
                                className="flex size-9 shrink-0 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                            >
                                <span className="material-icons-round text-[20px]">close</span>
                            </button>
                        </div>

                        {/* Campos */}
                        <form
                            onSubmit={(e) => {
                                e.preventDefault();
                                onSubmit?.();
                            }}
                            className="space-y-3"
                        >
                            {listaCampos.map((campo, i) => (
                                <label key={campo.key || i} className="block">
                                    <span className="mb-1 block text-[11px] font-medium text-slate-500 dark:text-slate-400">
                                        {campo.label}
                                    </span>
                                    <CampoControl
                                        campo={campo}
                                        inputRef={i === 0 ? primerCampo : undefined}
                                        onSubmit={onSubmit}
                                    />
                                </label>
                            ))}

                            {extra}

                            {hint && (
                                <p className="text-[11px] leading-relaxed text-slate-400">{hint}</p>
                            )}

                            {/* Botones: mismo par en todos los modales */}
                            <div className="flex flex-col-reverse gap-2 pt-1 sm:flex-row">
                                <button
                                    type="button"
                                    onClick={onClose}
                                    disabled={loading}
                                    className="min-h-10 flex-1 rounded-lg border border-slate-200 px-4 text-[12px] font-medium text-slate-600 transition-colors hover:bg-slate-50 disabled:opacity-50 focus-ring dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                                >
                                    Cancelar
                                </button>
                                <button
                                    type="button"
                                    onClick={() => onSubmit?.()}
                                    disabled={loading}
                                    className="min-h-10 flex-1 rounded-lg bg-slate-900 px-4 text-[12px] font-medium text-white transition-colors hover:bg-slate-700 disabled:opacity-60 focus-ring dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
                                >
                                    <span className="material-icons-round text-[18px]" aria-hidden="true">{submitIcon}</span>
                                    {loading ? 'Consultando…' : submitLabel}
                                </button>
                            </div>
                        </form>
                    </motion.div>
                </div>
            )}
        </AnimatePresence>
    );

    return createPortal(contenido, document.body);
}

/**
 * Input de un campo. El estado vive en el padre (controlado) para que la
 * auto-búsqueda y las validaciones se manejen en un solo sitio.
 *
 * Se usa `defaultValue`-like a través de un input no controlado en apariencia
 * pero con el valor inyectado por el padre mediante `value` en `campo`.
 */
function CampoControl({ campo, inputRef, onSubmit }) {
    const {
        value = '',
        onChange,
        onKeyDown,
        placeholder,
        maxLength,
        numeric = false,
        uppercase = false,
        mask,
    } = campo;

    const manejar = (e) => {
        let v = e.target.value;
        if (mask) v = mask(v);
        else if (numeric) v = v.replace(/\D/g, '');
        else if (uppercase) v = v.toUpperCase();
        onChange?.(v);
    };

    if (campo.type === 'select') {
        return (
            <select
                ref={inputRef}
                value={value}
                onChange={(e) => onChange?.(e.target.value)}
                className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5 text-[13px] text-slate-900 outline-none transition-colors focus:border-slate-400 focus-ring dark:border-slate-700 dark:bg-slate-800 dark:text-white"
            >
                {(campo.options || []).map((item) => (
                    <option key={item.value} value={item.value}>{item.label}</option>
                ))}
            </select>
        );
    }

    return (
        <input
            ref={inputRef}
            type="text"
            value={value}
            onChange={manejar}
            onKeyDown={(e) => {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    onSubmit?.();
                    return;
                }
                onKeyDown?.(e);
            }}
            inputMode={campo.inputMode || (numeric ? 'numeric' : 'text')}
            maxLength={maxLength}
            placeholder={placeholder}
            autoComplete="off"
            className={`w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5 text-[13px] text-slate-900 outline-none transition-colors focus:border-slate-400 focus-ring dark:border-slate-700 dark:bg-slate-800 dark:text-white ${
                numeric || mask
                    ? 'text-center font-mono text-lg font-bold tabular-nums'
                    : 'text-sm font-semibold'
            }`}
        />
    );
}
