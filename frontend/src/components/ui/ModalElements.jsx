import { DialogTitle } from '@headlessui/react';

const TONE_STYLES = {
    info: 'bg-primary/10 text-primary border-primary/20 dark:bg-primary-dark/15 dark:text-primary-dark dark:border-primary-dark/30',
    success: 'bg-emerald-50 text-emerald-700 border-emerald-100 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-900/60',
    warning: 'bg-amber-50 text-amber-700 border-amber-100 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-900/60',
    danger: 'bg-red-50 text-red-700 border-red-100 dark:bg-red-950/40 dark:text-red-300 dark:border-red-900/60',
    neutral: 'bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:border-slate-700',
};

const BUTTON_STYLES = {
    primary: 'bg-slate-900 text-white hover:bg-slate-800 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200',
    info: 'bg-primary text-white hover:bg-primary-hover dark:bg-primary-dark dark:hover:bg-primary-dark/80',
    success: 'bg-emerald-600 text-white hover:bg-emerald-700 dark:bg-emerald-500 dark:hover:bg-emerald-600',
    danger: 'bg-red-600 text-white hover:bg-red-700 dark:bg-red-500 dark:hover:bg-red-600',
    secondary: 'border border-slate-200 bg-white dark:bg-slate-900 text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800',
    ghost: 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800',
};

export function ModalCloseButton({ onClick, label = 'Cerrar', className = '' }) {
    return (
        <button
            type="button"
            onClick={onClick}
            aria-label={label}
            className={`absolute right-3 top-3 z-10 flex size-11 items-center justify-center rounded-full text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900 focus-ring dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white ${className}`}
        >
            <span className="material-icons-round text-[20px]" aria-hidden="true">close</span>
        </button>
    );
}

export function ModalIcon({ icon, tone = 'info', className = '' }) {
    return (
        <div
            className={`flex size-10 shrink-0 items-center justify-center rounded-xl border ${TONE_STYLES[tone] || TONE_STYLES.info} ${className}`}
            aria-hidden="true"
        >
            <span className="material-icons-round text-[24px]">{icon}</span>
        </div>
    );
}

export function ModalHeader({ title, description, icon, logo, tone = 'info', align = 'left', reserveCloseSpace = true, className = '' }) {
    const centered = align === 'center';
    const spacing = reserveCloseSpace ? (centered ? 'px-14' : 'pr-14') : '';

    return (
        <div className={`${centered ? 'items-center text-center' : 'items-start text-left'} flex flex-col gap-3 ${spacing} ${className}`}>
            {icon && <ModalIcon icon={icon} tone={tone} />}
            <div className="min-w-0 space-y-1">
                <div className={`flex items-center gap-2.5 ${centered ? 'justify-center' : ''}`}>
 {logo && (
 <img src={logo} alt="" className="h-8 w-auto max-w-[64px] shrink-0 object-contain sm:h-10" />
 )}
 <DialogTitle className={`min-w-0 font-semibold leading-snug tracking-[-0.01em] text-balance text-slate-900 dark:text-white ${logo ? 'text-[16px] sm:text-[17px]' : 'text-[17px]'}`}>
                    {title}
                </DialogTitle>
 </div>
                {description && (
                    <p className="text-[13px] leading-relaxed text-slate-500 text-pretty dark:text-slate-400">
                        {description}
                    </p>
                )}
            </div>
        </div>
    );
}

export function ModalButton({ children, variant = 'primary', className = '', type = 'button', ...props }) {
    return (
        <button
            type={type}
            className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-4 py-2 text-[13px] font-medium transition-colors focus-ring disabled:cursor-not-allowed disabled:opacity-60 ${BUTTON_STYLES[variant] || BUTTON_STYLES.primary} ${className}`}
            {...props}
        >
            {children}
        </button>
    );
}

export function ModalSection({ children, className = '' }) {
    return (
        <div className={`rounded-xl border border-slate-200/80 bg-slate-50 p-4 dark:border-slate-700/80 dark:bg-slate-800/40 ${className}`}>
            {children}
        </div>
    );
}
