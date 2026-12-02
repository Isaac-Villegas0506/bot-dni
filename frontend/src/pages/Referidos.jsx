import { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useAuth } from '../context/AuthContext';
import { toast } from 'sonner';
import { ERRORES_CONSULTA } from '../utils/mensajes';

export default function ReferidosPage() {
    useAuth();
    const [referralCode, setReferralCode] = useState('');
    const [loading, setLoading] = useState(true);
    
    // Promo form state
    const [tiktokUrl, setTiktokUrl] = useState('');
    const [tiktokUsername, setTiktokUsername] = useState('');
    const [submittingPromo, setSubmittingPromo] = useState(false);
    
    // History & Alerts
    const [promoHistory, setPromoHistory] = useState([]);
    const [referralsHistory, setReferralsHistory] = useState([]);
    const [alertModal, setAlertModal] = useState({ isOpen: false, data: null });

    useEffect(() => {
        const fetchReferralAndHistory = async () => {
            try {
                const token = localStorage.getItem('token');
                
                // Fetch referral code
                const refRes = await fetch('/api/user/referral', {
                    headers: { 'Authorization': `Bearer ${token}` }
                });
                if (refRes.ok) {
                    const refData = await refRes.json();
                    setReferralCode(refData.referral_code);
                }

                // Fetch promo history
                const histRes = await fetch('/api/promos/history', {
                    headers: { 'Authorization': `Bearer ${token}` }
                });

                // Fetch referrals history
                const refsHistRes = await fetch('/api/user/referrals/history', {
                    headers: { 'Authorization': `Bearer ${token}` }
                });
                if (refsHistRes.ok) {
                    const refsData = await refsHistRes.json();
                    setReferralsHistory(refsData.referred_users || []);
                }
                if (histRes.ok) {
                    const history = await histRes.json();
                    setPromoHistory(history);
                    
                    // Check for unnotified alerts
                    const unnotified = history.find(req => !req.user_notified && req.status !== 'pending');
                    if (unnotified) {
                        setAlertModal({ isOpen: true, data: unnotified });
                    }
                }
            } catch (err) {
                console.error("Error fetching data:", err);
            } finally {
                setLoading(false);
            }
        };
        fetchReferralAndHistory();
    }, []);

    const referralLink = `${window.location.origin}/?ref=${referralCode}`;

    const handleCopy = () => {
        navigator.clipboard.writeText(referralLink);
        toast.success('¡Enlace copiado al portapapeles!');
    };

    const handlePromoSubmit = async (e) => {
        e.preventDefault();
        if (!tiktokUrl || !tiktokUsername) return toast.error(ERRORES_CONSULTA.campoFaltante('todos los datos'));
        
        setSubmittingPromo(true);
        try {
            const token = localStorage.getItem('token');
            const res = await fetch('/api/promos/request', {
                method: 'POST',
                headers: { 
                    'Content-Type': 'application/json',
                    'Authorization': `Bearer ${token}`
                },
                body: JSON.stringify({ tiktok_username: tiktokUsername, video_url: tiktokUrl })
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || 'Error al enviar');
            toast.success(data.message || 'Solicitud enviada. ¡Será revisada pronto!');
            setTiktokUrl('');
            setTiktokUsername('');
            
            // Refresh history
            const histRes = await fetch('/api/promos/history', { headers: { 'Authorization': `Bearer ${token}` } });
            if (histRes.ok) setPromoHistory(await histRes.json());

        } catch (err) {
            toast.error(err.message);
        } finally {
            setSubmittingPromo(false);
        }
    };

    const handleAcknowledgeAlert = async () => {
        if (!alertModal.data) return;
        const reqId = alertModal.data.id;
        setAlertModal({ isOpen: false, data: null });
        
        try {
            const token = localStorage.getItem('token');
            await fetch(`/api/promos/${reqId}/acknowledge`, {
                method: 'POST',
                headers: { 'Authorization': `Bearer ${token}` }
            });
            // Update local state to hide "NEW" badge if any
            setPromoHistory(prev => prev.map(p => p.id === reqId ? { ...p, user_notified: true } : p));
        } catch (err) {
            console.error("Failed to acknowledge promo", err);
        }
    };

    return (
        <div className="mx-auto w-full max-w-4xl animate-fade-in pb-16">
            <header className="border-b border-slate-200/80 pb-5 dark:border-slate-800">
                <h1 className="text-[28px] font-medium tracking-[-0.025em] text-slate-900 dark:text-white">Ganar créditos</h1>
                <p className="mt-1 text-[13px] text-slate-500 dark:text-slate-400">
                    Invita a tus amigos y recibe créditos para tus consultas.
                </p>
            </header>

            <section className="mt-6 rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
                <div className="flex flex-col gap-1 sm:flex-row sm:items-start sm:justify-between sm:gap-6">
                    <div>
                        <h2 className="text-[17px] font-medium text-slate-900 dark:text-white">Tu enlace de invitación</h2>
                        <p className="mt-1 max-w-lg text-[13px] leading-relaxed text-slate-500 dark:text-slate-400">
                            Ganas <span className="font-medium text-slate-900 dark:text-slate-100">15 créditos</span> por cada amigo que se registre con tu enlace; tu amigo recibe <span className="font-medium text-slate-900 dark:text-slate-100">10 créditos</span> de bienvenida.
                        </p>
                    </div>
                    <p className="shrink-0 text-[12px] tabular-nums text-slate-400 dark:text-slate-500">+15 / +10</p>
                </div>

                <div className="mt-5">
                    {loading ? (
                        <div className="h-11 w-full animate-pulse rounded-xl bg-slate-100 dark:bg-slate-800" />
                    ) : referralCode ? (
                        <div className="flex flex-col gap-2 sm:flex-row">
                            <input
                                type="text"
                                readOnly
                                aria-label="Tu enlace de referido"
                                value={referralLink}
                                className="field-input h-11 min-w-0 flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3.5 font-mono text-[12px] text-slate-700 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-200"
                            />
                            <button
                                onClick={handleCopy}
                                className="inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-xl bg-slate-900 px-5 text-[13px] font-medium text-white transition-colors hover:bg-slate-700 focus-ring dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
                            >
                                <span className="material-icons-round text-[17px]" aria-hidden="true">content_copy</span>
                                Copiar enlace
                            </button>
                        </div>
                    ) : (
                        <p role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-[13px] text-red-700 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-300">
                            No se pudo cargar tu código de referido. Inténtalo de nuevo más tarde.
                        </p>
                    )}
                </div>
            </section>

            <section className="mt-10">
                <div className="flex items-baseline justify-between gap-4">
                    <h2 className="text-[16px] font-medium text-slate-900 dark:text-white">Amigos referidos</h2>
                    <span className="text-[11px] tabular-nums text-slate-400 dark:text-slate-500">{referralsHistory.length}</span>
                </div>
                <div className="mt-3 overflow-hidden rounded-2xl border border-slate-200/80 bg-white dark:border-slate-800 dark:bg-slate-900">
                    {loading ? (
                        <p className="py-10 text-center text-[13px] text-slate-500 dark:text-slate-400">Cargando…</p>
                    ) : referralsHistory.length === 0 ? (
                        <div className="flex flex-col items-center px-5 py-10 text-center">
                            <span className="material-icons-round text-[22px] text-slate-300 dark:text-slate-600" aria-hidden="true">group_add</span>
                            <p className="mt-2 text-[13px] text-slate-500 dark:text-slate-400">Aún no has invitado a ningún amigo.</p>
                        </div>
                    ) : (
                        <div className="max-h-[350px] divide-y divide-slate-100 overflow-y-auto dark:divide-slate-800">
                            {referralsHistory.map(refUser => {
                                const emailParts = refUser.email?.split('@') || [];
                                const maskedEmail = emailParts.length === 2
                                    ? `${emailParts[0].charAt(0)}${'*'.repeat(8)}@${emailParts[1]}`
                                    : refUser.email;

                                return (
                                    <div key={refUser.id} className="flex items-center justify-between gap-3 px-4 py-3">
                                        <div className="flex min-w-0 items-center gap-3">
                                            <div className="flex size-9 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[13px] font-medium uppercase text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                                {refUser.full_name ? refUser.full_name.charAt(0) : refUser.email.charAt(0)}
                                            </div>
                                            <div className="min-w-0">
                                                <p className="truncate text-[13px] font-medium text-slate-900 dark:text-white">
                                                    {refUser.full_name || 'Usuario'}
                                                </p>
                                                <p className="truncate text-[11px] text-slate-400">{maskedEmail}</p>
                                            </div>
                                        </div>
                                        <div className="shrink-0 text-right">
                                            <p className="text-[12px] font-medium tabular-nums text-emerald-600 dark:text-emerald-400">+15</p>
                                            <p className="text-[10px] text-slate-400">
                                                {refUser.created_at ? new Date(refUser.created_at).toLocaleDateString('es-PE', { timeZone: 'America/Lima' }) : ''}
                                            </p>
                                        </div>
                                    </div>
                                );
                            })}
                        </div>
                    )}
                </div>
            </section>

            <div className="mt-10 grid grid-cols-1 gap-6 lg:grid-cols-2">
                <section className="rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
                    <h2 className="text-[16px] font-medium text-slate-900 dark:text-white">Promoción en TikTok</h2>
                    <p className="mt-1 text-[13px] leading-relaxed text-slate-500 dark:text-slate-400">
                        Muestra cómo funciona la plataforma. Si tu video es válido, ganas 5 días de acceso ilimitado.
                    </p>

                    <form onSubmit={handlePromoSubmit} className="mt-5 space-y-4">
                        <div>
                            <label htmlFor="tiktok-user" className="ds-label">Usuario de TikTok</label>
                            <input
                                id="tiktok-user"
                                type="text"
                                required
                                value={tiktokUsername}
                                onChange={(e) => setTiktokUsername(e.target.value)}
                                placeholder="@usuario"
                                className="field-input mt-1.5 h-11 w-full rounded-xl border border-slate-200 bg-white px-3.5 text-[13px] text-slate-900 placeholder:text-slate-400 dark:border-slate-700 dark:bg-slate-950/50 dark:text-white dark:placeholder:text-slate-500"
                            />
                        </div>
                        <div>
                            <label htmlFor="tiktok-url" className="ds-label">Enlace del video</label>
                            <input
                                id="tiktok-url"
                                type="url"
                                required
                                value={tiktokUrl}
                                onChange={(e) => setTiktokUrl(e.target.value)}
                                placeholder="https://www.tiktok.com/@usuario/video/123"
                                className="field-input mt-1.5 h-11 w-full rounded-xl border border-slate-200 bg-white px-3.5 text-[13px] text-slate-900 placeholder:text-slate-400 dark:border-slate-700 dark:bg-slate-950/50 dark:text-white dark:placeholder:text-slate-500"
                            />
                        </div>
                        <button
                            type="submit"
                            disabled={submittingPromo}
                            className="inline-flex h-11 w-full items-center justify-center rounded-xl bg-slate-900 px-4 text-[13px] font-medium text-white transition-colors hover:bg-slate-700 focus-ring disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
                        >
                            {submittingPromo ? 'Enviando…' : 'Enviar solicitud'}
                        </button>
                    </form>
                </section>

                <section className="flex flex-col rounded-2xl border border-slate-200/80 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 sm:p-6">
                    <h2 className="text-[16px] font-medium text-slate-900 dark:text-white">Historial de solicitudes</h2>
                    <div className="mt-4 flex-1 space-y-2 overflow-y-auto pr-0.5">
                        {loading ? (
                            <p className="py-8 text-center text-[13px] text-slate-500 dark:text-slate-400">Cargando…</p>
                        ) : promoHistory.length === 0 ? (
                            <div className="flex h-full min-h-32 flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 px-4 py-8 text-center dark:border-slate-700">
                                <p className="text-[13px] text-slate-500 dark:text-slate-400">Aún no has enviado solicitudes.</p>
                            </div>
                        ) : (
                            promoHistory.map(req => (
                                <div key={req.id} className="flex flex-col gap-2 rounded-xl border border-slate-200/80 p-3 dark:border-slate-800">
                                    <div className="flex items-center justify-between gap-3">
                                        <span className="truncate text-[13px] font-medium text-slate-800 dark:text-slate-200" title={req.tiktok_username}>
                                            {req.tiktok_username}
                                        </span>
                                        <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                            req.status === 'pending' ? 'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300' :
                                            req.status === 'approved' ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300' :
                                            'bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-300'
                                        }`}>
                                            {req.status === 'pending' ? 'En revisión' : req.status === 'approved' ? 'Aprobada' : 'Rechazada'}
                                        </span>
                                    </div>
                                    <div className="flex items-center justify-between">
                                        <span className="text-[11px] tabular-nums text-slate-400">{req.created_at.split(' ')[0]}</span>
                                        <a href={req.video_url} target="_blank" rel="noreferrer" className="text-[11px] text-slate-500 underline-offset-2 hover:underline dark:text-slate-400">
                                            Ver video
                                        </a>
                                    </div>
                                </div>
                            ))
                        )}
                    </div>
                </section>
            </div>

            <AnimatePresence>
                {alertModal.isOpen && alertModal.data && (
                    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/45 px-4 py-6">
                        <motion.div
                            initial={{ opacity: 0, y: 8 }}
                            animate={{ opacity: 1, y: 0 }}
                            exit={{ opacity: 0, y: 8 }}
                            className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 text-center shadow-xl dark:border-slate-700 dark:bg-slate-900"
                        >
                            <h3 className="text-[18px] font-medium text-slate-900 dark:text-white">
                                {alertModal.data.status === 'approved' ? 'Promoción aprobada' : 'Promoción rechazada'}
                            </h3>
                            <p className="mt-2 text-[13px] leading-relaxed text-slate-500 dark:text-slate-400">
                                Tu solicitud para <span className="font-medium text-slate-900 dark:text-slate-200">{alertModal.data.tiktok_username}</span> fue revisada.
                            </p>
                            <p className={`mt-4 rounded-xl border p-3 text-[13px] ${
                                alertModal.data.status === 'approved'
                                    ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/30 dark:text-emerald-300'
                                    : 'border-red-200 bg-red-50 text-red-800 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-300'
                            }`}>
                                {alertModal.data.status === 'approved'
                                    ? 'Se añadieron 5 días de acceso ilimitado a tu cuenta.'
                                    : 'El video no cumplió los requisitos. Puedes enviar uno nuevo.'}
                            </p>
                            <button
                                onClick={handleAcknowledgeAlert}
                                className="mt-5 inline-flex h-11 w-full items-center justify-center rounded-xl bg-slate-900 text-[13px] font-medium text-white hover:bg-slate-700 focus-ring dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
                            >
                                Entendido
                            </button>
                        </motion.div>
                    </div>
                )}
            </AnimatePresence>
        </div>
    );
}
