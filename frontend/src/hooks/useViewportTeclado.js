import { useEffect, useRef } from 'react';

/**
 * Ajuste de un modal al teclado del móvil.
 *
 * En Android el teclado es una capa que no reduce `100dvh`: el modal seguía
 * midiendo la pantalla entera y el campo activo quedaba tapado. `visualViewport`
 * da la altura realmente visible. Se publica como variables CSS (`--vvh`,
 * `--vv-top`) sobre el contenedor, para que el panel se ajuste a la altura real
 * y los botones queden encima del teclado.
 *
 * `alEnfocar`: elemento (ref) al que se desplaza la vista cuando el campo
 * activo puede quedar tapado (por defecto el propio campo enfocado).
 */
export function useViewportTeclado(activo) {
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
