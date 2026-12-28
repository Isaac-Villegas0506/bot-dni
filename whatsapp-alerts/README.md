# whatsapp-alerts

Microservicio independiente (Node.js 22 + Baileys 7.3.1 + PostgreSQL) que envía
las alertas administrativas de Info DNI a **un único destinatario** fijado por
`ADMIN_PHONE`. Vive en el mismo repositorio que el backend y se despliega como
Web Service **Free** en Render con Root Directory `whatsapp-alerts`.

No atiende conversaciones, no responde mensajes entrantes, no envía a clientes
ni a grupos, y no acepta destinatarios desde el backend: solo `ADMIN_PHONE`.

## Arquitectura

```
FastAPI (bot-dni-backend)
   │  INSERT alert_outbox (PostgreSQL)  ← la operación de negocio ya hizo COMMIT
   │  worker asíncrono con reintentos
   ▼  POST /notify  (Authorization: Bearer ALERTS_TOKEN)
whatsapp-alerts (Render Free)
   ├─ valida evento/campos, deduplica por event_id
   ├─ encola en wa_alerts_notifications (PostgreSQL)
   ├─ worker con FOR UPDATE SKIP LOCKED y reintentos exponenciales
   └─ Baileys → WhatsApp de ADMIN_PHONE
```

El backend nunca habla con WhatsApp ni bloquea una consulta, pago, compra o
cambio de créditos si este servicio está desconectado o caído.

## Endpoints

| Método | Ruta | Autenticación | Descripción |
|---|---|---|---|
| GET | `/health` | pública | Estado básico: `ok`, conexión, QR pendiente, cola, base de datos, uptime. Sin secretos. HTTP 200 mientras el proceso esté vivo; `ok=false` si no está conectado o la base falla. |
| GET | `/status` | Bearer | Igual que `/health` + teléfono enmascarado y flags seguros. |
| GET | `/qr` | Bearer | QR vigente como `qr_data_url` (PNG data URL) mientras Baileys espera escaneo. 409 si ya está conectado; 404 si no hay QR. |
| POST | `/notify` | Bearer | Ingresa una alerta. 202 nueva, 200 duplicada (no reenvía), 400 validación, 401 token, 429 rate limit, 503 base no disponible. |
| GET | `/whatsapp/events` | — | No existe: la bitácora de cola se consulta desde el panel admin de Info DNI. |

### Contrato de `/notify`

```json
{
  "event_id": "uuid-o-id-unico",
  "event": "ADMIN_LOGIN",
  "payload": {
    "user_email": "admin@example.com",
    "ip": "203.0.113.10",
    "result": "Inicio de sesión correcto"
  },
  "occurred_at": "2026-12-27T10:00:00-05:00"
}
```

- `event` debe ser uno de: `NEW_USER`, `CONSULTATION`, `SYSTEM_ERROR`, `PAYMENT`,
  `SUSPICIOUS_LOGIN`, `CREDIT_CHANGE`, `SERVER_DOWN`, `ADMIN_LOGIN`, `REPEATED_DNI`,
  `DNI_PATTERN`, `TEST_DNI_USED`, `AUTO_BAN`, `ADMIN_SECURITY_CHANGE`, `TEST_MESSAGE`.
- `payload` usa una lista blanca estricta de campos escalares (ver
  `src/events.js`). Se rechazan claves de destino (`to`, `recipient`, `phone`,
  `numero`), secretos (`password`, `token`, `otp`, `secret`, `session`, …), DNI
  completo (`dni`, `documento`, `search_term` con 8 dígitos) y claves
  desconocidas. Los DNI enmascarados deben tener forma `72****76`.
- El cuerpo máximo es 16 KiB (payload 8 KiB).
- `event_id` es único en PostgreSQL: un reintento del backend con el mismo id
  devuelve 200 `deduplicated=true` y **no** vuelve a enviar.
- Rate limit global del token: 120 solicitudes/minuto (se responde 429).
- Los mensajes se construyen con plantillas en español (`src/messages.js`),
  fecha/hora de Perú (`America/Lima`) y nunca incluyen el texto crudo del
  backend como mensaje.

## Persistencia y cifrado

Tablas creadas por el servicio en la misma PostgreSQL (schema `public`):

| Tabla | Contenido |
|---|---|
| `wa_alerts_auth_creds` | Credenciales de Baileys; valor cifrado AES-256-GCM. |
| `wa_alerts_auth_keys` | Claves de señalización de Baileys; valor cifrado AES-256-GCM. |
| `wa_alerts_notifications` | Cola persistente: `event_id` único, evento, payload saneado, estado, intentos, próximo reintento, error. |

- La clave de cifrado se deriva (SHA-256 con separación de dominio) de
  `SESSION_ENCRYPTION_KEY`, **independiente** de `ALERTS_TOKEN` y de las claves
  del backend. Formato `v1:base64url(iv || ciphertext || tag)`; un fallo de
  autenticación no cae a texto plano.
- Las credenciales se actualizan en cada `creds.update` y las claves en cada
  operación de Baileys. Si el servicio se reinicia o Render lo duerme, la
  sesión se restaura desde PostgreSQL; no se usa el disco efímero para nada
  permanente.
- Si las filas cifradas no se pueden descifrar (clave rotada/corrupta), el
  arranque falla con un mensaje seguro y **no** modifica las filas. Para
  re-vincular hay que limpiar `wa_alerts_auth_*` y escanear un QR nuevo.
- La sesión de WhatsApp no se guarda en logs ni se expone por la API. El QR
  solo se devuelve por `/qr` autenticado y vive en memoria hasta conectar.

## Variables de entorno (Render → Environment)

| Variable | Obligatoria | Descripción |
|---|---|---|
| `NODE_ENV` | sí | `production` en Render. `WA_DRY_RUN` se rechaza en producción. |
| `ADMIN_PHONE` | recomendada | Número internacional del receptor. En este despliegue: `+51928669585`. Único destinatario. Si falta, se usa ese número por defecto. |
| `SENDER_PHONE` | recomendada | Número internacional de la cuenta emisora que se vincula por QR. En este despliegue: `+639550180340` (`https://wa.me/639550180340`). Debe ser distinto de `ADMIN_PHONE`. Si falta, se usa ese número por defecto. |
| `ALERTS_TOKEN` | sí | Secreto compartido con FastAPI (mín. 32 caracteres, aleatorio). |
| `SESSION_ENCRYPTION_KEY` | sí | Clave independiente para cifrar la sesión (mín. 32 caracteres). |
| `DATABASE_URL` | sí | Conexión PostgreSQL existente (la misma de Supabase). |
| `ALERTS_ENABLED` | recomendada | `true` envía; `false` registra como `skipped` sin enviar. |
| `PORT` | Render | Lo inyecta Render automáticamente. |

Generar secretos localmente sin publicarlos:

```bash
node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"   # ALERTS_TOKEN
node -e "console.log(require('crypto').randomBytes(32).toString('base64'))" # SESSION_ENCRYPTION_KEY
```

Configura los valores reales **solo** en Render. El backend principal requiere
`WHATSAPP_ALERTS_URL` (URL pública del servicio, sin `/` final) y
`WHATSAPP_ALERTS_TOKEN` (el mismo `ALERTS_TOKEN`), además de `ALERTS_ENABLED=true`.

## Render Free (crear el servicio)

1. New → Web Service → repositorio privado `Isaac-Villegas0506/bot-dni`, rama `main`.
2. Name: `bot-dni-whatsapp-alerts` (o similar).
3. Root Directory: `whatsapp-alerts`.
4. Runtime: Node 22 (Render detecta `engines.node >= 22`; fija Node.js Version
   `22` en Advanced si el panel lo pide).
5. Build Command: `npm ci --omit=dev` (o `npm install`).
6. Start Command: `npm start`.
7. Plan: **Free**. Health Check Path: `/health`.
8. Environment: las variables de la tabla anterior.
9. Deploy y revisa logs (`service_started`, `qr_ready`, `whatsapp_connected`).

**Restricción de auto-deploy:** añade un Build Filter en el servicio
(`paths: ["whatsapp-alerts/**"]`) o desactiva el auto-deploy del backend si
Render no respeta filtros por directorio. El repositorio alimenta también a
`bot-dni-backend` (Root Directory vacío, autoDeploy activo), de modo que un push
a `whatsapp-alerts/` puede redesplegar el backend sin cambios funcionales. No se
debe interrumpir el backend principal. En este proyecto el backend tolera commits
sin cambios de código, pero conviene configurar el filtro antes de operar.

## Vincular WhatsApp y probar

1. Configura `ADMIN_PHONE=+51928669585` (quien recibe) y
   `SENDER_PHONE=+639550180340` (quien envía). Deben ser números distintos: el
   servicio rechaza arrancar si coinciden y bloquea cualquier envío al propio
   chat del emisor.
2. Abre en el panel admin **Alertas WhatsApp** (consume `/status` y `/qr` a
   través del backend autenticado) o consulta `/qr` con el token:

   ```bash
   curl -H "Authorization: Bearer $ALERTS_TOKEN" https://<servicio>.onrender.com/qr
   ```
3. Escanea el QR desde WhatsApp del número emisor (`+639550180340`): Ajustes →
   Dispositivos vinculados → Vincular un dispositivo.
4. Espera a que `/health` muestre `connected: true`.
5. Envía un mensaje de prueba desde el panel (`POST /api/admin/whatsapp/test`) o:

   ```bash
   curl -X POST https://<servicio>.onrender.com/notify \
     -H "Authorization: Bearer $ALERTS_TOKEN" -H "Content-Type: application/json" \
     -d '{"event_id":"test-0001","event":"TEST_MESSAGE","payload":{"result":"Prueba de recepción"}}'
   ```
6. Confirma la recepción en el WhatsApp de `ADMIN_PHONE` (`+51928669585`). **No se debe afirmar
   que está conectado hasta haber escaneado el QR y recibido el mensaje.**

El estado `/health` expone `sender_is_admin`, `self_send_blocked` y
`own_phone_masked`. Si el teléfono vinculado no coincide con `SENDER_PHONE`, el
servicio no envía: la alerta permanece pendiente/reintentable hasta vincular la
cuenta correcta.

## Pruebas locales

```bash
cd whatsapp-alerts
npm ci
npm test                 # unitarias: config, auth, crypto, sanitización, rate limit, logger…
npm audit --omit=dev
npm run check            # comprobaciones básicas de sintaxis/estructura
```

`WA_DRY_RUN=true` (solo desarrollo/test) crea el estado dry-run sin abrir
socket real; permite probar `/health`, `/notify` y la cola sin depender de
WhatsApp. No usar en producción.

## Limitaciones conocidas

- **Render Free se duerme** tras inactividad y tiene arranque en frío; el
  servicio despierta cuando el monitor o el backend lo tocan. El worker de
  alertas reanuda la cola pendiente al arrancar.
- **Un servicio caído no puede avisar de su propia caída.** `SERVER_DOWN` solo
  es útil si lo dispara un vigilante externo; este microservicio no puede
  detectar su propia indisponibilidad ni sustituir al monitor existente.
- La vinculación de WhatsApp usa la API no oficial de WhatsApp Web (Baileys):
  cambios de WhatsApp pueden romper la sesión; ante un `loggedOut` habrá que
  escanear un QR nuevo. No se usa para mensajes masivos ni atención al cliente.
- El envío no es transaccional con el COMMIT de la cola: si el proceso muere
  justo después de que WhatsApp acepte el mensaje y antes de marcar `sent`, ese
  mensaje podría reenviarse al reanudar. Es una ventana mínima inherente a un
  mensajero externo; la deduplicación por `event_id` y el bloqueo por fila
  eliminan cualquier otra duplicación.
- `npm audit` debe revisarse tras actualizar Baileys; usar versiones mantenidas
  (`baileys@7.3.1` al momento de esta implementación).
