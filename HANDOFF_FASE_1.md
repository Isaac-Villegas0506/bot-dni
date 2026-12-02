# HANDOFF — FASE 1: Auditoría y preparación para el rediseño

> Informe de transferencia para la Fase 2 (implementación del nuevo diseño).
> Estado del proyecto al cierre de esta fase: **build y lint verdes**, servidor de desarrollo verificado en navegador.

---

## 1. Arquitectura encontrada

| Aspecto | Valor |
|---|---|
| Tipo | SPA monorepo-ligera: `frontend/` (React) + `backend/` (Python FastAPI, no se tocó) |
| Framework | React **19.2** + Vite **8.1** (JSX, sin TypeScript) |
| Estilos | Tailwind CSS **v4** (`@import "tailwindcss"` + `@theme` en `src/index.css`) + `tailwind.config.js` legacy (solo utilidades scrollbar) |
| Router | `react-router-dom` 7.14 con rutas lazy (`React.lazy` + `Suspense`) en `App.jsx` |
| Estado | Context API: `AuthContext`, `LoadingContext`, `SettingsContext` |
| Animación (preexistente) | `framer-motion` 12.34 (usado en Sidebar, MobileNav, modales) |
| Iconos | Material Icons Round (font, 231 usos) + `@font-face` en `index.html` |
| Notificaciones | `sonner` (Toaster global en `main.jsx`) |
| PWA | `vite-plugin-pwa` (autoUpdate, precache 64 entradas / ~2.7 MB) |
| Analytics | `@vercel/analytics` + `@vercel/speed-insights` |
| Despliegue | Vercel (root `vercel.json` reescribe `/api/*` y SPA fallback) |
| Gestor de paquetes | **npm** (hay `package-lock.json`; no usar yarn/pnpm) |

### Estructura de carpetas relevante

```
frontend/
├── index.html                  # Inter + Material Icons, tema dark por defecto (script inline)
├── vite.config.js              # PWA + proxy /api /images /files → 127.0.0.1:8000
├── tailwind.config.js          # darkMode:'class', screens xs, utilidades scrollbar
└── src/
    ├── index.css               # ★ SISTEMA DE DISEÑO ACTUAL (tokens @theme, utilidades, glass, botones)
    ├── main.jsx                # Providers + Toaster + Analytics
    ├── App.jsx                 # Rutas + layout global + mapa VIEW_ROUTES legacy
    ├── components/             # 40+ componentes (servicios, modales, navegación)
    │   ├── admin/              # 17 componentes del panel de administración
    │   ├── ui/                 # Modal, ModalElements, ConsultSurface, CountUp (nuevo)
    │   ├── Sidebar.jsx         # ★ CONSERVAR identidad (drawer escritorio)
    │   └── MobileNav.jsx       # ★ CONSERVAR identidad (tab bar + Bottom Sheet móvil)
    ├── pages/                  # 22 páginas (Home, Historial, Tienda, Admin, servicios…)
    ├── hooks/                  # useSearch, useCredits, useNotifications, useAnnouncements…
    ├── context/                # Auth, Loading, Settings
    └── utils/                  # api, formatters, pdf*, mensajes
```

### Archivos principales (los que mandan)

- `src/index.css` — todos los tokens del sistema actual (colores, radios, sombras, glass, botones base). **Punto de partida de la Fase de sistema de diseño.**
- `src/App.jsx` — rutas, layout, dark mode, mapa `VIEW_ROUTES` (compatibilidad Sidebar legacy).
- `src/components/Sidebar.jsx` y `src/components/MobileNav.jsx` — navegación (ver §5).
- `src/pages/Home.jsx` — buscador principal; delega modales en `pages/home/*`.
- `src/components/ResultCard.jsx` — render de resultados de consultas (973 líneas).

## 2. Tecnologías y versiones (al cierre)

- react / react-dom **19.2.0**, vite **8.1.0**, tailwindcss **4.1.18**
- framer-motion **12.34.0**, react-router-dom **7.14.2**, sonner **2.0.7**
- firebase **12.9.0** (auth), axios **1.13.5**, jspdf **4.1.0**, react-pdf **10.4.1**
- **Nuevas:** `gsap@3.15.1`, `lenis@1.3.30`
- Node 24.11.1 · npm (lockfile respetado)

## 3. Cambios realizados en esta fase

1. **Instalación de GSAP y Lenis** (`npm i gsap lenis`) — sin dependencias extra transitivas problemáticas; build verificado después de instalar.
2. **Skill Unslop instalada** en el entorno del agente (`~/.agents/skills/unslop`, copia de `skills/unslop` del repo oficial, licencia CC BY 4.0 conservada). Método usado: clonar repo + copiar la skill (el CLI `npx skills add` no era aplicable a este agente). No es una dependencia del proyecto.
3. **Componente React Bits `CountUp`** preparado en `src/components/ui/CountUp.jsx` (vía oficial de copia de código de reactbits.dev, versión Tailwind/JS). **Corrección aplicada:** cambiaba `import … from 'motion/react'` a `framer-motion` (v12 exporta `animate`, `cubicBezier`, `useInView`; así no se añade el paquete `motion`). Compilación verificada inyectándolo temporalmente en el bundle.
4. **Verificación visual en navegador** (servidor Vite + preview): la home renderiza sin errores de consola; se confirmó el estado actual de la interfaz (dark por defecto, slate oscuro, acento azul).
5. `npm run build` y `npm run lint` ejecutados: **ambos pasan** (lint sin advertencias; build con la advertencia preexistente de chunk > 500 kB).

## 4. Problemas encontrados (auditoría visual/técnica priorizada)

### Prioridad alta (afectan coherencia del nuevo diseño)

1. **Paleta fuera de sistema:** 3.314 usos de `slate-*` + 16 tonos decorativos adicionales (indigo, violet, fuchsia, sky…) dispersos sin regla. La Fase de sistema de diseño debe definir la rampa única y sustituir.
2. **Tipografía sobre-expresiva:** 150 × `font-black`, 481 × `font-bold`, 137 × `uppercase`, 31 × `tracking-widest`. La referencia Apple del proyecto usa 400/500/600; hay que bajar pesos y quitar mayúsculas sostenidas.
3. **Gradientes slop puntuales:** 18 coincidencias; las peores son texto con gradiente (`TelefonoDNI.jsx` ×2, `Referidos.jsx` h1) y botones degradados (`Facial.jsx`, `CreditRequests.jsx`, `DashboardHome.jsx`). El resto son hairlines aceptables.
4. **Radios sin escala:** 5 tamaños de rounded sin justificación (`rounded-2xl`, `3xl`, `[2rem]`, `[2.5rem]`…). Ya existen tokens `--radius-*` en `index.css` que nadie consume; hay que adoptarlos o rehacerlos.

### Prioridad media

5. **OG image inexistente:** `index.html` no tiene ninguna etiqueta `og:*` ni `twitter:*` (solo favicon, description y theme-color). Fase 8 debe crear la imagen 1200×630 y todos los metadatos.
6. **PWA precachea 2.7 MB** (incluye PDFs de guidelines). Revisar `globPatterns` para no precachear assets pesados.
7. **Chunk inicial 512 kB** (main bundle). Rutas ya son lazy; revisar qué pesa (ver §8).
8. **Modo oscuro por defecto** con slide-up de tema propio; el script inline de `index.html` y `App.jsx` duplican la lógica del tema (funcional, pero conviene unificar cuando se toque).

### Prioridad baja

9. Archivos gigantes difíciles de mantener: `TelefonoDNI.jsx` (1.673 líneas), `ResultCard.jsx` (973), `FamiliaresDNI.jsx` (861), `CreditShop.jsx` (765). No romperlos en esta fase; extraer en la fase de organización si el rediseño los toca.
10. `_vite_err.log` / `_vite_out.log` en la raíz de frontend (artefactos de sesiones previas, se pueden ignorar/borrar).

## 5. Componentes que DEBEN conservarse (identidad de navegación)

- **`Sidebar.jsx` (drawer de escritorio):** estructura, orden de secciones (Saldo → Servicios → Mi Cuenta → Administración), estados activos, countdown de crédito. Solo pulir con el nuevo sistema de tokens.
- **`MobileNav.jsx` (tab bar + Bottom Sheet móvil):** aparición desde abajo, asa de arrastre (drag de framer-motion con cierre por offset/velocidad), cabecera con avatar/datos/créditos, accesos rápidos, cuadrícula de servicios, cierre por backdrop y botón. No convertirlo en sidebar.
- **`Header.jsx`:** patrón sticky con blur al hacer scroll.
- **`App.jsx` → `VIEW_ROUTES`:** el Sidebar usa ids legacy (`home`, `history`, `shop`…); cualquier nueva pestaña debe registrarse ahí o el clic vuelve a `/`.

## 6. Funcionalidades que NO deben modificarse

Auth (Firebase) y `ProtectedRoute`/`RequireAdmin` · sistema de créditos y countdown · flujos de consulta (`useSearch` + backend FastAPI) · pagos (Yape/Plin, receipts) · panel admin y sus gestiones · PWA/service worker · proxy de `/api` · `window.fetch` shim de `App.jsx` (reescribe rutas `/api/*`) · validaciones de formularios (Turnstile incluido).

## 7. Páginas que necesitan rediseño (todas las vivas)

`Home`, `Historial`, `Tienda` (créditos/pagos), `Referidos` (`/creditos`), `InfoGlobal`, `Generador`, `Familiares`, `Telefono`, `Policiales`, `Delitos`, `Fiscalia`, `Actas`, `Sunat`, `Propiedades`, `Recetas`, `PagosReales`, `Venezolanos`, `Estudios`, `Gastos`, `Descansos`, `Vehiculos`, `Facial`, `Terms`, `Admin` (+ 17 componentes admin). También modales globales: `AuthModal`, `WelcomeModal`, `PromoModal`, `ModalLoading`, `SearchOptionModal`, `AlertModal`.

## 8. Rendimiento — base de partida

- Bundle main: **512 kB** (min). Chunks pesados: `PdfViewer` 416 kB, `jspdf` 392 kB, `html2canvas` 196 kB (ya lazy por ruta, pero conviene agrupar/dinamizar lo de PDF solo donde se usa).
- PWA precache: **2,69 MB** — revisar `globPatterns` en `vite.config.js`.
- `logo.png` pesa 240 kB (favicon + icono PWA); candidato a optimizar.
- Fuentes: Inter (Google Fonts, 5 pesos) + Material Icons Round; ya hay `preconnect`.

## 9. Resultado de verificaciones

| Verificación | Resultado |
|---|---|
| `npm run build` | ✅ 5–6 s, 64 entradas precache |
| `npm run lint` (eslint) | ✅ sin errores |
| Dev server + navegador | ✅ home carga, sin errores de consola |
| CountUp compila dentro del bundle | ✅ (test temporal, luego revertido) |
| Pruebas unitarias | ⚠️ No existen tests en el proyecto (nada que ejecutar) |

## 10. Problemas pendientes para la siguiente fase

1. Ninguna página consume aún GSAP/Lenis/CountUp: están instalados y verificados, **pendiente de integración** (Fase de animaciones).
2. Sistema de diseño: sustituir rampa slate por los tokens nuevos y bajar pesos tipográficos (trabajo principal de la Fase de rediseño).
3. OG image + metadatos completos (Fase 8 del plan maestro).
4. Limpieza de gradientes/pesos/radios según auditoría del §4.
5. PWA precache y tamaño del `logo.png`.
6. Borrar `_vite_*.log` cuando se despliegue.

## 11. Documentación consultada

- GSAP docs v3 (instalación npm confirmada, uso pendiente en fase de animaciones)
- Lenis README (GitHub) — integración con React y `data-lenis-prevent` para scroll interno
- React Bits (reactbits.dev + repo `DavidHDev/react-bits`) — vía oficial: copiar componente; se usó la fuente `src/tailwind/TextAnimations/CountUp`
- Unslop (`heydamir/unslop`) — SKILL.md + referencias leídas; instalada como skill del agente, no como dependencia npm

---
*Unslop © Damir Sokolovsky, CC BY 4.0 (skill instalada en el entorno del agente).*
