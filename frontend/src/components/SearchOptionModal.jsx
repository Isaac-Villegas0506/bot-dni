import { useState } from 'react';
import QueryConfirmModal from './ui/QueryConfirmModal';
import { formatCreditCost, useCreditCosts } from '../hooks/useCredits';

export default function SearchOptionModal({ isOpen, onClose, onConfirm, user, targetUser }) {
    const [searchType, setSearchType] = useState('basic');
    const { getCost } = useCreditCosts();
    const premiumCost = getCost('dni_premium', 1);
    const basicCost = getCost('dni_gratis', 0);
    const cost = searchType === 'premium' ? premiumCost : basicCost;

    const handleConfirm = () => {
        onConfirm(searchType);
        onClose();
    };

    return (
        <QueryConfirmModal
            isOpen={isOpen}
            onClose={onClose}
            onSubmit={handleConfirm}
            option={{
                title: 'Elige el tipo de consulta',
                desc: `Para: ${targetUser?.nombre_completo || 'Usuario'}`,
                icon: 'manage_search',
                color: 'bg-slate-900',
            }}
            fields={[]}
            cost={cost}
            submitLabel="Consultar"
            submitIcon="search"
            maxWidth="max-w-md"
            extra={(
                <div className="space-y-2.5" role="radiogroup" aria-label="Tipo de consulta">
                    <Choice
                        checked={searchType === 'basic'}
                        onChange={() => setSearchType('basic')}
                        value="basic"
                        title="Datos básicos"
                        badge={formatCreditCost(basicCost)}
                        description="Consulta estándar con la cuota gratuita."
                    />

                    <Choice
                        checked={searchType === 'premium'}
                        onChange={() => setSearchType('premium')}
                        value="premium"
                        title="Datos premium"
                        badge={formatCreditCost(premiumCost)}
                        description="Incluye fotos de rostro, firma y huellas."
                        note={!user ? 'Requiere iniciar sesión.' : undefined}
                    />
                </div>
            )}
            extraSummary={[{ label: 'Tipo', value: searchType === 'premium' ? 'Datos premium' : 'Datos básicos' }]}
        />
    );
}

function Choice({ checked, onChange, value, title, badge, description, note }) {
    const activeClass = 'border-slate-900 bg-slate-50/80 ring-1 ring-slate-900 dark:border-white dark:bg-slate-800/60 dark:ring-white';
    const inactiveClass = 'border-slate-200 hover:border-slate-300 hover:bg-slate-50/60 dark:border-slate-700 dark:hover:border-slate-600';

    return (
        <label className={`flex cursor-pointer items-start gap-3 rounded-2xl border p-3.5 transition-colors focus-within:ring-2 focus-within:ring-slate-400 ${checked ? activeClass : inactiveClass}`}>
            <div className={`mt-0.5 flex size-[18px] shrink-0 items-center justify-center rounded-full border ${checked ? 'border-slate-900 dark:border-white' : 'border-slate-300 dark:border-slate-600'}`}>
                {checked && <span className="size-2 rounded-full bg-slate-900 dark:bg-white" />}
            </div>
            <input
                type="radio"
                name="modalSearchType"
                value={value}
                checked={checked}
                onChange={onChange}
                className="sr-only"
            />
            <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[14px] font-medium text-slate-900 dark:text-white">{title}</span>
                    {badge && (
                        <span className="rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
                            {badge}
                        </span>
                    )}
                </div>
                <p className="mt-0.5 text-[12px] leading-relaxed text-slate-500 dark:text-slate-400">{description}</p>
                {note && <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">{note}</p>}
            </div>
        </label>
    );
}
