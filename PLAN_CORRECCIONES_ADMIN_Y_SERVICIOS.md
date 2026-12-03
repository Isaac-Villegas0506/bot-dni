# Plan de correcciones — Administración y servicios

Fecha de análisis: 2026-12-03 · Rama: `main`

## 1. Problemas reproducidos

### 1.1 Scroll lateral del admin (escritorio)
- **Síntoma:** la rueda no desplaza la barra lateral; con ventanas bajas quedan opciones fuera de alcance.
- **Causa:** `ScrollProvider` inicializa Lenis para toda la página. Sólo excluye los nodos con `data-lenis-prevent`; el `nav` del panel y la región de contenido administrativo no tienen ese atributo. Además el `nav` flexible no declara `min-h-0` y no contiene el overscroll.
- **Archivos:** `frontend/src/components/admin/AdminDashboard.jsx`, `frontend/src/components/ScrollProvider.jsx`.
- **Solución:** marcar sidebar, contenido y hoja móvil con `data-lenis-prevent`; añadir `min-h-0`, `overscroll-contain` y `scrollbar-gutter` sin cambiar la estructura visual.

### 1.2 Scroll de modales administrativos
- **Síntoma:** contenidos largos (detalle de usuario, pagos, historial, módulos) no responden a la rueda y pueden quedar cortados.
- **Causa:** el modal compartido usa `DialogPanel` con `overflow-y-auto`, pero Lenis intercepta la rueda al no existir `data-lenis-prevent`. Los modales propios (`UserDetailPanel`, `CreditRequests`, rechazo de pago) repiten el mismo patrón y algunos no limitan correctamente la altura de su columna flexible (`min-h-0`).
- **Archivos:** `frontend/src/components/ui/Modal.jsx`, `frontend/src/components/admin/UserDetailPanel.jsx`, `frontend/src/components/admin/CreditRequests.jsx`, `frontend/src/components/admin/AdminDashboard.jsx`.
- **Solución:** excluir del scroll global los overlays/paneles; usar `max-h`, `overflow-y-auto`, `overscroll-contain`, `min-h-0`. Mantener cabeceras y botones fuera del área desplazable. En el modal compartido, Headless UI ya aporta foco atrapado, Escape, retorno de foco y bloqueo temporal del fondo.

### 1.3 Familiares no abre el formulario
- **Síntoma:** al pulsar una opción aparece `ReferenceError: SearchInputModal is not defined`.
- **Causa:** el componente se usa en `FamiliaresDNI.jsx` pero falta su importación. El error del ErrorBoundary es una consecuencia, no un problema del backend.
- **Archivo:** `frontend/src/components/FamiliaresDNI.jsx`.
- **Solución:** importar `SearchInputModal`, mantener la opción de texto y validar el DNI de 8 dígitos antes de enviar.

### 1.4 Modales de búsqueda con lenguajes distintos
- **Síntoma:** Info Global usa un modal propio; Teléfono usa otro; el modal compartido tiene bordes, botones y jerarquía diferentes.
- **Causa:** evolución separada de `pages/InfoGlobal.jsx`, `TelefonoDNI.jsx` y `ui/SearchInputModal.jsx`.
- **Solución:** tomar el modal de Info Global como referencia (tarjeta centrada, icono oscuro, título/descripción, campo con anillo suave, primario azul, cancelar discreto, cierre accesible) y aplicarla al modal compartido. Info Global y Teléfono pasarán a usar el componente compartido conservando todos sus campos y su auto-búsqueda. Añadir validación visible por campo (`aria-invalid`, `aria-describedby`, `role="alert"`) sin bloquear campos opcionales.

### 1.5 Resultados de escritorio poco diferenciados
- **Síntoma:** los resultados usan una columna `max-w-3xl` también en PC; sólo cambia el ancho.
- **Causa:** las vistas de resultado de los servicios se diseñaron mobile-first y no tienen composición de escritorio.
- **Solución:** crear `ResultDesktopLayout` en las primitivas compartidas: en móvil conserva el orden y los componentes actuales; desde `lg` usa un área principal amplia y una barra lateral de resumen/acciones. Adaptar por servicio según sus datos, sin unificar formularios que necesitan campos distintos. Home conserva su tarjeta responsive existente, que ya se adaptaba correctamente.

## 2. Alcance de implementación
1. Scroll del sidebar y del contenido admin.
2. Scroll y accesibilidad de modales admin compartidos y propios.
3. Corrección de Familiares.
4. Unificación visual de modales de búsqueda.
5. Resultados de escritorio para Home/Info Global/Familiares y los servicios con resultado (Actas, Antecedentes, Recetas, Propiedades, SUNAT, Delitos, Fiscalía, Teléfono, Generador, Vehículos, Estudios, Descansos, Gastos, Pagos reales, Venezolanos).
6. Pruebas de navegación, validaciones, consola, scroll y responsive.

## 3. Pruebas previstas
- Navegador real con sesión admin local de prueba.
- Rueda real sobre sidebar y modales; medición de `scrollTop`, `clientHeight` y `scrollHeight`.
- Apertura de todos los modales de búsqueda, campos vacíos, formatos inválidos, longitudes límite y validaciones.
- Revisión de consola y peticiones de red. Las búsquedas externas reales no se ejecutarán con datos de terceros; los resultados se comprobarán con respuestas controladas cuando sea necesario.
- Resoluciones: 1440, 1024, 768, 390, 375 y 320 px.
- `npm run lint`, `npm run build` y suite backend si se toca lógica compartida.

## 4. Criterio de conservación móvil
En cada vista de resultado, la composición móvil se mantiene en el DOM y en el orden actual. Los cambios usan variantes `lg:` o un contenedor que sólo reordena desde escritorio. No se modifica tipografía, tarjetas, botones ni espaciado móvil salvo los arreglos funcionales solicitados.