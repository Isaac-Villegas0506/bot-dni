import gsap from 'gsap';

/**
 * Constantes de movimiento compartidas por toda la interfaz.
 * Una sola curva y tres duraciones: la animación no es protagonista,
 * solo confirma lo que ocurre.
 */
export const EASE = 'power3.out';
export const DUR = { fast: 0.18, base: 0.32, slow: 0.55 };
export const STAGGER = 0.045;

/** Respeta prefers-reduced-motion en tiempo real (por si cambia en sesión). */
export const prefersReducedMotion = () =>
    typeof window !== 'undefined' &&
    window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/** Breakpoints de GSAP.matchMedia, alineados con las clases de Tailwind. */
export const MOTION_QUERIES = {
    desktop: '(min-width: 768px)',
    mobile: '(max-width: 767px)',
};

export { gsap };
