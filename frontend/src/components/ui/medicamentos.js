/**
 * Une las filas de medicamentos en el texto que espera el bot.
 *
 * "PARACETAMOL 500MG 1 CADA 8 HORAS, IBUPROFENO 400MG"
 */
export function unirMedicamentos(filas) {
    if (!Array.isArray(filas)) return '';
    return filas
        .filter((f) => (f.nombre || '').trim())
        .map((f) => {
            const nombre = f.nombre.trim();
            const indicacion = (f.indicacion || '').trim();
            return indicacion ? `${nombre} ${indicacion}` : nombre;
        })
        .join(', ');
}
