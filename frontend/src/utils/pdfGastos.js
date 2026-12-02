/**
 * PDFs de la pestaña Gastos generados en el navegador.
 *
 * /consu llega como PDF de SUNAT y /trabajos como .txt; la web ya tiene los
 * datos estructurados (backend/telegram/gastos_parser.py), así que aquí solo
 * se maquetan con la cabecera y el pie promocional de utils/pdfMarca.
 */

import { cabeceraPromocional, piePromocional, ALTO_PIE } from './pdfMarca';

const TINTA = [15, 23, 42];
const GRIS = [100, 116, 139];
const AMBAR = [245, 158, 11];
const BORDE = [226, 232, 240];
const FONDO = [248, 250, 252];
const VERDE = [4, 120, 87];
const M = 44;

const soles = (valor) => {
    const numero = Number(valor) || 0;
    return `S/ ${numero.toLocaleString('es-PE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};

const limpio = (valor, respaldo = '') => {
    const texto = String(valor ?? '').replace(/\s+/g, ' ').trim();
    return texto || respaldo;
};

const fechaCorta = (fecha) => {
    const partes = String(fecha || '').split('/');
    return partes.length === 3 ? `${partes[0]}/${partes[1]}/${partes[2].slice(-2)}` : limpio(fecha, '—');
};

/**
 * Banda compacta que se repite al cambiar de página, para que las tablas
 * largas no empiecen en un folio en blanco sin contexto.
 */
function bandaPagina(doc, titulo, detalle) {
    const W = doc.internal.pageSize.getWidth();
    doc.setFillColor(...TINTA);
    doc.rect(0, 0, W, 3, 'F');
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(8.4);
    doc.setTextColor(...TINTA);
    doc.text(titulo, M, 40);
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(6.6);
    doc.setTextColor(...GRIS);
    doc.text(detalle, M, 51);
    doc.setDrawColor(...BORDE);
    doc.line(M, 60, W - M, 60);
    return 76;
}

/** Pies promocionales con la paginación real (se dibujan al final). */
function cerrarPies(doc, nota) {
    const total = doc.getNumberOfPages();
    for (let pagina = 1; pagina <= total; pagina += 1) {
        doc.setPage(pagina);
        piePromocional(doc, { nota: `${nota} · Pág. ${pagina}/${total}` });
    }
}

/**
 * Consumos SUNAT de una persona (/consu).
 *
 * @param {object} datos
 * @param {string} datos.dni        DNI consultado.
 * @param {object} datos.compras    { titular, resumen, emisores, comprobantes }.
 */
export async function pdfConsumosSunat({ dni, compras }) {
    const { jsPDF } = await import('jspdf');
    const doc = new jsPDF({ unit: 'pt', format: 'a4' });
    const W = doc.internal.pageSize.getWidth();
    const H = doc.internal.pageSize.getHeight();
    const contenidoW = W - M * 2;
    const titular = compras?.titular || {};
    const resumen = compras?.resumen || {};
    const comprobantes = compras?.comprobantes || [];
    const emisores = compras?.emisores || [];
    const nombre = limpio(titular.razon_social || titular.nombre, 'Titular no registrado');
    const limite = H - ALTO_PIE - 26;

    let y = cabeceraPromocional(
        doc,
        'Consumos SUNAT',
        `DNI ${dni} · ${comprobantes.length} ${comprobantes.length === 1 ? 'comprobante' : 'comprobantes'}`,
    );

    // ── Titular ──
    doc.setFillColor(...FONDO);
    doc.roundedRect(M, y, contenidoW, 62, 6, 6, 'F');
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(6.6);
    doc.setTextColor(...GRIS);
    doc.text('CONTRIBUYENTE', M + 14, y + 17);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(12);
    doc.setTextColor(...TINTA);
    doc.text(doc.splitTextToSize(nombre, contenidoW - 28)[0], M + 14, y + 34);
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(7.4);
    doc.setTextColor(...GRIS);
    const ubicacion = [titular.distrito, titular.provincia, titular.departamento].filter(Boolean).join(' · ');
    doc.text(
        doc.splitTextToSize(`DNI ${limpio(titular.dni, dni)}  ·  RUC ${limpio(titular.ruc, 'No registra')}  ·  ${ubicacion || 'Sin ubicación'}`, contenidoW - 28)[0],
        M + 14,
        y + 50,
    );
    y += 78;

    // ── Indicadores ──
    const cajas = [
        ['TOTAL CONSUMOS', soles(resumen.total_consumos)],
        ['COMPROBANTES', String(comprobantes.length)],
        ['PROMEDIO', soles(resumen.promedio)],
        ['MONTO MÁXIMO', soles(resumen.monto_maximo)],
        ['MONTO MÍNIMO', soles(resumen.monto_minimo)],
        ['MESES ACTIVOS', String(Number(resumen.meses_activos) || 0)],
    ];
    const cajaW = (contenidoW - 20) / 3;
    cajas.forEach(([etiqueta, valor], i) => {
        const col = i % 3;
        const fila = Math.floor(i / 3);
        const x = M + col * (cajaW + 10);
        const top = y + fila * 54;
        doc.setFillColor(...FONDO);
        doc.roundedRect(x, top, cajaW, 46, 5, 5, 'F');
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(6.2);
        doc.setTextColor(...GRIS);
        doc.text(etiqueta, x + 11, top + 17);
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(11.5);
        doc.setTextColor(...TINTA);
        doc.text(valor, x + 11, top + 34);
    });
    y += 2 * 54 + 6;

    // ── Top emisores ──
    if (emisores.length) {
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(8.6);
        doc.setTextColor(...TINTA);
        doc.text('TOP EMISORES POR MONTO', M, y);
        y += 16;
        emisores.slice(0, 8).forEach((emisor) => {
            if (y > limite - 20) return;
            doc.setFont('helvetica', 'normal');
            doc.setFontSize(7.8);
            doc.setTextColor(...TINTA);
            doc.text(doc.splitTextToSize(limpio(emisor.nombre), contenidoW - 190)[0], M, y);
            doc.setFont('helvetica', 'bold');
            doc.setFontSize(7.8);
            doc.text(soles(emisor.monto), W - M - 62, y, { align: 'right' });
            doc.setFont('helvetica', 'normal');
            doc.setFontSize(7);
            doc.setTextColor(...GRIS);
            doc.text(`${emisor.porcentaje}%`, W - M - 6, y, { align: 'right' });
            doc.setDrawColor(241, 245, 249);
            doc.line(M, y + 4, W - M, y + 4);
            y += 14;
        });
        y += 8;
    }

    // ── Detalle de comprobantes ──
    const columnas = [
        { titulo: 'FECHA', x: M, derecha: false },
        { titulo: 'RAZÓN SOCIAL', x: M + 56, ancho: contenidoW - 56 - 170 },
        { titulo: 'CATEGORÍA', x: W - M - 170, ancho: 104, derecha: false },
        { titulo: 'MONTO', x: W - M, ancho: 66, derecha: true },
    ];

    const dibujarCabecera = () => {
        doc.setFillColor(...FONDO);
        doc.rect(M, y, contenidoW, 18, 'F');
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(6.4);
        doc.setTextColor(...GRIS);
        columnas.forEach((col) => {
            doc.text(col.titulo, col.x, y + 12, col.derecha ? { align: 'right' } : undefined);
        });
        y += 18;
    };

    doc.setFont('helvetica', 'bold');
    doc.setFontSize(8.6);
    doc.setTextColor(...TINTA);
    doc.text(`DETALLE DE COMPROBANTES (${comprobantes.length})`, M, y);
    y += 12;
    dibujarCabecera();

    comprobantes.forEach((item, i) => {
        if (y > limite) {
            doc.addPage();
            y = bandaPagina(doc, 'Consumos SUNAT', `DNI ${dni} · detalle de comprobantes`);
            dibujarCabecera();
        }
        if (i % 2 === 1) {
            doc.setFillColor(252, 253, 254);
            doc.rect(M, y, contenidoW, 17, 'F');
        }
        doc.setFont('helvetica', 'normal');
        doc.setFontSize(7.4);
        doc.setTextColor(...TINTA);
        doc.text(fechaCorta(item.fecha), columnas[0].x, y + 11.5);
        doc.text(doc.splitTextToSize(limpio(item.razon_social, '—'), columnas[1].ancho)[0], columnas[1].x, y + 11.5);
        doc.setFontSize(6.8);
        doc.setTextColor(...GRIS);
        doc.text(doc.splitTextToSize(limpio(item.categoria, 'Otros'), columnas[2].ancho)[0], columnas[2].x, y + 11.5);
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(7.6);
        doc.setTextColor(...TINTA);
        doc.text(soles(item.monto), columnas[3].x, y + 11.5, { align: 'right' });
        y += 17;
    });

    if (!comprobantes.length) {
        doc.setFont('helvetica', 'normal');
        doc.setFontSize(8);
        doc.setTextColor(...GRIS);
        doc.text('El reporte no incluyó el detalle de comprobantes.', M, y + 14);
    } else {
        // Cierre con el total verificado, para que la última página no quede
        // como una tabla huérfana sin resumen.
        y += 10;
        if (y > limite - 36) {
            doc.addPage();
            y = bandaPagina(doc, 'Consumos SUNAT', `DNI ${dni} · resumen del detalle`);
        }
        doc.setFillColor(...FONDO);
        doc.roundedRect(M, y, contenidoW, 34, 5, 5, 'F');
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(6.6);
        doc.setTextColor(...GRIS);
        doc.text(`TOTAL DE LOS ${comprobantes.length} COMPROBANTES`, M + 12, y + 15);
        doc.text(`PROMEDIO ${soles(resumen.promedio)}`, M + 12, y + 26);
        doc.setFontSize(13);
        doc.setTextColor(...TINTA);
        doc.text(soles(resumen.total_consumos || resumen.suma_detalle), W - M - 12, y + 23, { align: 'right' });
    }

    cerrarPies(doc, `SUNAT · DNI ${dni}`);
    doc.save(`consumos_sunat_${dni}.pdf`);
}

/**
 * Historial laboral (/trabajos): resumen + todos los registros, del más
 * reciente al más antiguo.
 *
 * @param {object} datos
 * @param {string} datos.dni        DNI consultado.
 * @param {object} datos.historial  { titular, resumen, trabajos }.
 */
export async function pdfHistorialLaboral({ dni, historial }) {
    const { jsPDF } = await import('jspdf');
    const doc = new jsPDF({ unit: 'pt', format: 'a4' });
    const W = doc.internal.pageSize.getWidth();
    const H = doc.internal.pageSize.getHeight();
    const contenidoW = W - M * 2;
    const titular = historial?.titular || {};
    const resumen = historial?.resumen || {};
    const trabajos = historial?.trabajos || [];
    const nombre = limpio(titular.nombre, 'Titular no registrado');
    const limite = H - ALTO_PIE - 26;

    let y = cabeceraPromocional(
        doc,
        'Historial Laboral',
        `DNI ${dni} · ${trabajos.length} ${trabajos.length === 1 ? 'registro' : 'registros'}`,
    );

    // ── Titular ──
    doc.setFillColor(...FONDO);
    doc.roundedRect(M, y, contenidoW, 50, 6, 6, 'F');
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(6.6);
    doc.setTextColor(...GRIS);
    doc.text('TRABAJADOR', M + 14, y + 17);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(12);
    doc.setTextColor(...TINTA);
    doc.text(doc.splitTextToSize(nombre, contenidoW - 220)[0], M + 14, y + 35);
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(7.4);
    doc.setTextColor(...GRIS);
    const rango = resumen.desde && resumen.hasta ? `${resumen.desde} — ${resumen.hasta}` : 'Sin periodo';
    doc.text(`DNI ${limpio(titular.dni, dni)}  ·  ${rango}`, W - M - 14, y + 35, { align: 'right' });
    y += 66;

    // ── Resumen ──
    const cajas = [
        ['MESES APORTADOS', String(resumen.total_meses ?? trabajos.length)],
        ['TRABAJOS', String(resumen.total_trabajos ?? trabajos.length)],
        ['EMPRESAS', String(resumen.empresas ?? 0)],
        ['ACTIVOS', String(resumen.activos ?? 0)],
    ];
    const cajaW = (contenidoW - 30) / 4;
    cajas.forEach(([etiqueta, valor], i) => {
        const x = M + i * (cajaW + 10);
        doc.setFillColor(...FONDO);
        doc.roundedRect(x, y, cajaW, 42, 5, 5, 'F');
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(6);
        doc.setTextColor(...GRIS);
        doc.text(etiqueta, x + 10, y + 16);
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(11);
        doc.setTextColor(...(i === 3 ? VERDE : TINTA));
        doc.text(valor, x + 10, y + 32);
    });
    y += 58;

    // ── Tabla de registros ──
    const columnas = [
        { titulo: 'PERIODO', x: M, ancho: 50 },
        { titulo: 'RUC', x: M + 56, ancho: 78 },
        { titulo: 'ESTADO', x: M + 138, ancho: 76 },
        { titulo: 'PLAN', x: M + 218, ancho: contenidoW - 218 - 152 },
        { titulo: 'FUENTE', x: M + 364, ancho: 68 },
        { titulo: 'CÓD. SEGURO', x: W - M, ancho: 74, derecha: true },
    ];

    const dibujarCabecera = () => {
        doc.setFillColor(...FONDO);
        doc.rect(M, y, contenidoW, 18, 'F');
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(6.2);
        doc.setTextColor(...GRIS);
        columnas.forEach((col) => {
            doc.text(col.titulo, col.x, y + 12, col.derecha ? { align: 'right' } : undefined);
        });
        y += 18;
    };

    doc.setFont('helvetica', 'bold');
    doc.setFontSize(8.6);
    doc.setTextColor(...TINTA);
    doc.text(`REGISTROS (${trabajos.length})`, M, y);
    y += 12;
    dibujarCabecera();

    trabajos.forEach((item, i) => {
        if (y > limite) {
            doc.addPage();
            y = bandaPagina(doc, 'Historial Laboral', `DNI ${dni} · registros`);
            dibujarCabecera();
        }
        if (i % 2 === 1) {
            doc.setFillColor(252, 253, 254);
            doc.rect(M, y, contenidoW, 14, 'F');
        }
        const activo = String(item.estado || '').toUpperCase().startsWith('ACTIVO');
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(7);
        doc.setTextColor(...TINTA);
        doc.text(limpio(item.periodo, '—'), columnas[0].x, y + 10);
        doc.setFont('helvetica', 'normal');
        doc.text(limpio(item.ruc, '—'), columnas[1].x, y + 10);
        doc.setTextColor(...(activo ? VERDE : GRIS));
        doc.text(String(limpio(item.estado, '—')).replace(/\s*\(.*\)$/, ''), columnas[2].x, y + 10);
        doc.setTextColor(...TINTA);
        doc.text(doc.splitTextToSize(limpio(item.plan, '—'), columnas[3].ancho)[0], columnas[3].x, y + 10);
        doc.setTextColor(...GRIS);
        doc.text(limpio(item.fuente, '—'), columnas[4].x, y + 10);
        doc.text(limpio(item.cod_seguro, '—'), columnas[5].x, y + 10, { align: 'right' });
        y += 14;
    });

    if (!trabajos.length) {
        doc.setFont('helvetica', 'normal');
        doc.setFontSize(8);
        doc.setTextColor(...GRIS);
        doc.text('El reporte no incluyó registros laborales.', M, y + 14);
    } else {
        // Cierre del informe: totales a la vista y periodo cubierto.
        y += 10;
        if (y > limite - 36) {
            doc.addPage();
            y = bandaPagina(doc, 'Historial Laboral', `DNI ${dni} · cierre`);
        }
        doc.setFillColor(...FONDO);
        doc.roundedRect(M, y, contenidoW, 34, 5, 5, 'F');
        doc.setFont('helvetica', 'bold');
        doc.setFontSize(6.6);
        doc.setTextColor(...GRIS);
        doc.text(`TOTAL DE REGISTROS · ${resumen.total_meses ?? trabajos.length} MESES APORTADOS`, M + 12, y + 15);
        doc.text(`PERIODO ${rango} · ${resumen.empresas ?? 0} EMPRESAS`, M + 12, y + 26);
        doc.setFontSize(13);
        doc.setTextColor(...TINTA);
        doc.text(String(trabajos.length), W - M - 12, y + 23, { align: 'right' });
    }

    cerrarPies(doc, `Historial laboral · DNI ${dni}`);
    doc.save(`historial_laboral_${dni}.pdf`);
}
