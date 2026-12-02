# Informe final del proyecto — Fase 3

**Proyecto:** Bot DNI / Consulta Reniec  
**Fecha de auditoría:** 2 de diciembre de 2026 (Fase 3); corrección y verificación de comprobantes: 2 de diciembre de 2026  
**Alcance:** frontend React/Vite, revisión de código, build de producción, navegador real Chromium, axe-core y auditoría de dependencias.  
**Backend:** disponible en la verificación final posterior (`127.0.0.1:8000`, FastAPI + PostgreSQL). Durante la Fase 3 original estuvo caído (502), por lo que las conclusiones de esa fase se conservan como históricas y el anexo K las actualiza para el flujo de compra y comprobantes.

> **Veredicto corto:** el frontend queda aprobado con reservas en calidad visual, responsive, accesibilidad automatizada, build y PWA local. El flujo concreto de compra de créditos, comprobante privado y revisión administrativa sí quedó verificado de extremo a extremo en el anexo K. El resto del sistema no se declara aprobado sin repetir sus flujos con servicios reales.

---

## A. Estado general

La Fase 3 se ejecutó sobre el código real, no sobre las afirmaciones de los handoffs. Se revisaron las rutas, los componentes compartidos, los formularios, los modales, la navegación de escritorio y móvil, los tokens visuales, el service worker y el lockfile.

| Área | Resultado | Evidencia principal |
|---|---|---|
| Build de producción | ✅ Pasa | `npm run build`, 2.63 s, sin errores |
| Lint | ✅ Pasa | `npm run lint`, exit 0 |
| Rutas | ✅ 24 rutas renderizan | Barrido a 1440 px autenticado y 390 px invitado |
| Responsive | ✅ Sin recortes visibles | 320, 360, 375, 390, 844×390 y 1440 px |
| Accesibilidad automatizada | ✅ 0 violaciones axe | Rutas y modales en estados estables |
| PWA local | ✅ Instalable, sin errores de instalación | Manifest válido, service worker activo, `Page.getInstallabilityErrors` vacío |
| Seguridad de dependencias | ⚠️ 8 vulnerabilidades residuales | 4 high y 4 moderate, con origen transitivo en Firebase/gRPC y Workbox |
| Rendimiento | ⚠️ Aceptable en local, main bundle alto | FCP 300 ms / LCP 500 ms sin throttling; main 783.13 kB tras retirar Firebase Analytics sin uso |
| Funcionalidad real | ⚠️ Parcial verificada | Compra/comprobante/admin probados con backend real; login, consultas, PDFs y pagos reales siguen fuera de esta prueba |

**Entorno de prueba:** Windows, Node.js v24.11.1, npm 11.6.2, Chromium controlado por CDP en el puerto 9333, axe-core local y preview de producción en `http://localhost:4173`. Durante la Fase 3 el backend FastAPI no respondió; en la verificación posterior de comprobantes se usó FastAPI + PostgreSQL reales en `127.0.0.1:8000`. Los 502 de la Fase 3 fueron de entorno, no una regresión del frontend.

**Método:** lectura del código, inspección del DOM y de la red, capturas en resoluciones reales, pruebas de teclado y foco, `axe.run`, `Page.getInstallabilityErrors`, build/lint, `npm audit` y `pytest`. No se usó Playwright; las pruebas de comprobantes se hicieron con la API real, PostgreSQL y el navegador de la sesión.

---

## B. Cambios confirmados

No se rediseñó la interfaz ni se cambió la identidad visual por preferencia personal. Los cambios de esta fase fueron correctivos y quedaron verificados:

| Área | Cambio | Archivos principales | Verificación |
|---|---|---|---|
| Layout 320 px | Se añadió `min-w-0` al contenedor de la columna principal para que el formulario y el hero puedan encogerse por debajo del ancho de su contenido mínimo. Antes el contenido medía 358 px en un viewport de 320 px y quedaba recortado por `overflow-x: clip`. | `frontend/src/pages/Home.jsx` | A 320 px: hero, párrafo y formulario miden 288 px; documento 320 px; sin recortes; axe limpio |
| Tap target del logo | El botón «Bot DNI» del header pasó a `min-h-11` (44 px). | `frontend/src/components/Header.jsx` | Auditoría de controles visible: ningún botón/input/select/textarea por debajo de 24×24 px en 390 y 1440 px |
| Pestañas de búsqueda | `SearchBar` usa `role=tablist`, `role=tab`, `role=tabpanel`, `aria-selected`, `aria-controls` y navegación con flechas/Home/End. | `frontend/src/components/SearchBar.jsx` | Cambio DNI/nombre con teclado y clic; axe limpio |
| Tarjetas clicables | Se sustituyeron `div` clicables por controles reales o botones superpuestos con etiqueta accesible: resultados populares, carga facial, previsualizaciones del generador, tarjetas de teléfono, QR de pago y copia de DNI de padre/madre. | `Home.jsx`, `Facial.jsx`, `GeneratorReniec.jsx`, `TelefonoDNI.jsx`, `CreditShop.jsx`, `ResultCard.jsx`, `ConsultSurface.jsx` | Activación con Enter/Espacio, foco visible y axe sin violaciones |
| Modales | Se añadieron nombres accesibles, trampa de foco, Escape, restauración de foco y cierres de 44 px donde correspondía: términos, guía de carga, promociones, créditos ilimitados y modales del admin. | `TermsModal.jsx`, `UploadGuidelinesModal.jsx`, `PromoModal.jsx`, `UnlimitedExpiredModal.jsx`, `admin/SettingsManagement.jsx`, `admin/HistorialAdmin.jsx`, `ui/Modal.jsx`, `ui/ModalElements.jsx` | Foco inicial dentro, Tab atrapado, Escape cierra y devuelve el foco; axe limpio en los modales accesibles |
| Navegación de escritorio | El sidebar se expone como diálogo, bloquea el scroll de fondo, atrapa el foco y se cierra con Escape; el disparador declara `aria-controls`. | `Sidebar.jsx`, `Header.jsx` | 22 pulsaciones de Tab atrapadas; cierre con Escape; foco devuelto a `#sidebar-toggle-btn` |
| Navegación móvil | El bottom sheet declara diálogo y nombre, enfoca al abrir, atrapa el foco, cierra con Escape y devuelve el foco al botón «Menú». | `MobileNav.jsx` | 20 Tab atrapados; foco devuelto; sin desbordes; axe limpio a 320 y 390 px |
| Admin | Se eliminó el `main` anidado, se añadió una región desplazable con foco y se corrigieron atributos del sheet móvil y `aria-current` de la navegación. | `admin/AdminDashboard.jsx` | `/admin` autenticado renderiza contenido, sin `main` duplicado, axe limpio |
| Semántica de progreso y contraste | La guía de carga usa `role=progressbar` con `aria-valuemin/max/now`; se corrigieron contrastes del modal de ayuda y de la propia guía. | `UploadGuidelinesModal.jsx`, `HelpModal.jsx` | axe limpio en estado estable; captura visual revisada |
| Motion | Se retiraron `ScrollTrigger` y `useGSAP` del módulo GSAP; Lenis se integra con el ticker de GSAP y respeta `prefers-reduced-motion`. | `frontend/src/lib/gsap.js`, `frontend/src/components/ScrollProvider.jsx`, `index.css` | Con reduced motion: `lenis` ausente, `scroll-behavior: auto`, transición de 0.01 ms |
| Dependencias | Actualización dentro de semver de axios, Firebase, PostCSS, React Router y Vite; lockfile regenerado. No se aplicaron cambios forzados ni downgrades que rompan la app. | `frontend/package.json`, `frontend/package-lock.json` | Build y lint pasan; audit baja de 30 a 8 vulnerabilidades |

**Cambio de layout más importante:** el defecto de 320 px era real y no lo detectaban las comprobaciones basadas solo en `document.scrollWidth`, porque `body` recorta el desborde horizontal. Se detectó comparando los rectángulos de los elementos visibles contra el viewport, y se corrigió en la raíz del grid, no ocultando el síntoma.

---

## C. Funcionalidades

### Rutas verificadas

Se recorrieron las 24 rutas declaradas en `App.jsx`:

| Grupo | Rutas | Estado de interfaz |
|---|---|---|
| Consulta | `/` | Formulario DNI/nombre, pestañas, selector básico/premium, resultados populares y modales |
| Cuenta e historial | `/historial`, `/creditos`, `/tienda` | Guard de acceso, estados vacíos y estructura de compra |
| Consultas especiales | `/infoglobal`, `/generador`, `/familiares`, `/telefono`, `/policiales`, `/delitos`, `/fiscalia`, `/actas`, `/sunat`, `/propiedades`, `/recetas`, `/pagos-reales`, `/venezolanos`, `/estudios`, `/gastos`, `/descansos`, `/vehiculos`, `/facial` | Renderizan su interfaz; las llamadas de datos quedan bloqueadas por el backend |
| Legal | `/terminos` | Modal obligatorio de términos; sin cierre por overlay/Escape; guarda `terms_accepted` |
| Administración | `/admin` | Guard de rol; dashboard, navegación y regiones del panel |
| Fallback | `*` | Redirección a `/` |

### Lo que sí se probó

- Render de todas las rutas, sin pantallas en blanco ni excepciones no capturadas en los recorridos automatizados.
- Navegación por header, sidebar de escritorio, bottom sheet móvil, menú de admin y rutas protegidas.
- Apertura del modal de acceso al entrar directamente a una ruta protegida como invitado. El modal permanece abierto mientras la sesión no existe; la ruta se normaliza a `/`.
- `/admin` como invitado redirige al inicio sin abrir el modal, comportamiento silencioso ya definido.
- Formulario de términos: el checkbox habilita «Continuar» y el estado se persiste en `localStorage`.
- Pestañas de búsqueda, cambio de modo, interacción con los campos y foco. La consulta real no se completó porque el backend/captcha no está operativo.
- Cierres de modales con Escape y con botón, restauración de foco y bloqueo del scroll de fondo en los casos aplicables.

### Lo que no se pudo verificar

- Login real con Firebase, Google o credenciales; creación/renovación de sesión y cierre de sesión.
- Consultas DNI/nombre contra el proveedor, captcha/Turnstile, créditos, historial, admin y cualquier operación de escritura.
- Pagos, QR, compra de créditos y conciliación.
- Generación/descarga de PDFs, visor PDF, carga y procesamiento facial, descargas TXT y archivos estáticos.
- Reglas de autorización del servidor y protección real de datos personales. Los guards del frontend son UX, no una frontera de seguridad.

**Resultado funcional:** la interfaz está completa y es navegable; la funcionalidad de negocio queda pendiente de integración y prueba con servicios reales.

---

## D. Diseño

### Sistema visual

Se mantuvo la dirección de la Fase 2: superficies neutras, tipografía Inter, un único acento azul, bordes y radios consistentes, sombras discretas y ausencia de decoraciones azules gratuitas. El modo oscuro y el claro comparten jerarquía y tokens de Tailwind v4 definidos en `@theme`.

- Header compacto con identificador, acceso y control de tema; en móvil el menú se resuelve con bottom sheet.
- Jerarquía de la home: un `h1` claro, subtítulo, pestañas, formulario, selector de tipo de consulta y enlaces secundarios.
- Botones primarios blancos/oscuros según tema; acciones secundarias con borde; estados de foco visibles.
- Formularios con etiquetas o nombres accesibles, campos principales de 44 px y mensajes de validación cuando el flujo lo permite.
- Modales sin blur de fondo, con cabecera, contenido desplazable y cierre táctil amplio.
- Tablas y paneles del admin contenidos en regiones con scroll propio; no se modificó su lenguaje visual.

### Responsive

| Viewport | Cobertura | Resultado |
|---|---|---|
| 320×720 | Home y rutas públicas; barrido de las 24 rutas con sesión sembrada para recortes | 0 elementos visibles recortados tras el fix; home con contenido de 288 px y axe limpio |
| 360 y 375 px | Home (ancho del formulario) | Sin desbordes; el formulario se adapta |
| 390×844 | Las 24 rutas como invitado | Sin desbordes; 0 violaciones axe; guards en rutas protegidas |
| 844×390 (landscape) | Rutas públicas | Sin desbordes horizontales |
| 1440×900 | Las 24 rutas autenticadas | Sin desbordes; jerarquía y sidebar correctos |

El defecto de 320 px se manifestaba como recorte del párrafo, del botón de búsqueda y del enlace «Apoyar con Yape». La corrección permite que el contenido llegue a 288 px útiles. A 320 px el botón de búsqueda muestra solo la flecha, con nombre accesible; es una adaptación deliberada, no una pérdida de función.

### Estados

Se revisaron carga, vacío, error, modales y transiciones. Los estados vacíos conservan títulos semánticos; los errores de red no producen pantallas en blanco. La indisponibilidad del backend impide valorar la calidad de los datos y de algunos mensajes de error específicos, pero no se observó un fallo de render.

---

## E. Rendimiento

### Build de producción

| Artefacto | Tamaño | Gzip |
|---|---:|---:|
| `index-*.js` (entrada) | 783.13 kB | 251.51 kB |
| `index-*.css` | 162.14 kB | 23.78 kB |
| `PdfViewer-*.js` (lazy) | 422.77 kB | 124.62 kB |
| `jspdf.es.min-*.js` (lazy) | 399.06 kB | 129.60 kB |
| `html2canvas-*.js` (lazy) | 199.21 kB | 46.48 kB |
| Precache PWA | 56 entradas, 1.59 MiB | — |

El build termina en 3.95 s. Vite mantiene la advertencia de chunk principal mayor de 500 kB. La fusión de vendor en la entrada con Vite 8.4/Rolldown hace que el número del `index` no sea comparable de forma aislada con el build anterior, pero el total inicial sigue siendo alto y conviene dividirlo.

### Métricas locales

Medición en Chromium contra el preview de producción local, sin throttling de red:

| Escenario | FCP | LCP | CLS | Load | Long tasks |
|---|---:|---:|---:|---:|---:|
| Sin throttling | 300 ms | 500 ms | 0 | 189.9 ms | 5 / 359 ms total, máx. 96 ms |
| CPU 4× | 1,104 ms | 2,900 ms | 0.0118 | — | 12 / 4,436 ms total, máx. 512 ms |

La transferencia inicial sin throttling fue de 317,876 B en 22 recursos. La segunda pasada con CPU 4× reutilizó recursos en caché, por lo que su transferencia no es representativa. **Estas cifras son de laboratorio local; no son datos de campo ni garantizan Core Web Vitals en producción.**

El LCP observado es texto, no una imagen. El CLS es 0 en la pasada normal y 1.18 % con CPU 4×, por debajo del umbral de 10 %. El coste de CPU y las tareas largas confirman que el main bundle y la hidratación son el principal margen de optimización.

### PWA

- Manifest válido: nombre, `short_name`, `id`, `start_url` y `scope` en `/`, `display: standalone`, `lang: es`, tema/fondo `#0B0B0D`.
- Iconos 192×192 (10,224 B), 512×512 (49,747 B) y maskable 512×512 (33,942 B).
- Service worker activo y controlando la página; `Page.getInstallabilityErrors` devolvió `[]`.
- Los chunks JS pesados de PDF (`PdfViewer`, jsPDF, html2canvas) están excluidos del precache. Permanecen en el precache helpers pequeños y el CSS del visor; es un residuo a revisar al crecer la app, no un fallo funcional.
- No se probó navegación offline completa ni instalación desde un dispositivo real.

### Motion

Se confirmó que con `prefers-reduced-motion: reduce` Lenis no se inicializa, `scroll-behavior` pasa a `auto` y las transiciones CSS quedan en 0.01 ms. Con la preferencia normal, Lenis está activo. No se observaron bloqueos ni errores de motion en las rutas auditadas.

---

## F. Errores encontrados

### Corregidos

| Severidad | Hallazgo | Corrección | Verificación |
|---|---|---|---|
| Alta | Home se recortaba a 320 px: el grid no permitía encoger la columna y el contenido medía 358 px dentro de 320 px; `body` ocultaba el desborde y las pruebas automáticas no lo veían. | `min-w-0` en la columna principal de `Home.jsx` | Contenido de 288 px, documento de 320 px, sin recortes y axe limpio |
| Media | El logo de inicio medía 53×23 px, por debajo del objetivo táctil de 44 px. | `min-h-11` en el botón del logo | Auditoría de controles: sin elementos interactivos por debajo de 24×24 px en 390 y 1440 px |
| Media | Varias tarjetas clicables eran `div` sin teclado ni nombre accesible. | Botones superpuestos o `role=button` con `tabIndex`, Enter/Espacio, etiqueta y foco visible | axe limpio; activación por teclado revisada |
| Media | Modales sin nombre accesible, sin trampa de foco o sin restauración de foco; cierres pequeños. | Nombres `aria-label`/`aria-labelledby`, `Modal` con cierre de 44 px, foco inicial y retorno, Escape selectivo | Pruebas de foco y axe en términos, guía, acceso, admin y sidebar |
| Media | El modal de términos mostraba un cierre muerto cuando el cierre estaba deshabilitado. | `showCloseButton={false}` | No hay controles de cierre; Escape/overlay no cierran; axe limpio |
| Media | `/admin` tenía un `main` anidado y una región desplazable sin foco. | Shell sin `main` duplicado y región con `tabIndex=0` y nombre | `/admin` autenticado sin violaciones axe |
| Baja | Encabezados de sección usaban `h3` sin `h2` previo en historial. | Jerarquía corregida | Un solo `h1` y orden de encabezados en las rutas auditadas |
| Baja | Contraste insuficiente en textos secundarios del modal de ayuda y de la guía. | Tokens de color ajustados | axe sin `color-contrast` en estado estable |
| Baja | `ScrollTrigger` y `useGSAP` se importaban sin uso, añadiendo peso y complejidad. | Eliminados; Lenis conserva su integración con GSAP | Build y lint pasan; reduced motion verificado |

### Encontrados y no resueltos

1. **Backend no disponible durante la Fase 3.** Las llamadas de datos fallaban con 502 en ese momento. En la verificación posterior se levantó y se probaron compra, comprobante, permisos y listado admin; el resto de flujos sigue pendiente (ver K).
2. **Vulnerabilidades residuales:** 8 (4 high, 4 moderate) en Firebase/Firestore/gRPC y en la cadena de build de Workbox. La corrección requiere cambios mayores o downgrades incompatibles; no se aplicaron a la fuerza.
3. **Main bundle de 783.13 kB** y advertencia de Vite. Es el principal riesgo de rendimiento en redes lentas y CPU baja.
4. **Sin cabeceras de seguridad declaradas** en los `vercel.json` auditados (CSP, `X-Content-Type-Options`, `Referrer-Policy`, etc.). Vercel puede añadir algunas en el borde, pero no están versionadas ni verificadas.
5. **PromoModal no es alcanzable en local** porque `/api/banners` devuelve 502. Su semántica y lint están corregidos, pero no se probó en ejecución real.
6. **Error de parseo en `/tienda` con 502:** el fetch intenta leer JSON de una respuesta no JSON y registra un `SyntaxError` en consola. La página no se rompe, pero el mensaje no es específico. Queda como mejora de manejo de errores dependiente de la integración.
7. **Dominio de producción sin confirmar:** el canonical/OG usa `https://bot-dni.vercel.app`, mientras el repositorio contiene referencias a `infodni.online`. Debe fijarse el dominio definitivo antes de publicar.
8. **Cobertura backend:** en la verificación final se instaló `pytest` y se ejecutaron **141 pruebas, todas correctas**, incluidas 6 nuevas de comprobantes. Persisten sin prueba automatizada las migraciones contra una base vacía y los flujos E2E de navegador.
9. **Pruebas de accesibilidad y PWA limitadas:** no se usó lector de pantalla real, dispositivo móvil físico ni prueba offline completa.

---

## G. Dependencias

### Actualizaciones aplicadas

| Paquete | Antes | Después | Tipo |
|---|---:|---:|---|
| `axios` | 1.18.1 | 1.22.0 | minor/patch dentro de semver |
| `firebase` | 12.9.0 | 12.19.0 | minor |
| `postcss` | 8.5.15 | 8.5.34 | patch |
| `react-router-dom` | 7.18.0 | 7.18.7 | patch |
| `vite` | 8.1.0 | 8.4.1 | minor |
| `vite-plugin-pwa` | 1.3.0 | 1.3.0 | sin cambio |

El lockfile registra 84 paquetes modificados, 3 añadidos y 3 eliminados. No se usó `npm audit fix --force`. El build y el lint posteriores pasan.

### Auditoría final

`npm audit` en `frontend` reporta **8 vulnerabilidades: 4 high y 4 moderate**. Proceden de:

- `firebase` → `@firebase/firestore` / `@firebase/firestore-compat` → `@grpc/grpc-js`.
- `vite-plugin-pwa` → `workbox-build` → `glob` / `minimatch` (cadena de build).

La auditoría inicial era de 30 vulnerabilidades (2 critical, 17 high, 10 moderate, 1 low). La reducción se logró con actualizaciones compatibles. Las restantes exigen una versión mayor de Firebase o un downgrade de `vite-plugin-pwa` que rompería la configuración actual; se documentan en lugar de forzar una solución inestable.

### Backend

Python 3.14.2 y FastAPI 0.128.8 están instalados. En la verificación final se ejecutó la suite `pytest` del repositorio: **141 pruebas correctas**, 6 de ellas nuevas para comprobantes. Los archivos `.env` y `serviceAccountKey.json` están correctamente ignorados por Git; no se expusieron credenciales durante la auditoría.

---

## H. Seguridad y accesibilidad

### Accesibilidad

| Comprobación | Cobertura | Resultado |
|---|---|---|
| axe-core | 24 rutas a 1440 px autenticado | 0 violaciones |
| axe-core | 24 rutas a 390 px invitado | 0 violaciones; rutas protegidas validaron el modal de acceso |
| axe-core | Home y menú a 320 px; modales de acceso, términos, ayuda y guía | 0 violaciones en estado estable |
| Teclado | Sidebar, sheet móvil, auth, términos, ayuda y guía | Foco atrapado, Escape y restauración verificados |
| Objetivos táctiles | Botones/inputs/select/textarea en 24 rutas a 390 y 1440 px | 0 controles visibles por debajo de 24×24 px; cierres principales de 44 px |
| Reduced motion | `prefers-reduced-motion: reduce` | Lenis desactivado, scroll nativo, transiciones reducidas |
| Jerarquía | Rutas de escritorio y móvil | Un `h1` por página; sin `main` duplicado en admin |

Los enlaces de texto en línea no se forzaron a 44 px, porque la WCAG 2.2 permite excepciones para contenido en línea; los controles de acción sí se ampliaron. Las tarjetas usan botones superpuestos con etiquetas específicas, de modo que el foco no queda en un contenedor sin nombre.

**Limitaciones:** axe detecta problemas automatizables, no toda la accesibilidad. No se probó con VoiceOver, NVDA o TalkBack, ni con usuarios reales. La validación de contraste durante animaciones de entrada puede fluctuar momentáneamente; los estados estables auditados están limpios.

### Seguridad

- Los guards de rutas (`RequireAuth`, `RequireAdmin`) son controles de experiencia. La autorización, los créditos, el historial y los datos personales **deben** validarse en el backend; el cliente no es una frontera de seguridad.
- No se encontró `dangerouslySetInnerHTML` en `frontend/src`. Los enlaces con `target=_blank` revisados incluyen `rel=noreferrer` o `noopener noreferrer`.
- La clave de Firebase del cliente es pública por diseño; no es un secreto de servidor. No se encontraron claves privadas, service accounts ni secretos de backend en el frontend.
- Los errores 502 no mostraron datos sensibles ni trazas internas en la interfaz; sí generan mensajes genéricos y, en `/tienda`, un parseo de JSON no controlado.
- No hay CSP ni cabeceras de seguridad versionadas en los `vercel.json` revisados. Es una brecha de endurecimiento pendiente, no una vulnerabilidad explotada en las pruebas.
- Las 8 vulnerabilidades residuales de dependencias se detallan en la sección G. No se aplicó `--force`.

---

## I. Pendientes

### P0 — Imprescindibles para entrega end-to-end

1. Levantar el backend y ejecutar el recorrido completo: login Firebase/Google, captcha, consulta DNI/nombre, créditos, historial, admin, pagos, PDFs y facial.
2. Verificar autorización y aislamiento de datos en el servidor, incluidos admin y descargas estáticas.
3. Confirmar el dominio definitivo y alinear canonical, Open Graph, PWA y variables de entorno.
4. Validar el backend con una base de datos real y una suite de pruebas; instalar `pytest` y resolver el `bot.db` de 0 bytes si corresponde.

### P1 — Antes de una entrega pública

5. Dividir el main bundle (783.13 kB) y reevaluar el coste de hidratación; repetir Lighthouse/Core Web Vitals con red y CPU representativas.
6. Planificar la actualización mayor de Firebase y de la cadena de `vite-plugin-pwa` para eliminar las 8 vulnerabilidades residuales.
7. Añadir cabeceras de seguridad en el hosting (CSP compatible con Firebase/analytics, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`) y revisar cookies/almacenamiento.
8. Probar `PromoModal` con banners reales y corregir el manejo de respuestas no JSON en `/tienda` y endpoints similares.
9. Verificar instalación/offline de la PWA en un dispositivo real y confirmar que el precache de helpers PDF sigue siendo adecuado.

### P2 — Calidad continua

10. Pruebas con lector de pantalla, dispositivo móvil físico y usuarios; mantener axe en CI.
11. Añadir Playwright u otra suite E2E reproducible al repositorio; las pruebas de esta fase fueron scripts de auditoría temporales.
12. Instrumentar RUM para métricas de campo y revisar el comportamiento bajo redes lentas.
13. Revisar el precache de CSS/helpers del visor PDF para reducir el peso de instalación.

---

## J. Estado de entrega

| Criterio | Estado |
|---|---|
| Código, build y lint | ✅ Aprobado |
| Diseño y responsive (320–1440 px) | ✅ Aprobado en las rutas y estados probados |
| Accesibilidad automatizada | ✅ Aprobada; quedan pruebas manuales |
| Navegación, modales y foco | ✅ Aprobados en los flujos alcanzables |
| PWA local | ✅ Manifest e instalabilidad sin errores; offline no probado |
| Rendimiento | ⚠️ Aceptable en local; main bundle y tareas largas mejorables |
| Seguridad de dependencias | ⚠️ 8 residuales; sin cambios forzados |
| Compra de créditos y comprobantes | ✅ Verificada con backend real, sin pago real |
| Resto de integración backend/Firebase/pagos | ⚠️ Parcial; no se repitieron todos los flujos |
| Validación end-to-end del negocio | ❌ No realizada |

**Entrega del frontend:** aprobada con reservas. La Fase 3 corrigió los defectos visuales y de accesibilidad encontrados, dejó el build y el lint en verde y verificó la PWA local. No se detectaron recortes visibles en 320 px después del último fix.

**Entrega del sistema:** no aprobada todavía de extremo a extremo. El motivo no es el diseño ni el build: es la ausencia del backend y de los servicios externos, más las vulnerabilidades residuales, el tamaño del bundle y la configuración de producción. No se declara terminado lo que no pudo probarse.

**Condición para cerrar la Fase 3 sin reservas:** restaurar backend y servicios, ejecutar el recorrido funcional completo con datos de prueba, confirmar dominio y cabeceras, y repetir las pruebas de rutas, formularios, responsive, consola/red y accesibilidad sobre el entorno real.

---

## K. Corrección de comprobantes de pago y verificación final

Esta sección se ejecutó después de la Fase 3, ya con FastAPI en `127.0.0.1:8000` y PostgreSQL disponible. Sustituye, para el flujo de compra y comprobantes, las conclusiones históricas de «backend no disponible».

### K.1 Causa exacta

El fallo no era de CSS ni del componente que mostraba la imagen. El flujo anterior hacía lo siguiente:

1. Intentaba subir el comprobante a ImgBB. Si la clave o la subida fallaban, lo guardaba en `backend/static/receipts/<uuid>.<ext>`.
2. En la base de datos guardaba únicamente la URL `/api/static/receipts/<archivo>`.
3. El disco de Render es efímero: al reiniciar o desplegar, los archivos desaparecían, pero la URL seguía en `credit_purchases.receipt_image_url`.
4. El frontend renderizaba esa URL con un `<img>` público. Cuando el archivo ya no existía, aparecía la imagen rota.
5. El respaldo en ImgBB era público por diseño, de modo que el comprobante quedaba accesible a quien tuviera la URL.

En la base actual hay **14 comprobantes locales cuyo archivo ya no existe**; son pérdidas reales del almacenamiento efímero y no se pueden reconstruir. El sistema ahora los muestra como no disponibles, sin inventar ni sustituir la imagen.

### K.2 Solución implementada

| Capa | Cambio | Archivo |
|---|---|---|
| Subida | El comprobante se normaliza a JPEG con `read_limited_image_upload` y se guarda directamente como bytes; ya no se sube a ImgBB ni se escribe en disco. | `backend/main.py` |
| Base de datos | Nueva tabla `credit_purchase_receipts(purchase_id PK, image_data BYTEA, mime_type, created_at, FK ON DELETE CASCADE)`. La compra y el comprobante se confirman en una sola transacción. | `backend/database.py` |
| Descarga | Nuevo `GET /api/admin/purchases/{id}/receipt?thumbnail=false`, protegido con `get_current_admin`. Devuelve el BYTEA con `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff` y `Content-Disposition: inline`. | `backend/main.py` |
| Miniaturas | `miniatura_jpeg()` genera JPEG de hasta 480 px con LANCZOS para el listado, sin cargar las imágenes completas en todas las tarjetas. | `backend/image_convert.py` |
| Estáticos | `ProtectedStaticFiles` bloquea todo `/api/static/receipts/*` salvo los banners `banner_*`. Los comprobantes ya no tienen URL pública. | `backend/main.py` |
| Migración legada | Si la fila no tiene BYTEA, el endpoint lee un archivo local seguro o una URL HTTPS allowlisted (`i.ibb.co`, `firebasestorage.googleapis.com`), valida el MIME real, limita a 8 MiB, no sigue redirecciones y guarda una copia privada. | `backend/main.py` |
| Frontend | `useReceiptImage` descarga con `Authorization: Bearer`, crea un object URL y lo revoca al desmontar. El detalle y el visor ampliado usan ese blob; la lista usa un thumbnail lazy con `IntersectionObserver`. | `frontend/src/components/admin/ReceiptImage.jsx` |
| Admin | El detalle y las tarjetas dejaron de construir URLs públicas y usan `ReceiptPreview`/`ReceiptThumbnail`. | `frontend/src/components/admin/CreditRequests.jsx` |
| Capas | `Z_INDEX.lightbox = 300`, por encima del modal de detalle (`modalAbove = 200`), para que el visor reciba foco y Escape correctamente. | `frontend/src/lib/zIndex.js` |

El endpoint no acepta IDs de otros usuarios ni permite acceso anónimo: resuelve el comprobante por `purchase_id` y exige rol administrativo. El frontend nunca recibe una URL pública que pueda reutilizar sin token.

### K.3 Permisos y privacidad

| Prueba | Resultado |
|---|---|
| `GET /api/admin/purchases/44/receipt` sin token | `401` |
| Con token de usuario normal | `403` |
| Con token de administrador | `200`, `image/jpeg`, 49 545 B, `cache-control: private, no-store`, `nosniff` |
| `GET /api/admin/purchases` con usuario normal | `403` |
| URL pública antigua del comprobante | `404` |
| Archivo de banner público | `200` |
| Solicitud sin archivo (ID 47) | `404`; la UI muestra «El archivo no está disponible» |

Los comprobantes nuevos no se escriben en el sistema de archivos ni se envían a servicios de imágenes. La única copia es el BYTEA de PostgreSQL, accesible por el endpoint administrativo. Los banners siguen públicos porque son recursos de marketing, no comprobantes.

### K.4 Estado de los 27 comprobantes existentes

| Situación | Cantidad | Comportamiento |
|---|---:|---|
| Guardados en PostgreSQL | 12 | Se sirven por el endpoint privado; incluye el último comprobante de ImgBB migrado al abrirlo |
| URL local perdida (disco efímero) | 14 | `404` honesto y fallback visual; no hay archivo que recuperar |
| Sin comprobante asociado | 1 | `404` honesto y fallback visual |
| ImgBB pendiente de migrar | 0 | Todos los recuperables ya se migraron |

Los 14 archivos perdidos no se pueden restaurar desde el repositorio ni desde Render. Para esos casos la solución de producto pendiente es habilitar que el usuario vuelva a subir el comprobante; no se implementó un reemplazo ficticio.

### K.5 Pruebas realizadas

| Prueba | Evidencia |
|---|---|
| Suite backend | `python -m pytest tests/unit -q` → **141 passed**; se añadieron 6 pruebas de comprobantes |
| Compra segura sin pago real | Solicitudes sintéticas 48 y 49 creadas con el plan Promo 1 Sol y un comprobante de prueba; sin aprobación, sin créditos y eliminadas después |
| Subida y almacenamiento | `receipt_image_url = null`; fila BYTEA con JPEG normalizado; la ruta pública devuelve `404` |
| Recuperación admin | `200 image/jpeg`; 49 545 B en la solicitud 44; miniatura 306×480 y original 1020×1600 (misma relación de aspecto) |
| Listado admin | La tarjeta carga la miniatura autenticada solo al acercarse al viewport; las solicitudes sin archivo muestran el icono de no disponible |
| Detalle admin | La imagen se carga con token, sin URL pública; el botón «Ampliar» abre el visor |
| Visor ampliado | Imagen a 476×747 en un viewport de 542 px, con scroll interno y proporción intacta; el texto del comprobante se lee con claridad |
| Cierre del visor | Escape cierra solo el visor y devuelve el foco a «Ampliar»; el detalle permanece abierto |
| Comprobante ausente | La solicitud 47 muestra «El archivo no está disponible. / No está registrado o ya no existe.», sin imagen de ejemplo |
| Permisos | 401 anónimo, 403 usuario normal, 200 admin; listado admin también 403 para usuario normal |
| Limpieza | 27 compras totales; 0 solicitudes de prueba restantes; 0 filas de comprobante de prueba |
| Regresión frontend | `npm run lint` → exit 0; `npm run build` → exit 0 |

El comprobante sintético usado medía 900×620 y estaba rotulado «COMPROBANTE DE PRUEBA / NO ES UN PAGO REAL». Se eliminó junto con las solicitudes de prueba; no se usó ningún comprobante real como ejemplo ni se aprobó ningún pago.

### K.6 Visualización y fallback

- El detalle conserva la proporción con `object-contain`; un comprobante vertical 1020×1600 no se deforma.
- El visor ampliado usa el ancho disponible y scroll vertical, en lugar de encoger la imagen hasta hacer ilegible el texto. En el viewport de prueba se mostró a 476×747 px.
- La miniatura del listado usa `object-cover` para ocupar la tarjeta; no es la imagen de revisión, sino una ayuda de identificación. El detalle siempre abre el original.
- Si la petición devuelve `404`, `401/403` o falla la red, el componente muestra un estado distinto y honesto. En `missing` no ofrece reintento porque el archivo no existe; en `failed` sí permite reintentar.
- No se encontró ningún `getImageUrl` residual ni una URL pública de comprobante en el frontend.

### K.7 Dependencias, bundle y deuda técnica

`npm audit --omit=dev` sigue reportando **4 vulnerabilidades high**. `npm audit` completo reporta **8: 4 high y 4 moderate**. No son ocho fallos independientes: son cuatro nodos afectados por cadena en producción y cuatro nodos de la cadena de build.

| Cadena | Versiones | Estado |
|---|---|---|
| `firebase` → `@firebase/firestore` / `@firebase/firestore-compat` → `@grpc/grpc-js` | `firebase@12.19.0`, `@firebase/firestore@4.17.2`, `@grpc/grpc-js@1.9.16` | 4 high. Firestore fija `@grpc/grpc-js ~1.9.0`; incluso Firestore 4.20.0 mantiene esa restricción. El `fix` de npm propone degradar Firebase a 9.14.0 |
| `vite-plugin-pwa` → `workbox-build` → `glob` → `minimatch` | `vite-plugin-pwa@1.3.0`, `workbox-build@7.4.1`, `glob@11.1.0`, `minimatch@10.2.6` | 4 moderate, solo build. `vite-plugin-pwa@2.0.0` no declara soporte para Vite 8 y Workbox sigue usando `glob` 11 |

Advisories principales: `GHSA-m9gg-hp2v-232j` (gRPC, high) y `GHSA-f596-whhp-79r4` (gRPC, low); `GHSA-3g3m-2fjr-6pw4` (glob) y `GHSA-g3hv-75wg-m249` / `GHSA-c859-jr93-m5j4` (minimatch).

No se aplicó `npm audit fix --force` porque degradaría Firebase a 9.14.0 (salto mayor) y/o cambiaría `vite-plugin-pwa` a una versión incompatible con Vite 8. Tampoco se forzó un override de `@grpc/grpc-js` 1.13.6 ni de `glob` 13: son cambios mayores dentro de dependencias transitivas y no se validó su compatibilidad con Firestore/Workbox. Las cuatro moderate son de herramientas de build y no forman parte del bundle servido al navegador.

**Bundle:** la entrada principal bajó de **800.73 kB (257.13 kB gzip)** a **783.13 kB (251.51 kB gzip)** al retirar Firebase Analytics, que estaba inicializado pero no se usaba; la analítica de producto la aporta Vercel Analytics. La reducción es de 17.6 kB (2.2 %). Vite mantiene la advertencia de chunk >500 kB. El resto del peso está en Firebase Auth y el shell de React; dividirlo exige diferir la autenticación y no se hizo sin volver a probar login/Google.

La suite backend ya existe y pasa, pero las pruebas de navegador de esta revisión siguen siendo comprobaciones manuales/automatizadas con el navegador de la sesión, no una suite E2E versionada. Persiste como deuda de CI.

### K.8 Archivos modificados en esta corrección

| Archivo | Cambio |
|---|---|
| `backend/main.py` | Endpoint privado, bloqueo de estáticos, carga/migración legada, subida sin ImgBB |
| `backend/database.py` | Migración de tabla, guardado/lectura privada y transacción atómica |
| `backend/image_convert.py` | Generación de miniaturas JPEG |
| `backend/tests/unit/test_receipt_storage.py` | 6 pruebas de privacidad, MIME, migración, traversal y cabeceras |
| `frontend/src/components/admin/ReceiptImage.jsx` | Hook autenticado, thumbnail lazy, estados honestos y visor ampliado |
| `frontend/src/components/admin/CreditRequests.jsx` | Integración del detalle y la lista con los nuevos componentes |
| `frontend/src/lib/zIndex.js` | Capa `lightbox` |
| `frontend/src/firebaseConfig.js` | Retiro de Firebase Analytics no usado |
| `INFORME_FINAL_PROYECTO.md` | Esta sección y actualización del estado |

### K.9 Pendientes reales

1. **Comprobantes perdidos:** 14 archivos locales ya no existen. Hay que definir un flujo de re-subida para esos usuarios; no se puede recuperar el byte original.
2. **Copias antiguas en ImgBB:** ya no hay ninguna URL de ImgBB referenciada, pero una copia antigua pudo quedar cacheada fuera del sistema. No es recuperable ni borrable desde este repositorio.
3. **Bundle:** 783.13 kB iniciales. La siguiente optimización segura sería cargar Firebase Auth bajo demanda al abrir el modal de acceso, con prueba previa de email/Google.
4. **Dependencias:** mantener seguimiento de Firestore/gRPC y de Workbox; no forzar overrides hasta que sus mantenedores publiquen versiones compatibles.
5. **E2E:** convertir las comprobaciones manuales de compra, permisos y visor en una suite Playwright reproducible en CI.
6. **Retención:** definir cuánto tiempo se conservan los BYTEA y cómo se eliminan cuando se borra una compra (hoy la FK `ON DELETE CASCADE` lo hace automáticamente).

### K.10 Veredicto de esta corrección

El defecto de imágenes quedó corregido en la causa, no ocultado en la UI: los comprobantes nuevos son privados, sobreviven a reinicios, se recuperan con autorización y se visualizan sin deformarse. Los comprobantes antiguos recuperables se migraron; los perdidos se muestran honestamente como no disponibles. No se sustituyó ningún comprobante real por una imagen de ejemplo.

La compra de prueba no movió dinero ni otorgó créditos y fue eliminada. La compra real, los pagos y la aprobación de créditos no se alteraron.

---

### Trazabilidad de las verificaciones principales

- `cd frontend && npm run build` → exit 0; main 783.13 kB (251.51 kB gzip); 56 entradas de precache; advertencia de chunk principal.
- `cd backend && python -m pytest tests/unit -q` → **141 passed**, incluidas 6 pruebas de comprobantes.
- `cd frontend && npm run lint` → exit 0.
- `cd frontend && npm audit` → 8 vulnerabilidades (4 high, 4 moderate); `--omit=dev` → 4 high.
- API real: 401 anónimo, 403 usuario normal, 200 admin, 404 comprobante ausente; URL pública antigua 404.
- Preview de producción en `http://localhost:4173`; barrido de rutas y modales mediante CDP y axe-core.
- Revisión de código de `Home`, `SearchBar`, `Header`, `Sidebar`, `MobileNav`, `Modal`, `ResultCard`, `CreditShop`, `GeneratorReniec`, `TelefonoDNI`, `Facial`, `UploadGuidelinesModal`, `PromoModal`, `AdminDashboard` y rutas.

*Informe generado como cierre de la Fase 3 y actualizado con la corrección de comprobantes. Las cifras de rendimiento son mediciones locales y se presentan con sus condiciones; no sustituyen datos de campo.*
