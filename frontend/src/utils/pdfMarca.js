/**
 * Marca y publicidad para los PDFs que genera la web.
 *
 * IMPORTANTE: esto se aplica SOLO a los PDFs que crea el frontend con jsPDF.
 * Los PDFs que entrega el bot (@Bitxdatabot) se descargan tal cual y no se
 * tocan: modificar su contenido rompería plantillas oficiales.
 *
 * Diseño (v2): cabecera oscura con marca y botón de la web, y pie claro con
 * marca, servicios y un botón azul de llamada a la acción. El mismo par se
 * usa en TODOS los informes para que la publicidad se vea consistente.
 */

/** Web pública que se anuncia en los PDFs. */
export const WEB_URL = 'www.infodni.online';

/** Texto sin protocolo, para mostrar. */
export const WEB_URL_TEXTO = 'infodni.online';

// Paleta
const TINTA = [15, 23, 42];
const AZUL = [0, 113, 227];
const AMBAR = [245, 158, 11];
const BLANCO = [255, 255, 255];
const GRIS_CLARO = [148, 163, 184];
const GRIS = [100, 116, 139];
const FONDO_PIE = [248, 250, 252];
const BORDE = [226, 232, 240];

/** Alto de la banda de cabecera. */
export const ALTO_CABECERA = 112;

/** Alto de la banda de pie (incluye la línea de paginación). */
export const ALTO_PIE = 92;

/** Recorta un texto a una sola línea para que no invada el botón del PDF. */
function unaLinea(doc, texto, ancho) {
    const lineas = doc.splitTextToSize(String(texto || ''), ancho);
    return lineas.length > 1 ? `${lineas[0]}…` : lineas[0] || '';
}

/**
 * Cabecera con título, marca y botón de la web.
 *
 * @param {object} doc
 * @param {string} titulo      Título del informe ("Reporte del Hogar").
 * @param {string} subtitulo   Línea secundaria (DNI, nº de líneas...).
 * @returns {number} Y donde debe continuar el contenido.
 */
export function cabeceraPromocional(doc, titulo, subtitulo) {
    const W = doc.internal.pageSize.getWidth();
    const M = 44;

    // Fondo oscuro uniforme (jsPDF no soporta degradados nativos).
    doc.setFillColor(...TINTA);
    doc.rect(0, 0, W, ALTO_CABECERA, 'F');

    // Franja ámbar superior: color de marca sin tapar el texto
    doc.setFillColor(...AMBAR);
    doc.rect(0, 0, W, 4, 'F');

    // Sello de marca
    doc.setFillColor(...AMBAR);
    doc.roundedRect(M, 22, 26, 26, 7, 7, 'F');
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(10);
    doc.setTextColor(...TINTA);
    doc.text('BD', M + 13, 39, { align: 'center' });

    doc.setTextColor(...BLANCO);
    doc.setFontSize(11);
    doc.text('BOT DNI', M + 36, 33);
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(6.4);
    doc.setTextColor(251, 191, 36);
    doc.text('CONSULTAS E INFORMES', M + 36, 44);

    // Título y subtítulo (recortados para no chocar con el botón)
    const anchoTexto = W - M * 2 - 196;
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(16);
    doc.setTextColor(...BLANCO);
    doc.text(unaLinea(doc, titulo, anchoTexto), M, 78);

    if (subtitulo) {
        doc.setFont('helvetica', 'normal');
        doc.setFontSize(8.4);
        doc.setTextColor(...GRIS_CLARO);
        doc.text(unaLinea(doc, subtitulo, anchoTexto), M, 94);
    }

    // ── Botón de la web, arriba a la derecha: lo primero que se ve ──
    const ctaW = 168;
    const ctaX = W - M - ctaW;
    doc.setFillColor(...AZUL);
    doc.roundedRect(ctaX, 24, ctaW, 42, 8, 8, 'F');

    doc.setFont('helvetica', 'normal');
    doc.setFontSize(6);
    doc.setTextColor(205, 228, 255);
    doc.text('MÁS CONSULTAS EN', ctaX + 13, 39);

    doc.setFont('helvetica', 'bold');
    doc.setFontSize(10.5);
    doc.setTextColor(...BLANCO);
    doc.text(WEB_URL, ctaX + 13, 54);

    // Pequeña flecha dentro del botón
    doc.setFontSize(12);
    doc.text('»', ctaX + ctaW - 13, 54, { align: 'center' });

    return ALTO_CABECERA + 24;
}

/**
 * Banda de pie con marca, servicios y botón de la web.
 *
 * Se dibuja encima de la zona reservada: el contenido nunca debe llegar aquí.
 *
 * @param {object} doc
 * @param {object} opts
 * @param {string} opts.nota  Texto gris a la izquierda del pie.
 */
export function piePromocional(doc, { nota } = {}) {
    const W = doc.internal.pageSize.getWidth();
    const H = doc.internal.pageSize.getHeight();
    const M = 44;
    const top = H - ALTO_PIE;

    // Fondo claro y línea ámbar superior
    doc.setFillColor(...FONDO_PIE);
    doc.rect(0, top, W, ALTO_PIE, 'F');
    doc.setFillColor(...AMBAR);
    doc.rect(0, top, W, 2, 'F');

    // Sello de marca
    doc.setFillColor(...TINTA);
    doc.roundedRect(M, top + 14, 20, 20, 5, 5, 'F');
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(7.5);
    doc.setTextColor(...AMBAR);
    doc.text('BD', M + 10, top + 27, { align: 'center' });

    doc.setTextColor(...TINTA);
    doc.setFontSize(9);
    doc.text('BOT DNI', M + 28, top + 22);

    doc.setFont('helvetica', 'normal');
    doc.setFontSize(6.4);
    doc.setTextColor(...GRIS);
    doc.text('DNI · Teléfonos · Denuncias · Familiares · Vehículos · Estudios', M + 28, top + 33);

    // Botón azul a la derecha
    const ctaW = 186;
    const ctaX = W - M - ctaW;
    doc.setFillColor(...AZUL);
    doc.roundedRect(ctaX, top + 12, ctaW, 30, 6, 6, 'F');

    doc.setFont('helvetica', 'normal');
    doc.setFontSize(6);
    doc.setTextColor(205, 228, 255);
    doc.text('CONSULTA MÁS INFORMES EN', ctaX + 12, top + 22);

    doc.setFont('helvetica', 'bold');
    doc.setFontSize(9.5);
    doc.setTextColor(...BLANCO);
    doc.text(WEB_URL, ctaX + 12, top + 34);

    doc.setFontSize(11);
    doc.text('»', ctaX + ctaW - 12, top + 34, { align: 'center' });

    // Línea inferior con paginación
    doc.setDrawColor(...BORDE);
    doc.line(M, H - 24, W - M, H - 24);
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(6.4);
    doc.setTextColor(...GRIS);
    doc.text(nota || 'Bot DNI · Documento informativo', M, H - 13);
    doc.text(WEB_URL_TEXTO, W - M, H - 13, { align: 'right' });
}

/**
 * Pie compacto (una línea) para documentos con poco espacio.
 * Devuelve la Y siguiente.
 */
export function pieCompacto(doc, { y } = {}) {
    const W = doc.internal.pageSize.getWidth();
    const H = doc.internal.pageSize.getHeight();
    const M = 44;
    const base = y ?? H - 34;

    doc.setFont('helvetica', 'bold');
    doc.setFontSize(7.5);
    doc.setTextColor(...GRIS);
    doc.text('Bot DNI', M, base);
    doc.setTextColor(...AZUL);
    doc.text(WEB_URL, W - M, base, { align: 'right' });
    return base + 12;
}
