import Modal from './ui/Modal';
import { ModalButton, ModalCloseButton, ModalHeader, ModalSection } from './ui/ModalElements';

/**
 * Modal de ayuda de una consulta.
 *
 * `note` es un aviso adicional que se muestra destacado al final. Se usa, por
 * ejemplo, para la nota de confidencialidad de las medidas de protección.
 */
export default function HelpModal({ isOpen, onClose, title, description, details = [], note }) {
    return (
        <Modal showCloseButton={false} isOpen={isOpen} onClose={onClose} size="sm" panelClassName="overflow-hidden">
            <ModalCloseButton onClick={onClose} />

            <div className="space-y-5 p-5 pt-6">
                <ModalHeader
                    title={title}
                    description={description}
                    icon="help_outline"
                    tone="info"
                />

                {details.length > 0 && (
                    <ModalSection>
                        <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                            Características
                        </p>
                        <ul className="space-y-2">
                            {details.map((item, idx) => (
                                <li key={idx} className="flex items-start gap-2 text-sm leading-relaxed text-slate-700 dark:text-slate-300">
                                    <span className="material-icons-round mt-0.5 text-[16px] text-blue-600 dark:text-blue-300" aria-hidden="true">check_circle</span>
                                    <span>{item}</span>
                                </li>
                            ))}
                        </ul>
                    </ModalSection>
                )}

                {note && (
                    <div className="flex items-start gap-2.5 rounded-lg border border-amber-200 bg-amber-50 p-3 dark:border-amber-900/40 dark:bg-amber-950/20">
                        <span className="material-icons-round mt-0.5 shrink-0 text-[16px] text-amber-600 dark:text-amber-400">
                            warning
                        </span>
                        <p className="text-[11px] leading-relaxed text-amber-900 dark:text-amber-200">
                            {note}
                        </p>
                    </div>
                )}

                <ModalButton onClick={onClose} className="w-full">
                    Entendido
                </ModalButton>
            </div>
        </Modal>
    );
}
