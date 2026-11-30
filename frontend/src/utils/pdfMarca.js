/**
 * Pie promocional para los PDFs que genera la web.
 *
 * IMPORTANTE: esto se aplica SOLO a los PDFs que crea el frontend con jsPDF.
 * Los PDFs que entrega el bot (@Bitxdatabot) se descargan tal cual y no se
 * tocan: modificar su contenido rompería plantillas oficiales.
 *
 * Se usa una función en vez de repetir el bloque en cada generador para que el
 * enlace y el diseño sean idénticos en todos los informes.
 */

/** Web pública que se anuncia en el pie de los PDFs. */
export const WEB_URL = 'www.infodni.online';

/** Alias sin www, por si se cambia el dominio principal. */
export const WEB_URL_CORTA = 'infodni.online';

/**
 * Dibuja el bloque de marca + enlace al pie de la página actual.
 *
 * @param {object} doc   Instancia de jsPDF
 * @param {object} opts
 * @param {number} opts.y        Y donde empieza el pie (por defecto, al final)
 * @param {boolean} opts.linea   Dibujar la línea separadora (por defecto sí)
 */
export function piePromocional(doc, { y, linea = true } = {}) {
    const W = doc.internal.pageSize.getWidth();
    const H = doc.internal.pageSize.getHeight();
    const M = 44;
    const base = y ?? H - 50;

    if (linea) {
        doc.setDrawColor(226, 232, 240);
        doc.setLineWidth(0.5);
        doc.line(M, base, W - M, base);
    }

    // Marca
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(8);
    doc.setTextColor(15, 23, 42);
    doc.text('Bot DNI', M, base + 14);

    doc.setFont('helvetica', 'normal');
    doc.setFontSize(7);
    doc.setTextColor(100, 116, 139);
    doc.text('Consultas de datos del Perú', M, base + 24);

    // Enlace, alineado a la derecha
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(8);
    doc.setTextColor(0, 113, 227);
    doc.text(WEB_URL, W - M, base + 14, { align: 'right' });

    doc.setFont('helvetica', 'normal');
    doc.setFontSize(7);
    doc.setTextColor(148, 163, 184);
    doc.text('Consulta desde tu navegador', W - M, base + 24, { align: 'right' });

    return base + 30;
}

/**
 * Pie de una sola línea, para documentos con poco espacio.
 * Devuelve la Y siguiente.
 */
export function pieCompacto(doc, { y } = {}) {
    const W = doc.internal.pageSize.getWidth();
    const H = doc.internal.pageSize.getHeight();
    const M = 44;
    const base = y ?? H - 34;

    doc.setFont('helvetica', 'bold');
    doc.setFontSize(7.5);
    doc.setTextColor(100, 116, 139);
    doc.text('Bot DNI', M, base);
    doc.setTextColor(0, 113, 227);
    doc.text(WEB_URL, W - M, base, { align: 'right' });
    return base + 12;
}

/**
 * Espacio que ocupa el pie, para reservarlo al paginar contenido y que no se
 * solape con la última fila.
 */
export const ALTO_PIE = 62;
