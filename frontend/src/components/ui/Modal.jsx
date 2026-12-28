import { useEffect, useRef } from 'react';
import { Dialog, DialogPanel } from '@headlessui/react';
import { Z_INDEX } from '../../lib/zIndex';

/**
 * Ajuste del modal al teclado del móvil.
 *
 * En Android el teclado es una capa que no reduce `100dvh`: el modal seguía
 * midiendo la pantalla entera y el campo activo quedaba tapado. `visualViewport`
 * sí da la altura realmente visible. Se publica como variables CSS (`--vvh`,
 * `--vv-top`) y, al enfocar un campo, se desplaza el contenedor para que quede
 * a la vista. Al cerrarse el teclado, las variables vuelven a la normalidad.
 */
function useViewportTeclado(activo) {
  const ref = useRef(null);

  useEffect(() => {
    if (!activo) return undefined;
    const vv = window.visualViewport;
    const contenedor = ref.current;
    if (!vv || !contenedor) return undefined;

    const aplicar = () => {
      const alto = Math.round(vv.height);
      const top = Math.round(vv.offsetTop);
      contenedor.style.setProperty('--vvh', `${alto}px`);
      contenedor.style.setProperty('--vv-top', `${top}px`);
      contenedor.style.setProperty(
        '--teclado-movil',
        vv.height < window.innerHeight - 120 ? '1' : '0',
      );
    };

    const enfocar = (evento) => {
      const objetivo = evento.target;
      if (!objetivo || !objetivo.closest || !objetivo.closest('[data-modal-panel]')) return;
      // Se espera al siguiente frame para que el teclado haya animado su altura.
      requestAnimationFrame(() => {
        setTimeout(() => {
          try {
            objetivo.scrollIntoView({ block: 'center', behavior: 'smooth' });
          } catch {
            objetivo.scrollIntoView();
          }
        }, 120);
      });
    };

    aplicar();
    vv.addEventListener('resize', aplicar);
    vv.addEventListener('scroll', aplicar);
    document.addEventListener('focusin', enfocar);
    return () => {
      vv.removeEventListener('resize', aplicar);
      vv.removeEventListener('scroll', aplicar);
      document.removeEventListener('focusin', enfocar);
      contenedor.style.removeProperty('--vvh');
      contenedor.style.removeProperty('--vv-top');
      contenedor.style.removeProperty('--teclado-movil');
    };
  }, [activo]);

  return ref;
}

const SIZE_MAP = {
    sm: 'max-w-sm',
    md: 'max-w-md',
    lg: 'max-w-2xl',
    xl: 'max-w-4xl',
    full: 'max-w-7xl',
};

/**
 * Modal accesible compartido (Headless UI Dialog + Tailwind).
 *
 * Garantiza:
 * - role="dialog" + aria-modal="true" + focus trap + ESC + click-outside
 * - Render en portal (no queda atrapado por overflow:hidden de padres)
 * - Scroll-lock del body mientras está abierto
 * - Animaciones via data-[closed] (Tailwind v4 + Headless UI v2)
 */
export default function Modal({
    isOpen,
    onClose,
    size = 'md',
    variant = 'centered',
    closeOnOverlay = true,
    zIndex = Z_INDEX.modal,
    panelClassName = '',
    showCloseButton = true,
  ariaLabel,
    children,
}) {
    const sizeCls = SIZE_MAP[size] || SIZE_MAP.md;
    const isSheet = variant === 'sheet';
    const contenedorRef = useViewportTeclado(isOpen);

    return (
        <Dialog
      aria-label={ariaLabel}
            open={isOpen}
            onClose={closeOnOverlay ? onClose : () => {}}
            transition
            className="relative transition duration-200 ease-out data-[closed]:opacity-0"
            style={{ zIndex }}
        >
            <div className="fixed inset-0 min-h-[100dvh] bg-slate-950/45" aria-hidden="true" />

            <div
                ref={contenedorRef}
                data-lenis-prevent
                data-modal-host
                className={`fixed inset-x-0 flex justify-center overflow-y-auto overscroll-contain ${isSheet
                    ? 'items-end pt-[var(--safe-top)] pb-[var(--safe-bottom)] sm:items-center sm:p-4'
                    : 'items-center px-[max(1rem,var(--safe-left))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))] pr-[max(1rem,var(--safe-right))]'}`}
                style={{
                    top: 'var(--vv-top, 0px)',
                    height: 'var(--vvh, 100dvh)',
                    maxHeight: 'var(--vvh, 100dvh)',
                }}
            >
                <DialogPanel
                    data-modal-panel
        data-lenis-prevent
                    transition
                    className={`relative w-full overflow-y-auto overscroll-contain bg-white outline-none dark:bg-slate-900
                        max-h-[calc(var(--vvh,100dvh)-var(--safe-top)-var(--safe-bottom)-2rem)]
                        border border-slate-200/80 shadow-[0_24px_70px_-24px_rgba(15,23,42,0.35)] dark:border-slate-700/80 dark:shadow-[0_24px_70px_-24px_rgba(0,0,0,0.8)]
                        transition duration-200 ease-out
                        data-[closed]:opacity-0 data-[closed]:translate-y-2 data-[closed]:scale-[0.985]
                        motion-reduce:transition-none motion-reduce:data-[closed]:translate-y-0 motion-reduce:data-[closed]:scale-100
                        ${isSheet ? 'rounded-t-3xl sm:rounded-3xl' : 'rounded-2xl'}
                        ${sizeCls} ${panelClassName}`}
                >
                    {showCloseButton && onClose && (
                        <button
                            type="button"
                            onClick={onClose}
                            aria-label="Cerrar"
                            className="absolute right-3 top-3 z-10 flex size-11 items-center justify-center rounded-full text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900 focus-ring dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white"
                        >
                            <span className="material-icons-round text-[19px]" aria-hidden="true">close</span>
                        </button>
                    )}
                    {children}
                </DialogPanel>
            </div>
        </Dialog>
    );
}
