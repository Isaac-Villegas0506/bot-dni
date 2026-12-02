import { useState } from 'react';

/**
 * Lista editable de medicamentos para las recetas.
 *
 * El bot recibe todos los medicamentos en un solo campo separado por comas.
 * Escribirlos a mano en un textarea funciona, pero es fácil olvidar la coma o
 * mezclar las indicaciones. Con filas separadas cada medicamento es una línea
 * y se unen al enviar.
 *
 * Cada fila tiene:
 *   · Medicamento (nombre + dosis): "PARACETAMOL 500MG"
 *   · Indicación (cada cuánto):      "1 cada 8 horas"
 *
 * Al enviar se concatenan como "PARACETAMOL 500MG 1 CADA 8 HORAS, IBUPROFENO...",
 * que es el formato que entiende el bot.
 */

const MAX_MEDICAMENTOS = 8;

export default function ListaMedicamentos({ valor, onChange }) {
    // valor es el array de {nombre, indicacion}
    const filas = Array.isArray(valor) && valor.length ? valor : [{ nombre: '', indicacion: '' }];
    const [foco, setFoco] = useState(null);

    const actualizar = (indice, campo, texto) => {
        const nuevas = filas.map((f, i) => (i === indice ? { ...f, [campo]: texto } : f));
        onChange(nuevas);
    };

    const añadir = () => {
        if (filas.length >= MAX_MEDICAMENTOS) return;
        const nuevas = [...filas, { nombre: '', indicacion: '' }];
        onChange(nuevas);
        // Foco en la fila nueva después de que React la pinte.
        setTimeout(() => setFoco(filas.length), 50);
    };

    const quitar = (indice) => {
        if (filas.length === 1) {
            // Si solo queda una, se limpia en vez de eliminarla.
            onChange([{ nombre: '', indicacion: '' }]);
            return;
        }
        onChange(filas.filter((_, i) => i !== indice));
    };

    const campoBase =
        'w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-slate-900 outline-none transition-colors focus:border-primary focus:ring-2 focus:ring-primary/15 dark:border-slate-700 dark:bg-slate-800 dark:text-white';

    return (
        <div className="space-y-2">
            <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                    Medicamentos
                </span>
                <span className="text-[10px] font-bold text-slate-400 tabular-nums">
                    {filas.filter((f) => f.nombre.trim()).length} de {MAX_MEDICAMENTOS}
                </span>
            </div>

            {filas.map((fila, i) => (
                <div
                    key={i}
                    className="rounded-lg border border-slate-200 bg-white dark:bg-slate-900 p-2.5 dark:border-slate-700 dark:bg-slate-800/60"
                >
                    <div className="mb-1.5 flex items-center justify-between">
                        <span className="text-[10px] font-bold uppercase tracking-wide text-slate-400">
                            Medicamento {i + 1}
                        </span>
                        {filas.length > 1 && (
                            <button
                                type="button"
                                onClick={() => quitar(i)}
                                aria-label={`Quitar medicamento ${i + 1}`}
                                className="flex size-6 items-center justify-center rounded-md text-slate-400 transition-colors hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-900/20"
                            >
                                <span className="material-icons-round text-[16px]">close</span>
                            </button>
                        )}
                    </div>

                    <div className="space-y-1.5">
                        <input
                            type="text"
                            value={fila.nombre}
                            autoFocus={foco === i}
                            onChange={(e) => actualizar(i, 'nombre', e.target.value.toUpperCase())}
                            placeholder="Ej: PARACETAMOL 500MG"
                            maxLength={60}
                            autoComplete="off"
                            className={`${campoBase} text-sm font-semibold`}
                        />
                        <input
                            type="text"
                            value={fila.indicacion}
                            onChange={(e) => actualizar(i, 'indicacion', e.target.value.toUpperCase())}
                            placeholder="Ej: 1 cada 8 horas"
                            maxLength={60}
                            autoComplete="off"
                            className={`${campoBase} text-xs`}
                        />
                    </div>
                </div>
            ))}

            {filas.length < MAX_MEDICAMENTOS && (
                <button
                    type="button"
                    onClick={añadir}
                    className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-dashed border-slate-300 py-2 text-xs font-bold text-slate-500 transition-colors hover:border-primary hover:text-primary dark:border-slate-600 dark:text-slate-400 dark:hover:border-primary dark:hover:text-primary"
                >
                    <span className="material-icons-round text-[16px]">add</span>
                    Añadir otro medicamento
                </button>
            )}

            <p className="text-[10px] leading-relaxed text-slate-400">
                Se unirán en una sola lista separada por comas al generar la receta.
            </p>
        </div>
    );
}

