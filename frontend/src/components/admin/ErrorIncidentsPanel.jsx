import { useCallback, useEffect, useState } from 'react';
import { getApiUrl } from '../../utils/api';

/**
 * Panel de incidentes de consultas (solo administradores).
 *
 * Permite descargar TODOS los incidentes registrados (fallos técnicos,
 * consultas sin resultados, cancelaciones, etc.) en un archivo JSONL: un
 * incidente por línea, ya saneado y sin datos sensibles, listo para análisis.
 * Los registros solo se leen desde el backend; este panel no los expone en
 * ningún otro lugar.
 */

function apiFetch(path, options = {}) {
    const token = localStorage.getItem('token');
    return fetch(getApiUrl(path), {
        ...options,
        cache: 'no-store',
        headers: {
            ...(options.headers || {}),
            ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
    });
}

function selloFecha() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
}

export default function ErrorIncidentsPanel() {
    const [total, setTotal] = useState(null);
    const [cargando, setCargando] = useState(true);
    const [exportando, setExportando] = useState(false);
    const [aviso, setAviso] = useState(null);

    const cargarTotal = useCallback(async () => {
        setCargando(true);
        try {
            const res = await apiFetch('/api/admin/error-incidents?limit=1&offset=0');
            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                throw new Error(data.detail || `Error ${res.status}`);
            }
            const data = await res.json();
            setTotal(Number(data.total ?? 0));
        } catch (err) {
            setTotal(null);
            setAviso({ tipo: 'error', texto: err?.message || 'No se pudo consultar el total de errores.' });
        } finally {
            setCargando(false);
        }
    }, []);

    useEffect(() => {
        cargarTotal();
    }, [cargarTotal]);

    const exportarTodos = async () => {
        setExportando(true);
        setAviso(null);
        try {
            const res = await apiFetch('/api/admin/error-incidents/export?format=jsonl');
            if (!res.ok) {
                const data = await res.json().catch(() => ({}));
                throw new Error(data.detail || `Error ${res.status}`);
            }
            const blob = await res.blob();
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `incidentes-errores-${selloFecha()}.jsonl`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
            const cantidad = res.headers.get('X-Incident-Total');
            setAviso({
                tipo: 'ok',
                texto: cantidad !== null
                    ? `Descargados ${cantidad} incidentes.`
                    : 'Archivo de incidentes descargado.',
            });
        } catch (err) {
            setAviso({ tipo: 'error', texto: err?.message || 'No se pudieron exportar los errores.' });
        } finally {
            setExportando(false);
        }
    };

    return (
        <div className="mx-auto w-full max-w-3xl space-y-5">
            <div>
                <h2 className="text-[22px] font-semibold tracking-[-0.01em] text-slate-900 dark:text-white">
                    Errores de consultas
                </h2>
                <p className="mt-1 text-[13px] text-slate-500 dark:text-slate-400">
                    Registro interno de solicitudes que no terminaron con respuesta exitosa.
                </p>
            </div>

            <div className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm dark:border-slate-700/70 dark:bg-slate-900">
                <div className="flex items-start gap-3">
                    <span aria-hidden="true" className="material-icons-round text-[24px] text-primary dark:text-primary-dark">
                        bug_report
                    </span>
                    <div className="min-w-0 flex-1">
                        <p className="text-[15px] font-medium text-slate-900 dark:text-white">
                            Exportar todos los errores
                        </p>
                        <p className="mt-1 text-[13px] text-slate-500 dark:text-slate-400">
                            Descarga un archivo <span className="font-mono">.jsonl</span> con todos los incidentes
                            registrados hasta ahora: errores técnicos, consultas sin resultados, cancelaciones y fallos del navegador.
                            Cada línea es un incidente. Los datos personales ya están enmascarados.
                        </p>

                        <div className="mt-3 flex flex-wrap items-center gap-3">
                            <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-3 py-1 text-[12px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                                <span aria-hidden="true" className="material-icons-round text-[15px]">inventory_2</span>
                                {cargando
                                    ? 'Contando…'
                                    : total === null
                                        ? 'Total no disponible'
                                        : `${total} incidente${total === 1 ? '' : 's'} registrado${total === 1 ? '' : 's'}`}
                            </span>
                            <button
                                type="button"
                                onClick={exportarTodos}
                                disabled={exportando}
                                className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-[13px] font-semibold text-white transition-opacity hover:opacity-90 focus-ring disabled:cursor-not-allowed disabled:opacity-60 dark:bg-primary-dark"
                            >
                                <span aria-hidden="true" className="material-icons-round text-[18px]">
                                    {exportando ? 'hourglass_top' : 'download'}
                                </span>
                                {exportando ? 'Exportando…' : 'Exportar todos los errores'}
                            </button>
                        </div>

                        {aviso && (
                            <p
                                role="status"
                                className={`mt-3 text-[13px] ${
                                    aviso.tipo === 'ok'
                                        ? 'text-emerald-700 dark:text-emerald-300'
                                        : 'text-rose-700 dark:text-rose-300'
                                }`}
                            >
                                {aviso.texto}
                            </p>
                        )}

                        {total === 0 && !cargando && (
                            <p className="mt-3 text-[12px] text-slate-500 dark:text-slate-400">
                                Todavía no hay incidentes registrados. El archivo se descargará vacío.
                            </p>
                        )}
                    </div>
                </div>
            </div>
        </div>
    );
}
