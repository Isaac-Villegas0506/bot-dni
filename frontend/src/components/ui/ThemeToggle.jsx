import { prefersReducedMotion } from '../../lib/gsap';

/**
 * Interruptor de tema. El icono cambia sin rotaciones largas: la transición
 * de color de la app ya comunica el cambio.
 */
export default function ThemeToggle({ darkMode, setDarkMode }) {
    const toggle = () => {
        // Se marca el modo de transición para que el intercambio de colores
        // sea gradual solo cuando hay animación permitida.
        if (!prefersReducedMotion()) {
            const root = document.documentElement;
            root.classList.add('theme-transitioning');
            window.setTimeout(() => root.classList.remove('theme-transitioning'), 320);
        }
        setDarkMode(!darkMode);
    };

    return (
        <button
            onClick={toggle}
            aria-label={darkMode ? 'Cambiar a modo claro' : 'Cambiar a modo oscuro'}
            aria-pressed={darkMode}
            title={darkMode ? 'Modo claro' : 'Modo oscuro'}
            className="flex size-9 shrink-0 items-center justify-center rounded-lg text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white focus-ring"
        >
            <span className="material-icons-round text-[19px]" aria-hidden="true">{darkMode ? 'light_mode' : 'dark_mode'}</span>
        </button>
    );
}
