import { useState } from 'react';
import { motion } from 'framer-motion';
import { piePromocional, ALTO_PIE } from '../utils/pdfMarca';

/**
 * Resultado de la consulta SIDPOL MEDIDAS.
 *
 * Diseño: una "ficha" con cabecera, resumen y medidas numeradas. Cada medida
 * se puede abrir para ver sus agresores. Incluye descarga en PDF generada en
 * el navegador (jsPDF se carga bajo demanda para no engordar el bundle).
 */

const VIOLETA = [124, 58, 237];
const TINTA = [15, 23, 42];
const GRIS = [100, 116, 139];
const ROJO = [220, 38, 38];
const VERDE = [5, 150, 105];

function Dato({ etiqueta, valor, color }) {
    if (!valor) return null;
    return (
        <div className="flex items-baseline gap-1.5 text-xs">
            <span className="shrink-0 font-semibold text-slate-400">{etiqueta}</span>
            <span className={`min-w-0 font-semibold ${color || 'text-slate-800 dark:text-slate-100'}`}>
                {valor}
            </span>
        </div>
    );
}

export default function MedidasProteccion({ datos, onBack, onDownload }) {
    const [abiertas, setAbiertas] = useState(() => new Set([0]));
    const [generando, setGenerando] = useState(false);

    const medidas = datos?.medidas || [];
    const total = datos?.total || medidas.length;
    const dni = datos?.dni_consultado || '';

    const victima = medidas
        .flatMap((m) => m.victimas || [])
        .find((v) => v?.nombre);

    // Agresores sin repetir (el bot repite medidas y por tanto personas).
    const agresoresUnicos = (() => {
        const mapa = new Map();
        medidas.forEach((m) => (m.agresores || []).forEach((a) => {
            const clave = a.dni || a.nombre;
            if (clave && !mapa.has(clave)) mapa.set(clave, a);
        }));
        return [...mapa.values()];
    })();

    const alternar = (i) => {
        setAbiertas((prev) => {
            const nuevo = new Set(prev);
            if (nuevo.has(i)) nuevo.delete(i);
            else nuevo.add(i);
            return nuevo;
        });
    };

    /** Genera el PDF en el navegador respetando el aviso de "no descargado". */
    const descargarPDF = async () => {
        setGenerando(true);
        try {
            const { jsPDF } = await import('jspdf');
            const doc = new jsPDF({ unit: 'pt', format: 'a4' });
            const M = 44;
            const W = doc.internal.pageSize.getWidth();
            const H = doc.internal.pageSize.getHeight();
            let y = 0;

            // ── Cabecera ──
            doc.setFillColor(...TINTA);
            doc.rect(0, 0, W, 92, 'F');
            doc.setTextColor(245, 158, 11);
            doc.setFont('helvetica', 'bold');
            doc.setFontSize(9);
            doc.text('BOT DNI', M, 34);
            doc.setTextColor(255, 255, 255);
            doc.setFontSize(18);
            doc.text('Medidas de Protección', M, 60);
            doc.setFont('helvetica', 'normal');
            doc.setFontSize(9);
            doc.setTextColor(148, 163, 184);
            doc.text(`SIDPOL · DNI ${dni} · ${medidas.length} de ${total} medidas`, M, 76);
            y = 118;

            // ── Resumen ──
            doc.setFillColor(248, 250, 252);
            doc.rect(M, y, W - M * 2, 54, 'F');
            doc.setTextColor(...GRIS);
            doc.setFontSize(7);
            doc.setFont('helvetica', 'bold');
            doc.text('PERSONA PROTEGIDA', M + 12, y + 18);
            doc.text('AGRESORES', W - M - 90, y + 18);
            doc.setTextColor(...TINTA);
            doc.setFontSize(10);
            const nombre = victima?.nombre || 'No especificada';
            doc.text(doc.splitTextToSize(nombre, W - M * 2 - 150)[0], M + 12, y + 34);
            doc.setFontSize(13);
            doc.text(String(agresoresUnicos.length), W - M - 90, y + 36);
            y += 74;

            // ── Medidas ──
            medidas.forEach((medida) => {
                const agresores = medida.agresores || [];
                const alto = 58 + agresores.length * 40;
                // Se reserva el pie promocional para que no se solapen.
                if (y + alto > H - ALTO_PIE - 24) {
                    doc.addPage();
                    y = 52;
                }

                // Título de la medida
                doc.setFillColor(...VIOLETA);
                doc.roundedRect(M, y, 22, 22, 4, 4, 'F');
                doc.setTextColor(255, 255, 255);
                doc.setFontSize(10);
                doc.setFont('helvetica', 'bold');
                doc.text(String(medida.numero), M + 11, y + 15, { align: 'center' });

                doc.setTextColor(...TINTA);
                doc.setFontSize(11);
                doc.text(`EXP. ${medida.numero_expediente || '—'}`, M + 32, y + 10);
                doc.setFont('helvetica', 'normal');
                doc.setFontSize(8);
                doc.setTextColor(...GRIS);
                doc.text(
                    `${medida.autoridad || 'Sin autoridad'} · ${medida.comisaria || 'Sin comisaría'}`,
                    M + 32, y + 22,
                );
                y += 36;

                // Agresores
                agresores.forEach((ag) => {
                    doc.setFillColor(254, 242, 242);
                    doc.roundedRect(M + 32, y - 10, W - M * 2 - 32, 30, 3, 3, 'F');
                    doc.setTextColor(...ROJO);
                    doc.setFontSize(7);
                    doc.setFont('helvetica', 'bold');
                    doc.text('AGRESOR', M + 40, y + 1);
                    doc.setTextColor(...TINTA);
                    doc.setFontSize(9);
                    const partes = [ag.nombre || 'Sin nombre'];
                    if (ag.dni) partes.push(`DNI ${ag.dni}`);
                    if (ag.nacimiento) partes.push(ag.nacimiento);
                    if (ag.genero) partes.push(ag.genero);
                    doc.text(
                        doc.splitTextToSize(partes.join('  ·  '), W - M * 2 - 120)[0],
                        M + 40, y + 13,
                    );
                    y += 38;
                });

                y += 12;
            });

            // ── Pie en cada página: marca, enlace y paginación ──
            const paginas = doc.internal.getNumberOfPages();
            const fecha = new Date().toLocaleDateString('es-PE', { timeZone: 'America/Lima' });
            for (let p = 1; p <= paginas; p += 1) {
                doc.setPage(p);
                piePromocional(doc, { y: H - 52, linea: true });
                doc.setFont('helvetica', 'normal');
                doc.setFontSize(6.5);
                doc.setTextColor(...GRIS);
                doc.text(`SIDPOL · ${fecha} · Pág. ${p}/${paginas}`, M, H - 16);
            }

            doc.save(`medidas_proteccion_${dni}.pdf`);
            if (onDownload) onDownload();
        } finally {
            setGenerando(false);
        }
    };

    return (
        <motion.div
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.2 }}
            className="mx-auto flex w-full max-w-2xl flex-col"
        >
            {/* Cabecera */}
            <div className="mb-4 flex items-center gap-3">
                <button
                    onClick={onBack}
                    aria-label="Volver"
                    className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700"
                >
                    <span className="material-icons-round text-[20px]">arrow_back</span>
                </button>
                <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-violet-100 text-violet-700 dark:bg-violet-900/30 dark:text-violet-400">
                    <span className="material-icons-round text-[20px]">shield</span>
                </div>
                <div className="min-w-0 flex-1">
                    <h3 className="text-base font-bold leading-tight text-slate-900 text-balance dark:text-white">
                        Medidas de Protección
                    </h3>
                    <p className="truncate text-xs text-slate-500 dark:text-slate-400">
                        SIDPOL · DNI {dni}
                    </p>
                </div>
                <span className="shrink-0 rounded-full bg-violet-100 px-2.5 py-1 text-[11px] font-bold text-violet-700 tabular-nums dark:bg-violet-900/30 dark:text-violet-400">
                    {medidas.length}/{total}
                </span>
            </div>

            {/* Resumen */}
            <div className="mb-4 grid grid-cols-2 gap-2">
                <div className="rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-800">
                    <p className="text-[10px] font-bold uppercase tracking-wide text-slate-400">
                        Protegida
                    </p>
                    <p className="mt-0.5 line-clamp-2 text-sm font-bold leading-snug text-slate-900 dark:text-white">
                        {victima?.nombre || 'No especificada'}
                    </p>
                    {victima?.dni && (
                        <p className="mt-0.5 text-[11px] text-slate-500 tabular-nums dark:text-slate-400">
                            DNI {victima.dni}
                        </p>
                    )}
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-800">
                    <p className="text-[10px] font-bold uppercase tracking-wide text-slate-400">
                        Agresores
                    </p>
                    <p className="mt-0.5 text-2xl font-bold leading-none text-slate-900 tabular-nums dark:text-white">
                        {agresoresUnicos.length}
                    </p>
                    <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                        con restricción
                    </p>
                </div>
            </div>

            {/* Medidas */}
            <div className="space-y-2">
                {medidas.map((medida, i) => {
                    const abierta = abiertas.has(i);
                    const agresores = medida.agresores || [];
                    return (
                        <div
                            key={`${medida.numero}-${medida.numero_expediente}`}
                            className="overflow-hidden rounded-xl border border-slate-200 bg-white transition-shadow hover:shadow-sm dark:border-slate-700 dark:bg-slate-800"
                        >
                            <button
                                onClick={() => alternar(i)}
                                aria-expanded={abierta}
                                className="flex w-full items-center gap-2.5 px-3.5 py-3 text-left"
                            >
                                <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-violet-100 text-xs font-bold text-violet-700 tabular-nums dark:bg-violet-900/30 dark:text-violet-400">
                                    {medida.numero}
                                </span>
                                <div className="min-w-0 flex-1">
                                    <p className="truncate text-sm font-bold leading-tight text-slate-900 dark:text-white">
                                        Exp. {medida.numero_expediente || '—'}
                                    </p>
                                    <p className="truncate text-[11px] text-slate-500 dark:text-slate-400">
                                        {medida.autoridad || 'Sin autoridad'} ·{' '}
                                        {agresores.length} agresor{agresores.length === 1 ? '' : 'es'}
                                    </p>
                                </div>
                                <span
                                    className={`material-icons-round shrink-0 text-[20px] text-slate-400 transition-transform ${abierta ? 'rotate-180' : ''}`}
                                >
                                    expand_more
                                </span>
                            </button>

                            {abierta && (
                                <div className="border-t border-slate-100 px-3.5 py-3 dark:border-slate-700">
                                    <div className="mb-2.5 space-y-1">
                                        <Dato etiqueta="Comisaría" valor={medida.comisaria} />
                                        <Dato etiqueta="Autoridad" valor={medida.autoridad} />
                                        {medida.estado && (
                                            <Dato etiqueta="Estado" valor={medida.estado} color="text-emerald-600 dark:text-emerald-400" />
                                        )}
                                        {medida.victimas?.map((v, vi) => (
                                            <Dato
                                                key={vi}
                                                etiqueta="Víctima"
                                                valor={v.nombre + (v.dni ? ` (${v.dni})` : '')}
                                            />
                                        ))}
                                    </div>

                                    {agresores.length > 0 && (
                                        <div className="space-y-1.5">
                                            {agresores.map((ag, ai) => (
                                                <div
                                                    key={ai}
                                                    className="rounded-lg border-l-2 border-red-400 bg-red-50/70 px-2.5 py-2 dark:bg-red-950/20"
                                                >
                                                    <p className="text-[9px] font-bold uppercase tracking-wide text-red-600 dark:text-red-400">
                                                        Agresor
                                                    </p>
                                                    <p className="text-xs font-bold leading-tight text-slate-900 dark:text-white">
                                                        {ag.nombre || 'Sin nombre'}
                                                    </p>
                                                    <p className="mt-0.5 text-[10px] text-slate-500 tabular-nums dark:text-slate-400">
                                                        {[ag.dni && `DNI ${ag.dni}`, ag.nacimiento, ag.genero]
                                                            .filter(Boolean)
                                                            .join(' · ')}
                                                    </p>
                                                </div>
                                            ))}
                                        </div>
                                    )}
                                </div>
                            )}
                        </div>
                    );
                })}
            </div>

            {/* Acciones */}
            <div className="mt-5 flex flex-col gap-2 sm:flex-row">
                <button
                    onClick={descargarPDF}
                    disabled={generando}
                    className="btn-primary-minimal flex flex-1 items-center justify-center gap-2 px-4 text-sm disabled:opacity-60"
                >
                    <span className={`material-icons-round text-[18px] ${generando ? 'animate-spin' : ''}`}>
                        {generando ? 'sync' : 'download'}
                    </span>
                    {generando ? 'Generando…' : 'Descargar PDF'}
                </button>
                <button onClick={onBack} className="btn-secondary-minimal flex-1 px-4 text-sm">
                    Volver
                </button>
            </div>
        </motion.div>
    );
}
