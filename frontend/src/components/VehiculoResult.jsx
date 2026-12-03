import { motion } from 'framer-motion';
import { ResultAsideCard, ResultAsideRow, ResultActionButton } from './ui/ConsultSurface';

/**
 * Resultado de las consultas de vehículo por placa (SUNARP, SOAT, revisión
 * técnica y TIVE).
 *
 * El bot devuelve los datos en bloques temáticos (vehículo, póliza, vigencia),
 * así que aquí se agrupan por prefijo de clave en lugar de mostrarlos en una
 * lista plana. Los archivos (PDF o imágenes de revisión) van arriba.
 */

/** Etiqueta legible para una clave del parser. */
const ETIQUETAS = {
    placa: 'Placa',
    n_placa: 'Placa',
    partida: 'Partida registral',
    sede: 'Sede',
    oficina: 'Oficina registral',
    prefijo: 'Prefijo',
    clase: 'Clase',
    uso: 'Uso',
    marca: 'Marca',
    modelo: 'Modelo',
    color: 'Color',
    motor: 'N.º de motor',
    serie: 'N.º de serie',
    combustible: 'Combustible',
    estado: 'Estado',
    estado_soat: 'Estado SOAT',
    compania: 'Compañía',
    nro_poliza: 'N.º de póliza',
    inicio: 'Inicio de vigencia',
    fin: 'Fin de vigencia',
    registros: 'Registros encontrados',
    anio: 'Año',
    categoria: 'Categoría',
    carroceria: 'Carrocería',
    cilindrada: 'Cilindrada',
    potencia: 'Potencia',
    asientos: 'Asientos',
    ruedas: 'Ruedas',
    ejes: 'Ejes',
    peso_bruto: 'Peso bruto',
    peso_neto: 'Peso neto',
    carga_util: 'Carga útil',
    titulo: 'N.º de título',
    fecha_inscripcion: 'Fecha de inscripción',
    propietario: 'Propietario',
};

/** Grupos temáticos por prefijo de clave. */
const GRUPOS = [
    { id: 'poliza', titulo: 'Póliza', icono: 'shield', prefijos: ['compania', 'estado_soat', 'nro_poliza'] },
    { id: 'vigencia', titulo: 'Vigencia', icono: 'event', prefijos: ['inicio', 'fin'] },
    { id: 'tecnico', titulo: 'Datos técnicos', icono: 'settings', prefijos: ['motor', 'serie', 'combustible', 'cilindrada', 'potencia', 'categoria', 'carroceria'] },
    { id: 'registral', titulo: 'Registro', icono: 'description', prefijos: ['partida', 'sede', 'oficina', 'prefijo', 'titulo', 'fecha_inscripcion'] },
];

const IGNORAR = new Set([
    'raw_text', 'file_path', 'file_paths', 'image_paths', 'frontal', 'reverso',
    'archivos', 'parsedRecord', 'queryTarget', 'queryType',
]);

/** Convierte "n_placa" en "N.º placa" si no hay etiqueta conocida. */
function legible(clave) {
    if (ETIQUETAS[clave]) return ETIQUETAS[clave];
    const texto = clave.replace(/_/g, ' ').trim();
    return texto.charAt(0).toUpperCase() + texto.slice(1);
}

/** ¿Es un valor mostrable? */
function util(v) {
    return v !== null && v !== undefined && v !== '' && v !== '—' && v !== '-';
}

export default function VehiculoResult({ datos, tipo, onBack, onDownload }) {
    const archivos = datos?.archivos || [];
    const esImagen = (ruta) => /\.(png|jpe?g|webp)$/i.test(ruta || '');

    // Campos sueltos, sin los ya agrupados ni las claves internas.
    const agrupados = new Set(GRUPOS.flatMap((g) => g.prefijos));
    // El parser genera duplicados con prefijo de sección
    // ("vigencia_inicio", "datos_de_la_poliza_compania") y conserva la
    // variante rota "compa_ia". Se muestran solo los nombres limpios.
    const DUPLICADOS = new Set(['compa_ia']);
    const PREFIJOS_SECCION = [
        'datos_del_vehiculo_', 'datos_de_la_poliza_', 'datos_generales_',
        'datos_tecnicos_', 'vigencia_', 'registro_',
    ];

    const campos = Object.entries(datos || {}).filter(
        ([k, v]) => !IGNORAR.has(k)
            && !k.startsWith('_')
            && !agrupados.has(k)
            && !DUPLICADOS.has(k)
            && !PREFIJOS_SECCION.some((p) => k.startsWith(p))
            && util(v),
    );

    const grupos = GRUPOS.map((g) => ({
        ...g,
        items: g.prefijos
            .filter((p) => util(datos?.[p]))
            .map((p) => [legible(p), datos[p]]),
    })).filter((g) => g.items.length > 0);

    const titulos = {
        vehiculo_placa: 'Consulta Vehicular',
        soat: 'Certificado SOAT',
        revitec: 'Revisión Técnica',
        tiveg: 'Tarjeta TIVE',
    };

    return (
        <motion.div
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.2 }}
            className="mx-auto flex w-full max-w-3xl flex-col lg:grid lg:max-w-5xl lg:grid-cols-[minmax(0,1fr)_18rem] lg:items-start lg:gap-6 lg:[&>*:not(.result-aside)]:col-start-1"
        >
            {/* Cabecera */}
            <div className="mb-5 flex items-center gap-3">
                <button
                    onClick={onBack}
                    aria-label="Volver"
                    className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white dark:bg-slate-900 text-slate-500 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700"
                >
                    <span className="material-icons-round text-[20px]">arrow_back</span>
                </button>
                <div className="min-w-0 flex-1">
                    <h3 className="text-base font-bold leading-tight text-slate-900 text-balance dark:text-white">
                        {titulos[tipo] || 'Consulta Vehicular'}
                    </h3>
                    <p className="truncate text-xs text-slate-500 tabular-nums dark:text-slate-400">
                        Placa {datos?.placa || datos?.n_placa || '—'}
                    </p>
                </div>
                <span className="shrink-0 rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-bold text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400">
                    Encontrado
                </span>
            </div>

            {/* Archivos */}
            {archivos.length > 0 && (
                <div className="mb-4 rounded-xl border border-slate-200 bg-white dark:bg-slate-900 p-3 dark:border-slate-700 dark:bg-slate-800">
                    <p className="mb-2 text-[10px] font-bold uppercase tracking-wide text-slate-400">
                        Documentos ({archivos.length})
                    </p>
                    <div className="space-y-1.5">
                        {archivos.map((ruta, i) => (
                            <a
                                key={i}
                                href={`/api/static/${ruta}`}
                                target="_blank"
                                rel="noopener noreferrer"
                                onClick={() => onDownload && onDownload()}
                                className="flex items-center gap-2 rounded-lg bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100 dark:bg-slate-900/40 dark:text-slate-200 dark:hover:bg-slate-700"
                            >
                                <span className="material-icons-round text-[18px] text-slate-400">
                                    {esImagen(ruta) ? 'image' : 'picture_as_pdf'}
                                </span>
                                <span className="min-w-0 flex-1 truncate">
                                    {ruta.split('/').pop()}
                                </span>
                                <span className="material-icons-round text-[16px] text-slate-400">open_in_new</span>
                            </a>
                        ))}
                    </div>
                </div>
            )}

            {/* Campos principales */}
            {campos.length > 0 && (
                <div className="mb-3 overflow-hidden rounded-xl border border-slate-200 bg-white dark:bg-slate-900 dark:border-slate-700 dark:bg-slate-800">
                    <div className="divide-y divide-slate-100 dark:divide-slate-700">
                        {campos.map(([k, v]) => (
                            <div key={k} className="flex items-baseline justify-between gap-3 px-3.5 py-2.5">
                                <span className="shrink-0 text-xs font-semibold text-slate-500 dark:text-slate-400">
                                    {legible(k)}
                                </span>
                                <span className="min-w-0 break-words text-right text-xs font-bold text-slate-900 dark:text-white">
                                    {String(v)}
                                </span>
                            </div>
                        ))}
                    </div>
                </div>
            )}

            {/* Grupos temáticos */}
            {grupos.map((g) => (
                <div
                    key={g.id}
                    className="mb-3 overflow-hidden rounded-xl border border-slate-200 bg-white dark:bg-slate-900 dark:border-slate-700 dark:bg-slate-800"
                >
                    <div className="flex items-center gap-2 border-b border-slate-100 px-3.5 py-2 dark:border-slate-700">
                        <span className="material-icons-round text-[16px] text-slate-400">{g.icono}</span>
                        <p className="text-xs font-bold text-slate-800 dark:text-slate-100">{g.titulo}</p>
                    </div>
                    <div className="divide-y divide-slate-100 dark:divide-slate-700">
                        {g.items.map(([etiqueta, valor]) => (
                            <div key={etiqueta} className="flex items-baseline justify-between gap-3 px-3.5 py-2.5">
                                <span className="shrink-0 text-xs font-semibold text-slate-500 dark:text-slate-400">
                                    {etiqueta}
                                </span>
                                <span className="min-w-0 break-words text-right text-xs font-bold text-slate-900 dark:text-white">
                                    {String(valor)}
                                </span>
                            </div>
                        ))}
                    </div>
                </div>
            ))}

            <button onClick={onBack} className="btn-secondary-minimal mt-2 w-full px-4 text-sm">
                Volver
            </button>
      <aside className="result-aside mt-5 hidden lg:col-start-2 lg:row-start-1 lg:mt-0 lg:block lg:sticky lg:top-24">
        <ResultAsideCard title="Resumen" icon="summarize">
          <ResultAsideRow label="Placa" value={datos?.placa || datos?.n_placa || '—'} mono />
          <ResultAsideRow label="Documentos" value={archivos.length} />
          <ResultAsideRow label="Consulta" value={titulos[tipo] || 'Vehicular'} />
        </ResultAsideCard>
        <ResultActionButton variant="secondary" className="mt-3" onClick={onBack}>
          <span className="material-icons-round text-[18px]" aria-hidden="true">refresh</span>
          Nueva consulta
        </ResultActionButton>
      </aside>
        </motion.div>
    );
}
