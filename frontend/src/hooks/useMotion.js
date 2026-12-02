import { useEffect, useLayoutEffect, useRef } from 'react';
import { gsap, EASE, DUR, STAGGER, prefersReducedMotion } from '../lib/gsap';

/**
 * Animación de entrada para una vista (dashboard, página de servicio,
 * resultado de consulta). Un solo gesto: el bloque principal aparece y los
 * hijos marcados con data-reveal lo acompañan con un escalonado corto.
 * Solo toca transform y opacity para no provocar reflow.
 */
export function useReveal({ selector = '[data-reveal]', stagger = STAGGER, y = 10, duration = DUR.slow } = {}) {
    const ref = useRef(null);

    useLayoutEffect(() => {
        const root = ref.current;
        if (!root) return undefined;

        const targets = root.querySelectorAll(selector);

        if (prefersReducedMotion() || typeof IntersectionObserver === 'undefined') {
            gsap.set(targets, { clearProps: 'all' });
            return undefined;
        }

        const ctx = gsap.context(() => {
            gsap.fromTo(root, { opacity: 0 }, { opacity: 1, duration: DUR.base, ease: EASE, clearProps: 'opacity' });
            if (targets.length === 0) return;
            gsap.fromTo(
                targets,
                { opacity: 0, y },
                { opacity: 1, y: 0, duration, ease: EASE, stagger, clearProps: 'transform,opacity' },
            );
        }, root);

        return () => ctx.revert();
    }, [selector, stagger, y, duration]);

    return ref;
}

/**
 * Escalona la entrada de los hijos de un contenedor (listas de servicios o
 * resultados). Desplazamiento menor a 8 px: el orden importa, el efecto no.
 */
export function useStaggerChildren(selector, { step = 0.04, duration = DUR.base } = {}) {
    const ref = useRef(null);

    useLayoutEffect(() => {
        const root = ref.current;
        if (!root || prefersReducedMotion()) return undefined;
        const items = root.querySelectorAll(selector);
        if (items.length === 0) return undefined;

        const ctx = gsap.context(() => {
            gsap.fromTo(
                items,
                { opacity: 0, y: 6 },
                { opacity: 1, y: 0, duration, ease: EASE, stagger: step, clearProps: 'transform,opacity' },
            );
        }, root);

        return () => ctx.revert();
    }, [selector, step, duration]);

    return ref;
}

/**
 * El indicador de un grupo de pestañas se desplaza hasta la opción activa.
 * El contenedor usa position:relative y la píldora [data-indicator] es
 * absolute inset-y-1 left-0. Se recalcula con ResizeObserver.
 */
export function useSlidingIndicator(activeKey) {
    const containerRef = useRef(null);

    useEffect(() => {
        const container = containerRef.current;
        if (!container) return undefined;

        const move = (animate) => {
            const active = container.querySelector('[data-active="true"]');
            const indicator = container.querySelector('[data-indicator]');
            if (!active || !indicator) return;
            const cRect = container.getBoundingClientRect();
            const aRect = active.getBoundingClientRect();
            if (aRect.width === 0) return;
            const next = { x: aRect.left - cRect.left, width: aRect.width };
            if (!animate || prefersReducedMotion()) {
                gsap.set(indicator, next);
                return;
            }
            gsap.to(indicator, { ...next, duration: DUR.base, ease: EASE, overwrite: 'auto' });
        };

        move(false);
        const observer = new ResizeObserver(() => move(true));
        observer.observe(container);
    return () => {
      observer.disconnect();
      const indicator = container.querySelector('[data-indicator]');
      if (indicator) gsap.killTweensOf(indicator);
    };
    }, [activeKey]);

    return containerRef;
}

/** Confirma un cambio de cifra (saldo de créditos) con un pulso corto. */
export function useNumberPulse(value) {
    const ref = useRef(null);
    const previous = useRef(value);

    useEffect(() => {
        if (previous.current === value) return;
        previous.current = value;
        const node = ref.current;
        if (!node || prefersReducedMotion() || value === undefined || value === null) return undefined;
        const tween = gsap.fromTo(node, { y: 6, opacity: 0.4 }, { y: 0, opacity: 1, duration: 0.4, ease: EASE, clearProps: 'transform,opacity' });
        return () => tween.kill();
    }, [value]);

    return ref;
}
