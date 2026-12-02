import { motion } from 'framer-motion';

function DashboardSkeleton() {
    return (
        <div className="w-full animate-pulse space-y-6">
            <div className="space-y-2">
                <div className="h-6 w-40 rounded-md bg-slate-200 dark:bg-slate-800" />
                <div className="h-3 w-56 rounded-md bg-slate-100 dark:bg-slate-800/60" />
            </div>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                {[1, 2, 3, 4, 5, 6].map(i => (
                    <div key={i} className="h-[92px] rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900" />
                ))}
            </div>
            <div className="h-64 rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900" />
        </div>
    );
}

const TONE_MAP = {
    blue: 'bg-blue-50 text-blue-700 dark:bg-primary-dark/15 dark:text-primary-dark',
    emerald: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-400/10 dark:text-emerald-300',
    purple: 'bg-violet-50 text-violet-700 dark:bg-violet-400/10 dark:text-violet-300',
    amber: 'bg-amber-50 text-amber-700 dark:bg-amber-400/10 dark:text-amber-300',
};

export function StatCard({ title, value, icon, color = 'blue' }) {
    return (
        <div className="rounded-xl border border-slate-200/80 bg-white p-4 transition-colors hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-slate-700">
            <div className="flex items-center justify-between gap-2">
                <p className="truncate text-[11px] font-medium text-slate-500 dark:text-slate-400">{title}</p>
                <span className={'flex size-7 shrink-0 items-center justify-center rounded-lg ' + (TONE_MAP[color] || TONE_MAP.blue)}>
                    <span className="material-icons-round text-[15px]" aria-hidden="true">{icon}</span>
                </span>
            </div>
            <p className="mt-3 truncate text-[24px] font-medium leading-none tracking-[-0.02em] tabular-nums text-slate-900 dark:text-white">
                {value}
            </p>
        </div>
    );
}

export default function DashboardHome({ stats }) {
    if (!stats) return <DashboardSkeleton />;

    const { stats: mainStats, daily_searches } = stats;
    const hasChartData = daily_searches?.length > 0;
    const max = hasChartData ? Math.max(...daily_searches.map(d => d.count)) || 1 : 1;

    return (
        <div className="w-full space-y-5">
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                <div>
                    <h2 className="text-[22px] font-medium tracking-[-0.02em] text-slate-900 dark:text-white">Resumen</h2>
                    <p className="mt-0.5 text-[12px] text-slate-500 dark:text-slate-400">Métricas del sistema en tiempo real.</p>
                </div>
                <span className="inline-flex items-center gap-1.5 self-start rounded-full border border-slate-200 px-2.5 py-1 text-[11px] text-slate-500 dark:border-slate-700 dark:text-slate-400 sm:self-auto">
                    <span className="size-1.5 rounded-full bg-emerald-500" aria-hidden="true" />
                    Sistema operativo
                </span>
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                <StatCard title="Usuarios" value={(mainStats.total_users || 0).toLocaleString('es-PE')} icon="group" color="blue" />
                <StatCard title="Búsquedas" value={(mainStats.total_searches || 0).toLocaleString('es-PE')} icon="search" color="blue" />
                <StatCard title="Premium" value={mainStats.premium_users || 0} icon="workspace_premium" color="purple" />
                <StatCard title="Consultas hoy" value={(mainStats.today_searches || 0).toLocaleString('es-PE')} icon="today" color="blue" />
                <StatCard title="Planes vendidos" value={(mainStats.total_purchases || 0).toLocaleString('es-PE')} icon="shopping_cart" color="emerald" />
                <StatCard title="Ingresos" value={'S/ ' + Number(mainStats.total_revenue || 0).toLocaleString('es-PE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} icon="payments" color="amber" />
            </div>

            <section className="rounded-xl border border-slate-200/80 bg-white dark:border-slate-800 dark:bg-slate-900">
                <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3 dark:border-slate-800">
                    <div>
                        <h3 className="text-[13px] font-medium text-slate-900 dark:text-white">Consultas por día</h3>
                        <p className="mt-0.5 text-[11px] text-slate-400 dark:text-slate-500">Últimos 7 días</p>
                    </div>
                    <span className="material-icons-round text-[16px] text-slate-300 dark:text-slate-600" aria-hidden="true">trending_up</span>
                </div>

                {hasChartData ? (
                    <div className="px-4 pb-4 pt-6">
                        <div className="flex h-48 items-end gap-2 sm:gap-4">
                            {daily_searches.map((day, i) => {
                                const h = Math.max((day.count / max) * 100, 4);
                                return (
                                    <div key={i} className="group flex h-full flex-1 flex-col items-center justify-end gap-2">
                                        <span className="text-[10px] tabular-nums text-slate-400 opacity-0 transition-opacity group-hover:opacity-100 dark:text-slate-500">
                                            {day.count}
                                        </span>
                                        <motion.div
                                            initial={{ height: 0 }}
                                            animate={{ height: h + '%' }}
                                            transition={{ duration: 0.6, delay: i * 0.04, ease: [0.16, 1, 0.3, 1] }}
                                            className="w-full max-w-10 rounded-t bg-primary/25 transition-colors group-hover:bg-primary dark:bg-primary-dark/30 dark:group-hover:bg-primary-dark"
                                            title={day.count + ' consultas'}
                                        />
                                        <span className="text-[10px] capitalize text-slate-400 dark:text-slate-500">
                                            {new Date(day.date + 'T12:00:00').toLocaleDateString('es-PE', { weekday: 'short' })}
                                        </span>
                                    </div>
                                );
                            })}
                        </div>
                    </div>
                ) : (
                    <div className="flex flex-col items-center justify-center px-4 py-16 text-center">
                        <span className="material-icons-round text-[22px] text-slate-300 dark:text-slate-600" aria-hidden="true">insights</span>
                        <p className="mt-2 text-[12px] text-slate-500 dark:text-slate-400">Sin datos de actividad.</p>
                    </div>
                )}
            </section>
        </div>
    );
}
