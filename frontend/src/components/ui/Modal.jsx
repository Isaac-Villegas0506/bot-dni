import { Dialog, DialogPanel } from '@headlessui/react';
import { Z_INDEX } from '../../lib/zIndex';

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
 *  - role="dialog" + aria-modal="true" + focus trap + ESC + click-outside
 *  - Render en portal (no queda atrapado por overflow:hidden de padres)
 *  - Scroll-lock del body mientras está abierto
 *  - Animaciones via data-[closed] / data-[enter] (Tailwind v4 + Headless UI v2)
 *
 * Props:
 *   isOpen          boolean
 *   onClose         function (también dispara con ESC y backdrop click)
 *   size            'sm' | 'md' | 'lg' | 'xl' | 'full' (default 'md')
 *   variant         'centered' (default) | 'sheet' (bottom-sheet en móvil)
 *   closeOnOverlay  boolean (default true)
 *   zIndex          number (default Z_INDEX.modal)
 *   panelClassName  clases extra para el panel
 *   showCloseButton boolean (default true). Ponlo en false si el contenido
 *                   ya incluye un ModalCloseButton, para no duplicar la X.
 *   children        contenido. Para a11y completa, dentro coloca un elemento
 *                   con `id` y referencialo desde aria-labelledby (Headless UI
 *                   ya pone aria-labelledby automáticamente si usas DialogTitle).
 */
export default function Modal({
    isOpen,
    onClose,
    size = 'md',
    variant = 'centered',
    closeOnOverlay = true,
    zIndex = Z_INDEX.modal,
    panelClassName = '',
    // Algunos modales ya colocan su propia X (ModalCloseButton) en el
    // contenido; con esto se evita que aparezcan dos.
    showCloseButton = true,
    children,
}) {
    const sizeCls = SIZE_MAP[size] || SIZE_MAP.md;
    const isSheet = variant === 'sheet';

    return (
        <Dialog
            open={isOpen}
            onClose={closeOnOverlay ? onClose : () => {}}
            transition
            className="relative transition duration-200 ease-out data-[closed]:opacity-0"
            style={{ zIndex }}
        >
            <div
                className="fixed inset-0 min-h-[100dvh] bg-slate-950/55 backdrop-blur-sm"
                aria-hidden="true"
            />

            <div
                className={`fixed inset-0 min-h-[100dvh] overflow-y-auto overscroll-contain flex justify-center ${
                    isSheet
                        ? 'items-end sm:items-center px-[var(--safe-left)] pr-[var(--safe-right)] pt-[var(--safe-top)] pb-[var(--safe-bottom)] sm:p-4'
                        : 'items-center px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))]'
                }`}
            >
                <DialogPanel
                    transition
                    className={`relative w-full ${sizeCls} bg-white dark:bg-slate-900 shadow-xl border border-slate-200 dark:border-slate-700
                        max-h-[calc(100dvh-var(--safe-top)-var(--safe-bottom)-2rem)] overflow-y-auto overscroll-contain outline-none
                        transition duration-200 ease-out
                        data-[closed]:opacity-0 data-[closed]:scale-95 data-[closed]:translate-y-4
                        motion-reduce:transition-none motion-reduce:data-[closed]:translate-y-0 motion-reduce:data-[closed]:scale-100
                        ${isSheet
                            ? 'rounded-t-xl sm:rounded-xl max-h-[calc(100dvh-var(--safe-top)-var(--safe-bottom))]'
                            : 'rounded-xl my-4 sm:my-0'
                        }
                        ${panelClassName}`}
                >
                    {/* Botón de cerrar siempre visible. Antes el Modal no
                        renderizaba ninguna X (la prop `title` se ignoraba), así
                        que en modales sin botón propio no había forma de cerrar
                        salvo con ESC o tocando el fondo. */}
                    {showCloseButton && onClose && (
                        <button
                            type="button"
                            onClick={onClose}
                            aria-label="Cerrar"
                            className="absolute right-2 top-2 z-10 flex size-10 items-center justify-center rounded-full text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700 focus-ring dark:hover:bg-slate-800 dark:hover:text-slate-200"
                        >
                            <span className="material-icons-round text-[20px]">close</span>
                        </button>
                    )}
                    {children}
                </DialogPanel>
            </div>
        </Dialog>
    );
}
