/**
 * PDF de grados y títulos SUNEDU generado en el navegador.
 *
 * SUNEDU responde solo con texto, así que el informe se compone con jsPDF
 * usando la misma cabecera y el mismo pie promocional que el resto de
 * informes de la web (utils/pdfMarca).
 */

import { cabeceraPromocional, piePromocional, ALTO_PIE } from './pdfMarca';

const TINTA = [15, 23, 42];
const GRIS = [100, 116, 139];
const AZUL = [0, 113, 227];
const AMBAR = [245, 158, 11];
const BORDE = [226, 232, 240];
const FONDO = [248, 250, 252];
const M = 44;

/** Etiqueta + valor de cada título. Se omiten los vacíos y los 'N/A'. */
function filasTitulo(item) {
    const limpio = (valor) => {
        const texto = String(valor ?? '').trim();
        return texto && texto.toUpperCase() !== 'N/A' ? texto : null;
    };
    return [
        ['Universidad', limpio(item.universidad)],
        ['Carrera', limpio(item.carrera)],
        ['Facultad', limpio(item.facultad)],
        ['Especialidad', limpio(item.especialidad)],
        ['Tipo de obtención', limpio(item.tipo_obtencion)],
        ['Fecha de diploma', limpio(item.fecha_diploma)],
        ['N° de diploma', limpio(item.n_diploma)],
        ['Resolución', limpio(item.resolucion)],
    ].filter(([, valor]) => valor);
}

/**
 * Genera y descarga el PDF con todos los grados y títulos del DNI.
 *
 * @param {object} datos
 * @param {string} datos.dni      DNI consultado.
 * @param {string} datos.titular  Nombre del titular (si el bot lo devolvió).
 * @param {Array}  datos.items    Registros de SUNEDU.
 */
export async function pdfTitulosSunedu({ dni, titular, items = [] }) {
    const { jsPDF } = await import('jspdf');
    const doc = new jsPDF({ unit: 'pt', format: 'a4' });
    const W = doc.internal.pageSize.getWidth();
    const H = doc.internal.pageSize.getHeight();
    const anchoTarjeta = W - M * 2;

    let y = cabeceraPromocional(
        doc,
        'Grados y Títulos SUNEDU',
        `DNI ${dni} · ${items.length} ${items.length === 1 ? 'registro' : 'registros'}`,
    );

    // ── Titular ──
    doc.setFillColor(...FONDO);
    doc.roundedRect(M, y, anchoTarjeta, 54, 6, 6, 'F');
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(6.6);
    doc.setTextColor(...GRIS);
    doc.text('TITULAR', M + 14, y + 18);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(12);
    doc.setTextColor(...TINTA);
    doc.text(doc.splitTextToSize(titular || 'No especificado', anchoTarjeta - 150)[0], M + 14, y + 37);
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(6.6);
    doc.setTextColor(...GRIS);
    doc.text('REGISTROS', W - M - 14, y + 18, { align: 'right' });
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(14);
    doc.setTextColor(...AZUL);
    doc.text(String(items.length), W - M - 14, y + 37, { align: 'right' });
    y += 72;

    // ── Títulos / grados ──
    const valorAncho = anchoTarjeta - 24 - 96;
    items.forEach((item, indice) => {
        const filas = filasTitulo(item);
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(8.6);
        const alturas = filas.map(([, valor]) => Math.max(12, doc.splitTextToSize(String(valor), valorAncho).length * 11.5));

        const tituloAncho = anchoTarjeta - 24 - 26;
        const grado = String(item.grado_titulo || item.carrera || 'Grado / título no registrado');
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(10);
        const lineasGrado = doc.splitTextToSize(grado, tituloAncho).slice(0, 3);
        doc.setFont('helvetica', 'normal');
        doc.setFontSize(7.6);
        const lineasUni = item.universidad ? doc.splitTextToSize(String(item.universidad), tituloAncho).slice(0, 1) : [];

        const altoCabecera = 18 + lineasGrado.length * 12.5 + lineasUni.length * 10.5;
        const alto = altoCabecera + alturas.reduce((total, valor) => total + valor + 6, 0) + 14;

        if (y + alto > H - ALTO_PIE - 16) {
            doc.addPage();
            y = 56;
        }

        doc.setDrawColor(...BORDE);
        doc.roundedRect(M, y, anchoTarjeta, alto, 6, 6, 'S');

        // Número del registro
        doc.setFillColor(...AMBAR);
        doc.roundedRect(M + 12, y + 12, 18, 18, 4, 4, 'F');
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(8.5);
        doc.setTextColor(255, 255, 255);
        doc.text(String(item.numero || indice + 1), M + 21, y + 25, { align: 'center' });

        // Grado / título y universidad
        let ty = y + 12;
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(10);
        doc.setTextColor(...TINTA);
        lineasGrado.forEach((linea) => {
            ty += 12.5;
            doc.text(linea, M + 38, ty);
        });
        doc.setFont('helvetica', 'normal');
        doc.setFontSize(7.6);
        doc.setTextColor(...GRIS);
        lineasUni.forEach((linea) => {
            ty += 10.5;
            doc.text(linea, M + 38, ty);
        });

        // Filas etiqueta / valor
        let fy = y + altoCabecera + 12;
        filas.forEach(([etiqueta, valor], i) => {
            doc.setFont('helvetica', 'normal');
            doc.setFontSize(6.6);
            doc.setTextColor(...GRIS);
            doc.text(String(etiqueta).toUpperCase(), M + 12, fy);

            doc.setFont('helvetica', 'bold');
            doc.setFontSize(8.6);
            doc.setTextColor(...TINTA);
            doc.text(doc.splitTextToSize(String(valor), valorAncho), M + 12 + 96, fy);
            fy += alturas[i] + 6;
        });

        y += alto + 12;
    });

    if (!items.length) {
        doc.setFillColor(...FONDO);
        doc.roundedRect(M, y, anchoTarjeta, 46, 6, 6, 'F');
        doc.setFont('helvetica', 'normal');
        doc.setFontSize(9);
        doc.setTextColor(...GRIS);
        doc.text('SUNEDU no devolvió grados ni títulos para este DNI.', M + 14, y + 27);
    }

    // ── Pie en todas las páginas ──
    const paginas = doc.internal.getNumberOfPages();
    const fecha = new Date().toLocaleDateString('es-PE', { timeZone: 'America/Lima' });
    for (let p = 1; p <= paginas; p += 1) {
        doc.setPage(p);
        piePromocional(doc, { nota: `SUNEDU · ${fecha} · Pág. ${p}/${paginas}` });
    }

    doc.save(`titulos_sunedu_${dni}.pdf`);
}
