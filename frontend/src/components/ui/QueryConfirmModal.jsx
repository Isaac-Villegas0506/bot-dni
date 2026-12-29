import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { AnimatePresence, motion } from 'framer-motion';
import { formatCreditCost, useCreditCosts } from '../../hooks/useCredits';
import { useViewportTeclado } from '../../hooks/useViewportTeclado';

/**
 * Modal único de consulta y confirmación (Info DNI).
 *
 * Sustituye a SearchInputModal y lo usan todas las pantallas que piden datos
 * antes de ejecutar una consulta o generar un documento. Muestra el nombre y
 * la descripción de la opción, el precio real leído de `/api/credits/costs`
 * (o "Gratis"), los campos, un resumen en vivo con lo que se va a consultar y
 * los botones Cancelar / Continuar.
 *
 * Props
 * -----
 * isOpen, onClose, onSubmit
 * loading    boolean — consulta en curso (deshabilita todo y muestra spinner)
 * option     { id, title, icon, color, logo, desc, placeholder, credits }
 * fields     Array de campos controlados. `undefined` usa un único campo de
 *            documento; `[]` no muestra campos (p. ej. selector de Home).
 *            { key, label, placeholder, maxLength, inputMode, numeric,
 *              uppercase, mask, autoSearch, value, onChange, type, options }
 * cost       number opcional. Si se omite se resuelve con useCreditCosts a
 *            partir de option.id (los alias y las gratuitas están cubiertos).
 * extraSummary Array [{ label, value }] para añadir datos al resumen.
 * extra      Contenido extra bajo los campos (p. ej. lista de medicamentos).
 * hint       Nota opcional bajo los campos.
 * error      string | { title, message } — error de la consulta a mostrar.
 * submitLabel / submitIcon / loadingLabel
 * maxWidth   Clase Tailwind de ancho máximo.
 * zIndex
 * autoSearch Se dispara el submit al completarse un campo con autoSearch
 *            (se conserva la búsqueda automática existente).
 */
export default function QueryConfirmModal({
  isOpen,
  onClose,
  onSubmit,
  loading = false,
  option,
  fields,
  cost,
  submitLabel = 'Continuar',
  submitIcon = 'arrow_forward',
  loadingLabel = 'Procesando…',
  hint,
  extra,
  extraSummary,
  error,
  maxWidth = 'max-w-md',
  zIndex = 100,
}) {
  const baseId = useId();
  const titleId = `${baseId}-title`;
  const descId = `${baseId}-desc`;
  const errorId = `${baseId}-error`;
  const primerCampo = useRef(null);
  const panelRef = useRef(null);
  const autoEnviadoRef = useRef('');
  const submitRef = useRef(onSubmit);
  const closeRef = useRef(onClose);
  const lastFocusedRef = useRef(null);
  const [errors, setErrors] = useState({});
  const { getCost } = useCreditCosts();
  const contenedorRef = useViewportTeclado(isOpen);

  // Un solo campo por defecto: el caso más común (DNI o placa). Un array
  // vacío significa "sin campos" (selector de tipo de consulta de Home).
  const listaCampos = useMemo(
    () => (Array.isArray(fields)
      ? fields
      : [{
          key: 'value',
          label: 'Documento',
          placeholder: option?.placeholder || '',
          autoSearch: (v) => v.length === 8,
        }]),
    [fields, option?.placeholder],
  );

  useEffect(() => {
    submitRef.current = onSubmit;
    closeRef.current = onClose;
  }, [onSubmit, onClose]);

  // Al cerrar se limpian los errores para que la próxima apertura sea limpia.
  useEffect(() => {
    if (!isOpen) setErrors({});
  }, [isOpen]);

  // Precio real: prop explícita o tarifa de la API para la opción. Las
  // gratuitas devuelven 0 y se muestran como "Gratis".
  const resolvedCost = useMemo(() => {
    if (cost !== undefined && cost !== null) return cost;
    return getCost(option?.id, option?.credits ?? 1);
  }, [cost, getCost, option?.id, option?.credits]);
  const numericCost = Number(resolvedCost);
  const costValido = Number.isFinite(numericCost) ? numericCost : 0;
  const priceText = formatCreditCost(costValido);

  const errorInfo = !error
    ? null
    : typeof error === 'string'
      ? { title: '', message: error }
      : { title: error.title || '', message: error.message || '' };

  // Foco inicial, bloqueo del scroll de fondo y devolución del foco al cerrar.
  useEffect(() => {
    if (!isOpen) return undefined;
    lastFocusedRef.current = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    const t = setTimeout(() => {
      const objetivo = primerCampo.current
        || panelRef.current?.querySelector(
          'input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled])',
        )
        || panelRef.current?.querySelector('button[type="submit"]:not([disabled])')
        || panelRef.current?.querySelector('button:not([disabled])');
      objetivo?.focus();
    }, 60);
    document.body.style.overflow = 'hidden';
    return () => {
      clearTimeout(t);
      document.body.style.overflow = previousOverflow;
      lastFocusedRef.current?.focus?.();
    };
  }, [isOpen]);

  // Escape se escucha en window para que funcione aunque el foco se haya
  // movido fuera del panel. Mientras la consulta está en curso no se cierra.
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

  // Búsqueda automática: se dispara una sola vez cuando el campo declara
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

  const filasResumen = useMemo(() => {
    const filas = [];
    listaCampos.forEach((campo, i) => {
      const valor = String(campo.value ?? '').trim();
      if (!valor) return;
      let mostrado = valor;
      if (campo.type === 'select' && Array.isArray(campo.options)) {
        const encontrado = campo.options.find((item) => String(item.value) === String(valor));
        mostrado = encontrado?.label ?? valor;
      }
      filas.push({ label: campo.label || campo.key || `Campo ${i + 1}`, value: mostrado });
    });
    (extraSummary || []).forEach((fila) => {
      if (fila && fila.value !== undefined && fila.value !== null && String(fila.value) !== '') {
        filas.push(fila);
      }
    });
    return filas;
  }, [extraSummary, listaCampos, option?.title]);

  // El resumen solo aporta cuando hay varios campos o información extra; en
  // una consulta de un único DNI el propio campo ya es el resumen.
  const mostrarResumen = filasResumen.length > 1
    || (Array.isArray(extraSummary) && extraSummary.length > 0);

  // Validación visible: el botón es type="button"/submit controlado para no
  // cerrar el modal sin avisar cuando falta un dato o está incompleto.
  const validar = () => {
    if (loading) return {};
    const siguientes = {};
    listaCampos.forEach((campo, i) => {
      const key = campo.key || `field-${i}`;
      const valor = String(campo.value ?? '').trim();
      const etiqueta = campo.label || campo.key || 'dato';
      if (!valor) {
        siguientes[key] = `Completa el campo «${etiqueta}» para continuar.`;
        return;
      }
      const exigeLongitud = typeof campo.autoSearch === 'function'
        || (campo.numeric && [6, 8, 11].includes(campo.maxLength))
        || (campo.uppercase && campo.maxLength === 6);
      if (exigeLongitud && campo.maxLength && valor.length !== campo.maxLength) {
        siguientes[key] = `El campo «${etiqueta}» debe tener ${campo.maxLength} ${campo.numeric ? 'números' : 'caracteres'}. Ahora tiene ${valor.length}.`;
      }
    });
    return siguientes;
  };

  const handleSubmit = () => {
    if (loading) return;
    const siguientes = validar();
    setErrors(siguientes);
    if (Object.keys(siguientes).length) {
      const primeraKey = Object.keys(siguientes)[0];
      const control = panelRef.current?.querySelector(`#${CSS.escape(`${baseId}-${primeraKey}`)}`);
      control?.focus?.();
      return;
    }
    onSubmit?.();
  };

  const cerrar = () => {
    if (loading) return;
    setErrors({});
    onClose?.();
  };

  const onPanelKeyDown = (event) => {
    if (event.key !== 'Tab') return;
    const focusables = [...(panelRef.current?.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ) || [])].filter((el) => el.offsetParent !== null || el === document.activeElement);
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

  if (!option) return null;

  const contenido = (
    <AnimatePresence>
      {isOpen && (
        <div className="fixed inset-0" style={{ zIndex }}>
          {/* Capa de fondo independiente: el desenfoque no depende del scroll
              del panel y el clic fuera sigue cerrando (salvo si está cargando). */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.16 }}
            className="absolute inset-0 bg-slate-950/60 backdrop-blur-md"
            onClick={cerrar}
            aria-hidden="true"
          />

          <div
            ref={contenedorRef}
            data-lenis-prevent
            data-modal-host
            className="absolute inset-x-0 flex items-center justify-center overflow-y-auto overscroll-contain px-4 py-4 sm:px-6"
            style={{
              top: 'var(--vv-top, 0px)',
              height: 'var(--vvh, 100dvh)',
              maxHeight: 'var(--vvh, 100dvh)',
              paddingTop: 'max(1rem, var(--safe-top))',
              paddingBottom: 'max(1rem, var(--safe-bottom))',
            }}
            onKeyDown={onPanelKeyDown}
            onClick={(event) => {
              if (event.target === event.currentTarget) cerrar();
            }}
          >
            <motion.div
              ref={panelRef}
              role="dialog"
              aria-modal="true"
              aria-labelledby={titleId}
              aria-describedby={descId}
              aria-busy={loading || undefined}
              data-lenis-prevent
              data-modal-panel
              initial={{ scale: 0.96, opacity: 0, y: 8 }}
              animate={{ scale: 1, opacity: 1, y: 0 }}
              exit={{ scale: 0.96, opacity: 0, y: 8 }}
              transition={{ duration: 0.16, ease: 'easeOut' }}
              className={`relative my-auto flex w-full ${maxWidth} max-h-[calc(var(--vvh,100dvh)-var(--safe-top)-var(--safe-bottom)-2rem)] flex-col overflow-hidden rounded-3xl border border-white/70 bg-white shadow-[0_24px_70px_-20px_rgba(15,23,42,0.45)] sm:max-w-[440px] dark:border-slate-700/80 dark:bg-slate-900 dark:shadow-[0_24px_70px_-20px_rgba(0,0,0,0.8)]`}
            >
              {/* Cabecera compacta: icono, nombre, descripción y precio real. */}
              <div className="flex shrink-0 items-start gap-3 px-5 pb-4 pt-5 sm:px-6 sm:pt-6">
                <div className={`flex size-11 shrink-0 items-center justify-center overflow-hidden rounded-2xl ${option.logo ? 'border border-slate-200 bg-white p-1 dark:border-slate-700 dark:bg-slate-900' : `text-white shadow-sm ${option.color || 'bg-slate-900'}`}`}>
                  {option.logo ? (
                    <img src={option.logo} alt="" className="size-full object-contain" />
                  ) : (
                    <span className="material-icons-round text-[21px]" aria-hidden="true">{option.icon || 'search'}</span>
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <h3 id={titleId} className="pr-7 text-balance text-base font-semibold leading-tight tracking-[-0.01em] text-slate-900 dark:text-white">
                    {option.title}
                  </h3>
                  <p id={descId} className="mt-1 text-pretty text-[12.5px] leading-relaxed text-slate-500 dark:text-slate-400">
                    {option.desc || 'Completa los datos para consultar'}
                  </p>
                  <div className="mt-2.5 flex flex-wrap items-center gap-2">
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${costValido === 0
                        ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300'
                        : 'border-blue-100 bg-blue-50 text-blue-700 dark:border-blue-900/60 dark:bg-blue-950/40 dark:text-blue-300'}`}
                      aria-label={`Costo de la consulta: ${priceText}`}
                    >
                      <span className="material-icons-round text-[14px] opacity-70" aria-hidden="true">toll</span>
                      <span>{priceText}</span>
                      {costValido > 0 && (
                        <span className="font-normal opacity-70">· por consulta</span>
                      )}
                    </span>
                    {costValido === 0 && (
                      <span className="text-[11px] text-slate-400 dark:text-slate-500">No consume créditos</span>
                    )}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={cerrar}
                  disabled={loading}
                  aria-label="Cerrar"
                  className="absolute right-3.5 top-3.5 flex size-9 shrink-0 items-center justify-center rounded-full text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700 focus-ring disabled:cursor-not-allowed disabled:opacity-40 dark:hover:bg-slate-800 dark:hover:text-slate-100 sm:right-4 sm:top-4"
                >
                  <span className="material-icons-round text-[19px]" aria-hidden="true">close</span>
                </button>
              </div>

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleSubmit();
                }}
                className="flex min-h-0 flex-1 flex-col"
              >
                {/* Solo el cuerpo hace scroll; cabecera y botones no se mueven. */}
                <div className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain px-5 pb-4 sm:px-6">
                  {listaCampos.length > 0 && (
                    <div className="space-y-3">
                      {listaCampos.map((campo, i) => {
                        const key = campo.key || `field-${i}`;
                        return (
                          <label key={key} className="block">
                            <span className="mb-1.5 block text-[11px] font-semibold uppercase tracking-[0.07em] text-slate-500 dark:text-slate-400">
                              {campo.label}
                            </span>
                            <CampoControl
                              campo={campo}
                              fieldId={`${baseId}-${key}`}
                              inputRef={i === 0 ? primerCampo : undefined}
                              onSubmit={handleSubmit}
                              disabled={loading}
                              error={errors[key]}
                              onClear={() => setErrors((prev) => {
                                if (!prev[key]) return prev;
                                const next = { ...prev };
                                delete next[key];
                                return next;
                              })}
                            />
                          </label>
                        );
                      })}
                    </div>
                  )}

                  {extra}

                  {hint && (
                    <p className="flex items-start gap-1.5 text-[11.5px] leading-relaxed text-slate-500 dark:text-slate-400">
                      <span className="material-icons-round mt-[1px] shrink-0 text-[14px] text-slate-400" aria-hidden="true">info</span>
                      <span>{hint}</span>
                    </p>
                  )}

                  {errorInfo && (
                    <div
                      id={errorId}
                      role="alert"
                      className="flex items-start gap-2 rounded-2xl border border-red-200 bg-red-50 px-3 py-2.5 text-[12px] text-red-700 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-300"
                    >
                      <span className="material-icons-round shrink-0 text-[16px]" aria-hidden="true">error_outline</span>
                      <div className="min-w-0">
                        {errorInfo.title && <p className="font-semibold">{errorInfo.title}</p>}
                        {errorInfo.message && <p className="leading-relaxed">{errorInfo.message}</p>}
                      </div>
                    </div>
                  )}

                  {/* Resumen solo cuando hay varios datos que confirmar. */}
                  {mostrarResumen && (
                    <section
                      aria-label="Resumen de la consulta"
                      className="rounded-2xl border border-slate-200/80 bg-slate-50/80 px-4 py-3 dark:border-slate-700/80 dark:bg-slate-800/40"
                    >
                      <dl className="space-y-1.5 text-[12px]">
                        {filasResumen.map((fila, i) => (
                          <div key={`${fila.label}-${i}`} className="flex items-start justify-between gap-3">
                            <dt className="shrink-0 text-slate-500 dark:text-slate-400">{fila.label}</dt>
                            <dd className="min-w-0 break-words text-right font-medium text-slate-900 dark:text-white">
                              {fila.value}
                            </dd>
                          </div>
                        ))}
                        <div className={`flex items-center justify-between gap-3 pt-1.5 ${filasResumen.length ? 'border-t border-slate-200/80 dark:border-slate-700/80' : ''}`}>
                          <dt className="shrink-0 text-slate-500 dark:text-slate-400">Costo de la consulta</dt>
                          <dd className="min-w-0 text-right text-[13px] font-semibold text-slate-900 dark:text-white">
                            {priceText}
                          </dd>
                        </div>
                      </dl>
                    </section>
                  )}
                </div>

                <div className="shrink-0 border-t border-slate-100 bg-slate-50/70 px-5 py-4 sm:px-6 dark:border-slate-800 dark:bg-slate-900/70">
                  {loading && (
                    <p role="status" aria-live="polite" className="mb-2.5 flex items-center gap-2 text-[12px] font-medium text-slate-600 dark:text-slate-300">
                      <span className="block size-3.5 animate-spin rounded-full border-2 border-slate-300 border-t-slate-700 dark:border-slate-600 dark:border-t-slate-200" aria-hidden="true" />
                      {loadingLabel}
                    </p>
                  )}
                  <div className="grid grid-cols-2 gap-2.5">
                    <button
                      type="button"
                      onClick={cerrar}
                      disabled={loading}
                      className="min-h-11 rounded-2xl border border-slate-200 bg-white px-4 text-[13.5px] font-medium text-slate-600 transition-colors hover:bg-slate-50 focus-ring disabled:cursor-not-allowed disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
                    >
                      Cancelar
                    </button>
                    <button
                      type="submit"
                      disabled={loading}
                      className="flex min-h-11 items-center justify-center gap-1.5 rounded-2xl bg-slate-900 px-4 text-[13.5px] font-semibold text-white shadow-sm transition-colors hover:bg-slate-700 focus-ring disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
                    >
                      {loading ? (
                        <>
                          <span className="block size-4 animate-spin rounded-full border-2 border-white/30 border-t-white dark:border-slate-300/40 dark:border-t-slate-700" aria-hidden="true" />
                          {loadingLabel}
                        </>
                      ) : (
                        <>
                          {submitLabel}
                          <span className="material-icons-round text-[17px]" aria-hidden="true">{submitIcon}</span>
                        </>
                      )}
                    </button>
                  </div>
                </div>
              </form>
            </motion.div>
          </div>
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
function CampoControl({
  campo,
  fieldId,
  inputRef,
  onSubmit,
  disabled = false,
  error,
  onClear,
}) {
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

  const errorId = `${fieldId}-error`;

  if (campo.type === 'select') {
    return (
      <>
        <select
          id={fieldId}
          ref={inputRef}
          value={value}
          disabled={disabled}
          onChange={(e) => { onClear?.(); onChange?.(e.target.value); }}
          aria-required="true"
          aria-invalid={error ? 'true' : undefined}
          aria-describedby={error ? errorId : undefined}
          className="h-12 w-full rounded-2xl border-0 bg-slate-50 px-4 text-[14px] font-medium text-slate-900 outline-none ring-1 ring-slate-200 transition-colors focus:ring-2 focus:ring-slate-900 disabled:opacity-60 dark:bg-slate-800 dark:text-white dark:ring-slate-700 dark:focus:ring-white/70"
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
        id={fieldId}
        ref={inputRef}
        type="text"
        value={value}
        disabled={disabled}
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
        className={`h-12 w-full rounded-2xl border-0 bg-slate-50 px-4 text-slate-900 outline-none ring-1 ring-slate-200 transition-colors placeholder:font-normal placeholder:text-slate-400 focus:ring-2 focus:ring-slate-900 disabled:opacity-60 dark:bg-slate-800 dark:text-white dark:ring-slate-700 dark:placeholder:text-slate-500 dark:focus:ring-white/70 ${numeric || mask ? 'text-center font-mono text-[19px] font-semibold tracking-[0.14em] tabular-nums' : 'text-[15px] font-medium'}`}
      />
      {error && (
        <p id={errorId} role="alert" className="mt-1.5 text-xs font-medium text-red-600 dark:text-red-400">{error}</p>
      )}
    </>
  );
}
