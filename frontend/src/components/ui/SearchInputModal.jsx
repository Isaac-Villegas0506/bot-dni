import QueryConfirmModal from './QueryConfirmModal';

/**
 * Compatibilidad: TODAS las consultas usan ahora `QueryConfirmModal`.
 *
 * Antes cada pantalla montaba su propio modal (`SearchInputModal`) con
 * diferencias de diseño. Ahora este archivo es solo un envoltorio fino: la
 * interfaz, el precio real (leído de `/api/credits/costs`), el resumen y los
 * botones Cancelar/Continuar viven en `QueryConfirmModal`.
 *
 * Se conserva la API de props histórica (`isOpen`, `onClose`, `onSubmit`,
 * `loading`, `option`, `fields`, `submitLabel`, `submitIcon`, `hint`, `extra`,
 * `maxWidth`, `zIndex`) para no tocar las 15 pantallas que lo importan.
 *
 * Nota: `fields` vacío/ausente mantiene el comportamiento anterior (un único
 * campo de documento), por eso se normaliza a `undefined`.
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
  const listaCampos = Array.isArray(fields) && fields.length > 0 ? fields : undefined;

  return (
    <QueryConfirmModal
      isOpen={isOpen}
      onClose={onClose}
      onSubmit={onSubmit}
      loading={loading}
      option={option}
      fields={listaCampos}
      submitLabel={submitLabel}
      submitIcon={submitIcon}
      hint={hint}
      extra={extra}
      maxWidth={maxWidth}
      zIndex={zIndex}
    />
  );
}
