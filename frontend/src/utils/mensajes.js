/**
 * Mensajes de error en lenguaje llano.
 *
 * Regla de redacción (cada mensaje tiene que responder tres cosas):
 *   1. Qué pasó      -> sin jerga técnica ni códigos HTTP
 *   2. Por qué       -> el motivo real, cuando se conoce
 *   3. Qué hacer     -> la acción concreta que el usuario puede tomar
 *
 * Nunca se muestra al usuario un mensaje del backend tal cual: los proveedores
 * devuelven volcados con **, emojis y a veces datos de otra persona.
 */

/** Códigos estandarizados de error devueltos por el backend. */
export const CODIGOS_ERROR = {
    INVALID_INPUT: 'INVALID_INPUT',
    NO_DATA_FOUND: 'NO_DATA_FOUND',
    NO_RESULTS: 'NO_RESULTS',
    SERVER_ERROR: 'SERVER_ERROR',
    SERVER_TIMEOUT: 'SERVER_TIMEOUT',
    BOT_NO_RESPONSE: 'BOT_NO_RESPONSE',
    BOT_UNAVAILABLE: 'BOT_UNAVAILABLE',
    PROVIDER_ERROR: 'PROVIDER_ERROR',
    UNKNOWN_ERROR: 'UNKNOWN_ERROR',
};

/** Errores de red y tiempo de espera (los más comunes). */
export const ERRORES_RED = {
    timeout:
        'La consulta tardó más de lo permitido y se canceló. ' +
        'El proveedor de datos puede estar saturado. Vuelve a intentarlo en unos segundos; ' +
        'si el servidor alcanzó a responder, el resultado se recupera sin cobrar dos veces.',
    sinConexion:
        'No pudimos conectar con el servidor. ' +
        'Revisa tu conexión a internet y vuelve a intentarlo.',
    cancelado: 'Cancelaste la consulta. Si no querías cancelarla, vuelve a intentarlo.',
    generico:
        'La consulta no llegó a completarse por un problema de conexión. ' +
        'Revisa tu conexión y vuelve a intentarlo; si el servidor alcanzó a responder, ' +
        'el resultado se recuperará sin cobrar dos veces.',
};

/** Errores por tipo de consulta. */
export const ERRORES_CONSULTA = {
    dniSinDatos: (dni) =>
        `No encontramos información para el DNI ${dni}. ` +
        'Revisa que los 8 dígitos estén bien escritos y vuelve a intentarlo.',

    dniIncompleto:
        'El DNI debe tener exactamente 8 números. ' +
        'Escríbelo de nuevo sin espacios ni guiones. Ejemplo: 12345678.',

    nombreSinDatos:
        'No encontramos a nadie con ese nombre. ' +
        'Prueba escribiendo solo el nombre y el apellido paterno, ' +
        'o revisa si está bien escrito.',

    nombreInvalido:
        'El nombre escrito no es válido. ' +
        'Escribe solo nombres y apellidos reales, con letras y espacios, sin frases ni signos. ' +
        'Ejemplo: JUAN PEREZ GARCIA.',

    nombreVacio:
        'No escribiste ningún nombre. ' +
        'Escribe al menos un nombre para poder buscar. Ejemplo: JUAN PEREZ.',

    captchaVencido:
        'La verificación de seguridad caducó o no se completó mientras escribías. ' +
        'Vuelve a intentarlo y complétala de nuevo.',

    sinCreditos: (tienes = 0, necesitas = 1) =>
        `Esta consulta cuesta ${necesitas} crédito${necesitas === 1 ? '' : 's'} ` +
        `y tienes ${tienes}. ` +
        'Puedes ganar créditos gratis o comprarlos en la tienda.',

    demasiadasConsultas:
        'Hiciste varias consultas muy seguidas. ' +
        'Espera unos segundos y vuelve a intentarlo.',

    esperaProveedor: (segundos) =>
        `El proveedor de datos pidió esperar ${segundos} segundo${segundos === 1 ? '' : 's'} ` +
        'antes de otra consulta. ' +
        'No es un error de tus datos; espera ese tiempo y vuelve a intentarlo.',

    servicioOcupado:
        'El servicio está ocupado porque los proveedores están atendiendo otras consultas. ' +
        'No es un error de tus datos; espera unos segundos y vuelve a intentarlo.',

    opcionDesactivada:
        'Esta opción está desactivada por el momento. ' +
        'Elige otra opción disponible o vuelve a intentarlo más tarde.',

    servicioNoDisponible:
        'No hay un proveedor disponible para esta consulta en este momento. ' +
        'No es un error de tus datos; vuelve a intentarlo en unos segundos.',

    errorInterno:
        'El servidor tuvo un problema interno al procesar la consulta. ' +
        'No es un error de tus datos; vuelve a intentarlo en unos segundos.',

    servicioPausado:
        'Esta función está desactivada por el momento. ' +
        'Estamos trabajando en ello; prueba más tarde.',

    mantenimiento:
        'El servicio está en mantenimiento. ' +
        'No es un error de tus datos; volverá a estar disponible en unos minutos.',

    requiereSesion:
        'Necesitas iniciar sesión para usar esta función. ' +
        'Entra con tu cuenta de Google y vuelve a intentarlo.',

    documentoBloqueado:
        'Has sido baneado: esta consulta no está permitida porque el documento o nombre está bloqueado en el sistema. ' +
        'Si crees que fue un error, puedes apelar por WhatsApp.',

    sinPermisos:
        'Tu cuenta no tiene acceso a esta función. ' +
        'Si crees que es un error, escríbenos por WhatsApp.',

    archivoNoDisponible:
        'No pudimos preparar el archivo solicitado. ' +
        'Vuelve a generar la consulta e inténtalo otra vez.',

    archivoVacio:
        'El archivo llegó vacío. ' +
        'Vuelve a generar la consulta.',

    // ── Otros apartados ────────────────────────────────────────────────────
    telefonoSinDatos: (num) =>
        `No encontramos información para el número ${num}. ` +
        'Revisa que tenga 9 dígitos y que sea un celular peruano (empieza por 9).',

    telefonoInvalido:
        'El número debe tener 9 dígitos y empezar por 9. ' +
        'Escríbelo de nuevo sin espacios ni guiones. Ejemplo: 987654321.',

    placaSinDatos: (placa) =>
        `No encontramos información para la placa ${placa}. ` +
        'Verifica que esté bien escrita (6 caracteres, sin guiones).',

    placaInvalida:
        'La placa debe tener 6 caracteres. ' +
        'Escríbela sin espacios ni guiones, por ejemplo: ABC123.',

    dniSinDatosOtro:
        'No encontramos resultados para ese DNI. ' +
        'Verifica que los 8 dígitos estén bien escritos.',

    rucInvalido:
        'El RUC debe tener 11 dígitos. ' +
        'Escríbelo de nuevo sin espacios ni guiones. Ejemplo: 20467534026.',

    imagenInvalida:
        'Ese archivo no es una imagen válida. ' +
        'Sube una foto en formato JPG o PNG.',

    imagenFaltante:
        'No adjuntaste ninguna foto. ' +
        'Selecciona una imagen de tu dispositivo y vuelve a intentarlo.',

    rostroNoReconocido:
        'No pudimos reconocer un rostro en la foto. ' +
        'Usa una imagen clara, de frente y con buena luz.',

    campoFaltante: (campo) =>
        `Falta completar ${campo}. ` +
        'Rellena ese dato y vuelve a intentarlo.',
};

/** Errores de cuenta y acceso. */
export const ERRORES_CUENTA = {
    credencialesMal:
        'El correo o la contraseña no coinciden. ' +
        'Revísalos y vuelve a intentarlo.',

    correoNoRegistrado:
        'No encontramos una cuenta con ese correo. ' +
        'Verifica que esté bien escrito o crea una cuenta nueva.',

    correoYaRegistrado:
        'Ya existe una cuenta con ese correo. ' +
        'Inicia sesión en lugar de registrarte.',

    correoInvalido:
        'Ese correo no parece válido. ' +
        'Escríbelo completo, por ejemplo: nombre@gmail.com.',

    contrasenaCorta:
        'La contraseña es demasiado corta. ' +
        'Usa al menos 6 caracteres.',

    googleFalló:
        'No pudimos conectar con Google. ' +
        'Cierra la ventana e inténtalo de nuevo.',

    correoNoEnviado:
        'No pudimos enviar el correo. ' +
        'Revisa que la dirección esté bien escrita e inténtalo otra vez.',

    cuentaBaneada:
        'Has sido baneado: tu cuenta está suspendida. ' +
        'Si crees que fue un error, puedes apelar por WhatsApp.',
};

const CODIGOS_POR_PREFIJO =
    Object.keys(CODIGOS_ERROR).sort((a, b) => b.length - a.length);

function limpiarTexto(msg) {
    if (typeof msg !== 'string') return '';
    return msg
        .replace(/^[A-Z_]+:\s*/, '')
        .replace(/❰[^❱]*❱/g, '')
        .replace(/\\u274c|\\u2705/gi, '')
        .replace(/[*`➮➾➟➡➣➤]/g, '')
        .replace(/\s+/g, ' ')
        .trim();
}

/** Extrae texto legible y datos de cualquier formato de `detail`. */
function extraerDetalle(detail) {
    if (detail == null) return { texto: '', datos: {} };
    if (typeof detail === 'string') return { texto: detail.trim(), datos: {} };
    if (Array.isArray(detail)) {
        const partes = detail.map((item) => {
            if (typeof item === 'string') return item;
            if (!item || typeof item !== 'object') return '';
            const loc = Array.isArray(item.loc) ? item.loc : [];
            const campo = loc.length ? String(loc[loc.length - 1]) : '';
            const msg = item.msg || item.message || '';
            if (!msg) return '';
            return campo && !/^(body|query|path|header)$/i.test(campo)
                ? `El campo ${campo} tiene un formato incorrecto.`
                : String(msg);
        }).filter(Boolean);
        return { texto: partes.join(' '), datos: {} };
    }
    if (typeof detail === 'object') {
        const texto = String(detail.message || detail.detail || detail.error || '').trim();
        return { texto, datos: detail };
    }
    return { texto: '', datos: {} };
}

function esLegible(texto) {
    if (!texto) return false;
    if (texto.length < 4 || texto.length > 240) return false;
    if (/[*`➮➾➟➡➣➤]|tg:\/\//.test(texto)) return false;
    if (texto === texto.toUpperCase()) return false;
    return true;
}

function segundosEspera(texto) {
    const m = String(texto || '').match(
        /(?:espera|espere)[^\d]{0,15}(\d+(?:[.,]\d+)?)\s*(?:s\b|seg|segundos)?|(\d+(?:[.,]\d+)?)\s*(?:s\b|seg|segundos)\b/i,
    );
    if (!m) return null;
    const n = Number(String(m[1] || m[2]).replace(',', '.'));
    if (!Number.isFinite(n) || n <= 0) return null;
    return Math.max(1, Math.ceil(n));
}

function mensajeDatoInvalido(contexto, limpio, legible, detalleDatos = {}) {
    const low = `${limpio} ${String(detalleDatos.code || '')}`.toLowerCase();
    if (/captcha|turnstile|verificaci[oó]n/i.test(low)) {
        return {
            type: 'warning', errorCode: CODIGOS_ERROR.INVALID_INPUT, retryable: false,
            title: 'Verificación de seguridad',
            message: ERRORES_CONSULTA.captchaVencido,
        };
    }
    if (contexto === 'name') {
        if (/formato|inv[aá]lido|no es v[aá]lido|no acept[oó]|solo letras|letras y espacios/i.test(limpio)) {
            return {
                type: 'warning', errorCode: CODIGOS_ERROR.INVALID_INPUT, retryable: false,
                title: 'Revisa el nombre',
                message: legible ? limpio : ERRORES_CONSULTA.nombreInvalido,
            };
        }
    }
    if (contexto === 'telefono' && /n[uú]mero|celular|tel[eé]fono/i.test(limpio)) {
        return {
            type: 'warning', errorCode: CODIGOS_ERROR.INVALID_INPUT, retryable: false,
            title: 'Revisa el número',
            message: ERRORES_CONSULTA.telefonoInvalido,
        };
    }
    if (contexto === 'placa' && /placa/i.test(limpio)) {
        return {
            type: 'warning', errorCode: CODIGOS_ERROR.INVALID_INPUT, retryable: false,
            title: 'Revisa la placa',
            message: ERRORES_CONSULTA.placaInvalida,
        };
    }
    if (contexto !== 'name' && /dni/i.test(limpio)) {
        return {
            type: 'warning', errorCode: CODIGOS_ERROR.INVALID_INPUT, retryable: false,
            title: 'Revisa el DNI',
            message: ERRORES_CONSULTA.dniIncompleto,
        };
    }
    const porContexto =
        contexto === 'name' ? ERRORES_CONSULTA.nombreInvalido
            : contexto === 'telefono' ? ERRORES_CONSULTA.telefonoInvalido
                : contexto === 'placa' ? ERRORES_CONSULTA.placaInvalida
                    : contexto === 'dni' ? ERRORES_CONSULTA.dniIncompleto
                        : 'Los datos enviados tienen un formato incorrecto. Revisa lo que escribiste y vuelve a intentarlo.';
    const mensaje = legible && limpio.length >= 18 ? limpio : porContexto;
    return {
        type: 'warning', errorCode: CODIGOS_ERROR.INVALID_INPUT, retryable: false,
        title: 'Revisa los datos',
        message: mensaje,
    };
}

/**
 * Convierte un error de fetch/excepción en un mensaje para el usuario.
 *
 * Sustituye a getQueryErrorMessage: distingue timeout, falta de red,
 * cancelación y error desconocido, y en ningún caso devuelve el mensaje
 * técnico original.
 */
export function mensajeDeExcepcion(e) {
    if (e?.name === 'TimeoutError') return ERRORES_RED.timeout;
    if (e?.name === 'AbortError') return ERRORES_RED.cancelado;
    // TypeError de fetch = fallo de red (DNS, sin internet, CORS)
    if (e instanceof TypeError) return ERRORES_RED.sinConexion;
    return ERRORES_RED.generico;
}

/**
 * Resuelve cualquier error de una consulta a { type, title, message }.
 *
 * Acepta una excepción de red, un error de `queryFetch` o una respuesta de
 * endpoint con error ({status, detail, error_code, field}).
 */
export function mensajeDeError(error, contexto = 'generico', valor = '') {
    if (!error) {
        return {
            type: 'error',
            title: 'No se pudo completar la consulta',
            message: ERRORES_RED.generico,
            errorCode: null, field: null, retryable: true,
        };
    }

    // Consulta que sigue procesándose o falló al recuperar su resultado.
    if (error.name === 'QueryPendingError') {
        return {
            type: 'warning',
            title: 'La consulta sigue en proceso',
            message: error.message || 'La consulta sigue procesándose en el servidor. Al volver a la página se recuperará sin cobrar dos veces.',
            errorCode: null, field: null, retryable: false,
        };
    }
    if (error.name === 'QueryFailedError') {
        return {
            type: 'warning',
            title: 'No se pudo recuperar la consulta',
            message: error.message || 'La consulta anterior no se pudo completar. Inicia una nueva.',
            errorCode: null, field: null, retryable: true,
        };
    }

    // Respuesta HTTP ya inspeccionada por el componente (soporta error_code)
    if (error && (typeof error.status === 'number' || error.error_code || error.errorCode)) {
        const res = mensajeDeRespuesta(
            typeof error.status === 'number' ? error.status : 0,
            error.detail ?? error.message,
            contexto,
            valor,
            error.error_code || error.errorCode || null,
        );
        return { ...res, field: error.field || res.field || null };
    }
    // Excepción con código estandarizado
    if (error && error.code && CODIGOS_ERROR[error.code]) {
        const res = mensajeDeRespuesta(
            typeof error.status === 'number' ? error.status : 0,
            error.detail || error.message,
            contexto,
            valor,
            error.code,
        );
        return { ...res, field: error.field || res.field || null };
    }
    if (error instanceof TypeError || error.name === 'TimeoutError' || error.name === 'AbortError') {
        return {
            type: 'error',
            title: error.name === 'TimeoutError' ? 'La consulta tardó demasiado' : 'Problema de conexión',
            message: mensajeDeExcepcion(error),
            errorCode: error.name === 'TimeoutError' ? CODIGOS_ERROR.SERVER_TIMEOUT : CODIGOS_ERROR.SERVER_ERROR,
            field: null,
            retryable: true,
        };
    }

    // Excepción lanzada con un mensaje ya redactado por el backend
    const detalle = typeof error?.message === 'string' ? error.message : '';
    if (detalle) {
        const resultado = mensajeDeRespuesta(
            /cr[eé]dito/i.test(detalle) ? 402 : 0,
            detalle,
            contexto,
            valor,
        );
        return { ...resultado, field: error.field || null };
    }
    return {
        type: 'error',
        title: 'No se pudo completar la consulta',
        message: ERRORES_RED.generico,
        errorCode: null,
        field: null,
        retryable: true,
    };
}

/**
 * Elige el texto de "sin resultados" según lo que se consultó.
 */
function SIN_DATOS_POR_CONTEXTO(contexto, valor) {
    const v = valor || '';
    switch (contexto) {
        case 'name':
            return ERRORES_CONSULTA.nombreSinDatos;
        case 'telefono':
            return ERRORES_CONSULTA.telefonoSinDatos(v || 'consultado');
        case 'placa':
            return ERRORES_CONSULTA.placaSinDatos(v || 'consultada');
        case 'dni':
            return ERRORES_CONSULTA.dniSinDatos(v || 'consultado');
        default:
            return ERRORES_CONSULTA.dniSinDatosOtro;
    }
}

function mensajeBotsNoDisponible(limpio, low, legible) {
    if (/mantenimiento/i.test(low)) {
        return {
            type: 'warning', errorCode: CODIGOS_ERROR.BOT_UNAVAILABLE, retryable: true,
            title: 'Servicio en mantenimiento',
            message: ERRORES_CONSULTA.mantenimiento,
        };
    }
    if (/deshabilitad|desactivad|no está disponible en este momento|no esta disponible en este momento/i.test(low)) {
        return {
            type: 'warning', errorCode: CODIGOS_ERROR.BOT_UNAVAILABLE, retryable: true,
            title: 'Opción no disponible',
            message: ERRORES_CONSULTA.opcionDesactivada,
        };
    }
    if (/ocupad|espera|satura|anti.?spam|en pausa/i.test(low)) {
        const seg = segundosEspera(limpio);
        return {
            type: 'warning', errorCode: CODIGOS_ERROR.BOT_UNAVAILABLE, retryable: true,
            title: 'Servicio ocupado temporalmente',
            message: seg
                ? ERRORES_CONSULTA.esperaProveedor(seg)
                : ERRORES_CONSULTA.servicioOcupado,
        };
    }
    return {
        type: 'warning', errorCode: CODIGOS_ERROR.BOT_UNAVAILABLE, retryable: true,
        title: 'Servicio no disponible temporalmente',
        message: legible && limpio.length >= 18 ? limpio : ERRORES_CONSULTA.servicioNoDisponible,
    };
}

/**
 * Traduce un status HTTP + detalle del backend al mensaje del catálogo.
 */
export function mensajeDeRespuesta(status, detail, contexto = 'dni', valor = '', errorCode = null) {
    const { texto: rawDetalle, datos: detailData } = extraerDetalle(detail);
    const limpio = limpiarTexto(rawDetalle);
    const legible = esLegible(limpio);
    const low = `${limpio} ${String(detailData.code || '')}`.toLowerCase();

    const codeBackend = errorCode ||
        (detailData.code && CODIGOS_ERROR[String(detailData.code).toUpperCase()]
            ? String(detailData.code).toUpperCase()
            : null);

    // 0. Límite de espera del proveedor (429 / "POR FAVOR ESPERA 42 SEGUNDOS")
    if (status === 429 || /por favor espera|demasiadas (solicitudes|consultas)|rate.?limit/i.test(limpio)) {
        const seg = segundosEspera(limpio);
        return {
            type: 'warning', errorCode: null, retryable: true,
            title: 'Espera un momento',
            message: seg
                ? ERRORES_CONSULTA.esperaProveedor(seg)
                : ERRORES_CONSULTA.demasiadasConsultas,
        };
    }

    // 1. Captcha / verificación de seguridad
    if (/captcha|turnstile|verificaci[oó]n de seguridad/i.test(limpio)) {
        return {
            type: 'warning', errorCode: CODIGOS_ERROR.INVALID_INPUT, retryable: false,
            title: 'Verificación de seguridad',
            message: ERRORES_CONSULTA.captchaVencido,
        };
    }

    // 2. Créditos insuficientes (402 o detail {code: INSUFFICIENT_CREDITS})
    if (status === 402 || /insufficient_credits/i.test(low) || /cr[eé]ditos? insuficiente/i.test(limpio)) {
        const req = Number(detailData.required);
        const avail = detailData.available;
        const mensaje = (Number.isFinite(req) && req > 0)
            ? ERRORES_CONSULTA.sinCreditos(avail ?? 0, req)
            : (legible && /cr[eé]dito/i.test(limpio) ? limpio : ERRORES_CONSULTA.sinCreditos());
        return {
            type: 'insufficient_credits', errorCode: null, retryable: false,
            title: 'Saldo insuficiente',
            message: mensaje,
        };
    }

    // 3. Baneo / bloqueo de IP o cuenta
    if (status === 403 && /banead|bloquead|suspendid|no est[aá] permitida/i.test(low)) {
        return {
            type: 'warning', errorCode: null, retryable: false,
            title: 'Has sido baneado',
            message: legible ? limpio : ERRORES_CONSULTA.documentoBloqueado,
        };
    }

    // 4. Clasificación explícita por código del backend
    if (codeBackend) {
        if (codeBackend === CODIGOS_ERROR.INVALID_INPUT) {
            return mensajeDatoInvalido(contexto, limpio, legible, detailData);
        }
        if (codeBackend === CODIGOS_ERROR.NO_DATA_FOUND) {
            return {
                type: 'warning', errorCode: codeBackend, retryable: false,
                title: 'No se encontraron datos',
                message: SIN_DATOS_POR_CONTEXTO(contexto, valor),
            };
        }
        if (codeBackend === CODIGOS_ERROR.NO_RESULTS) {
            return {
                type: 'info', errorCode: codeBackend, retryable: false,
                title: 'Consulta sin resultados',
                message: 'La consulta se procesó correctamente, pero no se encontraron coincidencias. Revisa que los datos estén bien escritos o prueba con otros criterios.',
            };
        }
        if (codeBackend === CODIGOS_ERROR.SERVER_TIMEOUT) {
            return {
                type: 'error', errorCode: codeBackend, retryable: true,
                title: 'La consulta tardó demasiado',
                message: ERRORES_RED.timeout,
            };
        }
        if (codeBackend === CODIGOS_ERROR.BOT_NO_RESPONSE) {
            return {
                type: 'error', errorCode: codeBackend, retryable: true,
                title: 'El proveedor no respondió',
                message: 'El proveedor recibió la consulta, pero no respondió dentro del tiempo esperado. ' +
                    'No es un error de tus datos; el sistema cambia de proveedor automáticamente. Vuelve a intentarlo en unos segundos.',
            };
        }
        if (codeBackend === CODIGOS_ERROR.BOT_UNAVAILABLE) {
            return mensajeBotsNoDisponible(limpio, low, legible);
        }
        if (codeBackend === CODIGOS_ERROR.PROVIDER_ERROR) {
            return {
                type: 'error', errorCode: codeBackend, retryable: true,
                title: 'Error temporal del proveedor',
                message: 'El proveedor externo devolvió un error al procesar la consulta. ' +
                    'No es un problema de tus datos; vuelve a intentarlo en unos segundos.',
            };
        }
        if (codeBackend === CODIGOS_ERROR.SERVER_ERROR) {
            return {
                type: 'error', errorCode: codeBackend, retryable: true,
                title: 'Error interno del servidor',
                message: ERRORES_CONSULTA.errorInterno,
            };
        }
        if (codeBackend === CODIGOS_ERROR.UNKNOWN_ERROR) {
            return {
                type: 'error', errorCode: codeBackend, retryable: true,
                title: 'No se pudo completar la consulta',
                message: 'El proveedor devolvió una respuesta que no se pudo interpretar. ' +
                    'No es un error de tus datos; vuelve a intentarlo en unos segundos.',
            };
        }
    }

    switch (status) {
        case 400:
        case 422:
            return mensajeDatoInvalido(contexto, limpio, legible, detailData);
        case 401:
            return {
                type: 'warning', errorCode: null, retryable: false,
                title: 'Inicia sesión',
                message: ERRORES_CONSULTA.requiereSesion,
            };
        case 403: {
            if (/boleto|permiso|no tienes acceso|no autorizado|admin/i.test(limpio)) {
                return {
                    type: 'warning', errorCode: null, retryable: false,
                    title: 'Sin acceso',
                    message: legible ? limpio : ERRORES_CONSULTA.sinPermisos,
                };
            }
            return {
                type: 'warning', errorCode: null, retryable: false,
                title: 'Sin acceso',
                message: legible ? limpio : ERRORES_CONSULTA.sinPermisos,
            };
        }
        case 404:
            return {
                type: 'warning',
                errorCode: CODIGOS_ERROR.NO_DATA_FOUND,
                retryable: false,
                title: 'No se encontraron datos',
                message: SIN_DATOS_POR_CONTEXTO(contexto, valor),
            };
        case 503:
            return mensajeBotsNoDisponible(limpio, low, legible);
        case 502:
            return {
                type: 'error',
                errorCode: CODIGOS_ERROR.BOT_NO_RESPONSE,
                retryable: true,
                title: 'El proveedor no respondió',
                message: 'El proveedor recibió la consulta, pero no devolvió una respuesta válida. ' +
                    'No es un error de tus datos; vuelve a intentarlo en unos segundos.',
            };
        case 504:
            return {
                type: 'error',
                errorCode: CODIGOS_ERROR.SERVER_TIMEOUT,
                retryable: true,
                title: 'La consulta tardó demasiado',
                message: ERRORES_RED.timeout,
            };
        case 500:
            return {
                type: 'error',
                errorCode: CODIGOS_ERROR.SERVER_ERROR,
                retryable: true,
                title: 'Error interno del servidor',
                message: ERRORES_CONSULTA.errorInterno,
            };
        default:
            if (legible && /cr[eé]dito/i.test(limpio)) {
                return {
                    type: 'insufficient_credits', errorCode: null, retryable: false,
                    title: 'Saldo insuficiente',
                    message: limpio,
                };
            }
            return {
                type: 'error',
                errorCode: status === 0 ? null : CODIGOS_ERROR.UNKNOWN_ERROR,
                retryable: true,
                title: status === 0 ? 'No se pudo completar la consulta' : 'Error al procesar la consulta',
                message: status === 0 && legible
                    ? limpio
                    : (legible && status >= 400 && status < 500 ? limpio : ERRORES_CONSULTA.errorInterno),
            };
    }
}
