# HANDOFF — FASE 2

Rediseño visual integral de Bot DNI / Consulta Reniec. Documento de cierre para revisión final por DeepSeek V4.1 Flash.

## 1. Resumen ejecutivo

La Fase 2 reemplazó la capa visual heredada por un sistema neutral inspirado en la claridad de Apple, sin copiar la estructura comercial de Apple. Se conservaron rutas, autenticación, roles, créditos, pagos, historial, administración y toda la lógica de negocio existente.

El resultado es una interfaz con superficies blancas y grises cálidos, tipografía Inter, bordes de 1 px, elevación mínima, un único azul de acento para enlaces y estados, y movimiento contenido. El sidebar de escritorio y la hoja inferior móvil conservan su identidad y comportamiento.

Estado: implementado, compilado y revisado visualmente en local. El backend FastAPI no estaba disponible durante la verificación; ver limitaciones en la sección 13.

## 2. Alcance y restricciones respetadas

- Se trabajó directamente sobre el proyecto React/Vite, no sobre una maqueta paralela.
- No se eliminaron rutas, formularios, llamadas API, contextos, guards ni flujos de pago.
- Se mantuvieron los nombres de producto, la estructura de navegación y los textos legales.
- No se introdujo una URL de producción inventada. Los metadatos sociales usan rutas públicas relativas y quedan documentados para el despliegue.
- No se añadieron degradados decorativos, sombras pesadas ni animaciones ornamentales.
- La paleta base se respetó: #FFFFFF, #F5F5F7, #FAFAFC, #D6D6D6, #E6E6E8, #1D1D1F, #707070, #86868B, #0066CC y #0071E3.

## 3. Dirección visual y principios

1. Jerarquía por tipografía y espacio, no por cajas ni colores.
2. Superficies planas con bordes finos; la elevación se reserva para modales y hojas.
3. Un solo acento azul para enlaces, foco y estados informativos; el resto es neutral.
4. Controles grandes, áreas táctiles de al menos 44 px y radios contenidos.
5. Movimiento funcional: entrada de vistas, apertura de modales y hoja móvil. Nada rebota ni gira sin propósito.
6. Densidad distinta entre producto y administración, pero un mismo lenguaje de tokens.

## 4. Fundamentos: tokens, tipografía y espaciado

Los tokens viven en `frontend/src/index.css` dentro de `@theme` y en variables semánticas de superficie, texto, borde, foco y estado. Tailwind v4 se usa con `@import "tailwindcss"`; no hay configuración Tailwind separada.

Tipografía:

- Inter para toda la interfaz (400/500/600).
- H1 de producto: 26 px móvil / 30 px escritorio, peso 500, tracking negativo leve.
- H1 de portada: escala display propia, sin superar el ancho de lectura.
- Cuerpo: 13–15 px con line-height de 1.55–1.75.
- Metadatos: 11–12 px, gris medio; nunca se usan como texto principal.
- Se eliminaron mayúsculas forzadas, versalitas decorativas y negritas excesivas.

Espaciado: ritmo de 4/8 px, contenedor máximo de 1024 px para producto, padding horizontal de 16 px móvil y 24 px escritorio. Las páginas de lectura usan un ancho máximo de 768 px.

## 5. Color, superficies y bordes

- Fondo de app: `#F5F5F7` en claro y `#0B0B0C` en oscuro.
- Superficie principal: blanco / `#111113`; superficie secundaria: `#FAFAFC` / `#171719`.
- Bordes: `#E6E6E8` en claro y `#2A2A2D` en oscuro; separadores de 1 px.
- Texto principal: `#1D1D1F` / blanco; secundario: `#707070` / `#A1A1A6`.
- Azul `#0066CC` / `#0071E3` solo para enlaces, foco y estados.
- Rojo, ámbar y verde se reservan a errores, advertencias y estados semánticos.
- Se retiraron los degradados índigo, los badges ámbar y los iconos azules decorativos.

Radios: 8 px controles pequeños, 12 px campos y botones, 16 px tarjetas, 20–24 px modales y hoja móvil. Sombras: prácticamente ninguna en superficies; los modales usan una sombra amplia y suave.

## 6. Componentes y estados

Se consolidó un sistema común en `frontend/src/components/ui/` y utilidades de `index.css`:

- Botones primario, secundario, fantasma y destructivo; tamaños 36/40/44 px; estado hover, active, disabled y focus-visible.
- Campos con `field-input`, borde neutro, foco azul de 2 px y mensajes de error.
- Tarjetas de servicio con icono neutral, metadatos de créditos y acción secundaria.
- Modales y hojas con backdrop sin blur, panel plano, cierre de 36 px y botones alineados.
- Toasts sin colores ricos; el color se limita al icono o al texto de estado.
- Skeletons y `RouteFallback` para carga de rutas lazy.
- `PageHeader` compartido para las vistas de servicio.
- `CountUp` para cifras de saldo, respetando reducción de movimiento.

Estados cubiertos en la revisión: vacío, carga, error de red, éxito, deshabilitado, hover, foco y tema claro/oscuro.

## 7. Navegación y shell

- Header sticky de altura 56 px, marca Bot DNI, acceso a cuenta e ingreso, y selector de tema.
- Sidebar de escritorio: mismo contenido y jerarquía, badges “NUEVO” neutralizados, scroll interno con `data-lenis-prevent` y foco visible.
- Bottom nav móvil de cuatro destinos: Inicio, Historial, Créditos y Menú.
- Hoja móvil: indicador de arrastre, cabecera de usuario, saldo, accesos rápidos, servicios en dos columnas, scroll interno y animación GSAP de entrada/salida. Se conserva el gesto de arrastre y el cierre por backdrop/Escape.
- Rutas legacy normalizadas mediante `VIEW_ROUTES`; los enlaces del sidebar y la hoja siguen resolviendo a las rutas reales.
- Guards `RequireAuth` y `RequireAdmin` intactos; un invitado que abre una ruta privada vuelve a la home y recibe el modal de acceso.

## 8. Páginas y flujos rediseñados

| Área | Vista | Cambios principales |
| --- | --- | --- |
| Portada | `/` | Hero editorial, búsqueda DNI/nombres, ficha de ejemplo, selector básico/premium y accesos secundarios. |
| Servicios | `/generador`, `/familiares`, `/telefono`, `/policiales`, `/delitos`, `/fiscalia`, `/actas`, `/sunat`, `/propiedades`, `/recetas`, `/vehiculos`, `/infoglobal` | `PageHeader` común, tarjetas de opción neutrales, formularios y estados de consulta consistentes. |
| Facial | `/facial` | Cabecera propia con coste en créditos, zona de carga neutra, vista previa y resultados sin azul decorativo. |
| Historial | `/historial` | Lista y detalle de consultas, filtros, estados vacíos y pagos, sin tarjetas pesadas. |
| Tienda | `/tienda` | Paquetes, acceso ilimitado, historial de compras y flujo de pago neutralizado (sin degradados índigo). |
| Créditos | `/creditos` | Programa de referidos, enlace de invitación, historial y estados de error/vacío. |
| Legal | `/terminos` | Documento de lectura con jerarquía semántica, secciones parseadas, sin icono azul ni portada gigante. |
| Cuenta | Auth modal, bienvenida, términos, historial, notificaciones | Formularios de 44 px, jerarquía clara, foco y cierre accesibles. |
| Admin | `/admin` y pestañas | Shell propio claro/oscuro, dashboard, usuarios, pagos, precios, banners, correos, anuncios, bots, configuración e historial. |

Flujos verificados manualmente: búsqueda por DNI y por nombre, apertura de login, validación nativa de campos vacíos, apertura/cierre de modales, navegación inferior, hoja móvil, sidebar, cambio de tema y navegación entre rutas.

## 9. Movimiento y rendimiento

- GSAP 3.15.1 + `@gsap/react` para transiciones de vistas y hoja móvil.
- Lenis 1.3.30 para scroll suave global; contenedores internos llevan `data-lenis-prevent`.
- Framer Motion se conserva donde ya existía (modales y vistas admin).
- Todas las animaciones respetan `prefers-reduced-motion`; el hook `useMotion` centraliza la decisión.
- No se animan propiedades de layout; se usan transform y opacity. La hoja móvil usa `h-[88dvh]` y scroll propio.
- El bundle principal queda en 665.74 kB (213.66 kB gzip); `PdfViewer` se mantiene en chunk separado (424.40 kB / 125.11 kB gzip).

## 10. Responsive y accesibilidad

- Breakpoints revisados: 390×844, 768 y 1280×900, en tema claro y oscuro.
- Sin scroll horizontal en 21 rutas de escritorio ni en 9 rutas móviles auditadas.
- Un único H1 por vista; en administración se añadió un H1 accesible (`sr-only`) y las secciones conservan su jerarquía.
- Foco visible global azul de 2 px; se excluyó el contenedor de la hoja móvil para no dibujar un outline sobre toda la superficie.
- Botones con `aria-label` cuando el icono no tiene texto; tabs con `role=tablist/tab`; modales con `role=dialog` y cierre etiquetado.
- Contraste: texto principal y secundario sobre superficies claras y oscuras, revisado visualmente; metadatos decorativos quedan por debajo del cuerpo, no se usan para información crítica.
- Tamaños táctiles: controles principales de 36–44 px; nav inferior y cierre de hoja de 44 px.

## 11. SEO, metadatos y Open Graph

`frontend/index.html` incluye:

- `title`, `description`, `theme-color` claro/oscuro, `color-scheme` e iconos.
- Open Graph completo: tipo, sitio, locale `es_PE`, título, descripción, imagen, tipo, dimensiones, alt.
- Twitter/X: `summary_large_image`, título, descripción, imagen y alt.
- Título dinámico por ruta desde `App.jsx` (`PAGE_META` + `CUSTOM_TITLES`).

Imagen social: `frontend/public/og-image.png`, 1200×630, 79,395 bytes. Verificada por HTTP en Vite: `200 image/png`, mismo tamaño. Se sirve en `/og-image.png`.

Nota de despliegue: las etiquetas `og:image` y `twitter:image` usan ruta relativa porque el repositorio no define un dominio canónico. Al publicar, convertir a URL absoluta con el dominio real y añadir `og:url`; no se inventó ninguna URL.

## 12. Verificación técnica y evidencias

Comandos ejecutados en `frontend/`:

```
npm run lint   -> eslint . (sin errores)
npm run build  -> ✓ built in 3.74s
```

Auditoría automatizada con Chrome DevTools Protocol:

- 21 rutas de escritorio × 1280×900: 21/21 sin overflow horizontal, 21/21 con exactamente un H1, título de documento correcto.
- 9 rutas móviles × 390×844: 9/9 sin overflow; `scrollWidth === innerWidth`.
- Rutas cubiertas: home, generador, facial, familiares, teléfono, policiales, delitos, fiscalía, actas, SUNAT, propiedades, recetas, vehículos, info global, historial, tienda, créditos, términos, admin (usuarios, precios, configuración).
- Consola: solo errores 502 derivados del backend apagado y logs de Vercel Analytics; sin errores de React, sin excepciones no controladas.
- Revisión visual con capturas en claro/oscuro: portada, servicios, facial, historial, tienda, créditos, términos, auth, hoja móvil, sidebar y administración.

Archivos clave del rediseño:

- `frontend/src/index.css`: tokens, utilidades, foco, tipografía base.
- `frontend/src/App.jsx`: shell, rutas, títulos, headers.
- `frontend/src/components/ui/`: PageHeader, Modal, ModalElements, ThemeToggle, RouteFallback, CountUp, RecordPreview.
- `frontend/src/components/Header.jsx`, `Sidebar.jsx`, `MobileNav.jsx`: navegación.
- `frontend/src/components/AuthModal.jsx`, `SearchInputModal.jsx`, `PromoModal.jsx`, `ExitWithoutDownloadModal.jsx`, `UnlimitedExpiredModal.jsx`: diálogos.
- `frontend/src/components/ResultCard.jsx`, `CreditShop.jsx`, `UserHistory.jsx`, `pages/Terms.jsx`, `pages/Facial.jsx`, `pages/Referidos.jsx`: vistas de producto.
- `frontend/src/components/admin/*`: sistema administrativo.
- `frontend/src/lib/gsap.js`, `hooks/useMotion.js`, `components/ScrollProvider.jsx`: movimiento.

## 13. Limitaciones, deuda y handoff

Limitaciones de esta verificación:

1. El backend FastAPI en `127.0.0.1:8000` no estaba activo. Los flujos que dependen de datos reales (pagos, CRUD admin, historial, generación de PDF, Firebase) se revisaron en sus estados de error/vacío, no de extremo a extremo. Los 502 en consola son esperados.
2. La imagen OG usa rutas relativas hasta que exista un dominio canónico; no se inventó ninguno.
3. El gesto de arrastre de la hoja móvil se validó por implementación y revisión visual, no con una prueba automatizada de puntero.
4. No se añadió una suite nueva de tests; la verificación fue lint, build, auditoría CDP y revisión visual.

Antes de producción:

- Configurar la URL pública real y volver absolutos `og:image`, `twitter:image` y `og:url`.
- Ejecutar un smoke test con backend y Firebase activos (login, consulta, pago, historial, admin).
- Revisar las imágenes/logos de vouchers de pago, que conservan color de marca por ser contenido, no decoración.
- Mantener el sistema de tokens: no reintroducir clases `blue-*`/`indigo-*`, badges ámbar ni sombras `shadow-xl` en superficies.

El proyecto queda compilado, sin errores de lint y listo para la auditoría final de DeepSeek V4.1 Flash.
