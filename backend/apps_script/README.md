# Servicio de promociones · Google Apps Script + MailApp

Web App gratuita que envía las promociones de Info DNI desde
**PromosInfodni@gmail.com** usando `MailApp`. Sin SMTP, sin contraseña de
aplicación, sin Render y sin servicios de pago.

## Archivos

| Archivo | Qué es |
|---|---|
| `Codigo.gs` | El servicio: `doGet` (diagnóstico) y `doPost` (envío de un lote). |
| `appsscript.json` | Manifiesto: ejecuta como el dueño, acceso anónimo (la auth es por firma). |

## Alta (una vez, en la cuenta PromosInfodni@gmail.com)

1. Entra en <https://script.google.com> con **PromosInfodni@gmail.com** y crea
   un proyecto nuevo.
2. Pega `Codigo.gs` en el archivo `Código.gs` (borra lo que traiga).
3. Activa el manifiesto: **Vista → Archivo de manifiesto** y pega
   `appsscript.json`.
4. **Configuración del proyecto → Propiedades del script → Añadir propiedad**
   - Nombre: `SHARED_TOKEN`
   - Valor: un token largo y aleatorio (mismo que `EMAIL_SERVICE_TOKEN` del backend)
5. **Implementar → Nueva implementación → Aplicación web**
   - Ejecutar como: **Yo (PromosInfodni@gmail.com)**
   - Quién tiene acceso: **Cualquier usuario**
   - Implementar → concede los permisos que pida Google.
6. Copia la URL que termina en `/exec`.

## Conectar con el backend

En Render (variables de entorno del servicio `bot-dni-backend`):

- `EMAIL_SERVICE_URL` = la URL `/exec` copiada en el paso 6
- `EMAIL_SERVICE_TOKEN` = el mismo valor que `SHARED_TOKEN`

No pongas estos valores en el repositorio.

## Cómo se autentica

Cada petición lleva:

| Cabecera | Valor |
|---|---|
| `X-Infodni-Token` | el token compartido |
| `X-Infodni-Ts` | epoch en segundos |
| `X-Infodni-Sign` | HMAC-SHA256 de `TOKEN + "\n" + TS`, con clave `TOKEN` |

Se rechaza si el token no coincide, si el timestamp está a más de 300 s o si la
firma no cuadra. Una URL filtrada, sin el token, no sirve para enviar correos.

## Límites reales de Google que respeta

| Concepto | Límite | Uso en el código |
|---|---|---|
| Destinatarios/día con MailApp (cuenta de Gmail gratuito) | 100 | tope de seguridad 90 |
| Destinatarios por mensaje | 50 | 1 destinatario por envío |
| Ejecución por llamada | 6 min | lotes de 25 correos |
| Cupo restante | `MailApp.getRemainingDailyQuota()` | se consulta antes de cada envío |

## Prueba rápida

1. Abre la URL `/exec` en el navegador: debe responder
   `{"ok":true,"service":"infodni-promos","quota":100,...}` **sin** haber
   enviado nada.
2. Envía un `POST` firmado (el backend lo hace con
   `POST /api/admin/email/campaign/test`); debe responder
   `{"ok":true,"resultados":[{"to":"...","ok":true}]}`.
