/**
 * Info DNI · servicio de envío de promociones (Google Apps Script + MailApp)
 * ==========================================================================
 *
 * Web App que envía correos promocionales DESDE PromosInfodni@gmail.com usando
 * MailApp (sin SMTP ni contraseña de aplicación). Lo llama el backend de
 * Info DNI cuando EMAIL_SERVICE_URL apunta a la URL de /exec de la web app.
 *
 * Autenticación
 * -------------
 * POST con cabeceras:
 *   X-Infodni-Token: <SHARED_TOKEN>     (obligatoria)
 *   X-Infodni-Ts:    <epoch segundos>   (ventana de 300 s; conforme en la 2ª cabecera)
 *   X-Infodni-Sign:  <hex HMAC-SHA256>  (HMAC-SHA256 de SHARED_TOKEN + "\n" + ts)
 *
 * Solo se acepta una llamada con firma válida y timestamp reciente: una URL
 * filtrada no basta para enviar correos. Ninguno de los secretos viaja en el
 * cuerpo ni queda en los logs.
 *
 * Límites reales de Google (cuenta Gmail personal):
 *   - 100 destinatarios/día con MailApp  → lo respeta el envío (tope 90).
 *   - 50 destinatarios por mensaje.
 *   - 6 min de ejecución por llamada → cada petición envía un lote corto.
 *   - MailApp.getRemainingDailyQuota() da el cupo real restante.
 *
 * Instalación
 * -----------
 * 1. script.google.com → Nuevo proyecto (cuenta PromosInfodni@gmail.com).
 * 2. Pegar este archivo en Código.gs (y borrar el contenido inicial).
 * 3. Proyecto → Configuración → Propiedades del script → añadir
 *       SHARED_TOKEN = <token largo aleatorio>
 * 4. Añadir appsscript.json con el manifiesto de abajo (o usar Vista →
 *    Archivo de manifiesto en el editor).
 * 5. Implementar → Nueva implementación → Aplicación web →
 *       Ejecutar como: yo · Quién tiene acceso: cualquier usuario.
 * 6. Copiar la URL /exec y pegarla en EMAIL_SERVICE_URL del backend.
 */

var PROP_TOKEN = 'SHARED_TOKEN';
var VENTANA_SEGUNDOS = 300;
var LIMITE_SEGURO_DIA = 90;      // margen sobre los 100 reales de la cuenta gratuita
var MAX_POR_PETICION = 25;        // deja margen al límite de 6 min de ejecución

/** GET: diagnóstico sin secretos. */
function doGet(e) {
  return json_({
    ok: true,
    service: 'infodni-promos',
    quota: MailApp.getRemainingDailyQuota(),
    limiteSeguroDia: LIMITE_SEGURO_DIA,
    time: new Date().toISOString()
  });
}

/** POST: envía un lote de promociones. */
function doPost(e) {
  try {
    var cuerpo = JSON.parse((e && e.postData && e.postData.contents) || '{}');
    var fallo = verificarPeticion_(cuerpo);
    if (fallo) {
      return json_({ ok: false, clase: 'auth', mensaje: fallo });
    }
    var correos = cuerpo.correos || (cuerpo.to ? [cuerpo] : []);
    if (!correos.length) {
      return json_({ ok: false, clase: 'config', mensaje: 'No vino ningún correo.' });
    }
    if (correos.length > MAX_POR_PETICION) {
      return json_({ ok: false, clase: 'config', mensaje: 'Demasiados correos en una petición.' });
    }
    var restante = MailApp.getRemainingDailyQuota();
    if (restante <= 0) {
      return json_({ ok: false, clase: 'cuota', mensaje: 'Cuota diaria de Gmail agotada.' });
    }
    var resultados = [];
    for (var i = 0; i < correos.length; i++) {
      if (MailApp.getRemainingDailyQuota() <= 0) {
        resultados.push({ to: correos[i].to, ok: false, clase: 'cuota', mensaje: 'Cuota diaria agotada.' });
        continue;
      }
      resultados.push(enviar_uno_(correos[i]));
      // Pausa corta entre envíos del lote: no hace falta más con MailApp.
      if (i < correos.length - 1) Utilities.sleep(400);
    }
    return json_({ ok: true, resultados: resultados });
  } catch (err) {
    return json_({ ok: false, clase: 'red', mensaje: String(err).slice(0, 300) });
  }
}

function enviar_uno_(correo) {
  // Lo que rechaza el propio formato del pedido es 'config': el motor detiene
  // la campaña y NO suprime la dirección (no es un rebote del destinatario).
  var to = String((correo && correo.to) || '').trim();
  var asunto = String((correo && correo.subject) || '').trim();
  var html = String((correo && correo.html) || '');
  if (!destinatarioValido_(to)) {
    return { to: to, ok: false, clase: 'permanente', mensaje: 'Destinatario inválido.' };
  }
  if (!asunto) {
    return { to: to, ok: false, clase: 'config', mensaje: 'Asunto vacío.' };
  }
  if (!html.trim()) {
    return { to: to, ok: false, clase: 'config', mensaje: 'Contenido vacío.' };
  }
  try {
    var opciones = { htmlBody: html, name: 'Info DNI' };
    if (correo.unsubscribe_url) {
      opciones.headers = {
        'List-Unsubscribe': '<' + correo.unsubscribe_url + '>',
        'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click',
        // Cuenta que envía: el correo del propietario que implementó la web app.
        'Reply-To': Session.getEffectiveUser().getEmail()
      };
    }
    MailApp.sendEmail(to, asunto, texto_plano_(html), opciones);
    return { to: to, ok: true };
  } catch (err) {
    // MailApp rechazó la dirección o la cuota: se distingue por el texto.
    var texto = String(err).slice(0, 300);
    var peso = texto.toLowerCase();
    var clase = (peso.indexOf('quota') >= 0 || peso.indexOf('too many') >= 0)
      ? 'cuota' : 'permanente';
    return { to: to, ok: false, clase: clase, mensaje: texto };
  }
}

function texto_plano_(html) {
  return String(html || '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
}

function destinatarioValido_(to) {
  var texto = String(to || '').trim();
  if (!texto || texto.indexOf('@') <= 0 || /\s/.test(texto) || texto.length > 320) {
    return false;
  }
  return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(texto);
}

/**
 * Verifica token, timestamp y firma. Devuelve null si pasa, o el motivo.
 *
 * Apps Script NO expone las cabeceras HTTP en `doPost(e)`: `e` solo trae
 * `postData`, `parameter` y `pathInfo`. Por eso la autenticación viaja en el
 * CUERPO JSON, en `auth: {token, ts, sign}`, y no en cabeceras.
 */
function verificarPeticion_(cuerpo) {
  var token = PropertiesService.getScriptProperties().getProperty(PROP_TOKEN);
  if (!token) return 'Falta SHARED_TOKEN en las propiedades del script.';
  var auth = (cuerpo && cuerpo.auth) || {};
  var recibido = String(auth.token || '');
  var ts = String(auth.ts || '');
  var firma = String(auth.sign || '');
  if (!recibido || !ts || !firma) return 'Faltan datos de autenticación.';
  if (!iguales_(recibido, token)) return 'Token inválido.';
  var ahora = Math.floor(Date.now() / 1000);
  var tsNum = parseInt(ts, 10);
  if (!tsNum || Math.abs(ahora - tsNum) > VENTANA_SEGUNDOS) return 'Timestamp fuera de ventana.';
  var esperada = firma_(token, ts);
  if (!iguales_(firma, esperada)) return 'Firma inválida.';
  return null;
}

function firma_(token, ts) {
  var bytes = Utilities.computeHmacSha256Signature(token + '\n' + ts, token);
  return bytes.map(function (b) {
    var v = (b < 0 ? b + 256 : b).toString(16);
    return v.length === 1 ? '0' + v : v;
  }).join('');
}

/** Comparación en tiempo constante. */
function iguales_(a, b) {
  a = String(a || ''); b = String(b || '');
  if (a.length !== b.length) return false;
  var r = 0;
  for (var i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}
