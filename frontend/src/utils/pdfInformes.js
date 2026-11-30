/**
 * Generación de PDFs de consulta en el navegador.
 *
 * jsPDF se importa de forma dinámica: así no entra en el bundle inicial y solo
 * se descarga cuando el usuario pulsa "Descargar PDF".
 *
 * Todos los documentos comparten la misma cabecera y pie para que se vean como
 * parte de la misma app.
 */

import { piePromocional, ALTO_PIE } from './pdfMarca';

const TINTA = [15, 23, 42];
const GRIS = [100, 116, 139];
const GRIS_CLARO = [148, 163, 184];
const AZUL = [0, 113, 227];
const FONDO = [248, 250, 252];

const M = 44; // margen

/** Carga jsPDF bajo demanda. */
async function cargar() {
    const { jsPDF } = await import('jspdf');
    return jsPDF;
}

/** Cabecera oscura con título y subtítulo. Devuelve la Y donde continuar. */
function cabecera(doc, titulo, subtitulo) {
    const W = doc.internal.pageSize.getWidth();
    doc.setFillColor(...TINTA);
    doc.rect(0, 0, W, 88, 'F');

    doc.setTextColor(245, 158, 11);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(9);
    doc.text('BOT DNI', M, 32);

    doc.setTextColor(255, 255, 255);
    doc.setFontSize(17);
    doc.text(titulo, M, 56);

    if (subtitulo) {
        doc.setFont('helvetica', 'normal');
        doc.setFontSize(9);
        doc.setTextColor(...GRIS_CLARO);
        doc.text(subtitulo, M, 72);
    }
    return 108;
}

/**
 * Pie de todas las páginas: marca, enlace a la web y paginación.
 *
 * Sustituye al pie antiguo, que solo llevaba la fecha. Ahora cada PDF que
 * genera la web invita a visitar el sitio.
 */
function pie(doc) {
    const W = doc.internal.pageSize.getWidth();
    const H = doc.internal.pageSize.getHeight();
    const total = doc.internal.getNumberOfPages();
    const fecha = new Date().toLocaleDateString('es-PE', { timeZone: 'America/Lima' });

    for (let p = 1; p <= total; p += 1) {
        doc.setPage(p);

        // Bloque de marca + enlace
        piePromocional(doc, { y: H - 52, linea: true });

        // Paginación y fecha, debajo del bloque
        doc.setFont('helvetica', 'normal');
        doc.setFontSize(6.5);
        doc.setTextColor(...GRIS_CLARO);
        doc.text(`Documento informativo · ${fecha} · Pág. ${p}/${total}`, M, H - 16);
    }
}

/** Salta de página si no cabe `alto` a partir de `y`. */
function asegurar(doc, y, alto) {
    const H = doc.internal.pageSize.getHeight();
    // Se reserva el alto del pie promocional para que el contenido
    // nunca quede debajo del enlace.
    if (y + alto > H - ALTO_PIE - 24) {
        doc.addPage();
        return 52;
    }
    return y;
}

/** Título de sección con barra de color. */
function seccion(doc, y, texto, color = AZUL) {
    y = asegurar(doc, y, 30);
    const W = doc.internal.pageSize.getWidth();
    doc.setFillColor(...color);
    doc.rect(M, y - 8, 3, 13, 'F');
    doc.setTextColor(...TINTA);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(10);
    doc.text(String(texto).toUpperCase(), M + 9, y + 2);
    doc.setDrawColor(226, 232, 240);
    doc.line(M, y + 8, W - M, y + 8);
    return y + 22;
}

/** Par etiqueta/valor en una línea. */
function fila(doc, y, etiqueta, valor) {
    if (valor === null || valor === undefined || valor === '') return y;
    const W = doc.internal.pageSize.getWidth();
    y = asegurar(doc, y, 16);
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(8);
    doc.setTextColor(...GRIS);
    doc.text(String(etiqueta), M, y);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(9);
    doc.setTextColor(...TINTA);
    const lineas = doc.splitTextToSize(String(valor), W - M - 130);
    doc.text(lineas[0], M + 126, y);
    return y + 14;
}

/** Reemplaza caracteres que las fuentes estándar de PDF no soportan. */
function limpiar(texto) {
    return String(texto ?? '')
        .replace(/[áàâä]/g, 'a').replace(/[ÁÀÂÄ]/g, 'A')
        .replace(/[éèêë]/g, 'e').replace(/[ÉÈÊË]/g, 'E')
        .replace(/[íìîï]/g, 'i').replace(/[ÍÌÎÏ]/g, 'I')
        .replace(/[óòôö]/g, 'o').replace(/[ÓÒÔÖ]/g, 'O')
        .replace(/[úùûü]/g, 'u').replace(/[ÚÙÛÜ]/g, 'U')
        .replace(/[ñÑ]/g, (c) => (c === 'ñ' ? 'n' : 'N'))
        .replace(/[^\x20-\x7E]/g, '');
}

/**
 * Reporte del hogar / familiares.
 *
 * Args:
 *   vivienda:    {clasificacion, codigo_hogar, ubicacion, direccion, total_integrantes}
 *   integrantes: [{dni, nombre, fnac, edad, sexo, parentesco}]
 *   familiares:  [{nombres, apellidos, dni, edad, genero, fnac, relacion}] (modo árbol)
 */
export async function pdfHogar({ dni, vivienda, integrantes = [], familiares = [] }) {
    const JsPDF = await cargar();
    const doc = new JsPDF({ unit: 'pt', format: 'a4' });

    let y = cabecera(
        doc,
        'Reporte del Hogar',
        `SISFOH · DNI ${dni} · ${integrantes.length || familiares.length} integrantes`,
    );

    // ── Vivienda ──
    if (vivienda && (vivienda.clasificacion || vivienda.codigo_hogar || vivienda.ubicacion)) {
        y = seccion(doc, y, 'Datos de la vivienda');
        y = fila(doc, y, 'Clasificación', limpiar(vivienda.clasificacion));
        y = fila(doc, y, 'Código de hogar', limpiar(vivienda.codigo_hogar));
        y = fila(doc, y, 'Ubicación', limpiar(vivienda.ubicacion));
        y = fila(doc, y, 'Dirección', limpiar(vivienda.direccion));
        y = fila(doc, y, 'Total integrantes', vivienda.total_integrantes);
        y += 10;
    }

    // ── Integrantes ──
    const personas = integrantes.length
        ? integrantes
        : familiares.map((f) => ({
            dni: f.dni,
            nombre: [f.nombres, f.apellidos].filter(Boolean).join(' '),
            fnac: f.fnac,
            edad: f.edad,
            sexo: f.genero,
            parentesco: f.relacion,
        }));

    if (personas.length) {
        y = seccion(doc, y, `Integrantes (${personas.length})`);
        personas.forEach((p, i) => {
            y = asegurar(doc, y, 54);
            const W = doc.internal.pageSize.getWidth();

            // Bloque con fondo alterno
            if (i % 2 === 0) {
                doc.setFillColor(...FONDO);
                doc.rect(M, y - 11, W - M * 2, 44, 'F');
            }

            doc.setFont('helvetica', 'bold');
            doc.setFontSize(9);
            doc.setTextColor(...TINTA);
            const nombre = limpiar(p.nombre || p.nombres || 'Sin nombre');
            doc.text(doc.splitTextToSize(nombre, W - M * 2 - 90)[0], M + 8, y + 2);

            doc.setFont('helvetica', 'normal');
            doc.setFontSize(7.5);
            doc.setTextColor(...GRIS);
            const detalle = [
                p.dni ? `DNI ${p.dni}` : null,
                p.edad ? `${p.edad} años` : null,
                p.fnac || null,
                p.sexo || null,
                p.parentesco || null,
            ].filter(Boolean).join('  ·  ');
            doc.text(doc.splitTextToSize(limpiar(detalle), W - M * 2 - 90)[0], M + 8, y + 15);

            y += 44;
        });
    }

    pie(doc);
    doc.save(`reporte_hogar_${dni}.pdf`);
}

/**
 * Consulta de telefonía: números de un DNI, titular de una línea o
 * verificador de operadora.
 *
 * Args:
 *   titulo:   "Números de un DNI" | "Titular del número" | "Verificador de operadora"
 *   consulta: el DNI o teléfono consultado
 *   filas:    [{etiqueta, valor}] datos principales
 *   numeros:  [{telefono, operador, periodo, estado}] (solo /fonos)
 */
export async function pdfTelefonia({ titulo, consulta, filas = [], numeros = [] }) {
    const JsPDF = await cargar();
    const doc = new JsPDF({ unit: 'pt', format: 'a4' });
    const W = doc.internal.pageSize.getWidth();

    let y = cabecera(
        doc,
        titulo,
        `${consulta}${numeros.length ? ` · ${numeros.length} línea${numeros.length === 1 ? '' : 's'}` : ''}`,
    );

    // ── Datos ──
    const conDatos = filas.filter((f) => f.valor !== null && f.valor !== undefined && f.valor !== '');
    if (conDatos.length) {
        y = seccion(doc, y, 'Datos de la consulta');
        conDatos.forEach((f) => {
            y = fila(doc, y, limpiar(f.etiqueta), limpiar(f.valor));
        });
        y += 10;
    }

    // ── Números ──
    if (numeros.length) {
        y = seccion(doc, y, `Líneas encontradas (${numeros.length})`);

        numeros.forEach((n, i) => {
            y = asegurar(doc, y, 58);
            if (i % 2 === 0) {
                doc.setFillColor(...FONDO);
                doc.rect(M, y - 11, W - M * 2, 48, 'F');
            }

            // Número en grande
            doc.setFont('helvetica', 'bold');
            doc.setFontSize(12);
            doc.setTextColor(...TINTA);
            doc.text(limpiar(n.telefono || '—'), M + 8, y + 4);

            doc.setFont('helvetica', 'normal');
            doc.setFontSize(7.5);
            doc.setTextColor(...GRIS);
            const detalle = [
                n.operador || null,
                n.periodo || null,
                n.estado || null,
            ].filter(Boolean).join('  ·  ');
            if (detalle) doc.text(limpiar(detalle), M + 8, y + 18);

            y += 48;
        });
    } else if (!conDatos.length) {
        y = asegurar(doc, y, 30);
        doc.setFont('helvetica', 'normal');
        doc.setFontSize(9);
        doc.setTextColor(...GRIS);
        doc.text('Sin datos para mostrar.', M, y);
    }

    pie(doc);
    const limpio = String(consulta || 'consulta').replace(/[^A-Za-z0-9]/g, '');
    doc.save(`telefonia_${limpio}.pdf`);
}
