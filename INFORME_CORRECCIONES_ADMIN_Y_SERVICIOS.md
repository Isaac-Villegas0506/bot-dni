# Informe de correcciones — Administración y servicios

Fecha de cierre: 2026-12-03 · Rama: **main** · Ámbito: frontend React/Vite + API FastAPI local.

## 1. Resumen ejecutivo

Se corrigieron los bloqueos de scroll del panel administrativo y de sus modales, el error de Familiares, la falta de validación visible en los formularios de búsqueda y la ausencia de una composición de resultados propia para escritorio. La lengua visual de los modales de búsqueda quedó unificada tomando Info Global como referencia, sin eliminar campos ni flujos por servicio.

La composición móvil de los resultados se conservó: los cambios de escritorio están encapsulados en variantes **lg:** y las barras laterales nuevas usan **hidden lg:block**. Se comprobó a 390, 375 y 320 px que la cuadrícula no se activa, la barra lateral no aparece y no hay desbordamiento horizontal. En escritorio se añadió una segunda columna de resumen y acciones, con el contenido principal más ancho.

No se ejecutaron consultas reales a proveedores externos ni se consumieron créditos. Las pruebas de resultado usaron respuestas controladas. Esto se detalla en la sección 8.

## 2. Entorno y método

- Aplicación local en http://localhost:5173 y API en http://127.0.0.1:8000.
- Sesión local de administrador de prueba; sus credenciales y token no se incluyen en este informe.
- Navegador real Chrome headless mediante Playwright.
- Resoluciones: 1440, 1024, 768, 390, 375 y 320 px; alturas de 800/900 px y una prueba específica de 600 px para el scroll administrativo.
- Medición de **document.documentElement.scrollWidth**, **clientHeight**, **scrollHeight**, **scrollTop**, estilos calculados y capturas.
- Comprobación de consola y errores de página.
- **npm run lint** y **npm run build** al finalizar.

## 3. Hallazgos y correcciones

### 3.1 La rueda no desplazaba la barra lateral del admin

**Causa:** Lenis intercepta la rueda de forma global. El contenedor de navegación no estaba excluido con **data-lenis-prevent** y, además, el **nav** flexible no tenía **min-h-0**, por lo que su altura no se resolvía correctamente dentro del flex del panel.

**Corrección:** se marcaron como excluidos el **nav**, la región de contenido y la hoja móvil; se añadieron **min-h-0**, **overflow-y-auto**, **overscroll-contain** y **scrollbar-gutter-stable**. No se cambió la estructura, el diseño ni el orden de las opciones.

**Archivo:** **frontend/src/components/admin/AdminDashboard.jsx**.

**Verificación real (1024×600):** el **nav** tenía **scrollHeight 616** y **clientHeight 422**. Tras la rueda, **scrollTop pasó de 0 a 194**. A 1440×900 el **nav** mide 722/722 y sigue mostrando todas las opciones. No hay desbordamiento horizontal a 1440, 1024, 768, 390, 375 ni 320.

### 3.2 Los modales administrativos no desplazaban su contenido

**Causa:** los overlays propios y el panel compartido usaban **overflow-y-auto**, pero Lenis seguía capturando la rueda al faltar **data-lenis-prevent**. En el detalle de usuario, además, la columna flexible necesitaba **min-h-0** para que el área con scroll se limitara de verdad.

**Corrección:** se excluyeron overlay y panel del scroll global; se fijaron **max-h**, **min-h-0**, **overflow-y-auto** y **overscroll-contain** en detalle de usuario, solicitudes de crédito, rechazo de pago y confirmación de promociones. Las cabeceras y botones quedan fuera del área desplazable. Al cerrar se elimina el overlay y se restaura el **overflow** del body.

**Archivos:** **frontend/src/components/ui/Modal.jsx**, **frontend/src/components/admin/UserDetailPanel.jsx**, **frontend/src/components/admin/CreditRequests.jsx**, **frontend/src/components/admin/PromoRequests.jsx**.

**Verificación real (detalle de usuario, 1024×600):** **scrollHeight 680**, **clientHeight 439**; la rueda llevó **scrollTop de 0 a 241**. Al cerrar, el overlay desapareció y **document.body.style.overflow** quedó vacío.

### 3.3 Familiares no abría el formulario

**Causa:** **FamiliaresDNI.jsx** renderizaba **SearchInputModal** sin importarlo. El **ReferenceError** lo capturaba el ErrorBoundary y se mostraba como fallo de la consulta.

**Corrección:** se añadió el import del modal compartido y se mantuvo el flujo de texto y de árbol visual, la validación de 8 dígitos y la auto-búsqueda.

**Archivo:** **frontend/src/components/FamiliaresDNI.jsx**.

### 3.4 Modales de búsqueda con lenguajes distintos

**Causa:** Info Global, Teléfono y el modal compartido habían evolucionado por separado, con jerarquías, bordes y botones diferentes.

**Corrección:** se reescribió **SearchInputModal** con la lengua visual de Info Global: tarjeta centrada, icono oscuro, título y descripción, campos con anillo suave, cancelar discreto y primario azul. Info Global dejó su modal propio y Teléfono pasó a usar el compartido mediante un puente que conserva sus cuatro flujos. No se eliminó ningún campo específico.

También se añadió validación visible y accesible:

- Campo vacío: **Completa este campo.**
- DNI de 8 dígitos o RUC de 11 incompletos: **Ingresa N dígitos.**
- Placa de 6 caracteres incompleta: **Ingresa 6 caracteres.**
- Errores con **role="alert"**, **aria-invalid="true"** y **aria-describedby**.
- El error se limpia al escribir; al cerrar por X, Cancelar, fondo o Escape se reinicia el estado.
- El modal conserva foco inicial, trampa de Tab, Escape, cierre por fondo, restauración de foco y bloqueo/restauración del scroll del body.

La validación genérica exige campos completos, longitudes de documento (6/8/11) y la longitud exacta de los campos que declaran auto-búsqueda, como los teléfonos. Las reglas de negocio particulares, como fechas válidas o nombres, siguen en cada servicio y en el backend; no se duplicaron de forma incorrecta.

**Archivos:** **frontend/src/components/ui/SearchInputModal.jsx**, **frontend/src/pages/InfoGlobal.jsx**, **frontend/src/components/TelefonoDNI.jsx**.

### 3.5 Resultados de escritorio iguales a móvil estirado

**Causa:** las vistas de resultado usaban una sola columna **max-w-3xl** también en PC. El ancho aumentaba, pero no la jerarquía ni las acciones.

**Corrección:** se añadieron primitivas compartidas en **ConsultSurface.jsx**: **ResultDesktopLayout**, **ResultAsideCard**, **ResultAsideRow** y **ResultActionButton**. En móvil no se renderiza ninguna cuadrícula nueva; desde **lg** el resultado pasa a un área principal amplia y una barra lateral de resumen con documento, registros/estado y **Nueva consulta**. Las páginas sencillas usan una cuadrícula de **1fr + 18rem**; Info Global y Familiares usan **1fr + 17rem** y una barra con datos propios (denuncias, PDF, integrantes, vivienda o formato).

Servicios adaptados: Actas, Certificados Policiales, Generador RENIEC, Delitos (ANTPER), Fiscalía, Vehículos, Récord Vehicular, Recetas, Propiedades, SUNAT, Estudios, Descansos, Gastos, Venezolanos y Pagos reales. Home conserva su tarjeta responsive, que ya tenía una composición correcta.

**Archivos principales:** **frontend/src/components/ui/ConsultSurface.jsx**, **frontend/src/pages/InfoGlobal.jsx**, **frontend/src/components/FamiliaresDNI.jsx** y las vistas de servicio listadas en la sección 4.

## 4. Archivos modificados

| Área | Archivos |
|---|---|
| Scroll y modales admin | **AdminDashboard.jsx**, **UserDetailPanel.jsx**, **CreditRequests.jsx**, **PromoRequests.jsx**, **Modal.jsx** |
| Primitivas y modal compartido | **SearchInputModal.jsx**, **ConsultSurface.jsx** |
| Familiares e Info Global | **FamiliaresDNI.jsx**, **InfoGlobal.jsx** |
| Teléfono | **TelefonoDNI.jsx** |
| Resultados de servicios | **Actas.jsx**, **CertificadosPoliciales.jsx**, **GeneratorReniec.jsx**, **Delitos.jsx**, **Fiscalia.jsx**, **Vehiculos.jsx**, **VehiculoResult.jsx**, **Recetas.jsx**, **Propiedades.jsx**, **Sunat.jsx** |
| Páginas de servicio | **Estudios.jsx**, **Descansos.jsx**, **Gastos.jsx**, **PagosReales.jsx**, **Venezolanos.jsx** |
| Documentación | **PLAN_CORRECCIONES_ADMIN_Y_SERVICIOS.md**, este informe |

No se modificaron dependencias. Como seguimiento posterior al primer informe se corrigió en el backend la allowlist CORS (**X-Query-Id**) y el tratamiento de los preflight en el rate limit; se detalla en la sección 11.

## 5. Pruebas realizadas

### 5.1 Apertura y validación de todos los modales de servicio

Se abrió el primer servicio de cada página, se envió el formulario vacío y se comprobó el número de campos, errores visibles y atributos **aria-invalid**. Resultado a 1280×800:

| Página | Campos | Errores visibles | Campos marcados inválidos | Error JS |
|---|---:|---:|---:|---:|
| Actas | 1 | 1 | 1 | 0 |
| Delitos | 1 | 1 | 1 | 0 |
| Fiscalía | 1 | 1 | 1 | 0 |
| Recetas | 5 | 3 | 3 | 0 |
| Propiedades | 1 | 1 | 1 | 0 |
| SUNAT | 1 | 1 | 1 | 0 |
| Teléfono | 1 | 1 | 1 | 0 |
| Generador | 1 | 1 | 1 | 0 |
| Vehículos | 1 | 1 | 1 | 0 |
| Estudios | 1 | 1 | 1 | 0 |
| Descansos | 6 | 6 | 6 | 0 |
| Gastos | 1 | 1 | 1 | 0 |
| Pagos reales | 4 | 3 | 3 | 0 |
| Venezolanos | 1 | 1 | 1 | 0 |
| Familiares | 1 | 1 | 1 | 0 |
| Info Global | 1 | 1 | 1 | 0 |

En Recetas y Pagos reales los selects tienen valor por defecto; por eso hay menos errores que campos. En Descansos se validaron los seis campos de texto obligatorios del primer flujo. La consola terminó sin errores de JavaScript.

### 5.2 Casos concretos del modal compartido

- Familiares, envío vacío: aparece **Completa este campo.**
- Familiares, 7 dígitos: aparece **Ingresa 8 dígitos.**
- **aria-invalid="true"** y **aria-describedby="search-error-dni"** verificados.
- Escape cierra el modal, deja **document.body.style.overflow** vacío y al reabrir no conserva errores.
- Clic en fondo y botón Cancelar también cierran y restauran el scroll.
- A 320×800 el panel mide 288 px, queda a 16 px de cada borde y no genera scroll horizontal.
- Con 8 dígitos, la auto-búsqueda cierra el modal y dispara una sola petición; se comprobó con respuesta controlada.

### 5.3 Resultados: escritorio frente a móvil

**Estudios** con respuesta controlada:

| Viewport | scrollWidth | Cuadrícula | Columnas | Aside |
|---:|---:|---|---|---|
| 1440 | 1440 | 992 px | 680 / 288 | visible |
| 1024 | 1024 | 944 px | 632 / 288 | visible |
| 768 | 768 | sin grid | una columna | oculto |
| 390 | 390 | sin grid | una columna | oculto |
| 375 | 375 | sin grid | una columna | oculto |
| 320 | 320 | sin grid | una columna | oculto |

En todos los casos **scrollWidth = viewport**. La captura de 1024 muestra el resumen a la derecha, el contenido principal a la izquierda y los botones de descarga debajo del contenido, no dentro de la barra lateral.

**Info Global** con respuesta controlada de **/api/metadata**:

- 1440: cuadrícula de **696 / 272 px**, aside visible de 272 px, **scrollWidth 1440**.
- 320: aside en **display:none**, **scrollWidth 320**, sin desbordamiento.
- El modal se cerró, la petición se realizó una vez y el resultado se renderizó sin errores JS.

### 5.4 Administración responsive

| Viewport | scrollWidth | Resultado |
|---:|---:|---|
| 1440 | 1440 | sin desbordamiento |
| 1024 | 1024 | sin desbordamiento; sidebar desplazable |
| 768 | 768 | sin desbordamiento |
| 390 | 390 | sin desbordamiento; navegación móvil |
| 375 | 375 | sin desbordamiento |
| 320 | 320 | sin desbordamiento |

### 5.5 Calidad estática

- **npm run lint**: sin errores.
- **npm run build**: correcto. Sólo quedan las advertencias habituales de Vite por tamaño de chunks.

## 6. Conservación del móvil

Los cambios de escritorio se aplican desde **lg** y no reordenan el DOM móvil:

- Las barras laterales nuevas usan **hidden lg:block** (o **hidden lg:col-start-2**) y no se muestran por debajo de 1024 px.
- Las cuadrículas usan **lg:grid**, **lg:grid-cols-[...]** y **lg:items-start**. En móvil el contenedor sigue siendo el flujo vertical anterior.
- Los botones inferiores originales se conservan; en las vistas donde se duplicó la acción **Nueva consulta** en el aside, la versión móvil sigue siendo la original.
- No se cambiaron tipografías, radios, sombras, espaciados ni el orden de las tarjetas móviles.
- Se verificó visualmente a 390 y 320 px en Estudios y se midió la ausencia de grid/aside en 768, 390, 375 y 320.

La única diferencia móvil es funcional y buscada: los formularios ahora muestran el error de campo en lugar de no hacer nada ante un envío incompleto.

## 7. Adaptación de escritorio

La adaptación no es un simple aumento de ancho:

- El contenido principal ocupa una columna amplia y la información de resumen/acciones se separa en una barra lateral sticky.
- Se añadieron jerarquías y acciones propias de escritorio: documento consultado, número de registros, disponibilidad de PDF y nueva consulta.
- En Info Global y Familiares la barra lateral muestra datos específicos del servicio, no un resumen genérico.
- Las vistas con documentos mantienen la descarga y la vista previa en el área principal, dejando la barra lateral para el resumen.

## 8. Pendientes y límites de la verificación

1. **No se hicieron consultas reales a proveedores externos.** No se usaron datos personales de terceros ni se consumieron créditos. Los resultados de Estudios e Info Global se probaron con respuestas controladas.
2. **No se validaron con datos reales todos los resultados de servicios.** Las vistas de Delitos, Fiscalía, Vehículos, Actas, Certificados, Generador, Recetas, Propiedades, SUNAT, Descansos, Gastos, Pagos reales y Venezolanos se adaptaron y compilan, pero no se ejecutó una consulta real por cada una. Antes de producción deben probarse con datos autorizados.
3. **No se completaron flujos administrativos de aprobación real** (pagos, promociones, cambios de saldo). Se verificó la apertura, estructura y scroll de sus paneles, no la mutación de datos.
4. **No se probó el historial ni el descuento de créditos** con consultas reales, precisamente para no alterar saldos ni generar cargos.
5. **No se hizo una comparación pixel-perfect** contra capturas previas. La conservación móvil se verificó por estructura, estilos calculados, orden del DOM y capturas en los anchos indicados.
6. La validación del modal es de carácter general (obligatoriedad y longitud de documento). Reglas como fechas, montos o nombres válidos siguen dependiendo de cada servicio y del backend.

## 9. Recomendaciones

- Ejecutar una prueba end-to-end por servicio con datos de prueba autorizados y saldo controlado antes de desplegar.
- Mantener la convención **data-lenis-prevent** en cualquier contenedor con scroll propio que se añada al admin.
- Reutilizar **SearchInputModal** y **ResultDesktopLayout** en nuevas vistas para no reintroducir divergencias.
- Añadir una prueba automatizada de humo que abra cada modal y confirme que un envío vacío produce un error visible.

## 10. Conclusión

Los bloqueos funcionales reportados quedaron corregidos y verificados en navegador real: el admin desplaza su barra lateral y sus modales, Familiares abre y valida, y todos los servicios muestran errores de campo accesibles. La experiencia móvil de resultados se mantiene y el escritorio cuenta ahora con una composición propia. Las pruebas que no se pudieron realizar con datos reales quedan explícitas en la sección 8.

## 11. Anexo posterior: preflight CORS de las consultas

Al revisar la consola de producción se reprodujo un fallo específico: el navegador enviaba el preflight de **/api/dni** con el encabezado **X-Query-Id** y el backend respondía **400 Disallowed CORS headers**. El mismo preflight sin ese encabezado respondía 200. Los demás endpoints que no usan recuperación de consultas no fallaban.

**Causa:** **queryFetch** añade **X-Query-Id** a todas las peticiones para la recuperación idempotente, pero la allowlist de CORS del backend sólo permitía **Authorization**, **Content-Type** y **X-Turnstile-Token**. El navegador bloqueaba la petición real antes de enviarla.

**Corrección:**
- Se añadió **X-Query-Id** a **allow_headers** en **backend/main.py**.
- Se registró el rate limit antes que CORS para que CORS quede como middleware exterior y los 429 también incluyan cabeceras CORS.
- El rate limit ya no cuenta los **OPTIONS** como consultas; antes cada consulta consumía dos cupos (preflight + petición) y un preflight podía recibir 429 sin cabeceras.
- Se eliminó el **console.log** de anuncios que aparecía en producción.

**Verificación:** con **TestClient** sobre la app real, tres preflight seguidos a **/api/dni** devolvieron 200 con **X-Query-Id** permitido; con el límite en 1, la segunda petición devolvió 429 con **Access-Control-Allow-Origin** correcto. Los 31 tests de CORS y rate limit pasan.

El **404 de /api/query-status** era secundario: como el preflight fallaba, la consulta nunca llegaba a registrarse y el frontend intentaba recuperar un UUID inexistente. Al corregir CORS deja de producirse ese flujo. Los avisos **Cross-Origin-Opener-Policy** provienen del popup de Firebase/Google; no bloquean el inicio de sesión y no se modificó el flujo de autenticación. El cambio requiere volver a desplegar el backend en Render para sustituir el proceso que aún ejecuta la allowlist anterior.
