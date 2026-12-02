import { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { getApiUrl } from '../utils/api';
import { motion, AnimatePresence } from 'framer-motion';
import { Z_INDEX } from '../lib/zIndex';

export default function PromoModal({ isOpen, onClose }) {
    const navigate = useNavigate();
    const [banners, setBanners] = useState([]);
    const [currentIndex, setCurrentIndex] = useState(0);
    const [loading, setLoading] = useState(true);
const panelRef = useRef(null);
const closeRef = useRef(null);

    const fetchBanners = useCallback(async () => {
        setLoading(true);
        try {
            const res = await fetch('/api/banners');
            if (res.ok) {
                const data = await res.json();
                setBanners(data);
                
                // Si no hay banners, cerramos automáticamente
                if (data.length === 0) {
                    onClose();
                }
            }
        } catch (error) {
            console.error("Error fetching banners:", error);
            onClose(); // Cerrar si falla para no bloquear
        } finally {
            setLoading(false);
        }
    }, [onClose]);

    useEffect(() => {
        if (isOpen) {
            fetchBanners();
        } else {
            // Reset state when closed
            setCurrentIndex(0);
        }
    }, [isOpen, fetchBanners]);

    // Auto slide every 5 seconds
    useEffect(() => {
        if (!isOpen || banners.length <= 1) return;
        
        const timer = setInterval(() => {
            setCurrentIndex(prev => (prev + 1) % banners.length);
        }, 5000);
        
        return () => clearInterval(timer);
    }, [isOpen, banners.length]);

// Focus trap, Escape y bloqueo de scroll mientras el modal está abierto
useEffect(() => {
if (!isOpen) return undefined;
const previous = document.activeElement;
const previousOverflow = document.body.style.overflow;
document.body.style.overflow = 'hidden';
const focusTimer = setTimeout(() => closeRef.current?.focus(), 0);
const handleKeyDown = (event) => {
if (event.key === 'Escape') { event.preventDefault(); onClose(); return; }
if (event.key !== 'Tab') return;
const nodes = [...(panelRef.current?.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])') || [])].filter((node) => !node.disabled && node.offsetParent !== null);
if (nodes.length === 0) return;
const first = nodes[0];
const last = nodes[nodes.length - 1];
if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
};
document.addEventListener('keydown', handleKeyDown);
return () => {
clearTimeout(focusTimer);
document.removeEventListener('keydown', handleKeyDown);
document.body.style.overflow = previousOverflow;
previous?.focus?.();
};
}, [isOpen, onClose]);

    if (!isOpen || banners.length === 0) return null;

    const currentBanner = banners[currentIndex];

  // El backend guarda el banner como "avif|jpeg" (principal|respaldo).
  // Se separan aquí para servir AVIF cuando el navegador lo soporta y caer
  // al JPEG en los que no. Los banners antiguos solo tienen una URL.
  const partir = (valor) => {
    if (!valor) return { principal: '', respaldo: '' };
    const [principal, respaldo] = String(valor).split('|');
    return { principal, respaldo: respaldo || principal };
  };
  const desk = partir(currentBanner?.image_url_desktop);
  const mob = partir(currentBanner?.image_url_mobile);
  const avifEscritorio = getApiUrl(desk.principal);
  const jpegEscritorio = getApiUrl(desk.respaldo);
  const avifMovil = getApiUrl(mob.principal);
  const jpegMovil = getApiUrl(mob.respaldo);


    const handleBannerClick = () => {
        onClose();
        if (currentBanner.target_url) {
            // Check if it's an external link or internal route
            if (currentBanner.target_url.startsWith('http')) {
                window.open(currentBanner.target_url, '_blank');
            } else {
                navigate(currentBanner.target_url);
            }
        }
    };

    const nextSlide = (e) => {
        e.stopPropagation();
        setCurrentIndex(prev => (prev + 1) % banners.length);
    };

    const prevSlide = (e) => {
        e.stopPropagation();
        setCurrentIndex(prev => (prev - 1 + banners.length) % banners.length);
    };

    return (
        <div 
            className="fixed inset-0 flex items-center justify-center bg-slate-950/70 px-4 py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))]"
            style={{ zIndex: Z_INDEX.modalAbove }}
            onClick={onClose}
        >
            <motion.div 
                initial={{ opacity: 0, scale: 0.95, y: 10 }}
                animate={{ opacity: 1, scale: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.95, y: 10 }}
                onClick={(e) => e.stopPropagation()}
                ref={panelRef} role="dialog" aria-modal="true" aria-label="Promociones" className="relative flex max-h-[90dvh] w-full max-w-4xl items-center justify-center overflow-hidden rounded-2xl shadow-none"
            >
                {/* Close Button */}
                <button
                    ref={closeRef} type="button" onClick={onClose}
                    aria-label="Cerrar promociones"
                    className="absolute right-3 top-3 z-50 flex size-9 items-center justify-center rounded-full bg-slate-950/60 text-white transition-colors hover:bg-slate-950/80 focus-ring"
                >
                    <span className="material-icons-round text-lg md:text-xl">close</span>
                </button>

                {loading ? (
                    <div className="w-full aspect-[4/5] md:aspect-[16/9] bg-slate-800 animate-pulse rounded-2xl flex items-center justify-center">
                        <span className="material-icons-round animate-spin text-white text-4xl">refresh</span>
                    </div>
                ) : (
                    <div 
                        className="relative group aspect-[4/5] w-full overflow-hidden rounded-2xl md:aspect-[21/9]"
                    >
                        <AnimatePresence mode="wait">
                            <motion.div
                                key={currentIndex}
                                initial={{ opacity: 0 }}
                                animate={{ opacity: 1 }}
                                exit={{ opacity: 0 }}
                                transition={{ duration: 0.3 }}
                                className="w-full h-full"
                            >
                                <picture className="w-full h-full block">
                                    <source type="image/avif" media="(max-width: 767px)" srcSet={avifMovil} />
                                    <source type="image/avif" media="(min-width: 768px)" srcSet={avifEscritorio} />
                                    <source type="image/jpeg" media="(max-width: 767px)" srcSet={jpegMovil} />
                                    <img
                                        src={jpegEscritorio}
                                        alt={currentBanner.title || 'Promoción'}
                                        className="w-full h-full object-cover"
                                    />
                                </picture>
                            </motion.div>
                        </AnimatePresence>
<button type="button" onClick={handleBannerClick} aria-label={`Abrir promoción: ${currentBanner.title || 'Promoción'}`} className="absolute inset-0 z-10 cursor-pointer focus-ring" />

                        {/* Navigation Arrows (only if multiple banners) */}
                        {banners.length > 1 && (
                            <>
                                <button 
                                    onClick={prevSlide}
                                    aria-label="Banner anterior"
                                    className="absolute z-20 left-2 top-1/2 flex size-9 -translate-y-1/2 items-center justify-center rounded-full bg-slate-950/60 text-white opacity-0 transition-opacity focus-visible:opacity-100 hover:bg-slate-950/80 focus-ring group-hover:opacity-100 md:left-4"
                                >
                                    <span className="material-icons-round">chevron_left</span>
                                </button>
                                <button 
                                    onClick={nextSlide}
                                    aria-label="Siguiente banner"
                                    className="absolute z-20 right-2 top-1/2 flex size-9 -translate-y-1/2 items-center justify-center rounded-full bg-slate-950/60 text-white opacity-0 transition-opacity focus-visible:opacity-100 hover:bg-slate-950/80 focus-ring group-hover:opacity-100 md:right-4"
                                >
                                    <span className="material-icons-round">chevron_right</span>
                                </button>

                                {/* Dots */}
                                <div className="absolute bottom-3 left-1/2 z-40 flex -translate-x-1/2 items-center gap-1.5 rounded-full bg-slate-950/50 px-2.5 py-1.5">
                                    {banners.map((_, idx) => (
                                        <button
                                            key={idx}
                                            onClick={(e) => { e.stopPropagation(); setCurrentIndex(idx); }}
                                            className={`transition-all duration-300 rounded-full ${
                                                idx === currentIndex 
                                                ? 'w-4 h-1.5 bg-white dark:bg-slate-900' 
                                                : 'w-1.5 h-1.5 bg-white/50 hover:bg-white/80'
                                            }`}
                                            aria-label={`Ir a banner ${idx + 1}`}
                                        />
                                    ))}
                                </div>
                            </>
                        )}
                    </div>
                )}
            </motion.div>
        </div>
    );
}
