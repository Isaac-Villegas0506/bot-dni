import { motion, AnimatePresence } from 'framer-motion';
import { useState, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import AlertModal from './AlertModal';
import { BackButton } from './ui/ConsultSurface';
import { getApiUrl } from '../utils/api';
import { ERRORES_RED } from '../utils/mensajes';
import { piePromocional, WEB_URL } from '../utils/pdfMarca';

export default function ResultCard({ result: incomingResult, searchType, onOpenDonation, onBack }) {
    const [previewData, setPreviewData] = useState(null);
    const [c4Loading, setC4Loading] = useState(false);
    const [alertModal, setAlertModal] = useState({ isOpen: false, type: 'info', title: '', message: '' });
    const cardRef = useRef(null);
    const navigate = useNavigate();

    const baseResult = incomingResult.data || incomingResult || {};

    // Helper temprano: se usa antes de definir `hasValue` (que va más abajo)
    const hasValueSafe = (v) => v !== undefined && v !== null
        && String(v).trim() !== ''
        && String(v).trim() !== '-'

    // ── Normalización de imágenes de BitxData ──────────────────────────────
    // El bot premium devuelve `image_paths` (array) en lugar de `imagen_url`.
    // Para /dnif las 4 fotos son: [cara, huella?, huella?, firma?]; para los
    // DNI virtuales son [frontal, reverso]. Mapeamos a los campos que ya usa
    // esta tarjeta para que se muestren sin tocar el resto del componente.
    const paths = baseResult.image_paths || baseResult.data?.image_paths || [];
    const imagenes = { ...baseResult };
    if (paths.length > 0 && !imagenes.imagen_url) {
        imagenes.imagen_url = paths[0];                        // foto principal
    }
    // El backend ya entrega firma_imagen / huella_izquierda / huella_derecha
    // con el orden correcto (1 rostro, 2 firma, 3 huella izq, 4 huella der).
    // Solo rellenamos por posición cuando el backend NO los mandó (bots gratis,
    // DNI virtual frontal/reverso, etc.).
    if (!hasValueSafe(imagenes.firma_imagen) && paths.length >= 4) {
        imagenes.firma_imagen     = paths[1];
        imagenes.huella_izquierda = paths[2];
        imagenes.huella_derecha   = paths[3];
    } else if (paths.length > 1 && !hasValueSafe(imagenes.imagen_reverso)) {
        imagenes.imagen_reverso = paths[1];
    }

    const result = incomingResult.file_path
        ? { ...imagenes, file_path: incomingResult.file_path }
        : imagenes;

    const initials = `${result.nombres?.charAt(0) || ''}${result.apellidos?.charAt(0) || ''}`;

    // ── Ocultar campos sin datos ───────────────────────────────────────────
    // Los bots no devuelven siempre todos los campos. Mostrar "-" en cada
    // casilla deja la tarjeta llena de huecos vacíos.
    const hasValue = (v) => v !== undefined && v !== null
        && String(v).trim() !== ''
        && String(v).trim() !== '-'
        && String(v).trim().toUpperCase() !== 'N/A';

    // La sección de registro solo se pinta si algún campo tiene dato
    const hasRegistro = ['fecha_emision', 'fecha_inscripcion', 'fecha_caducidad', 'restriccion']
        .some((k) => hasValue(result[k]));

    // Biometría: solo si hay alguna imagen real
    const bioImgs = [result.firma_imagen, result.huella_izquierda, result.huella_derecha,
                     result.imagen_extra_1, result.imagen_extra_2];
    const hasBiometria = bioImgs.some((v) => hasValue(v));

    useEffect(() => {
        const handleEsc = (e) => {
            if (e.key === 'Escape') setPreviewData(null);
        };
        window.addEventListener('keydown', handleEsc);
        return () => window.removeEventListener('keydown', handleEsc);
    }, []);

    // jsPDF pesa ~350 KB y solo se necesita al pulsar "Descargar PDF".
    // Antes se importaba arriba y viajaba en el chunk de Home siempre.
    const loadJsPDF = async () => {
        const mod = await import('jspdf');
        return mod.default || mod.jsPDF;
    };

    const handleDownloadPDF = async () => {
        if (searchType === 'premium') {
            return await generatePremiumC4PDF();
        }
        try {
            const JsPDF = await loadJsPDF();
            const pdf = new JsPDF({ unit: 'pt', format: 'a4' });
            const W = pdf.internal.pageSize.getWidth();
            const H = pdf.internal.pageSize.getHeight();
            const M = 48;          // margen
            let y = M;

            // Foto del titular si el proveedor la devolvio. Se carga antes de
            // maquetar para reservar su hueco a la derecha de la cabecera.
            let foto = null;
            if (result.imagen_url) {
                try {
                    foto = await loadImgDataUrl(getApiUrl(result.imagen_url));
                } catch (e) {
                    console.warn('No se pudo cargar la foto para el PDF', e);
                }
            }
            const FOTO_W = 84;
            const FOTO_H = 110;
            const tituloAncho = foto ? W - M * 2 - FOTO_W - 16 : W - M * 2;

            // El PDF salia EN BLANCO: se creaba el documento y se guardaba sin
            // escribir ni una linea. Aqui se vuelca el resultado real.
            pdf.setFont('helvetica', 'bold');
            pdf.setFontSize(16);
            pdf.text('CONSULTA DNI', M, y);
            if (foto) {
                try {
                    pdf.addImage(foto, 'JPEG', W - M - FOTO_W, M - 4, FOTO_W, FOTO_H);
                    pdf.setDrawColor(210);
                    pdf.rect(W - M - FOTO_W, M - 4, FOTO_W, FOTO_H);
                } catch (e) {
                    console.warn('addImage fallo', e);
                }
            }
            y += 26;

            pdf.setFont('helvetica', 'normal');
            pdf.setFontSize(10);
            pdf.setTextColor(110);
            pdf.text(`DNI ${result.documento || ''}`, M, y);
            pdf.setTextColor(0);
            y += 8;
            // La foto termina en (M - 4 + FOTO_H). La regla horizontal se
            // dibuja debajo de ella; antes iba en y=82 y la atravesaba.
            if (foto) {
                y = Math.max(y, M - 4 + FOTO_H + 12);
            }
            pdf.setDrawColor(200);
            pdf.line(M, y, W - M, y);
            y += 22;

            const campos = [
                ['Nombres', result.nombres],
                ['Apellidos', result.apellidos],
                ['Documento', result.documento],
                ['Género', result.genero],
                ['Fecha de nacimiento', result.fecha_nacimiento],
                ['Edad', result.edad],
                ['Estado civil', result.estado_civil],
                ['Grado de instrucción', result.grado_instruccion || result.instruccion],
                ['Estatura', result.estatura],
                ['Padre', result.padre],
                ['Madre', result.madre],
                ['Nacimiento', [result.nacimiento_departamento, result.nacimiento_provincia, result.nacimiento_distrito].filter(Boolean).join(' / ')],
                ['Domicilio', [result.domicilio_departamento || result.departamento, result.domicilio_provincia || result.provincia, result.domicilio_distrito || result.distrito].filter(Boolean).join(' / ')],
                ['Dirección', result.direccion],
                ['Fecha de emisión', result.fecha_emision],
                ['Fecha de inscripción', result.fecha_inscripcion],
                ['Fecha de caducidad', result.fecha_caducidad],
                ['Restricción', result.restriccion],
                ['Ubigeo RENIEC', result.ubigeo_reniec],
                ['Ubigeo INEI', result.ubigeo_inei],
                ['Ubigeo SUNAT', result.ubigeo_sunat],
            ].filter(([, v]) => v !== undefined && v !== null && String(v).trim() !== '' && String(v).trim() !== 'N/A');

            for (const [label, valor] of campos) {
                if (y > H - M) {
                    pdf.addPage();
                    y = M;
                }
                pdf.setFont('helvetica', 'bold');
                pdf.setFontSize(9);
                pdf.setTextColor(110);
                pdf.text(String(label).toUpperCase(), M, y);
                pdf.setFont('helvetica', 'normal');
                pdf.setFontSize(11);
                pdf.setTextColor(0);
                const lineas = pdf.splitTextToSize(String(valor), tituloAncho);
                pdf.text(lineas, M, y + 13);
                y += 13 + lineas.length * 13 + 8;
            }

            // Pie con la marca y el enlace a la web
            piePromocional(pdf, { y: H - 56, linea: true });
            pdf.setFont('helvetica', 'normal');
            pdf.setFontSize(7);
            pdf.setTextColor(148, 163, 184);
            pdf.text(
                `Generado el ${new Date().toLocaleString('es-PE', { timeZone: 'America/Lima' })}`,
                M,
                H - 20,
            );

            pdf.save(`dni_${result.documento || 'consulta'}.pdf`);
        } catch (e) {
            console.error('Error generating PDF:', e);
        }
    };

    const generatePremiumC4PDF = async () => {
        try {
            setC4Loading(true);
            const JsPDF = await loadJsPDF();
            const pdf = new JsPDF({ unit: 'pt', format: 'a4' });
            const pageWidth = pdf.internal.pageSize.getWidth();
            const pageHeight = pdf.internal.pageSize.getHeight();
            
            const COLOR_HEADER = [0, 75, 135];
            const COLOR_BODY = [0, 91, 140];
            const COLOR_YELLOW = [255, 191, 0];
            
            const [foto, firma, huellaIzq, huellaDer, logoReniec, qrSecurity] = await Promise.all([
                result.imagen_url ? loadImgDataUrl(getApiUrl(result.imagen_url)) : Promise.resolve(null),
                result.firma_imagen ? loadImgDataUrl(getApiUrl(result.firma_imagen)) : Promise.resolve(null),
                result.huella_izquierda ? loadImgDataUrl(getApiUrl(result.huella_izquierda)) : Promise.resolve(null),
                result.huella_derecha ? loadImgDataUrl(getApiUrl(result.huella_derecha)) : Promise.resolve(null),
                loadImgDataUrl(window.location.origin + '/c4busPremiun/Reniec.png'),
                loadImgDataUrl(window.location.origin + '/c4busPremiun/qr-idperu.png')
            ]);

            pdf.setFillColor(COLOR_BODY[0], COLOR_BODY[1], COLOR_BODY[2]);
            pdf.rect(0, 0, pageWidth, pageHeight, 'F');

            pdf.setFillColor(COLOR_HEADER[0], COLOR_HEADER[1], COLOR_HEADER[2]);
            pdf.rect(0, 0, pageWidth, 100, 'F');
            if (logoReniec) {
                try {
                    pdf.addImage(logoReniec, 'PNG', 40, 15, 145, 75);
                } catch (e) { console.warn("Logo error", e); }
            }
            
            pdf.setTextColor(255, 255, 255);
            pdf.setFont('helvetica', 'bold');
            pdf.setFontSize(11);
            pdf.text('REGISTRO NACIONAL DE IDENTIFICACIÓN', 200, 35);
            pdf.text('Y ESTADO CIVIL', 200, 50);
            pdf.setFontSize(10);
            pdf.text('SERVICIO DE CONSULTA EN LÍNEA', 200, 75);
            
            pdf.setDrawColor(255, 255, 255);
            pdf.setLineWidth(1.5);
            pdf.line(40, 88, pageWidth - 40, 88);

            const marginX = 50;
            let currentY = 125;
            const rowStep = 17;
            const valueX = 200;

            const fields = [
                ['DNI:', `${result.documento} - ${result.digito_verificador || '0'}`],
                ['Apellido Paterno:', result.apellidos?.split(' ')[0] || '-'],
                ['Apellido Materno:', result.apellidos?.split(' ')[1] || '-'],
                ['Nombres:', result.nombres],
                ['Fecha de Nacimiento:', result.fecha_nacimiento],
                ['Departamento:', result.nacimiento_departamento],
                ['Provincia:', result.nacimiento_provincia],
                ['Distrito:', result.nacimiento_distrito],
                ['Nombre del Padre:', result.padre?.split(' ')[0] || '-'],
                ['Nombre de la Madre:', result.madre?.split(' ')[0] || '-'],
                ['Fecha de Emisión:', result.fecha_emision],
                ['Fecha de Inscripción:', result.fecha_inscripcion],
                ['Fecha de Caducidad:', result.fecha_caducidad],
                ['Estado Civil:', result.estado_civil],
                ['Edad:', `${result.edad || '-'} AÑOS`],
                ['Sexo:', result.genero],
                ['Grado de Instrucción:', result.grado_instruccion],
                ['Dirección:', result.direccion],
                ['Ubigeo Reniec:', result.ubigeo_reniec || 'N/A'],
                ['Ubigeo Inei:', result.ubigeo_inei || 'N/A'],
                ['Restricción:', result.restricciones || 'NINGUNA']
            ];

            fields.forEach(([label, value]) => {
                pdf.setFontSize(9);
                pdf.setFont('helvetica', 'bold');
                pdf.setTextColor(255, 255, 255);
                pdf.text(label, marginX, currentY);
                
                pdf.setTextColor(COLOR_YELLOW[0], COLOR_YELLOW[1], COLOR_YELLOW[2]);
                let valStr = String(value || '-').toUpperCase();
                if (valStr.length > 45) valStr = valStr.substring(0, 42) + '...';
                pdf.text(valStr, valueX, currentY);
                
                currentY += rowStep;
            });

            const rightX = pageWidth - 150;
            let imgY = 110;

            if (foto) {
                pdf.setDrawColor(200, 200, 200);
                pdf.rect(rightX, imgY, 110, 130);
                pdf.addImage(foto, 'JPEG', rightX + 2, imgY + 2, 106, 126);
            }
            imgY += 140;

            if (huellaIzq) {
                pdf.setDrawColor(200, 200, 200);
                pdf.rect(rightX, imgY, 110, 120);
                pdf.addImage(huellaIzq, 'JPEG', rightX + 2, imgY + 2, 106, 116);
            }
            imgY += 130;

            if (huellaDer) {
                pdf.setDrawColor(200, 200, 200);
                pdf.rect(rightX, imgY, 110, 120);
                pdf.addImage(huellaDer, 'JPEG', rightX + 2, imgY + 2, 106, 116);
            }
            imgY += 130;

            const signW = 160;
            const signH = 70;
            const signX = rightX - 25;
            pdf.setFillColor(255, 255, 255);
            pdf.rect(signX, imgY, signW, signH, 'F');
            pdf.setDrawColor(0, 0, 0);
            pdf.setLineWidth(1.5);
            pdf.rect(signX, imgY, signW, signH, 'D');
            
            if (firma) {
                pdf.addImage(firma, 'JPEG', signX + 5, imgY + 5, signW - 10, signH - 10);
            } else {
                pdf.setTextColor(0, 0, 0);
                pdf.setFontSize(20);
                pdf.text('x', signX + 10, imgY + 25);
                pdf.setFontSize(10);
                pdf.text('SIN FIRMA', signX + 50, imgY + 30);
                pdf.text('DISPONIBLE', signX + 50, imgY + 45);
            }

            const footerY = pageHeight - 160;
            pdf.setTextColor(255, 255, 255);
            pdf.setFontSize(9);
            pdf.text('Puedes verificar la información en línea:', 40, footerY);

            if (qrSecurity) {
                try {
                    pdf.setFillColor(255, 255, 255);
                    pdf.rect(60, footerY + 10, 75, 75, 'F');
                    pdf.addImage(qrSecurity, 'PNG', 62.5, footerY + 12.5, 70, 70);
                    pdf.setTextColor(255, 255, 255);
                    pdf.setFontSize(8);
                    pdf.text('Escanear QR', 68, footerY + 95);
                } catch (e) { console.warn("QR error", e); }
            }

            pdf.setFillColor(COLOR_HEADER[0], COLOR_HEADER[1], COLOR_HEADER[2]);
            pdf.rect(0, pageHeight - 30, pageWidth, 30, 'F');
            pdf.setTextColor(255, 255, 255);
            pdf.setFontSize(8);
            const now = new Date().toLocaleString('es-PE', { timeZone: 'America/Lima' });
            pdf.text(`Registro Nacional de Identificación y Estado Civil - RENIEC© 2016 ${now}`, pageWidth/2, pageHeight - 12, { align: 'center' });
            // Enlace de la web, discreto y dentro de la misma barra: este PDF
            // imita un documento oficial y no admite un bloque publicitario.
            pdf.setFontSize(6.5);
            pdf.setTextColor(200, 210, 225);
            pdf.text(WEB_URL, pageWidth - 12, pageHeight - 12, { align: 'right' });

            pdf.save(`C4_PREMIUM_${result.documento}.pdf`);
            setC4Loading(false);
        } catch (error) {
            console.error('Error premium PDF:', error);
            alert('Error al generar el C4 Premium');
            setC4Loading(false);
        }
    };

    const handleDownloadImage = async (url, filename) => {
        try {
            const res = await fetch(getApiUrl(url));
            const blob = await res.blob();
            const a = document.createElement('a');
            a.href = URL.createObjectURL(blob);
            a.download = filename;
            a.click();
            URL.revokeObjectURL(a.href);
        } catch (e) {
            console.error('Error downloading image', e);
        }
    };

    const loadImgDataUrl = (url) => new Promise((resolve) => {
        if (!url) return resolve(null);
        const img = new Image();
        img.crossOrigin = 'Anonymous';
        img.onload = () => {
            try {
                const canvas = document.createElement('canvas');
                canvas.width = img.width;
                canvas.height = img.height;
                const ctx = canvas.getContext('2d');
                ctx.drawImage(img, 0, 0);
                resolve(canvas.toDataURL('image/png'));
            } catch (e) {
                console.error("Canvas error", e);
                resolve(null);
            }
        };
        img.onerror = (e) => {
            console.error("Image load error", url, e);
            resolve(null);
        };
        const finalUrl = (url.startsWith('/') && !url.startsWith('/api')) 
            ? window.location.origin + url 
            : url;
        img.src = finalUrl;
    });

    const handleDownloadC4 = () => {
        if (searchType === 'premium') {
            generatePremiumC4PDF();
            return;
        }
        navigate('/generador', { 
            state: { 
                autoDni: result.documento, 
                autoOption: 'c4_azul' 
            } 
        });
    };

    const handleShare = async () => {
        const shareData = {
            title: `Ficha Reniec: ${result.documento}`,
            text: `📄 *Ficha Reniec*\n👤 ${result.nombres} ${result.apellidos}\n🆔 DNI: ${result.documento}\n🎂 Edad: ${result.edad || '-'} Años\n📍 ${result.distrito || '-'}, ${result.provincia || '-'}`
        };

        try {
            if (result.imagen_url && navigator.canShare && navigator.canShare({ files: [new File([], 'test.jpg')] })) {
                try {
                    const response = await fetch(getApiUrl(result.imagen_url));
                    const blob = await response.blob();
                    const file = new File([blob], `dni_${result.documento}.jpg`, { type: 'image/jpeg' });
                    await navigator.share({ ...shareData, files: [file] });
                    return;
                } catch (e) {
                    console.warn('Could not share image, falling back to text', e);
                }
            }
            if (navigator.share) {
                await navigator.share(shareData);
            } else {
                await navigator.clipboard.writeText(shareData.text);
                toast.success('Datos copiados al portapapeles');
            }
        } catch (error) {
            console.error('Error sharing:', error);
        }
    };

    const handleCopyDNI = (dni) => {
        if (!dni) return;
        navigator.clipboard.writeText(dni).then(() => toast.success('DNI copiado con éxito')).catch(() => toast.error(ERRORES_RED.generico));
    };

    if (!result) return null;

    return (
        <>
            <motion.main
                ref={cardRef}
                initial={{ opacity: 0, y: 16 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.97 }}
                transition={{ duration: 0.25, ease: [0.4, 0, 0.2, 1] }}
                className="mx-auto w-full min-w-0 max-w-md space-y-4 pb-20 sm:space-y-6 md:max-w-6xl"
            >
                {/* ── Barra de acciones ─────────────────────────────────────
                    Antes eran 4 botones en un `flex` sin wrap: en móvil se
                    salían de pantalla y quedaban pegados. Ahora es una barra
                    que envuelve (wrap), con separación real y agrupando a la
                    izquierda las acciones de documento y a la derecha las de
                    la ficha. En móvil cada grupo ocupa su propia fila. */}
                <div className="no-print mb-4 flex w-full flex-col gap-3 px-1 sm:mb-6 sm:flex-row sm:items-center sm:justify-between">
                    <div className="flex flex-wrap items-center gap-2">
                        {onBack && (
                            <BackButton onClick={onBack} />
                        )}

                        {searchType === 'premium' && (
                            <button
                                onClick={handleDownloadC4}
                                disabled={c4Loading}
                                className="flex min-h-[44px] items-center justify-center gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 text-sm font-bold text-amber-800 shadow-sm transition-colors hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-60 dark:border-amber-800 dark:bg-amber-950/25 dark:text-amber-300 dark:hover:bg-amber-950/40 md:px-5"
                            >
                                {c4Loading ? (
                                    <span>Generando...</span>
                                ) : (
                                    <>
                                        <span className="material-icons-round text-lg">badge</span>
                                        <span>Descargar C4</span>
                                    </>
                                )}
                            </button>
                        )}

                        {result.file_path && (
                            <button
                                onClick={async () => {
                                    try {
                                        const res = await fetch(getApiUrl(`/api/static/${result.file_path}`));
                                        const blob = await res.blob();
                                        const url = URL.createObjectURL(blob);
                                        const a = document.createElement('a');
                                        a.href = url;
                                        a.download = result.file_path.split('/').pop() || 'resultado.pdf';
                                        document.body.appendChild(a); 
                                        a.click(); 
                                        document.body.removeChild(a);
                                        URL.revokeObjectURL(url);
                                    } catch (err) {
                                        console.error('Error al descargar archivo:', err);
                                    }
                                }}
                                className="btn-primary-minimal px-4 text-sm md:px-5"
                            >
                                <span className="material-icons-round text-lg">download</span>
                                <span className="hidden sm:inline">Descargar archivo</span>
                                <span className="sm:hidden">Archivo</span>
                            </button>
                        )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                        <button
                            onClick={handleDownloadPDF}
                            className="flex min-h-[44px] flex-1 items-center justify-center gap-2 rounded-lg border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 shadow-sm transition-colors hover:bg-slate-50 focus-ring dark:border-slate-700 dark:bg-slate-800 dark:text-white dark:hover:bg-slate-700 sm:flex-none md:px-5"
                        >
                            <span className="material-icons-round text-lg">picture_as_pdf</span>
                            <span className="hidden sm:inline">Descargar PDF</span>
                            <span className="sm:hidden">PDF</span>
                        </button>

                        <button
                            onClick={handleShare}
                            className="flex min-h-[44px] flex-1 items-center justify-center gap-2 rounded-lg border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 shadow-sm transition-colors hover:bg-slate-50 focus-ring dark:border-slate-700 dark:bg-slate-800 dark:text-white dark:hover:bg-slate-700 sm:flex-none md:px-5"
                        >
                            <span className="material-icons-round text-lg">share</span>
                            <span className="hidden sm:inline">Compartir</span>
                            <span className="sm:hidden">Enviar</span>
                        </button>
                    </div>
                </div>

                <div className="bg-white dark:bg-slate-900 rounded-lg p-6 md:p-8 shadow-sm border border-slate-200 dark:border-slate-800 relative overflow-hidden transition-colors duration-300">
                    <div className="flex flex-col md:flex-row md:items-start md:gap-8">
                        <div className="flex justify-center md:justify-start mb-6 md:mb-0">
                        <div
                                onClick={() => result.imagen_url && setPreviewData({ url: result.imagen_url, filename: `foto_${result.documento}.jpg` })}
                                onKeyDown={(e) => { if ((e.key === 'Enter' || e.key === ' ') && result.imagen_url) setPreviewData({ url: result.imagen_url, filename: `foto_${result.documento}.jpg` }); }}
                                role={result.imagen_url ? 'button' : undefined}
                                tabIndex={result.imagen_url ? 0 : undefined}
                                aria-label={result.imagen_url ? 'Ver foto ampliada' : undefined}
                                className={`relative group rounded-lg overflow-hidden shadow-sm border border-slate-200 dark:border-slate-700 h-32 w-32 md:h-48 md:w-48 shrink-0 bg-slate-100 dark:bg-slate-800 ${result.imagen_url ? 'cursor-pointer hover:border-primary dark:hover:border-primary-dark transition-colors duration-300' : ''}`}
                            >
                                {result.imagen_url ? (
                                    <>
                                        <img
                                            src={getApiUrl(result.imagen_url)}
                                            alt="Foto"
                                            className="w-full h-full object-cover transition-transform duration-500 group-hover:scale-110"
                                        />
                                        <div className="absolute inset-0 bg-black/0 transition-colors group-hover:bg-black/20" />
                                    </>
                                ) : (
                                    <div className="w-full h-full flex items-center justify-center bg-primary text-white text-5xl font-bold">
                                        {initials}
                                    </div>
                                )}
                            </div>
                        </div>

                        <div className="flex-1 text-center md:text-left pt-2">
                            <h2 className="text-2xl md:text-4xl font-bold text-slate-900 dark:text-white leading-tight mb-2 tracking-tight uppercase">
                                {result.nombres}
                            </h2>
                            <p className="text-lg md:text-2xl font-semibold text-slate-600 dark:text-slate-300 mb-6 uppercase">
                                {result.apellidos}
                            </p>

                            {/* DNI y Género: mismas alturas y alineación a la
                                izquierda en ambas tarjetas. Antes Género iba
                                centrado y el botón de copiar (44px) descuadraba
                                la altura de la de DNI. */}
                            <div className="grid w-full max-w-sm grid-cols-2 gap-3 md:mx-0 md:max-w-md md:gap-4">
                                <div className="flex flex-col justify-between rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-800/60">
                                    <p className="mb-1 text-xs font-semibold text-slate-500 dark:text-slate-400">DNI</p>
                                    <div className="flex items-center gap-1.5">
                                        <p className="font-mono font-bold text-primary dark:text-primary-dark text-base md:text-xl">{result.documento}</p>
                                        <button
                                            onClick={() => handleCopyDNI(result.documento)}
                                            className="-mr-1.5 flex h-9 w-9 items-center justify-center rounded-lg text-slate-400 transition-[color,transform] hover:text-primary active:scale-90 dark:hover:text-primary-dark"
                                            aria-label="Copiar DNI"
                                            title="Copiar DNI"
                                        >
                                            <span className="material-icons-round text-[18px]">content_copy</span>
                                        </button>
                                    </div>
                                </div>
                                <div className="flex flex-col justify-between rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-800/60">
                                    <p className="mb-1 text-xs font-semibold text-slate-500 dark:text-slate-400">Género</p>
                                    <p className="font-bold text-slate-900 dark:text-white text-sm md:text-base">{result.genero || '—'}</p>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>

                {searchType === 'premium' && hasBiometria && (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4 bg-white dark:bg-slate-900 rounded-lg p-5 md:p-6 border border-slate-200 dark:border-slate-800 shadow-sm relative overflow-hidden">
                        <div className="md:col-span-2 flex items-center justify-between mb-2">
                            <div className="flex items-center gap-3">
                                <div>
                                    <h3 className="font-bold text-slate-900 dark:text-white text-lg">Biometría y Firmas</h3>
                                    <p className="text-xs text-slate-500 dark:text-slate-400 font-medium">Registros biométricos oficiales de RENIEC</p>
                                </div>
                            </div>
                            <span className="bg-amber-100 text-amber-600 dark:bg-amber-900/40 dark:text-amber-400 text-[10px] font-bold px-2 py-1 rounded-md border border-amber-200 dark:border-amber-700/50">Premium</span>
                        </div>
                        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 sm:gap-4 md:col-span-2">
                            <BioImageCard 
                                label="Firma" 
                                url={result.firma_imagen} 
                                onDownload={() => handleDownloadImage(result.firma_imagen, `firma_${result.documento}.jpg`)}
                                onPreview={() => setPreviewData({ url: result.firma_imagen, filename: `firma_${result.documento}.jpg` })}
                            />
                            <BioImageCard 
                                label="Huella Izquierda" 
                                url={result.huella_izquierda} 
                                onDownload={() => handleDownloadImage(result.huella_izquierda, `huella_izq_${result.documento}.jpg`)}
                                onPreview={() => setPreviewData({ url: result.huella_izquierda, filename: `huella_izq_${result.documento}.jpg` })}
                            />
                            <BioImageCard 
                                label="Huella Derecha" 
                                url={result.huella_derecha} 
                                onDownload={() => handleDownloadImage(result.huella_derecha, `huella_der_${result.documento}.jpg`)}
                                onPreview={() => setPreviewData({ url: result.huella_derecha, filename: `huella_der_${result.documento}.jpg` })}
                            />
                        </div>
                    </div>
                )}

                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                    <div className="bg-white dark:bg-slate-900 rounded-lg p-5 md:p-6 shadow-sm border border-gray-200 dark:border-gray-800 transition-colors duration-300 h-full">
                        <div className="flex items-center space-x-3 mb-6 border-b border-gray-100 dark:border-gray-800 pb-3">
                            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 dark:bg-primary-dark/15">
                                <span className="material-icons-round text-primary dark:text-primary-dark text-2xl">face</span>
                            </div>
                            <h3 className="font-bold text-slate-900 dark:text-white text-lg">Datos Personales</h3>
                        </div>
                        <div className="space-y-6">
                            <div className="grid grid-cols-2 gap-6">
                                {hasValue(result.fecha_nacimiento) && (
                                    <div>
                                        <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Nacimiento</p>
                                        <div className="flex items-center gap-2">
                                            <span className="material-icons-round text-slate-400 text-base">calendar_today</span>
                                            <p className="font-semibold text-slate-800 dark:text-slate-200 text-sm md:text-base">{result.fecha_nacimiento}</p>
                                        </div>
                                    </div>
                                )}
                                {hasValue(result.edad) && (
                                    <div>
                                        <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Edad</p>
                                        <p className="font-semibold text-slate-800 dark:text-slate-200 text-sm md:text-base">{result.edad} Años</p>
                                    </div>
                                )}
                            </div>
                            {searchType === 'premium' && (
                                <div className="grid grid-cols-2 gap-6 pt-2">
                                    {hasValue(result.estado_civil) && (
                                        <div>
                                            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Estado Civil</p>
                                            <p className="font-semibold text-slate-800 dark:text-slate-200 text-sm md:text-base">{result.estado_civil}</p>
                                        </div>
                                    )}
                                    {hasValue(result.genero) && (
                                        <div>
                                            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Género</p>
                                            <p className="font-semibold text-slate-800 dark:text-slate-200 text-sm md:text-base">{result.genero}</p>
                                        </div>
                                    )}
                                    {hasValue(result.grado_instruccion || result.instruccion) && (
                                        <div>
                                            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Instrucción</p>
                                            <p className="font-semibold text-slate-800 dark:text-slate-200 text-sm md:text-base">{result.grado_instruccion || result.instruccion}</p>
                                        </div>
                                    )}
                                    {hasValue(result.estatura) && (
                                        <div>
                                            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Estatura</p>
                                            <p className="font-semibold text-slate-800 dark:text-slate-200 text-sm md:text-base">{result.estatura}</p>
                                        </div>
                                    )}
                                    {hasValue(result.donacion_organos) && (
                                        <div className="col-span-2">
                                            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Donante de Órganos</p>
                                            <p className="font-semibold text-slate-800 dark:text-slate-200 text-sm md:text-base">{result.donacion_organos}</p>
                                        </div>
                                    )}
                                </div>
                            )}
                            {(result.padre || result.madre) && (
                                <div className="mt-5">
                                    <p className="mb-2.5 text-xs font-semibold text-slate-500 dark:text-slate-400">Filiación</p>
                                    {/* Padre y madre lado a lado en pantallas anchas:
                                        antes iban en una sola columna y se apilaban. */}
                                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                                        <div className="bg-slate-50 dark:bg-slate-800/60 p-4 rounded-xl border border-slate-200 dark:border-slate-700">
                                            <div className="flex items-center justify-between mb-2">
                                                <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Padre</p>
                                                {result.dni_padre && (
                                                    <span 
                                                        onClick={() => handleCopyDNI(result.dni_padre)}
                                                        className="cursor-pointer hover:bg-slate-300 dark:hover:bg-slate-600 transition-colors text-[10px] font-mono bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300 px-2 py-0.5 rounded-md"
                                                        title="Copiar DNI"
                                                    >
                                                        DNI: {result.dni_padre}
                                                    </span>
                                                )}
                                            </div>
                                            <p className="font-bold text-slate-800 dark:text-slate-200 text-sm md:text-base uppercase">{result.padre || 'No registrada'}</p>
                                        </div>
                                        <div className="bg-slate-50 dark:bg-slate-800/60 p-4 rounded-xl border border-slate-200 dark:border-slate-700">
                                            <div className="flex items-center justify-between mb-2">
                                                <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Madre</p>
                                                {result.dni_madre && (
                                                    <span 
                                                        onClick={() => handleCopyDNI(result.dni_madre)}
                                                        className="cursor-pointer hover:bg-slate-300 dark:hover:bg-slate-600 transition-colors text-[10px] font-mono bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300 px-2 py-0.5 rounded-md"
                                                        title="Copiar DNI"
                                                    >
                                                        DNI: {result.dni_madre}
                                                    </span>
                                                )}
                                            </div>
                                            <p className="font-bold text-slate-800 dark:text-slate-200 text-sm md:text-base uppercase">{result.madre || 'No registrada'}</p>
                                        </div>
                                    </div>
                                </div>
                            )}
                        </div>
                    </div>

                    <div className="bg-white dark:bg-slate-900 rounded-lg p-5 md:p-6 shadow-sm border border-gray-200 dark:border-gray-800 transition-colors duration-300 h-full flex flex-col">
                        <div className="flex items-center space-x-3 mb-6 border-b border-gray-100 dark:border-gray-800 pb-3">
                            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 dark:bg-primary-dark/15">
                                <span className="material-icons-round text-primary dark:text-primary-dark text-2xl">home</span>
                            </div>
                            <h3 className="font-bold text-slate-900 dark:text-white text-lg">Domicilio</h3>
                        </div>
                        <div className="flex flex-1 flex-col gap-4">
                            {/* Ubigeo: 3 columnas ya desde móvil; con 1 columna se
                                apilaban y dejaban el bloque muy alto. */}
                            <div className="grid grid-cols-3 gap-2 text-center">
                                <LocationBox label="Dpto" value={result.departamento} />
                                <LocationBox label="Prov" value={result.provincia} />
                                <LocationBox label="Dist" value={result.distrito} />
                            </div>
                            <div className="flex flex-col">
                                <p className="mb-2 text-xs font-semibold text-slate-500 dark:text-slate-400">Dirección completa</p>
                                <div className="flex items-start gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 transition-colors hover:bg-primary/5 dark:border-slate-700/50 dark:bg-slate-800/40 dark:hover:bg-primary-dark/10">
                                    <span className="material-icons-round mt-0.5 shrink-0 text-red-500">place</span>
                                    <p className="font-semibold leading-relaxed text-slate-800 dark:text-slate-200 text-sm md:text-base">
                                        {result.direccion || 'No registrada'}
                                    </p>
                                </div>
                            </div>
                        </div>
                    </div>

                    {searchType === 'premium' && hasRegistro && (
                        <div className="md:col-span-2 bg-white dark:bg-slate-900 rounded-lg p-5 md:p-6 shadow-sm border border-gray-200 dark:border-gray-800 transition-colors duration-300">
                            <div className="flex items-center space-x-3 mb-6 border-b border-gray-100 dark:border-gray-800 pb-3">
                                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 dark:bg-primary-dark/15">
                                    <span className="material-icons-round text-primary dark:text-primary-dark text-2xl">description</span>
                                </div>
                                <h3 className="font-bold text-slate-900 dark:text-white text-lg">Información de Registro</h3>
                            </div>
                            <div className="grid grid-cols-2 md:grid-cols-4 gap-6">
                                {hasValue(result.fecha_emision) && (
                                    <div>
                                        <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Emisión</p>
                                        <p className="font-semibold text-slate-800 dark:text-slate-200 text-sm md:text-base">{result.fecha_emision}</p>
                                    </div>
                                )}
                                {hasValue(result.fecha_inscripcion) && (
                                    <div>
                                        <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Inscripción</p>
                                        <p className="font-semibold text-slate-800 dark:text-slate-200 text-sm md:text-base">{result.fecha_inscripcion}</p>
                                    </div>
                                )}
                                {hasValue(result.fecha_caducidad) && (
                                    <div>
                                        <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Caducidad</p>
                                        <p className="font-semibold text-slate-800 dark:text-slate-200 text-sm md:text-base text-red-500 dark:text-red-400">{result.fecha_caducidad}</p>
                                    </div>
                                )}
                                {hasValue(result.restriccion) && (
                                    <div>
                                        <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Restricción</p>
                                        <p className="font-semibold text-slate-800 dark:text-slate-200 text-sm md:text-base">{result.restriccion}</p>
                                    </div>
                                )}
                            </div>
                        </div>
                    )}
                </div>

                {(result.ubigeo_reniec || result.ubigeo_sunat || result.ubigeo_inei) && (
                    <div className="bg-white dark:bg-slate-900 rounded-lg p-6 shadow-sm border border-gray-200 dark:border-gray-800 transition-colors duration-300">
                        <div className="flex items-center space-x-3 mb-6 border-b border-gray-100 dark:border-gray-800 pb-3">
                            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-emerald-50 dark:bg-emerald-900/30">
                                <span className="material-icons-round text-emerald-600 dark:text-emerald-400 text-2xl">map</span>
                            </div>
                            <h3 className="font-bold text-slate-900 dark:text-white text-lg">Ubigeos</h3>
                        </div>
                        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-center">
                            <div className="bg-slate-50 dark:bg-slate-800/60 p-3 rounded-xl border border-slate-200 dark:border-slate-700">
                                <p className="text-xs text-slate-500 dark:text-slate-400 uppercase font-bold mb-1">RENIEC</p>
                                <p className="font-mono font-bold text-slate-800 dark:text-slate-200">{result.ubigeo_reniec || '-'}</p>
                            </div>
                            <div className="bg-slate-50 dark:bg-slate-800/60 p-3 rounded-xl border border-slate-200 dark:border-slate-700">
                                <p className="text-xs text-slate-500 dark:text-slate-400 uppercase font-bold mb-1">SUNAT</p>
                                <p className="font-mono font-bold text-slate-800 dark:text-slate-200">{result.ubigeo_sunat || '-'}</p>
                            </div>
                            <div className="bg-slate-50 dark:bg-slate-800/60 p-3 rounded-xl border border-slate-200 dark:border-slate-700">
                                <p className="text-xs text-slate-500 dark:text-slate-400 uppercase font-bold mb-1">INEI</p>
                                <p className="font-mono font-bold text-slate-800 dark:text-slate-200">{result.ubigeo_inei || '-'}</p>
                            </div>
                            {searchType === 'premium' && (
                                <div className="bg-slate-50 dark:bg-slate-800/60 p-3 rounded-xl border border-slate-200 dark:border-slate-700">
                                    <p className="text-xs text-slate-500 dark:text-slate-400 uppercase font-bold mb-1">C. POSTAL</p>
                                    <p className="font-mono font-bold text-slate-800 dark:text-slate-200">{result.codigo_postal || '-'}</p>
                                </div>
                            )}
                        </div>
                    </div>
                )}

                <div className="flex justify-center w-full py-4 no-print">
                    <button
                        type="button"
                        onClick={onOpenDonation}
                        className="group flex items-center gap-2 px-5 py-2.5 min-h-[44px] rounded-lg transition-colors duration-200 bg-white dark:bg-slate-800 hover:bg-slate-50 dark:hover:bg-slate-700 shadow-sm hover:shadow-md"
                        style={{ border: '1.5px solid transparent', backgroundClip: 'padding-box', boxShadow: '0 0 0 1.5px #d946ef40, 0 2px 8px rgba(168,85,247,0.12)' }}
                    >
                        <span className="material-icons-round text-purple-500 text-lg group-hover:scale-110 transition-transform" aria-hidden="true">favorite</span>
                        <span className="text-sm font-bold text-slate-600 dark:text-slate-300">Apoya el proyecto con Yape</span>
                    </button>
                </div>

            </motion.main>

            <AlertModal
                isOpen={alertModal.isOpen}
                onClose={() => setAlertModal({ ...alertModal, isOpen: false })}
                title={alertModal.title}
                message={alertModal.message}
                type={alertModal.type}
            />

            {createPortal(
                <AnimatePresence>
                    {previewData && (
                        <motion.div
                            key="image-preview-modal"
                            initial={{ opacity: 0 }}
                            animate={{ opacity: 1 }}
                            exit={{ opacity: 0 }}
                            className="fixed inset-0 z-[99999] flex items-center justify-center bg-slate-950/70 backdrop-blur-md px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))] no-print"
                            onClick={() => setPreviewData(null)}
                        >
                            <motion.div
                                initial={{ scale: 0.9, opacity: 0 }}
                                animate={{ scale: 1, opacity: 1 }}
                                exit={{ scale: 0.9, opacity: 0 }}
                                transition={{ type: 'spring', damping: 25, stiffness: 300 }}
                                className="relative max-w-5xl max-h-full w-auto h-auto flex flex-col items-center justify-center"
                                onClick={(e) => e.stopPropagation()}
                            >
                                <div className="absolute -top-12 right-0 flex items-center gap-3">
                                    <button
                                        type="button"
                                        onClick={(e) => {
                                            e.stopPropagation();
                                            handleDownloadImage(previewData.url, previewData.filename);
                                        }}
                                        className="min-w-[44px] min-h-[44px] bg-white/20 hover:bg-primary text-white rounded-full transition-[background-color,transform] backdrop-blur-md border border-white/20 active:scale-90 shadow-lg flex items-center justify-center"
                                        aria-label="Descargar imagen"
                                        title="Descargar Imagen"
                                    >
                                        <span className="material-icons-round text-2xl">download</span>
                                    </button>
                                    <button
                                        type="button"
                                        onClick={(e) => {
                                            e.stopPropagation();
                                            setPreviewData(null);
                                        }}
                                        className="min-w-[44px] min-h-[44px] bg-white/20 hover:bg-red-500 text-white rounded-full transition-[background-color,transform] backdrop-blur-md border border-white/20 active:scale-90 shadow-lg flex items-center justify-center"
                                        aria-label="Cerrar vista previa"
                                        title="Cerrar"
                                    >
                                        <span className="material-icons-round text-2xl">close</span>
                                    </button>
                                </div>
                                <img
                                    src={getApiUrl(previewData.url)}
                                    alt="Vista Previa"
                                    className="max-w-full max-h-[85dvh] object-contain rounded-xl shadow-2xl border border-white/10"
                                />
                            </motion.div>
                        </motion.div>
                    )}
                </AnimatePresence>,
                document.body
            )}
        </>
    );
}

function LocationBox({ label, value }) {
    return (
        <div className="bg-slate-50 dark:bg-slate-800/60 rounded-lg p-3 border border-slate-200 dark:border-slate-700/50 hover:border-primary dark:hover:border-primary-dark transition-colors">
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">{label}</p>
            <p className="text-xs md:text-sm font-bold text-slate-900 dark:text-white truncate" title={value}>{value || '-'}</p>
        </div>
    );
}

function BioImageCard({ label, url, onDownload, onPreview }) {
    return (
        <div className="flex min-w-0 flex-col gap-2">
            {/* Etiqueta en caja baja y sin tracking (antes iba en mayúsculas
                espaciadas, que lee como etiqueta generada) */}
            <p className="truncate text-center text-xs font-semibold text-slate-500 dark:text-slate-400">{label}</p>
            <div 
                className={`group relative h-28 sm:h-32 md:h-36 bg-slate-50 dark:bg-slate-800 rounded-xl border border-slate-100 dark:border-slate-700 overflow-hidden shadow-sm transition-[box-shadow,border-color] hover:shadow-md hover:border-amber-200 dark:hover:border-amber-700/50 ${url ? 'cursor-pointer' : ''}`}
            >
                {url ? (
                    <>
                        <img 
                            src={getApiUrl(url)} 
                            alt={label} 
                            className="w-full h-full object-contain p-1.5 transition-transform duration-500 group-hover:scale-110" 
                        />
                        <button 
                            type="button"
                            onClick={onPreview}
                            className="absolute inset-0 bg-black/0 group-hover:bg-black/20 transition-[background-color,opacity] flex items-center justify-center opacity-0 group-hover:opacity-100 cursor-zoom-in z-0 w-full h-full border-none outline-none"
                        >
                            <span className="material-icons-round text-white text-3xl drop-shadow-md">zoom_in</span>
                        </button>
                        <button 
                            type="button"
                            onClick={(e) => {
                                e.stopPropagation();
                                e.preventDefault();
                                onDownload();
                            }}
                            className="absolute bottom-1.5 right-1.5 min-w-[44px] min-h-[44px] rounded-full bg-white dark:bg-slate-900 shadow-lg flex items-center justify-center text-slate-600 dark:text-slate-300 opacity-0 translate-y-2 group-hover:opacity-100 group-hover:translate-y-0 transition-[opacity,transform,background-color,color] hover:bg-amber-500 hover:text-white z-10"
                            aria-label={`Descargar ${label}`}
                            title="Descargar"
                        >
                            <span className="material-icons-round text-lg">download</span>
                        </button>
                    </>
                ) : (
                    <div className="w-full h-full flex flex-col items-center justify-center gap-1 opacity-20">
                        <span className="material-icons-round text-2xl">image_not_supported</span>
                        <span className="text-[8px] font-bold">N/A</span>
                    </div>
                )}
            </div>
        </div>
    );
}
