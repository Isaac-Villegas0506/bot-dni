# Plan técnico — Auditoría funcional, notificaciones, autenticación y recuperación de consultas

**Proyecto:** Bot DNI  
**Fase:** mejoras funcionales, notificaciones, autenticación y auditoría completa  
**Fecha:** 2026-02-14  
**Estado:** plan aprobado para ejecución  

---

## 1. Objetivo

Ejecutar una auditoría funcional real del producto y corregir los huecos detectados sin
romper lo que ya funciona: compras, comprobantes privados, aprobación manual, créditos,
autenticación, servicios gratuitos y de pago, historial, panel administrativo, móvil y modo
oscuro.

Esta fase agrega cuatro frentes:

1. Notificación por correo al administrador cuando entra una solicitud de pago, con
   reintentos, deduplicación y registro de entregas.
2. Protección explícita de las funciones privadas en frontend y backend, con etiquetas
   claras de «Gratis» y «Requiere iniciar sesión».
3. Recuperación de consultas interrumpidas por el navegador o el móvil, sin repetir
   cobros ni procesar dos veces la misma operación.
4. Auditoría funcional, de permisos, de estados vacíos/errores, de iconos del panel y de
   regresión completa, con informe final verificable.

### Fuera de alcance

- No se rediseña la identidad visual ni la arquitectura general.
- No se ejecutan consultas faciales reales. Solo se verifica que la pantalla y el endpoint
  siguen cargando y que la validación de autenticación responde.
- No se envían correos reales a usuarios ni a administradores durante las pruebas. Se usa
  el proveedor en modo simulado/mock y, si el propietario lo autoriza, un único buzón de
  prueba configurado.
- No se recuperan los 14 comprobantes históricos perdidos en disco. No se sustituyen por
  imágenes de ejemplo.

---

## 2. Línea base conocida

- Backend FastAPI en `127.0.0.1:8000`; frontend Vite (`5173`) y preview (`4173`).
- 141 pruebas backend aprobadas antes de esta fase.
- Build de producción: 783.13 kB (251.51 kB gzip), 56 entradas de precache PWA.
- Auditoría npm completa: 8 vulnerabilidades (4 high, 4 moderate); con `--omit=dev`:
  4 high. Se documentan y no se fuerza una actualización mayor sin verificar regresiones.
- Brevo ya está integrado, pero el remitente configurado respondió 403 «SMTP account is
  not yet activated». La compra se crea correctamente aunque el correo falle; esta fase no
  debe convertir un fallo de correo en un fallo de compra.
- Comprobantes: BYTEA privado en PostgreSQL, endpoint solo para administradores, sin
  ImgBB para archivos nuevos. Los banners públicos no son comprobantes.
- El backend ya exige token en la mayoría de servicios; el frontend todavía permite abrir
  varias rutas de servicio sin sesión. Esa brecha se cierra en esta fase.

---

## 3. Hallazgos que justifican los cambios

### 3.1 Compras y correo

- `send_purchase_notification_email` existe, pero el contenido no incluye todos los datos
  pedidos (nombre, créditos, fecha, estado, enlace directo al panel) y no hay outbox ni
  deduplicación persistente.
- El fallo de Brevo solo se registra en logs. No hay estado de entrega ni reintento
  controlado por solicitud.
- La aprobación actual actualiza la compra y los créditos sin una transacción única. En
  planes ilimitados hay una variable `credits` no definida después de activar el plan;
  además, dos administradores podrían aprobar a la vez. Riesgo de doble crédito o de
  estado inconsistente.
- El rechazo no genera una notificación clara al usuario.

### 3.2 Autenticación y navegación

- `RequireAuth` solo envuelve historial, tienda, Info Global, pagos reales, venezolanos,
  estudios, gastos, descansos, referidos y admin. Generador, familiares, teléfono,
  policiales, delitos, fiscalía, actas, SUNAT, propiedades, recetas, vehículos y facial
  se pueden abrir sin sesión.
- El backend sí responde 401/402, pero la experiencia no debe depender de que el usuario
  llegue al formulario para descubrirlo.
- Sidebar y MobileNav no indican qué es gratis y qué requiere sesión.

### 3.3 Consultas interrumpidas

- `queryFetch` aborta por temporizador y no conserva un identificador de operación.
- El backend no persiste el resultado de la consulta. Si el móvil suspende la pestaña o la
  red corta la respuesta, el trabajo puede terminar pero el frontend muestra error.
- No hay forma de distinguir «pendiente» de «falló» ni de recuperar el resultado.

### 3.4 Iconos del panel

- Hay combinaciones heredadas de `text-white` sobre fondos claros o sobre `dark:bg-white`
  que dejan la lupa, iniciales, historial o acciones prácticamente invisibles.
- No existe una regla única de contraste para iconos administrativos; hay que auditar
  todos los componentes del panel, no solo los mencionados.

### 3.5 Mensajes

- Varias pantallas muestran «Error al…», «Error de red» o mensajes técnicos sin explicar
  qué pasó ni qué hacer. El usuario pidió mensajes específicos y sin detalles internos.

---

## 4. Arquitectura de la solución

### 4.1 Notificaciones: patrón outbox

Se agrega una tabla `email_outbox` en PostgreSQL:

```sql
CREATE TABLE IF NOT EXISTS email_outbox (
  id SERIAL PRIMARY KEY,
  event_key TEXT NOT NULL UNIQUE,
  event_type VARCHAR(50) NOT NULL,
  purchase_id INTEGER NULL REFERENCES credit_purchases(id) ON DELETE CASCADE,
  recipient VARCHAR(320) NOT NULL,
  payload JSONB NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0,
  last_error TEXT NULL,
  next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
  sent_at TIMESTAMPTZ NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

Flujo:

1. La compra se confirma en base de datos.
2. Se calculan los administradores destinatarios (rol admin + `ADMIN_NOTIFICATION_EMAILS`).
3. Por cada destinatario se inserta una fila con clave única
   `purchase:<purchase_id>:admin:<email>`; si ya existe, no se duplica.
4. Un worker de fondo reclama pendientes, envía por Brevo/SMTP y registra `sent` o
   `failed` con `attempts`, `last_error` y próximo intento.
5. Reintentos escalonados (1, 5, 15, 60 minutos; máximo 5 intentos). Los fallos quedan
   visibles en logs y en el panel administrativo (solo metadatos, sin HTML completo).
6. Un fallo de correo nunca revierte la compra ni bloquea la respuesta HTTP.

El correo incluye:

- Asunto exacto: «Nueva solicitud de pago pendiente de verificación».
- Nombre del usuario (o «Sin nombre»), correo e ID.
- Paquete, créditos, importe, método de pago.
- Fecha/hora en `America/Lima`, estado «Pendiente de verificación» y código de compra.
- Enlace al panel: `/admin?tab=compras&purchase=<id>`.
- Aviso de que el comprobante solo se ve autenticado en el panel; no se adjunta ni se
  enlaza públicamente.

Variables: `BREVO_API_KEY`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, 
`ADMIN_NOTIFICATION_EMAILS`, `APP_PUBLIC_URL`. Ninguna se inventa ni se registra en el
repositorio.

### 4.2 Aprobación manual atómica e idempotente

`approve_purchase` se reescribe con transacción y bloqueo:

1. `BEGIN`; `SELECT ... FOR UPDATE` sobre la compra.
2. Solo continúa si el estado es `pending` o `processing`.
3. Actualiza la compra a `approved` con `reviewed_by`, `reviewed_at`.
4. Acredita créditos o extiende el plan ilimitado exactamente una vez.
5. Inserta `credit_log` y notificación web.
6. `COMMIT`; ante cualquier error, `ROLLBACK`.

`reject_purchase` usa la misma transacción y registra motivo, administrador y fecha.
Las rutas de aprobar/rechazar devuelven 409 si la solicitud ya fue resuelta. Se agrega
correo y notificación web de rechazo al usuario. No se envía nada si la operación no
cambió de estado.

### 4.3 Protección de rutas y etiquetas

- Todas las rutas de servicio privado se envuelven en `RequireAuth` con
  `openModalOnFail`.
- Las rutas públicas: `/` (consulta DNI/nombre básica gratuita), `/terminos` y el acceso a
  la tienda solo después de login.
- Sidebar y MobileNav reciben `free`/`protected`; muestran «Gratis» solo en Inicio y
  «Requiere iniciar sesión» + candado en servicios privados cuando no hay sesión.
- El backend sigue siendo la autoridad: cada endpoint privado exige token y créditos.
- No se carga ningún dato privado antes de resolver `authLoading`.

### 4.4 Recuperación de consultas

Se agrega una tabla de operaciones:

```sql
CREATE TABLE IF NOT EXISTS query_operations (
  id UUID PRIMARY KEY,
  user_id INTEGER NULL REFERENCES users(id) ON DELETE SET NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'processing',
  method VARCHAR(10) NOT NULL,
  path TEXT NOT NULL,
  response_status INTEGER NULL,
  response_body BYTEA NULL,
  content_type VARCHAR(200) NULL,
  response_headers JSONB NULL,
  error_message TEXT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

Middleware de FastAPI:

- Solo actúa si la petición trae `X-Query-Id` UUID y pertenece a un endpoint de consulta
  allowlisted.
- Registra `processing` antes de ejecutar. Si ya existe:
  - mismo dueño y completada → devuelve la respuesta guardada;
  - en curso → espera brevemente y devuelve 202 con `query_id`;
  - dueño distinto → 404, sin filtrar datos.
- Protege la ejecución con `asyncio.shield` para que una desconexión del cliente no
  cancele el trabajo ya iniciado.
- Guarda respuesta (JSON o archivo hasta 8 MB) y estado final. TTL de 24 horas con
  limpieza oportunista.
- Endpoint `GET /api/query-status/{id}` autenticado o ligado al UUID anónimo no adivinable.
  Devuelve 202 mientras procesa y la respuesta final cuando termina.

Frontend `queryFetch`:

- Genera UUID por operación y lo envía en `X-Query-Id`.
- Ante 202, hace polling con espera; al recuperar visibilidad consulta de inmediato.
- Ante timeout o corte de red, primero intenta recuperar por ID; nunca reenvía a ciegas.
- Si el usuario canceló manualmente, no recupera.
- Un error final se traduce a un mensaje específico («La consulta sigue procesándose», 
  «Se perdió la conexión; puedes recuperar el resultado», etc.).

Los servicios que aún usan `fetch` directo (Actas, SUNAT, Propiedades, Recetas) pasan a
`queryFetch` para tener la misma protección.

### 4.5 Iconos y contraste

- Auditoría de todos los componentes de `frontend/src/components/admin`.
- Regla: el color del icono se hereda del contenedor con contraste ≥ 3:1; nunca `text-white`
  sobre fondo blanco o `dark:bg-white` sin `dark:text-slate-900`.
- Corregir lupa, iniciales/avatar, historial, acciones, botones de cierre, estados vacíos y
  hover/active en claro y oscuro.
- Verificar visualmente en 1280 px y 390 px, claro y oscuro.

### 4.6 Mensajes de error

- Revisar los flujos principales para eliminar «Algo salió mal» y mensajes técnicos.
- Cada mensaje indica: qué pasó, por qué (si se conoce) y qué hacer.
- Los detalles internos solo van al log del backend.

---

## 5. Matriz de páginas, servicios y autenticación

| Ruta | Función | Acceso | Etiqueta | Verificación |
|---|---|---|---|---|
| `/` | DNI/nombre Reniec básico | Gratis | Gratis | Turnstile si es anónimo; sin créditos en DNI básico |
| `/terminos` | Términos | Gratis | — | Sin datos privados |
| `/generador` | Generador Reniec (C4, DNIE, azul, amarillo) | Login + créditos | Requiere iniciar sesión | 401 sin token; costo correcto |
| `/familiares` | Reporte de hogar y árbol visual | Login + créditos | Requiere iniciar sesión | 401 sin token; no ejecutar datos reales masivos |
| `/telefono` | Números, línea, operadora, titular | Login + créditos | Requiere iniciar sesión | Validación de 9 dígitos |
| `/policiales` | Antecedentes policiales | Login + créditos | Requiere iniciar sesión | DNI 8 dígitos; PDF privado |
| `/delitos` | Delitos | Login + créditos | Requiere iniciar sesión | DNI 8 dígitos |
| `/fiscalia` | Fiscalía | Login + créditos | Requiere iniciar sesión | DNI/nombre según formulario |
| `/actas` | Nacimiento, matrimonio, defunción | Login + créditos | Requiere iniciar sesión | Campos obligatorios |
| `/sunat` | RUC por DNI, razón social, PDF | Login + créditos | Requiere iniciar sesión | RUC/DNI válidos |
| `/propiedades` | Boleta, tarjeta, PDF | Login + créditos | Requiere iniciar sesión | DNI válido |
| `/recetas` | EsSalud, MINSA, La Luz | Login + créditos | Requiere iniciar sesión | DNI válido |
| `/pagos-reales` | Yape, Plin, BCP, Interbank, Scotiabank, Agora, Sipe | Login + créditos | Requiere iniciar sesión | Importe/formato |
| `/venezolanos` | Nombres y cédula | Login + créditos | Requiere iniciar sesión | Cédula válida |
| `/estudios` | MINEDU, SUNEDU | Login + créditos | Requiere iniciar sesión | DNI/código |
| `/gastos` | Compras e historial | Login + créditos | Requiere iniciar sesión | DNI/rango |
| `/descansos` | EsSalud, MINSA, La Luz | Login + créditos | Requiere iniciar sesión | DNI/código |
| `/vehiculos` | Placa, SOAT, revisión, TIVEG | Login + créditos | Requiere iniciar sesión | Placa 6 caracteres |
| `/facial` | Búsqueda facial | Login + créditos | Requiere iniciar sesión | Solo carga y 401; no consulta real |
| `/historial` | Historial de consultas | Login | Requiere iniciar sesión | Sin sesión no carga datos |
| `/tienda` | Compra de créditos y comprobante | Login | Requiere iniciar sesión | Pendiente hasta aprobación |
| `/creditos` | Referidos | Login | Requiere iniciar sesión | Sin sesión no carga datos |
| `/admin` | Panel administrativo | Admin | Solo admin | 403/redirección para usuario normal |

---

## 6. Matriz de pruebas funcionales

### 6.1 Autenticación y permisos

| Caso | Entrada/acción | Resultado esperado |
|---|---|---|
| A1 | Abrir ruta privada sin token | Redirección a inicio + modal de login; no se ven datos privados |
| A2 | Abrir ruta privada con token vencido | 401 del backend, sesión limpiada, mensaje específico |
| A3 | Abrir `/admin` como usuario normal | Redirección; backend 403 |
| A4 | Abrir `/admin` como admin | Panel carga; datos solo tras verificar rol |
| A5 | Recargar con servidor dormido | La sesión guardada no se borra por un fallo temporal |
| A6 | Cerrar sesión y volver atrás | No reaparecen datos privados; rutas protegidas vuelven a bloquear |
| A7 | Login desde modal en ruta privada | Se conserva la intención y se accede a la función |

### 6.2 Búsqueda gratuita

| Caso | Entrada | Resultado esperado |
|---|---|---|
| F1 | DNI vacío | Mensaje de validación, sin llamada |
| F2 | DNI con letras o longitud distinta de 8 | Mensaje específico, sin llamada |
| F3 | DNI válido sin sesión sin Turnstile | Se solicita verificación de seguridad |
| F4 | DNI válido con sesión | Resultado; sin descuento de créditos |
| F5 | Nombre vacío | Mensaje específico |
| F6 | Nombre válido con sesión | Resultado; sin descuento |
| F7 | Servicio caído/slow | Mensaje de reintento; no se muestra un volcado técnico |

### 6.3 Servicios de pago

| Caso | Entrada | Resultado esperado |
|---|---|---|
| S1 | Sin sesión | 401 y modal; no se ejecuta consulta |
| S2 | Con sesión y 0 créditos | 402 con costo y saldo; enlace a tienda |
| S3 | Con créditos suficientes | Un solo descuento y resultado |
| S4 | DNI/placa/campo inválido | 400/422 con mensaje específico |
| S5 | DNI bloqueado | Mensaje de documento bloqueado |
| S6 | Proveedor sin datos | Mensaje «no encontramos», sin cobro indebido |
| S7 | Doble clic en enviar | Un solo procesamiento/cobro |
| S8 | Respuesta lenta | Estado pendiente visible; recuperación sin duplicar |
| S9 | Pestaña en segundo plano y vuelta | Resultado recuperado o mensaje «sigue procesando» |
| S10 | Sin conexión | Mensaje de conexión; no se pierde el identificador |

### 6.4 Compras, comprobantes y aprobación

| Caso | Acción | Resultado esperado |
|---|---|---|
| C1 | Comprar sin sesión | No permitido; modal de login |
| C2 | Comprar con archivo inválido | Mensaje claro; no se crea compra |
| C3 | Comprar con archivo válido | Compra `pending`; créditos sin cambiar |
| C4 | Solicitud enviada | Correo al admin encolado una sola vez |
| C5 | Reintento de la misma compra | No duplica correo ni compra |
| C6 | Admin aprueba | Estado `approved`; créditos exactos; una sola vez |
| C7 | Dos aprobaciones simultáneas | Una gana; la otra 409; sin doble crédito |
| C8 | Admin rechaza | Estado `rejected`, motivo, fecha; usuario notificado |
| C9 | Usuario consulta su compra | Ve estado y motivo sin acceso al comprobante de otros |
| C10 | Usuario normal pide comprobante ajeno | 403/404 |
| C11 | Comprobante en correo | No se expone imagen ni URL pública |
| C12 | Fallo de correo | Compra válida; outbox reintenta; log con error |

### 6.5 Panel administrativo

| Caso | Acción | Resultado esperado |
|---|---|---|
| P1 | Cargar dashboard | Métricas y gráficos sin errores |
| P2 | Buscar usuario vacío/inexistente/válido | Estados diferenciados |
| P3 | Abrir detalle de usuario | Avatar/iniciales, lupa, historial y acciones visibles en claro/oscuro |
| P4 | Ajustar créditos +/− | Saldo correcto; log; sin negativos |
| P5 | Banear/desbanear | Estado y sesión coherentes |
| P6 | Historial con filtros | Filas, iconos y fechas legibles |
| P7 | Aprobar/rechazar compra | Igual que C6–C8 |
| P8 | Ver comprobante | Solo admin; imagen privada |
| P9 | Anuncios/banners/bots | Crear, editar, activar/desactivar y borrar |
| P10 | Campaña de correo | Validación; no enviar a terceros sin autorización |
| P11 | Móvil 390 px | Sin solapamientos; acciones accesibles |

### 6.6 Errores y estados vacíos

| Caso | Acción | Resultado esperado |
|---|---|---|
| E1 | Backend 500 | Mensaje específico sin stack trace |
| E2 | Timeout | Mensaje de demora y opción de reintentar |
| E3 | 401 | «Tu sesión venció; vuelve a ingresar» |
| E4 | 402 | Costo y saldo; enlace a tienda |
| E5 | 403 | «No tienes permiso para esta función» |
| E6 | 404 | «No encontramos…» |
| E7 | 429 | «Demasiadas consultas; espera…» |
| E8 | Lista vacía | Estado vacío claro, sin iconos invisibles |

---

## 7. Cambios concretos por archivo (previstos)

### Backend

- `backend/database.py`: migraciones de `email_outbox` y `query_operations`; métodos de
  outbox; operaciones de consulta; aprobación/rechazo transaccionales; joins de revisor.
- `backend/email_utils.py`: constructor HTML enriquecido, correo de rechazo y función de
  envío con detalle de error para el outbox.
- `backend/email_outbox.py` (nuevo): worker, reclamo, reintentos y envío.
- `backend/query_recovery.py` (nuevo): middleware, allowlist, cache y endpoint de estado.
- `backend/main.py`: registrar middleware/worker, encolar correos en compras, endpoint
  de estado, respuesta 409 en revisión, notificación de rechazo, enlace directo admin.
- `backend/tests/unit/`: pruebas de outbox, aprobación idempotente, recuperación y
  privacidad de comprobantes.

### Frontend

- `frontend/src/App.jsx`: proteger todas las rutas privadas.
- `frontend/src/components/Sidebar.jsx`, `MobileNav.jsx`: etiquetas Gratis/Requiere sesión,
  candado y gating de navegación.
- `frontend/src/utils/api.js`: UUID, 202, polling, recuperación, mensajes.
- `frontend/src/pages/...` y `components/...`: usar `queryFetch` en Actas, SUNAT,
  Propiedades y Recetas; mensajes específicos.
- `frontend/src/components/admin/*`: contraste de iconos; enlace profundo a compra;
  visualización de revisor/fecha; outbox si se expone.
- `frontend/src/components/CreditShop.jsx`: estados de compra pending/aprobada/rechazada
  y mensajes de correo.

### Documentación

- `INFORME_FINAL_PROYECTO.md`: sección de esta fase con matriz ejecutada, resultados,
  pendientes, riesgos, build/lint/tests y estado del push.
- `PLAN_AUDITORIA_FUNCIONAL.md`: este documento.

---

## 8. Secuencia de ejecución

1. **Plan y línea base**: guardar este plan; registrar versión, build y tests.
2. **Backend de correo**: migración outbox, constructor de correo, worker, pruebas.
3. **Aprobación atómica**: corregir transacción, doble aprobación, rechazo y auditoría.
4. **Frontend de compras**: estados, enlaces, mensajes; sin exponer comprobantes.
5. **Rutas y etiquetas**: proteger rutas; Sidebar/MobileNav; pruebas de permisos.
6. **Recuperación**: tabla, middleware, endpoint, `queryFetch`, servicios con fetch directo.
7. **Iconos y contraste**: auditoría del panel; correcciones claro/oscuro/móvil.
8. **Mensajes**: barrido de flujos principales; pruebas de error.
9. **Auditoría funcional**: matriz completa con datos vacíos/inválidos/válidos; permisos;
   sesión vencida; red lenta/cortada; compras; aprobaciones; créditos; historiales.
10. **Regresión**: build, lint, tests backend, preview, PWA, modo oscuro, móvil.
11. **Informe final**, revisión de secretos/temporales, commit y push.

---

## 9. Criterios de aceptación

- [ ] Una compra con comprobante queda `pending`; no acredita créditos hasta aprobación.
- [ ] El administrador recibe (o tiene encolado, si el proveedor falla) exactamente un
      correo por solicitud y destinatario, con todos los datos y enlace privado.
- [ ] El correo no contiene imagen pública ni URL de comprobante.
- [ ] Aprobar acredita exactamente una vez, incluso con doble clic o dos administradores.
- [ ] Rechazar conserva la compra, registra motivo/revisor/fecha y notifica al usuario.
- [ ] Ninguna ruta privada carga contenido antes de autenticar; el backend sigue
      devolviendo 401/403.
- [ ] Inicio muestra «Gratis»; servicios privados muestran «Requiere iniciar sesión»
      cuando no hay sesión. No se etiqueta todo como gratis.
- [ ] Una consulta interrumpida se puede recuperar por ID; no se cobra dos veces.
- [ ] Los iconos del panel son visibles en claro, oscuro, hover, activo y móvil.
- [ ] Los errores muestran mensajes específicos, sin detalles internos.
- [ ] Build, lint y pruebas backend pasan; el informe final refleja resultados reales.
- [ ] No se commitean secretos, `.env`, credenciales, archivos temporales ni evidencias
      con datos personales.

---

## 10. Riesgos y mitigaciones

| Riesgo | Mitigación |
|---|---|
| Middleware de recuperación afecta endpoints no previstos | Allowlist explícita y pruebas de rutas excluidas |
| Cachear datos personales demasiado tiempo | TTL 24 h, acceso por dueño/UUID no adivinable, limpieza |
| El worker envía correos duplicados | Clave única + estado `sending` + reintentos controlados |
| El proveedor de correo sigue en 403 | No bloquear compra; registrar outbox `failed`; documentar variable/activación |
| Transacción de aprobación bloquea la conexión | Lock corto, `ROLLBACK` en error, pruebas concurrentes |
| Ruta privada antigua queda sin proteger | Inventario completo + prueba automática de rutas + revisión manual |
| Cambios visuales rompen móvil | Revisión 390/768/1280, claro/oscuro, sin cambiar estructura |
| Build supera límite PWA | Revisar bundle; no agregar dependencias pesadas |

---

## 11. Evidencia y reporte

Para cada caso de la matriz se registrará: fecha, entorno, resultado esperado, resultado
observado, estado (`OK`, `FALLA`, `BLOQUEADO`, `NO APLICA`) y evidencia breve. Los casos
bloqueados por proveedores externos (por ejemplo Brevo 403) se documentarán como tales, sin
simular un éxito.

El informe final incluirá:

- resumen ejecutivo;
- cambios por archivo;
- matriz ejecutada y hallazgos;
- pruebas automáticas y manuales;
- build/lint/auditoría de dependencias;
- pendientes y riesgos;
- confirmación de commit y push (hash y remoto).

---

## 12. Definición de terminado

La fase termina cuando los criterios de aceptación están verificados o documentados como
bloqueados por una causa externa comprobada, el informe final está actualizado, no hay
secretos ni archivos temporales en el commit, y el repositorio queda limpio con el push
realizado.
