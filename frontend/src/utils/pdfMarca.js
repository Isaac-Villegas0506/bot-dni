/**
 * Marca y publicidad para los PDFs que genera la web.
 *
 * IMPORTANTE: esto se aplica SOLO a los PDFs que crea el frontend con jsPDF.
 * Los PDFs que entrega el bot (@Bitxdatabot) se descargan tal cual y no se
 * tocan: modificar su contenido rompería plantillas oficiales.
 *
 * Cada informe lleva dos bandas de marca:
 *   · Cabecera: título del informe + la web en un badge destacado.
 *   · Pie: banda azul a todo el ancho con la web en grande.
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

/** Alto de la banda de cabecera. */
export const ALTO_CABECERA = 96;

/** Alto de la banda de pie (incluye la línea de paginación). */
export const ALTO_PIE = 78;

/**
 * Cabecera con título y la web destacada.
 *
 * @param {object} doc
 * @param {string} titulo      Título del informe ("Reporte del Hogar").
 * @param {string} subtitulo   Línea secundaria (DNI, nº de líneas...).
 * @returns {number} Y donde debe continuar el contenido.
 */
export function cabeceraPromocional(doc, titulo, subtitulo) {
    const W = doc.internal.pageSize.getWidth();
    const M = 44;

    // Fondo oscuro
    doc.setFillColor(...TINTA);
    doc.rect(0, 0, W, ALTO_CABECERA, 'F');

    // Franja ámbar superior: da color de marca sin tapar el texto
    doc.setFillColor(...AMBAR);
    doc.rect(0, 0, W, 3, 'F');

    // Marca
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(8);
    doc.setTextColor(...AMBAR);
    doc.text('BOT DNI', M, 26);

    // Título
    doc.setTextColor(...BLANCO);
    doc.setFontSize(17);
    doc.text(titulo, M, 50);

    // Subtítulo
    if (subtitulo) {
        doc.setFont('helvetica', 'normal');
        doc.setFontSize(8.5);
        doc.setTextColor(...GRIS_CLARO);
        doc.text(subtitulo, M, 66);
    }

    // ── Badge de la web, arriba a la derecha: lo primero que se ve ──
    const badgeW = 132;
    const badgeX = W - M - badgeW;
    doc.setFillColor(...AZUL);
    doc.roundedRect(badgeX, 18, badgeW, 30, 5, 5, 'F');

    doc.setFont('helvetica', 'normal');
    doc.setFontSize(6);
    doc.setTextColor(200, 225, 255);
    doc.text('CONSULTA EN', badgeX + badgeW / 2, 29, { align: 'center' });

    doc.setFont('helvetica', 'bold');
    doc.setFontSize(10);
    doc.setTextColor(...BLANCO);
    doc.text(WEB_URL, badgeX + badgeW / 2, 41, { align: 'center' });

    return ALTO_CABECERA + 22;
}

/**
 * Banda de pie a todo el ancho con la web en grande.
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

    // Banda azul
    doc.setFillColor(...AZUL);
    doc.rect(0, top, W, 34, 'F');

    // "Consulta más en" + la web, en blanco y grande
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(7);
    doc.setTextColor(205, 228, 255);
    doc.text('Consulta más informes en', M, top + 13);

    doc.setFont('helvetica', 'bold');
    doc.setFontSize(14);
    doc.setTextColor(...BLANCO);
    doc.text(WEB_URL, M, top + 27);

    // Recordatorio de qué hace el sitio, a la derecha
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(7);
    doc.setTextColor(205, 228, 255);
    doc.text('DNI · Teléfonos · Denuncias', W - M, top + 14, { align: 'right' });
    doc.text('Familiares · Vehículos · Medidas', W - M, top + 24, { align: 'right' });

    // Línea inferior con paginación
    doc.setFontSize(6.5);
    doc.setTextColor(...GRIS);
    doc.text(nota || 'Bot DNI · Documento informativo', M, H - 18);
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
