import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import Lenis from 'lenis';
import 'lenis/dist/lenis.css';
import { gsap, prefersReducedMotion } from '../lib/gsap';

/**
 * Desplazamiento suave de la PÁGINA. Los contenedores con scroll propio
 * (Bottom Sheet, modales, tablas, paneles del admin) mantienen el scroll
 * nativo: basta con marcar su raíz con data-lenis-prevent.
 *
 * Se integra con GSAP mediante el ticker (un solo requestAnimationFrame) y
 * mantiene la página sincronizada con el ticker de GSAP.
 */
const preventSelector = '[data-lenis-prevent]';

export default function ScrollProvider({ children }) {
    const { pathname } = useLocation();

    useEffect(() => {
        if (prefersReducedMotion()) return undefined;

        const lenis = new Lenis({
            autoRaf: false,
            duration: 0.9,
            easing: (t) => Math.min(1, 1.001 - Math.pow(2, -10 * t)),
            smoothWheel: true,
            syncTouch: false, // en táctil el scroll nativo responde mejor
            prevent: (node) => !!node?.closest?.(preventSelector),
        });

        const raf = (time) => lenis.raf(time * 1000);
        gsap.ticker.add(raf);
        gsap.ticker.lagSmoothing(0);

        return () => {
                       gsap.ticker.remove(raf);
            lenis.destroy();
        };
    }, []);

    // Cada cambio de ruta vuelve arriba sin animar (contenido nuevo).
    useEffect(() => {
        window.scrollTo({ top: 0, behavior: 'auto' });
    }, [pathname]);

    return children;
}
