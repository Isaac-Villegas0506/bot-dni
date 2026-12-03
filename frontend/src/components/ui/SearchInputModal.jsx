import { useEffect, useRef, useState } from 'react';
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
 * isOpen boolean
 * onClose function
 * onSubmit function — se llama con el valor o con el objeto de campos
 * loading boolean — deshabilita los botones mientras consulta
 * option {title, icon, color, placeholder, desc} de la tarjeta pulsada
 * fields Array de campos. Por defecto uno solo.
 *   { key, label, placeholder, maxLength, inputMode, numeric,
 *     uppercase, mask, autoSearch }
 * submitLabel Texto del botón principal ("Buscar" por defecto)
 * autoSearch Se dispara el submit al completarse un campo con autoSearch
 *   (una función que recibe el valor y devuelve true/false).
 *   Si es null, nunca se busca automáticamente: solo con el botón.
 * hint Nota opcional bajo los campos.
 * zIndex Para casos donde hay algo encima (por defecto 100).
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
  const panelRef = useRef(null);
  const autoEnviadoRef = useRef('');
  const submitRef = useRef(onSubmit);
const [errors, setErrors] = useState({});
  const closeRef = useRef(onClose);
  const lastFocusedRef = useRef(null);

  // Un solo campo por defecto: el caso más común (DNI o placa).
  const listaCampos = fields?.length
    ? fields
    : [{ key: 'value', label: 'Documento', placeholder: option?.placeholder || '', autoSearch: (v) => v.length === 8 }];

  useEffect(() => {
    submitRef.current = onSubmit;
  }, [onSubmit]);


  useEffect(() => {
    closeRef.current = onClose;
  }, [onClose]);

  // Foco inicial, bloqueo del scroll de fondo y devolución del foco al cerrar.
  useEffect(() => {
    if (!isOpen) return undefined;
    lastFocusedRef.current = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    const t = setTimeout(() => primerCampo.current?.focus(), 60);
    document.body.style.overflow = 'hidden';
    return () => {
      clearTimeout(t);
      document.body.style.overflow = previousOverflow;
      lastFocusedRef.current?.focus?.();
    };
  }, [isOpen]);

  // Escape se escucha en window para que funcione aunque el foco se haya
  // movido fuera del panel (p. ej. al pulsar una zona vacía).
  useEffect(() => {
    if (!isOpen) return undefined;
    const onKey = (event) => {
      if (event.key === 'Escape' && !loading) {
        event.preventDefault();
 setErrors({});
        closeRef.current?.();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isOpen, loading]);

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


// Validacion visible: el boton es type="button" para no cerrar el modal
// sin avisar cuando el DNI/placa esta incompleto.
const handleSubmit = () => {
if (loading) return;
const siguientes = {};
listaCampos.forEach((campo, i) => {
const key = campo.key || 'field-' + i;
const valor = String(campo.value ?? "").trim();
if (!valor) {
siguientes[key] = "Completa este campo.";
} else if (typeof campo.autoSearch === 'function' || (campo.numeric && [6, 8, 11].includes(campo.maxLength)) || (campo.uppercase && campo.maxLength === 6)) {
if (valor.length !== campo.maxLength) siguientes[key] = "Ingresa " + campo.maxLength + (campo.numeric ? " dígitos." : " caracteres.");
}
});
setErrors(siguientes);
if (Object.keys(siguientes).length) return;
onSubmit?.();
};
  const onPanelKeyDown = (event) => {
    if (event.key !== 'Tab') return;
    const focusables = [...(panelRef.current?.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    ) || [])].filter((el) => el.offsetParent !== null);
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (!panelRef.current?.contains(document.activeElement)) {
      event.preventDefault();
      first.focus();
      return;
    }
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };

  const contenido = (
    <AnimatePresence>
      {isOpen && (
        <div
          data-lenis-prevent
          className="fixed inset-0 flex items-center justify-center overflow-y-auto overscroll-contain bg-black/50 px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))] backdrop-blur-sm"
          style={{ zIndex }}
          onKeyDown={onPanelKeyDown}
        >
          {/* Fondo: cierra el modal */}
          <div className="absolute inset-0" onClick={() => { setErrors({}); onClose?.(); }} aria-hidden="true" />

          <motion.div
            ref={panelRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="search-modal-title"
            aria-describedby="search-modal-desc"
            data-lenis-prevent
            initial={{ scale: 0.94, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.94, opacity: 0 }}
            transition={{ duration: 0.16 }}
            className={`relative z-10 max-h-[calc(100dvh-2rem)] w-full ${maxWidth} overflow-y-auto overscroll-contain rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-700 dark:bg-slate-900`}
          >
            {/* Cabecera: icono de la tarjeta + título + cerrar */}
            <div className="mb-6 flex items-start gap-3">
              <div className={`flex size-10 shrink-0 items-center justify-center overflow-hidden rounded-lg ${option.logo ? 'border border-slate-200 bg-white p-1 dark:border-slate-700 dark:bg-slate-900' : `text-white ${option.color || 'bg-primary'}`}`}>
                {option.logo ? (
                  <img src={option.logo} alt="" className="size-full object-contain" />
                ) : (
                  <span className="material-icons-round text-[20px]" aria-hidden="true">{option.icon}</span>
                )}
              </div>
              <div className="min-w-0 flex-1">
                <h3 id="search-modal-title" className="text-[15px] font-bold leading-tight text-slate-900 dark:text-white">
                  {option.title}
                </h3>
                <p id="search-modal-desc" className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                  {option.desc || 'Completa los datos para consultar'}
                </p>
              </div>
              <button
                type="button"
                onClick={() => { setErrors({}); onClose?.(); }}
                aria-label="Cerrar"
                className="flex size-9 shrink-0 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600 focus-ring dark:hover:bg-slate-800 dark:hover:text-slate-200"
              >
                <span className="material-icons-round text-[20px]">close</span>
              </button>
            </div>

            {/* Campos */}
            <form
              onSubmit={(e) => {
 e.preventDefault();
 handleSubmit();
 }}
              className="space-y-3"
            >
              {listaCampos.map((campo, i) => (
                <label key={campo.key || i} className="block">
                  <span className="mb-1.5 block text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                    {campo.label}
                  </span>
                  <CampoControl
                    campo={campo}
                    inputRef={i === 0 ? primerCampo : undefined}
 onSubmit={handleSubmit}
 error={errors[campo.key || 'field-' + i]}
 onClear={() => setErrors((prev) => {
 const key = campo.key || 'field-' + i;
 if (!prev[key]) return prev;
 const next = { ...prev };
 delete next[key];
 return next;
 })}
                  />
                </label>
              ))}

              {extra}

              {hint && (
                <p className="text-[11px] leading-relaxed text-slate-400">{hint}</p>
              )}

              {/* Mismo par de acciones que Info Global */}
              <div className="flex flex-col-reverse gap-3 pt-1 sm:flex-row">
                <button
                  type="button"
                  onClick={() => { setErrors({}); onClose?.(); }}
                  disabled={loading}
                  className="min-h-10 flex-1 rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-medium text-slate-500 transition-colors hover:bg-slate-50 focus-ring disabled:opacity-50 dark:border-slate-700 dark:text-slate-400 dark:hover:bg-slate-800"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  onClick={handleSubmit}
                  disabled={loading}
                  className="flex min-h-10 flex-1 items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-bold text-white shadow-lg shadow-blue-500/30 transition-all hover:bg-blue-700 focus-ring active:scale-95 disabled:cursor-not-allowed disabled:bg-slate-300 disabled:text-slate-500 disabled:shadow-none dark:disabled:bg-slate-700 dark:disabled:text-slate-400"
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
 */
function CampoControl({ campo, inputRef, onSubmit, error, onClear }) {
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
 onClear?.();
 onChange?.(v);
 };

 const errorId = 'search-error-' + (campo.key || 'field');

 if (campo.type === 'select') {
 return (
 <>
 <select
 ref={inputRef}
 value={value}
 onChange={(e) => { onClear?.(); onChange?.(e.target.value); }}
 aria-required="true"
 aria-invalid={error ? 'true' : undefined}
 aria-describedby={error ? errorId : undefined}
 className="w-full rounded-xl border-none bg-slate-50 px-3 py-3 text-[13px] text-slate-900 outline-none ring-1 ring-slate-200 transition-colors focus:ring-2 focus:ring-blue-500 dark:bg-slate-800 dark:text-white dark:ring-slate-700"
 >
 {(campo.options || []).map((item) => (
 <option key={item.value} value={item.value}>{item.label}</option>
 ))}
 </select>
 {error && (
 <p id={errorId} role="alert" className="mt-1.5 text-xs font-medium text-red-600 dark:text-red-400">{error}</p>
 )}
 </>
 );
 }

 return (
 <>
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
 aria-required="true"
 aria-invalid={error ? 'true' : undefined}
 aria-describedby={error ? errorId : undefined}
 className={"w-full rounded-xl border-none bg-slate-50 px-3 py-3 text-[13px] text-slate-900 outline-none ring-1 ring-slate-200 transition-colors focus:ring-2 focus:ring-blue-500 dark:bg-slate-800 dark:text-white dark:ring-slate-700 " + (numeric || mask ? 'text-center font-mono text-lg font-bold tabular-nums' : 'text-sm font-semibold')}
 />
 {error && (
 <p id={errorId} role="alert" className="mt-1.5 text-xs font-medium text-red-600 dark:text-red-400">{error}</p>
 )}
 </>
 );
}
