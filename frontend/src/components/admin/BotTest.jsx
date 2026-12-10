import { useState } from 'react';
import { getApiUrl, queryFetch, QUERY_TIMEOUTS } from '../../utils/api';

// Pruebas gratuitas del panel: DNI (/dnix), búsqueda por nombre y operadora (/op).
// La búsqueda premium la hace el administrador manualmente.
const TESTS = [
    { value: 'dni', label: 'DNI', icon: 'badge' },
    { value: 'nombre', label: 'Búsqueda por nombre', icon: 'person_search' },
    { value: 'operadora', label: 'Operadora', icon: 'wifi_calling' },
];

const authHeaders = () => ({ 'Authorization': `Bearer ${localStorage.getItem('token')}` });

export default function BotTest({ onBack }) {
    const [tab, setTab] = useState('dni');
    const [dni, setDni] = useState('');
    const [nombres, setNombres] = useState('');
    const [apPaterno, setApPaterno] = useState('');
    const [apMaterno, setApMaterno] = useState('');
    const [telefono, setTelefono] = useState('');
    const [loading, setLoading] = useState(false);
    const [result, setResult] = useState(null);
    const [error, setError] = useState('');

    const run = async (e) => {
        e.preventDefault();
        setError(''); setResult(null);
        setLoading(true);
        try {
            let res;
            if (tab === 'dni') {
                if (!/^\d{8}$/.test(dni)) throw new Error('El DNI debe tener 8 dígitos.');
                res = await queryFetch(getApiUrl(`/api/dni/${dni}`), { headers: authHeaders() }, { timeoutMs: QUERY_TIMEOUTS.reniec });
            } else if (tab === 'nombre') {
                if (!nombres.trim()) throw new Error('Escribe al menos el nombre.');
                const p = new URLSearchParams({ nombres: nombres.trim(), ap_paterno: apPaterno.trim(), ap_materno: apMaterno.trim() });
                res = await queryFetch(getApiUrl(`/api/search/name?${p.toString()}`), { headers: authHeaders() }, { timeoutMs: QUERY_TIMEOUTS.reniec });
            } else {
                if (!/^\d{9}$/.test(telefono)) throw new Error('El celular debe tener 9 dígitos.');
                res = await queryFetch('/api/telefono/verificador-operadora', {
                    method: 'POST',
                    headers: { ...authHeaders(), 'Content-Type': 'application/json' },
                    body: JSON.stringify({ phone: telefono }),
                }, { timeoutMs: QUERY_TIMEOUTS.telefonos });
            }
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Error ${res.status}`);
            setResult(data);
        } catch (err) {
            setError(err?.message || 'No se pudo completar la prueba.');
        } finally {
            setLoading(false);
        }
    };

    const field = 'w-full px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 outline-none text-sm font-bold dark:text-white focus:border-slate-300';

    return (
        <div className="space-y-6 w-full">
            <div className="flex items-center justify-between gap-4">
                <div>
                    <h2 className="text-[20px] font-medium tracking-[-0.02em] text-slate-900 dark:text-white">Probar bot</h2>
                    <p className="text-slate-500 dark:text-slate-400 mt-1 text-xs md:text-sm font-medium">Prueba las consultas gratuitas del sistema.</p>
                </div>
                <button onClick={onBack} className="h-[46px] px-4 rounded-xl bg-white dark:bg-slate-900 border border-slate-100 dark:border-slate-800 text-xs font-semibold text-slate-700 dark:text-white shadow-sm active:scale-95">Volver</button>
            </div>

            <div className="flex gap-2 overflow-x-auto pb-2">
                {TESTS.map(t => (
                    <button key={t.value} onClick={() => { setTab(t.value); setResult(null); setError(''); }}
                        className={`flex items-center gap-2 px-4 py-2 rounded-full text-[11px] font-semibold transition ${tab === t.value ? 'bg-slate-900 text-white' : 'bg-white dark:bg-slate-900 text-slate-500 border border-slate-200 dark:border-slate-700'}`}>
                        <span className="material-icons-round text-[16px]">{t.icon}</span>
                        {t.label}
                    </button>
                ))}
            </div>

            <form onSubmit={run} className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl p-6 space-y-4 shadow-sm">
                {tab === 'dni' && (
                    <div className="space-y-1.5">
                        <label className="text-[10px] font-semibold text-slate-400 ml-1">DNI</label>
                        <input value={dni} onChange={e => setDni(e.target.value.replace(/\D/g, '').slice(0, 8))} placeholder="48814362" className={field} />
                    </div>
                )}
                {tab === 'nombre' && (
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                        <div className="space-y-1.5">
                            <label className="text-[10px] font-semibold text-slate-400 ml-1">Nombres</label>
                            <input value={nombres} onChange={e => setNombres(e.target.value)} placeholder="YESICA BEATRIZ" className={field} />
                        </div>
                        <div className="space-y-1.5">
                            <label className="text-[10px] font-semibold text-slate-400 ml-1">Apellido paterno</label>
                            <input value={apPaterno} onChange={e => setApPaterno(e.target.value)} placeholder="TIMOTEO" className={field} />
                        </div>
                        <div className="space-y-1.5">
                            <label className="text-[10px] font-semibold text-slate-400 ml-1">Apellido materno</label>
                            <input value={apMaterno} onChange={e => setApMaterno(e.target.value)} placeholder="MENDOZA" className={field} />
                        </div>
                    </div>
                )}
                {tab === 'operadora' && (
                    <div className="space-y-1.5">
                        <label className="text-[10px] font-semibold text-slate-400 ml-1">Celular</label>
                        <input value={telefono} onChange={e => setTelefono(e.target.value.replace(/\D/g, '').slice(0, 9))} placeholder="928669585" className={field} />
                    </div>
                )}
                <div className="flex justify-end">
                    <button type="submit" disabled={loading} className="px-8 py-3 bg-slate-900 hover:bg-slate-700 text-white font-semibold rounded-xl text-[11px] shadow-lg shadow-slate-900/10 transition active:scale-95 disabled:opacity-50">
                        {loading ? 'Probando...' : 'Probar'}
                    </button>
                </div>
            </form>

            {error && (
                <div className="bg-red-50 dark:bg-red-900/20 border border-red-100 dark:border-red-900/30 text-red-700 dark:text-red-300 rounded-xl p-4 text-sm font-semibold">{error}</div>
            )}
            {result && (
                <pre className="bg-slate-900 text-slate-100 rounded-xl p-5 text-xs overflow-auto max-h-[480px]">{JSON.stringify(result, null, 2)}</pre>
            )}
        </div>
    );
}
