export default function PageHeader({ title, description }) {
    return (
        <header className="w-full px-4 pb-6 pt-1">
            <div className="flex flex-col gap-2 border-b border-slate-200/80 pb-4 dark:border-slate-800 sm:flex-row sm:items-end sm:justify-between sm:gap-8">
                <h1 className="text-[26px] font-medium leading-tight tracking-[-0.025em] text-slate-900 dark:text-white sm:text-[30px]">{title}</h1>
                {description && (
                    <p className="max-w-sm text-[13px] leading-relaxed text-slate-500 dark:text-slate-400 sm:text-right">{description}</p>
                )}
            </div>
        </header>
    );
}
