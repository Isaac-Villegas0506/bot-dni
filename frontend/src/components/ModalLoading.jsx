import { motion, AnimatePresence } from 'framer-motion';
import { useEffect, useMemo, useState } from 'react';
import Modal from './ui/Modal';
import { ModalButton, ModalCloseButton, ModalHeader, ModalSection } from './ui/ModalElements';
import { Z_INDEX } from '../lib/zIndex';

const getExpectedSeconds = (type, message) => {
    if (type === 'reniec') return 20;
    if (type === 'fiscalia') return 120; // Fiscalia can take a long time returning multiple cases
    if (type === 'delitos') return 60;
    if (type === 'policiales' || type === 'judiciales' || type === 'penales') return 25;
    if (type === 'vehiculos') return 20;
    if (type === 'telefonos') return 20;
    if (type === 'familiares') return 60; // Often produces PDFs
    if (type === 'metadata') return 60; // Info Global: reporte integrado en PDF
    if (type === 'facial') return 60;
    if (type === 'actas') return 90;
    if (type === 'sunat') return 60;
    if (type === 'propiedades') return 90;
    if (type === 'recetas') return 60; // RENIEC puede tardar en generar el acta

    if (!message) return 0;
    if (message.toUpperCase().includes('PDF')) return 60;
    if (message.includes('120s')) return 120;
    if (message.includes('50s')) return 50;
    return 15;
};

// 4 etapas de carga con ~5 variantes aleatorias cada una
const ALL_LOADING_PHRASES = {
    default: {
        stage1: [ // 0-3 segundos
            "Estableciendo conexión segura...",
            "Iniciando búsqueda en los registros...",
            "Preparando motores de búsqueda...",
            "Conectando con el servidor central...",
            "Analizando parámetros de entrada..."
        ],
        stage2: [ // 3-8 segundos
            "Consultando bases de datos gubernamentales...",
            "Cruzando información en tiempo real...",
            "Buscando coincidencias exactas...",
            "Verificando identidad en el sistema...",
            "Procesando grandes volúmenes de datos..."
        ],
        stage3: [ // 8-15 segundos
            "Aún buscando... esto puede tomar un momento...",
            "Recopilando antecedentes e historiales...",
            "Filtrando resultados encontrados...",
            "Validando la autenticidad de los datos...",
            "Consolidando el reporte de información..."
        ],
        stage4: [ // > 15 segundos
            "¡Casi listo! Dando formato al documento...",
            "Optimizando imágenes y certificados...",
            "Generando la vista final para ti...",
            "La búsqueda está tardando un poco, por favor espera...",
            "Ultimando detalles de tu consulta..."
        ]
    },
    reniec: {
        stage1: ["Conectando con RENIEC...", "Estableciendo conexión segura..."],
        stage2: ["Consultando padrón nacional...", "Verificando identidad..."],
        stage3: ["Cruzando datos biométricos...", "Recopilando información..."],
        stage4: ["Generando ficha RENIEC...", "Aún buscando... esto puede tomar un momento..."]
    },
    fiscalia: {
        stage1: ["Conectando con el Ministerio Público...", "Iniciando búsqueda de casos..."],
        stage2: ["Buscando antecedentes y denuncias...", "Consultando registros fiscales..."],
        stage3: ["Filtrando casos fiscales...", "Recopilando historiales..."],
        stage4: ["Consolidando reporte fiscal...", "Procesando documento..."]
    },
    policiales: {
        stage1: ["Conectando con la PNP...", "Estableciendo conexión..."],
        stage2: ["Consultando antecedentes policiales...", "Verificando base de datos PNP..."],
        stage3: ["Verificando requisitorias...", "Cruzando información..."],
        stage4: ["Generando certificado policial...", "Dando formato al documento..."]
    },
    judiciales: {
        stage1: ["Conectando con el Poder Judicial...", "Estableciendo conexión..."],
        stage2: ["Consultando antecedentes judiciales...", "Verificando registros..."],
        stage3: ["Verificando condenas...", "Cruzando información..."],
        stage4: ["Generando certificado judicial...", "Dando formato al documento..."]
    },
    penales: {
        stage1: ["Conectando con el INPE...", "Conectando con el Poder Judicial..."],
        stage2: ["Consultando antecedentes penales...", "Verificando registros..."],
        stage3: ["Verificando registros penitenciarios...", "Cruzando información..."],
        stage4: ["Generando certificado penal...", "Dando formato al documento..."]
    },
    vehiculos: {
        stage1: ["Conectando con SUNARP y MTC...", "Preparando consulta..."],
        stage2: ["Consultando registro vehicular...", "Buscando placa..."],
        stage3: ["Verificando papeletas y SOAT...", "Recopilando historial..."],
        stage4: ["Consolidando información del vehículo...", "Generando reporte..."]
    },
    telefonos: {
        stage1: ["Conectando con operadoras de telecomunicaciones...", "Iniciando consulta..."],
        stage2: ["Verificando titularidad de la línea...", "Consultando registros..."],
        stage3: ["Buscando líneas asociadas...", "Cruzando información..."],
        stage4: ["Generando reporte telefónico...", "Consolidando reporte..."]
    },
    // Actas RENIEC: el texto cambia según el acta que se esté generando.
    actas: {
        stage1: ["Conectando con RENIEC...", "Abriendo el registro civil..."],
        stage2: ["Buscando el acta en el archivo digital...", "Verificando el DNI en el padrón..."],
        stage3: ["Validando la partida...", "Sellando el documento..."],
        stage4: ["Generando el PDF del acta...", "Esto puede tardar un momento..."]
    },
    acta_nacimiento: {
        stage1: ["Conectando con RENIEC...", "Abriendo el registro civil..."],
        stage2: ["Buscando la partida de nacimiento...", "Verificando el titular..."],
        stage3: ["Validando el acta digital...", "Aplicando sello oficial..."],
        stage4: ["Generando el PDF del acta...", "Casi listo..."]
    },
    acta_defuncion: {
        stage1: ["Conectando con RENIEC...", "Consultando el registro civil..."],
        stage2: ["Buscando el acta de defunción...", "Verificando la fecha indicada..."],
        stage3: ["Validando el registro...", "Aplicando sello oficial..."],
        stage4: ["Generando el PDF del acta...", "Casi listo..."]
    },
    acta_matrimonio: {
        stage1: ["Conectando con RENIEC...", "Consultando el registro civil..."],
        stage2: ["Buscando el acta matrimonial...", "Verificando ambos cónyuges..."],
        stage3: ["Cruzando los DNI...", "Validando la fecha de celebración..."],
        stage4: ["Generando el PDF del acta...", "Casi listo..."]
    },
    recetas: {
        stage1: ["Conectando con el sistema de salud...", "Validando los datos del paciente..."],
        stage2: ["Generando la receta digital...", "Asignando código de receta..."],
        stage3: ["Aplicando formato oficial...", "Verificando los medicamentos..."],
        stage4: ["Creando el PDF de la receta...", "Casi listo..."]
    },
    propiedades: {
        stage1: ["Conectando con SUNARP...", "Validando la placa..."],
        stage2: ["Consultando el registro de propiedad vehicular...", "Buscando la partida..."],
        stage3: ["Recuperando datos del vehículo...", "Verificando propietarios..."],
        stage4: ["Generando el documento...", "Casi listo..."]
    },
    sunat: {
        stage1: ["Conectando con SUNAT...", "Validando el documento..."],
        stage2: ["Consultando el padrón de contribuyentes...", "Buscando el RUC..."],
        stage3: ["Verificando estado y condición...", "Cruzando información..."],
        stage4: ["Generando la ficha RUC...", "Casi listo..."]
    },
    requisitorias: {
        stage1: ["Conectando con la PNP...", "Estableciendo conexión..."],
        stage2: ["Consultando el registro de requisitorias...", "Verificando el DNI..."],
        stage3: ["Cruzando información policial...", "Buscando órdenes vigentes..."],
        stage4: ["Generando el certificado...", "Dando formato al documento..."]
    }
};

const getRandomPhrase = (stageArray) => stageArray[Math.floor(Math.random() * stageArray.length)];

export default function ModalLoading({ loading, showDonation, onClose, onCancel, customMessage = null, loadingType = 'default', startedAt = 0 }) {
    const [showQRViewer, setShowQRViewer] = useState(false);
    const [now, setNow] = useState(() => Date.now());
    const phrases = useMemo(
        () => ALL_LOADING_PHRASES[loadingType] || ALL_LOADING_PHRASES['default'],
        [loadingType],
    );
    const totalSeconds = getExpectedSeconds(loadingType, customMessage);

    useEffect(() => {
        let syncTimer;
        if (!loading && !showDonation) {
            syncTimer = setTimeout(() => setShowQRViewer(false), 0);
        }
        return () => clearTimeout(syncTimer);
    }, [loading, showDonation]);

    // Cada consulta arranca su cronómetro en cero (startedAt lo fija el
    // contexto en showLoading); antes la segunda consulta heredaba el
    // progreso y las frases de la anterior.
    useEffect(() => {
        if (!loading) return;

        const timer = setInterval(() => {
            setNow(Date.now());
        }, 1000);

        return () => clearInterval(timer);
    }, [loading]);

    const elapsedTime = loading ? Math.max(0, Math.floor((now - startedAt) / 1000)) : 0;

    // Las etapas se escalan al tiempo esperado de cada consulta y la frase
    // solo cambia al cambiar de etapa (antes se re-sortearía cada segundo).
    const stage = useMemo(() => {
        const base = totalSeconds > 0 ? totalSeconds : 15;
        if (elapsedTime < base * 0.15) return 1;
        if (elapsedTime < base * 0.4) return 2;
        if (elapsedTime < base * 0.75) return 3;
        return 4;
    }, [elapsedTime, totalSeconds]);

    const currentPhrase = useMemo(
        () => getRandomPhrase(phrases[`stage${stage}`]),
        [stage, phrases],
    );

    const openQRViewer = () => setShowQRViewer(true);
    const handleQRKeyDown = (event) => {
        if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            openQRViewer();
        }
    };

    let progress = 0;
    if (totalSeconds > 0) {
        // Use an asymptotic approach to slowly inch towards 99%
        // Math.exp(-elapsedTime / tau) creates a decay curve.
        // We'll use tau = totalSeconds / 3 so it reaches ~95% near totalSeconds.
        const tau = Math.max(totalSeconds / 3, 5); 
        const asymptoticProgress = 100 * (1 - Math.exp(-elapsedTime / tau));
        
        progress = Math.min(asymptoticProgress, 99); // Never exceed 99% just from time
        
        // Snap to 100 if no longer loading
        if (!loading) {
            progress = 100;
        }
    }

    return (
        <>
            <Modal showCloseButton={false}
                isOpen={loading || showDonation}
                onClose={onClose}
                size="sm"
                panelClassName="overflow-hidden md:max-w-3xl"
                closeOnOverlay={false}
            >
                {showDonation && !loading && <ModalCloseButton onClick={onClose} />}

                <div className="p-5 md:p-8">
                    {loading ? (
                        <div className="grid grid-cols-1 gap-6 md:grid-cols-2 md:gap-8">
                            <div className="flex flex-col items-center justify-center space-y-5 text-center md:border-r md:border-slate-200 md:pr-6 dark:md:border-slate-700">
                                <div className="relative">
                                    <div className="h-20 w-20 rounded-full border-4 border-slate-200 dark:border-slate-700" aria-hidden="true" />
                                    <div className="absolute inset-0 h-20 w-20 animate-spin rounded-full border-4 border-transparent border-t-primary dark:border-t-primary-dark" aria-hidden="true" />
                                    {totalSeconds > 0 && (
                                        <div className="absolute inset-0 flex items-center justify-center">
                                            <span className="text-xl font-bold text-primary dark:text-primary-dark">{Math.floor(progress)}%</span>
                                        </div>
                                    )}
                                </div>

                                <div className="min-h-[80px] w-full flex flex-col items-center justify-center">
                                    <AnimatePresence mode="wait">
                                        <motion.div
                                            key={currentPhrase}
                                            initial={{ opacity: 0, y: 5 }}
                                            animate={{ opacity: 1, y: 0 }}
                                            exit={{ opacity: 0, y: -5 }}
                                            transition={{ duration: 0.3 }}
                                            className="w-full"
                                        >
                                            <ModalHeader
                                                title={customMessage || 'Buscando datos...'}
                                                description={currentPhrase}
                                                tone="info"
                                                align="center"
                                                reserveCloseSpace={false}
                                            />
                                        </motion.div>
                                    </AnimatePresence>
                                </div>

                                {totalSeconds > 0 && (
                                    <div className="h-2 w-full overflow-hidden rounded-full border border-slate-200 bg-slate-100 dark:border-slate-700 dark:bg-slate-800" aria-hidden="true">
                                        <motion.div
                                            className="h-full w-full origin-left bg-primary dark:bg-primary-dark"
                                            initial={{ scaleX: 0 }}
                                            animate={{ scaleX: progress / 100 }}
                                            transition={{ duration: 1, ease: 'linear' }}
                                        />
                                    </div>
                                )}

                                {onCancel && (
                                    <button
                                        type="button"
                                        onClick={onCancel}
                                        className="min-h-[44px] rounded-lg px-4 text-sm font-semibold text-slate-500 transition-colors hover:text-slate-900 dark:text-slate-400 dark:hover:text-white"
                                    >
                                        Cancelar consulta
                                    </button>
                                )}
                            </div>

                            <div className="flex flex-col items-center justify-center space-y-4 text-center">
                                <button
                                    type="button"
                                    onClick={openQRViewer}
                                    onKeyDown={handleQRKeyDown}
                                    aria-label="Ver QR de donación ampliado"
                                    className="rounded-lg border border-slate-200 bg-white p-2 shadow-sm transition-colors hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-primary focus:ring-offset-2 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700 dark:focus:ring-offset-slate-900"
                                >
                                    <img src="/yape-qr.png" alt="Código QR de donación por Yape" className="mx-auto h-28 w-28 object-contain md:h-40 md:w-40" />
                                </button>

                                <ModalSection className="w-full text-center">
                                    <div className="mb-2 flex items-center justify-center gap-2">
                                        <h3 className="font-bold text-slate-900 dark:text-white">¿Nos apoyas?</h3>
                                    </div>
                                    <p className="mb-3 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
                                        Tu apoyo mantiene este servicio gratuito.
                                    </p>
                                    <div className="rounded-lg border border-slate-200 bg-white p-3 text-left dark:border-slate-700 dark:bg-slate-900">
                                        <p className="text-sm font-bold text-slate-900 dark:text-white">YER** VIL.</p>
                                        <span className="mt-2 inline-flex rounded-md bg-primary px-2 py-0.5 text-xs font-bold text-white">Yape</span>
                                    </div>
                                </ModalSection>
                            </div>
                        </div>
                    ) : (
                        <div className="space-y-6">
                            <ModalHeader
                                title="Apoya el proyecto"
                                description="Tu apoyo es vital para mantener este servicio gratuito para todos."
                                tone="info"
                                align="center"
                            />

                            <div className="grid grid-cols-1 gap-5 md:grid-cols-2 md:items-center">
                                <button
                                    type="button"
                                    onClick={openQRViewer}
                                    onKeyDown={handleQRKeyDown}
                                    aria-label="Ver QR de donación ampliado"
                                    className="mx-auto rounded-lg border border-slate-200 bg-white p-2 shadow-sm transition-colors hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-primary focus:ring-offset-2 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700 dark:focus:ring-offset-slate-900"
                                >
                                    <img src="/yape-qr.png" alt="Código QR de donación por Yape" className="h-48 w-48 object-contain md:h-64 md:w-64" />
                                </button>

                                <ModalSection className="space-y-4">
                                    <div>
                                        <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Titular</p>
                                        <p className="mt-1 text-lg font-bold text-slate-900 dark:text-white">YER** VIL.</p>
                                    </div>
                                    <span className="inline-flex rounded-md bg-primary px-2.5 py-1 text-xs font-bold text-white">
                                        Yape
                                    </span>
                                    <p className="text-sm text-slate-500 dark:text-slate-400">
                                        Toca el QR para ampliarlo.
                                    </p>
                                </ModalSection>
                            </div>

                            <ModalButton onClick={onClose} className="w-full">
                                Cerrar y continuar
                            </ModalButton>
                        </div>
                    )}
                </div>
            </Modal>

            <Modal showCloseButton={false}
                isOpen={showQRViewer}
                onClose={() => setShowQRViewer(false)}
                size="sm"
                zIndex={Z_INDEX.modalAbove}
                panelClassName="overflow-hidden"
            >
                <ModalCloseButton onClick={() => setShowQRViewer(false)} label="Cerrar visor de QR" />

                <div className="space-y-4 p-6 pt-14 text-center">
                    <ModalHeader
                        title="Código QR Yape"
                        description="Escanea el código QR con Yape."
                        tone="info"
                        align="center"
                        reserveCloseSpace={false}
                    />
                    <img src="/yape-qr.png" alt="Código QR Yape" className="h-auto w-full object-contain" />
                </div>
            </Modal>
        </>
    );
}
