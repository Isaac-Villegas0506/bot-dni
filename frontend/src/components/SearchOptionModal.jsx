import { useState } from 'react';
import Modal from './ui/Modal';
import { ModalButton, ModalCloseButton, ModalHeader } from './ui/ModalElements';

export default function SearchOptionModal({ isOpen, onClose, onConfirm, user, targetUser }) {
    const [searchType, setSearchType] = useState('basic');

    const handleConfirm = () => {
        onConfirm(searchType);
        onClose();
    };

    return (
        <Modal showCloseButton={false} isOpen={isOpen} onClose={onClose} size="md" panelClassName="overflow-hidden">
            <ModalCloseButton onClick={onClose} />

            <div className="space-y-5 p-5 pt-6">
                <ModalHeader
                    title="Selecciona el tipo de consulta"
                    description={`Para: ${targetUser?.nombre_completo || 'Usuario'}`}
                />

                <div className="space-y-3">
                    <Choice
                        checked={searchType === 'basic'}
                        onChange={() => setSearchType('basic')}
                        value="basic"
                        title="Datos básicos"
                        badge="Gratis"
                        description="Consulta estándar ilimitada."
                        tone="blue"
                    />

                    <Choice
                        checked={searchType === 'premium'}
                        onChange={() => setSearchType('premium')}
                        value="premium"
                        title="Datos premium"
                        description="Incluye fotos de rostro, firma y huellas."
                        note={!user ? 'Requiere iniciar sesión.' : (!user.is_premium ? '5 créditos cada 24 h (gratis).' : '')}
                        tone="amber"
                    />
                </div>
            </div>

            <div className="flex flex-col-reverse gap-2 border-t border-slate-100 p-5 sm:flex-row sm:justify-end dark:border-slate-800">
                <ModalButton onClick={onClose} variant="secondary">
                    Cancelar
                </ModalButton>
                <ModalButton onClick={handleConfirm}>
                    Consultar
                </ModalButton>
            </div>
        </Modal>
    );
}

function Choice({ checked, onChange, value, title, badge, description, note }) {
    const activeClass = 'border-slate-900 bg-slate-50/70 dark:border-white dark:bg-slate-800/40';
    const inactiveClass = 'border-slate-200 hover:border-slate-300 dark:border-slate-700 dark:hover:border-slate-600';

    return (
        <label className={`flex cursor-pointer items-start gap-3.5 rounded-xl border p-4 transition-colors ${checked ? activeClass : inactiveClass}`}>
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
                        <span className="rounded-md bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500 dark:bg-slate-800 dark:text-slate-400">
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
