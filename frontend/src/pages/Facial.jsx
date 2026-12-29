import { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useLoading } from '../context/LoadingContext';
import { getApiUrl, queryFetch, QUERY_TIMEOUTS } from '../utils/api';
import { useCreditCosts } from '../hooks/useCredits';
import PdfViewer from '../components/PdfViewer';
import UploadGuidelinesModal from '../components/UploadGuidelinesModal';
import AlertModal from '../components/AlertModal';
import { toast } from 'sonner';
import { createPortal } from 'react-dom';
import { ERRORES_CONSULTA, mensajeDeError } from '../utils/mensajes';

import ExitWithoutDownloadModal from '../components/ui/ExitWithoutDownloadModal';

export default function Facial() {
    const location = useLocation();
    const { user, token, refreshUser, openLoginModal } = useAuth();
    const { showLoading, hideLoading, registerAbort } = useLoading();
    const { getCost, loading: costsLoading } = useCreditCosts();
    const cost = getCost('busqueda_facial', 1);
    
    const [selectedFile, setSelectedFile] = useState(null);
    const [alert, setAlert] = useState({ isOpen: false, type: 'info', message: '' });
    const [previewUrl, setPreviewUrl] = useState(null);
    const [resultData, setResultData] = useState(null);
    const [pdfBlobUrl, setPdfBlobUrl] = useState(null);
    
    // Exit Logic States
    const [hasDownloaded, setHasDownloaded] = useState(false);
    const [showExitModal, setShowExitModal] = useState(false);
    const [exitCountDown, setExitCountDown] = useState(0);

    // Guidelines Modal States
    const [showGuidelines, setShowGuidelines] = useState(false);
    const [hasSeenGuidelines, setHasSeenGuidelines] = useState(false);

    useEffect(() => {
        if (location.state?.showUploadAlert) {
            toast.info("Por favor, sube la imagen nuevamente para repetir la búsqueda facial.");
            window.history.replaceState({}, document.title);
        }
    }, [location.state]);

    useEffect(() => {
        let timer;
        if (showExitModal && exitCountDown > 0) {
            timer = setInterval(() => {
                setExitCountDown(prev => prev - 1);
            }, 1000);
        }
        return () => clearInterval(timer);
    }, [showExitModal, exitCountDown]);

    useEffect(() => {
        if (resultData && resultData.file_path) {
            const fetchPdf = async () => {
                try {
                    const res = await fetch(getApiUrl(`/${resultData.file_path}`));
                    const blob = await res.blob();
                    const url = URL.createObjectURL(blob);
                    setPdfBlobUrl(url);
                } catch (err) {
                    console.error('Error fetching PDF blob:', err);
                }
            };
            fetchPdf();
        }
    }, [resultData]);

    useEffect(() => {
        return () => {
            if (pdfBlobUrl) URL.revokeObjectURL(pdfBlobUrl);
        };
    }, [pdfBlobUrl]);

    const handleFileChange = (e) => {
        const file = e.target.files[0];
        if (!file) return;
        
        const extension = file.name.split('.').pop().toLowerCase();
        const validExtensions = ['jpg', 'jpeg', 'png'];

        if ((file.type !== 'image/jpeg' && file.type !== 'image/png') || !validExtensions.includes(extension)) {
            toast.error(ERRORES_CONSULTA.imagenInvalida);
            return;
        }

        setSelectedFile(file);
        const reader = new FileReader();
        reader.onloadend = () => {
            setPreviewUrl(reader.result);
        };
        reader.readAsDataURL(file);
        setResultData(null);
    };

    const handleDragOver = (e) => {
        e.preventDefault();
        e.stopPropagation();
    };

    const handleDrop = (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (e.dataTransfer.files && e.dataTransfer.files[0]) {
            const file = e.dataTransfer.files[0];
            const extension = file.name.split('.').pop().toLowerCase();
            const validExtensions = ['jpg', 'jpeg', 'png'];

            if ((file.type !== 'image/jpeg' && file.type !== 'image/png') || !validExtensions.includes(extension)) {
                toast.error(ERRORES_CONSULTA.imagenInvalida);
                return;
            }
            setSelectedFile(file);
            const reader = new FileReader();
            reader.onloadend = () => {
                setPreviewUrl(reader.result);
            };
            reader.readAsDataURL(file);
            setResultData(null);
        }
    };

    const clearFile = () => {
        setSelectedFile(null);
        setPreviewUrl(null);
        setResultData(null);
        setPdfBlobUrl(null);
        setHasDownloaded(false);
    };

    const handleBackClick = () => {
        if (resultData && pdfBlobUrl && !hasDownloaded) {
            setExitCountDown(5);
            setShowExitModal(true);
        } else {
            clearFile();
        }
    };

    const confirmExit = () => {
        setShowExitModal(false);
        clearFile();
    };

    const downloadPdf = () => {
        setHasDownloaded(true);
        const a = document.createElement('a');
        a.href = pdfBlobUrl;
        a.download = resultData.file_path.split('/').pop() || 'resultado_facial.pdf';
        document.body.appendChild(a); 
        a.click(); 
        document.body.removeChild(a);
    };

    const handleSearch = async () => {
        if (!user) {
            openLoginModal();
            return;
        }
        if (!selectedFile) {
            setAlert({
                isOpen: true, type: 'warning', title: 'Falta la foto',
                message: ERRORES_CONSULTA.imagenFaltante,
                errorCode: 'INVALID_INPUT', field: 'image', retryable: false,
            });
            return;
        }

        try {
            showLoading(null, 'facial');

            const formData = new FormData();
            formData.append('image', selectedFile);

            const res = await queryFetch(getApiUrl('/api/facial/search'), {
                method: 'POST',
                headers: {
                    'Authorization': `Bearer ${token}`
                },
                body: formData
            }, { timeoutMs: QUERY_TIMEOUTS.facial, registerAbort });

            const data = await res.json();
            if (!res.ok) {
                const fallo = mensajeDeError(
                    { status: res.status, detail: data.detail, error_code: data.error_code, field: data.field },
                    'generico',
                );
                setAlert({
                    isOpen: true, type: fallo.type, title: fallo.title, message: fallo.message,
                    errorCode: fallo.errorCode, field: fallo.field, retryable: Boolean(fallo.retryable),
                });
                return;
            }

            setResultData(data.data);
            refreshUser(); // Actualizar créditos
            toast.success("Búsqueda completada con éxito.");

        } catch (error) {
            console.error(error);
            const fallo = mensajeDeError(error, 'generico');
            setAlert({
                isOpen: true, type: fallo.type, title: fallo.title, message: fallo.message,
                errorCode: fallo.errorCode, field: fallo.field, retryable: Boolean(fallo.retryable),
            });
        } finally {
            hideLoading();
        }
    };

    const parseResults = (rawText) => {
        if (!rawText) return [];
        const lines = rawText.split('\n');
        const matches = [];
        let currentMatch = null;

        lines.forEach(line => {
            const trimmed = line.trim();
            const titleMatch = trimmed.match(/•\s*\d+\s*[➣➤>]\s*(\d+)\s*「([\d.]+%?)」/);
            
            if (trimmed.startsWith('MEJOR MATCH')) {
                if (currentMatch) matches.push(currentMatch);
                currentMatch = {
                    dni: '',
                    percentage: '',
                    nombres: trimmed.split(':')[1]?.trim() || '',
                    apellidos: '',
                    edad: ''
                };
            } else if (titleMatch) {
                if (currentMatch) matches.push(currentMatch);
                currentMatch = {
                    dni: titleMatch[1],
                    percentage: titleMatch[2],
                    nombres: '',
                    apellidos: '',
                    edad: ''
                };
            } else if (currentMatch) {
                if (trimmed.includes('NOMBRES')) {
                    currentMatch.nombres = trimmed.split(/[➣➤>]/)[1]?.trim() || '';
                } else if (trimmed.includes('APELLIDOS')) {
                    currentMatch.apellidos = trimmed.split(/[➣➤>]/)[1]?.trim() || '';
                } else if (trimmed.includes('EDAD')) {
                    currentMatch.edad = trimmed.split(/[➣➤>]/)[1]?.trim() || '';
                } else if (trimmed.startsWith('DNI :')) {
                    currentMatch.dni = trimmed.split(':')[1]?.trim() || '';
                } else if (trimmed.startsWith('SIMILITUD :')) {
                    currentMatch.percentage = trimmed.split(':')[1]?.trim() || '';
                }
            }
        });
        if (currentMatch) matches.push(currentMatch);
        return matches;
    };

    const parsedMatches = parseResults(resultData?.raw_text);

    return (
        <div className="w-full max-w-4xl mx-auto flex flex-col items-center">
            
            <AlertModal
                isOpen={alert.isOpen}
                onClose={() => setAlert({ ...alert, isOpen: false })}
                type={alert.type}
                title={alert.title || null}
                message={alert.message}
                autoClose={true}
                duration={15000}
                errorCode={alert.errorCode || null}
                field={alert.field || null}
                retryable={Boolean(alert.retryable)}
            />

            {/* Encabezado de la página */}
            <header className="w-full border-b border-slate-200/80 pb-5 dark:border-slate-800">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
                    <div>
                        <h1 className="text-[26px] font-medium leading-tight tracking-[-0.03em] text-slate-900 dark:text-white">
                            Búsqueda facial
                        </h1>
                        <p className="mt-1 max-w-lg text-[13px] leading-relaxed text-slate-500 dark:text-slate-400">
                            Compara una fotografía con la base de datos nacional para encontrar coincidencias.
                        </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5 text-[12px] text-slate-500 dark:text-slate-400">
                        <span className="material-icons-round text-[15px] text-slate-400 dark:text-slate-500" aria-hidden="true">toll</span>
                        {costsLoading ? (
                            <span className="inline-block h-3.5 w-24 animate-pulse rounded bg-slate-200 dark:bg-slate-700" />
                        ) : (
                            <span>{cost} crédito{cost !== 1 ? 's' : ''} por consulta</span>
                        )}
                    </div>
                </div>
            </header>

            {/* Interfaz principal */}
            <div className="w-full bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 bg-white p-6 shadow-none dark:border-slate-800 dark:bg-slate-900 sm:p-10">
                
                {/* Upload Zone */}
                {!resultData && (
                    <motion.div 
                        initial={{ opacity: 0, y: 10 }}
                        animate={{ opacity: 1, y: 0 }}
                        className="flex flex-col items-center"
                    >
                        {!previewUrl ? (
                            <div 
                                className="relative w-full max-w-md cursor-pointer rounded-2xl border border-dashed border-slate-300 p-12 flex flex-col items-center justify-center transition-colors hover:border-slate-400 hover:bg-slate-50/60 dark:border-slate-700 dark:hover:border-slate-500 dark:hover:bg-slate-800/30 group"
                                onDragOver={handleDragOver}
                                onDrop={handleDrop}
                            >
                                <input 
                                    id="file-upload" 
                                    type="file" 
                                    accept="image/jpeg, image/png" 
                                    className="hidden" 
                                    onChange={handleFileChange}
                                    onClick={(e) => e.stopPropagation()}
                                />
                                <div className="mb-4 flex size-12 items-center justify-center rounded-xl bg-slate-100 dark:bg-slate-800">
                                    <span className="material-icons-round text-[22px] text-slate-500 dark:text-slate-400">add_photo_alternate</span>
                                </div>
                                <h2 id="facial-upload-title" className="mb-1 text-[14px] font-medium text-slate-900 dark:text-white">Subir fotografía</h2>
                                <p id="facial-upload-desc" className="text-center text-[12px] leading-relaxed text-slate-500 dark:text-slate-400">
                                    Arrastra una imagen o haz clic para explorar. Formatos soportados: JPG, PNG.
                                </p>
            <button
              type="button"
              onClick={() => {
                if (!hasSeenGuidelines) {
                  setShowGuidelines(true);
                } else {
                  document.getElementById('file-upload').click();
                }
              }}
              aria-labelledby="facial-upload-title"
              aria-describedby="facial-upload-desc"
              className="absolute inset-0 z-10 rounded-2xl focus-ring"
            />
                            </div>
                        ) : (
                            <div className="w-full max-w-md flex flex-col items-center">
                                <div className="relative mb-6 h-56 w-48 overflow-hidden rounded-2xl border border-slate-200 dark:border-slate-700 sm:h-64 sm:w-56">
                                    <img src={previewUrl} alt="Preview" className="w-full h-full object-cover" />
                                    <button 
                                        onClick={clearFile}
                                        className="absolute right-2 top-2 flex size-9 items-center justify-center rounded-full bg-slate-900/60 text-white transition-colors hover:bg-slate-900 focus-ring"
                                    >
                                        <span className="material-icons-round text-sm">close</span>
                                    </button>
                                </div>
                                
                                <button
                                    onClick={handleSearch}
                                    className="flex min-h-11 w-full items-center justify-center gap-2 rounded-xl bg-slate-900 px-6 text-[13px] font-medium text-white transition-colors hover:bg-slate-700 focus-ring dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200 sm:w-auto"
                                >
                                    <span className="material-icons-round">manage_search</span>
                                    Buscar coincidencia{costsLoading ? '' : ` (${cost} crédito${cost !== 1 ? 's' : ''})`}
                                </button>
                            </div>
                        )}
                    </motion.div>
                )}

                {/* Results Section */}
                <AnimatePresence>
                    {resultData && (
                        <motion.div
                            initial={{ opacity: 0, scale: 0.95 }}
                            animate={{ opacity: 1, scale: 1 }}
                            className="w-full flex flex-col items-center"
                        >
                            <div className="w-full flex items-center justify-between mb-6 pb-6 border-b border-slate-100 dark:border-slate-800">
                                <div className="flex items-center gap-3">
                                    <button 
                                        onClick={handleBackClick}
                                        className="min-h-[44px] min-w-[44px] rounded-lg border border-slate-200 bg-white dark:bg-slate-900 px-4 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-white dark:hover:bg-slate-700 flex items-center justify-center gap-2"
                                    >
                                        <span className="material-icons-round text-slate-400 text-[18px]">arrow_back</span>
                                        <span>Regresar</span>
                                    </button>
                                    <h2 className="hidden sm:flex text-xl font-semibold text-slate-800 dark:text-white items-center gap-2">
                                        <span className="material-icons-round text-emerald-600 dark:text-emerald-400">check_circle</span>
                                        Resultados de Búsqueda
                                    </h2>
                                </div>
                            </div>

                            <div className="w-full flex flex-col gap-8 max-w-3xl mx-auto">
                                {/* Target Image */}
                                <div className="flex flex-col items-center">
                                    <div className="w-48 h-48 sm:w-56 sm:h-56 mb-4 overflow-hidden rounded-2xl border border-slate-200 dark:border-slate-700">
                                        <img src={previewUrl} alt="Target" className="w-full h-full object-cover" />
                                    </div>
                                    <div className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 px-3 py-1 text-[10px] font-medium text-slate-500 dark:border-slate-700 dark:text-slate-400">
                                        <span className="material-icons-round text-sm">person_search</span>
                                        Imagen analizada
                                    </div>
                                </div>

                                {/* PDF Preview — funciona en desktop y móvil */}
                                {pdfBlobUrl && (
                                    <div className="w-full flex flex-col items-center">
                                        <h3 className="mb-3 text-[11px] font-medium text-slate-400">Vista Previa del Informe</h3>
                                        <PdfViewer
                                            url={pdfBlobUrl}
                                            height="500px"
                                            className="w-full"
                                        />
                                    </div>
                                )}

                                {/* Matches */}
                                <div className="flex flex-col gap-4 w-full">
                                    {parsedMatches.length > 0 ? (
                                        parsedMatches.map((match, idx) => (
                                            <div key={idx} className="flex items-center justify-between rounded-xl border border-slate-200 p-4 dark:border-slate-700">
                                                <div className="flex flex-col">
                                                    <span className="mb-1 text-[10px] font-medium text-slate-400">COINCIDENCIA #{idx + 1}</span>
                                                    <span className="text-[15px] font-medium text-slate-900 dark:text-white">{match.nombres} {match.apellidos}</span>
                                                    <div className="flex items-center gap-3 mt-1">
                                                        <span className="text-sm font-medium text-slate-600 dark:text-slate-300">DNI: <span className="font-bold">{match.dni}</span></span>
                                                        <span className="text-sm font-medium text-slate-600 dark:text-slate-300">EDAD: <span className="font-bold">{match.edad}</span></span>
                                                    </div>
                                                </div>
                                                <div className="flex flex-col items-center justify-center shrink-0 ml-4">
                                                    <div className="flex size-11 items-center justify-center rounded-full border border-slate-300 text-[11px] font-medium text-slate-600 dark:border-slate-600 dark:text-slate-300">
                                                        {match.percentage}
                                                    </div>
                                                    <span className="text-[10px] font-bold text-slate-400 mt-1">Similitud</span>
                                                </div>
                                            </div>
                                        ))
                                    ) : (
                                        <div className="flex h-full flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 p-6 text-center dark:border-slate-700">
                                            <span className="material-icons-round mb-2 text-[28px] text-slate-300 dark:text-slate-600">person_off</span>
                                            <span className="text-[12px] text-slate-500 dark:text-slate-400">No se encontraron coincidencias claras en la base de datos.</span>
                                        </div>
                                    )}
                                </div>

                                {/* Action Buttons */}
                                <div className="flex justify-center mt-2 w-full">
                                    {pdfBlobUrl && (
                                        <button
                                            onClick={downloadPdf}
                                            className="flex min-h-11 w-full items-center justify-center gap-2 rounded-xl bg-slate-900 px-5 text-[13px] font-medium text-white transition-colors hover:bg-slate-700 focus-ring dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200 sm:w-2/3"
                                        >
                                            <span className="material-icons-round text-[17px]">picture_as_pdf</span>
                                            Descargar informe PDF
                                        </button>
                                    )}
                                </div>
                            </div>
                        </motion.div>
                    )}
                </AnimatePresence>
            </div>

            {/* Exit Warning Modal */}
            <ExitWithoutDownloadModal
                isOpen={showExitModal}
                countdown={exitCountDown}
                onStay={() => setShowExitModal(false)}
                onExit={confirmExit}
            />

            {/* Upload Guidelines Modal */}
            {createPortal(
                <UploadGuidelinesModal 
                    isOpen={showGuidelines} 
                    onComplete={() => {
                        setShowGuidelines(false);
                        setHasSeenGuidelines(true);
                        // Using setTimeout to ensure modal unmounts completely before file dialog opens
                        setTimeout(() => {
                            document.getElementById('file-upload')?.click();
                        }, 50);
                    }} 
                />,
                document.body
            )}
        </div>
    );
}
