import { useEffect, useRef, useState } from 'react';
import Modal from '../ui/Modal';
import { getApiUrl } from '../../utils/api';
import { Z_INDEX } from '../../lib/zIndex';

function useReceiptImage(purchaseId, thumbnail = false, enabled = true) {
 const [state, setState] = useState({ key: '', status: 'loading', url: null, kind: null });
 const [attempt, setAttempt] = useState(0);
 const requestKey = purchaseId && enabled ? `${purchaseId}:${thumbnail}:${attempt}` : '';

 useEffect(() => {
 if (!purchaseId || !enabled) return undefined;
 let active = true;
 let objectUrl = null;
 const controller = new AbortController();
 const token = localStorage.getItem('token');
 const suffix = thumbnail ? '?thumbnail=true' : '';

 fetch(getApiUrl(`/api/admin/purchases/${purchaseId}/receipt${suffix}`), {
 headers: token ? { Authorization: `Bearer ${token}` } : {},
 signal: controller.signal,
 })
 .then(async (response) => {
 if (!response.ok) {
 const error = new Error('Receipt request failed');
 error.status = response.status;
 throw error;
 }
 const blob = await response.blob();
 if (!blob.type.startsWith('image/')) throw new Error('Unexpected receipt type');
 if (!active) return;
 objectUrl = URL.createObjectURL(blob);
 setState({ key: requestKey, status: 'ready', url: objectUrl, kind: null });
 })
 .catch((error) => {
 if (!active || error.name === 'AbortError') return;
 const kind = error.status === 404 ? 'missing' : (error.status === 401 || error.status === 403 ? 'forbidden' : 'failed');
 setState({ key: requestKey, status: 'error', url: null, kind });
 });

 return () => {
 active = false;
 controller.abort();
 if (objectUrl) URL.revokeObjectURL(objectUrl);
 };
 }, [purchaseId, thumbnail, enabled, requestKey]);

 const visible = !purchaseId
 ? { status: 'error', url: null, kind: 'missing' }
 : !enabled
 ? { status: 'idle', url: null, kind: null }
 : (state.key === requestKey ? state : { status: 'loading', url: null, kind: null });
 return { ...visible, retry: () => setAttempt((value) => value + 1) };
}

export function ReceiptThumbnail({ purchaseId }) {
 const holderRef = useRef(null);
 const [visible, setVisible] = useState(() => typeof IntersectionObserver === 'undefined');

 useEffect(() => {
 if (visible) return undefined;
 const node = holderRef.current;
 if (!node) return undefined;
 const observer = new IntersectionObserver((entries) => {
 if (entries.some((entry) => entry.isIntersecting)) {
 setVisible(true);
 observer.disconnect();
 }
 }, { rootMargin: '240px' });
 observer.observe(node);
 return () => observer.disconnect();
 }, [visible]);

 const image = useReceiptImage(purchaseId, true, visible);
 return (
 <div ref={holderRef} className="flex size-full items-center justify-center">
 {!visible || image.status === 'loading' ? (
 <span className="size-5 animate-pulse rounded bg-slate-200 dark:bg-slate-700" aria-label="Cargando comprobante" />
 ) : image.status === 'ready' ? (
 <img src={image.url} alt="Comprobante de pago" className="size-full object-cover" />
 ) : (
 <span className="material-icons-round text-xl text-slate-400" role="img" aria-label="Comprobante no disponible">broken_image</span>
 )}
 </div>
 );
}
function ReceiptStatus({ kind, onRetry, compact = false }) {
 const messages = {
 missing: ['El archivo no está disponible.', 'No está registrado o ya no existe.'],
 forbidden: ['No tienes acceso a este comprobante.', 'Inicia sesión como administrador.'],
 failed: ['No se pudo cargar el comprobante.', 'Revisa la conexión e inténtalo de nuevo.'],
 };
 const [title, detail] = messages[kind] || messages.failed;
 return (
 <div role="status" aria-live="polite" className={`flex flex-col items-center justify-center text-center text-slate-500 dark:text-slate-400 ${compact ? 'gap-1 p-1' : 'gap-2 p-6'}`}>
 <span className="material-icons-round text-slate-400 dark:text-slate-500" aria-hidden="true" style={{ fontSize: compact ? 22 : 38 }}>broken_image</span>
 <p className={`font-medium ${compact ? 'text-[9px]' : 'text-sm'}`}>{title}</p>
 {!compact && <p className="text-[11px] text-slate-400 dark:text-slate-500">{detail}</p>}
 {!compact && kind !== 'missing' && (
 <button type="button" onClick={onRetry} className="mt-1 min-h-9 rounded-lg border border-slate-200 px-3 text-xs font-medium text-slate-700 hover:bg-slate-50 focus-ring dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-800">
 Reintentar
 </button>
 )}
 </div>
 );
}
export function ReceiptPreview({ purchase }) {
 const image = useReceiptImage(purchase.id, false);
 const [expanded, setExpanded] = useState(false);

 if (image.status === 'loading') {
 return (
 <div role="status" aria-live="polite" className="flex h-full w-full flex-col items-center justify-center gap-2 text-slate-400">
 <span className="size-7 animate-spin rounded-full border-2 border-slate-200 border-t-slate-500 dark:border-slate-700 dark:border-t-slate-300" aria-hidden="true" />
 <span className="text-[11px] font-medium">Cargando comprobante…</span>
 </div>
 );
 }

 if (image.status === 'error') {
 return <ReceiptStatus kind={image.kind} onRetry={image.retry} />;
 }

 return (
 <>
 <button
 type="button"
 onClick={() => setExpanded(true)}
 aria-label="Ampliar comprobante de pago"
 className="group relative flex h-full w-full cursor-zoom-in items-center justify-center rounded-xl focus-ring"
 >
 <img src={image.url} alt="Comprobante de pago" className="max-h-full max-w-full rounded-xl border border-slate-200 object-contain shadow-lg transition group-hover:shadow-md dark:border-slate-700" />
 <span className="pointer-events-none absolute bottom-1 right-1 flex items-center gap-1 rounded-lg bg-black/60 px-2 py-1 text-[9px] font-bold text-white backdrop-blur sm:bottom-2 sm:right-2">
 <span className="material-icons-round text-xs" aria-hidden="true">zoom_in</span>
 Ampliar
 </span>
 </button>

 <Modal
 isOpen={expanded}
 onClose={() => setExpanded(false)}
 size="full"
 zIndex={Z_INDEX.lightbox}
 showCloseButton={false}
 ariaLabel="Comprobante de pago ampliado"
 panelClassName="!max-w-6xl !overflow-hidden !border-slate-700 !bg-slate-950 !p-0"
 >
 <div className="flex items-center justify-between gap-4 border-b border-white/10 px-4 py-3 sm:px-5">
 <div className="min-w-0">
 <p className="truncate text-sm font-semibold text-white">Comprobante de pago</p>
 <p className="mt-0.5 font-mono text-[10px] text-slate-400">Solicitud #{purchase.id}</p>
 </div>
 <button type="button" onClick={() => setExpanded(false)} aria-label="Cerrar vista ampliada" className="flex size-11 shrink-0 items-center justify-center rounded-full text-slate-300 transition-colors hover:bg-white/10 hover:text-white focus-ring">
 <span className="material-icons-round text-[21px]" aria-hidden="true">close</span>
 </button>
 </div>
 <div className="max-h-[calc(100dvh-9rem)] overflow-auto p-3 sm:p-5">
 <img src={image.url} alt={`Comprobante de pago de la solicitud ${purchase.id}`} className="mx-auto h-auto max-h-none w-auto max-w-full object-contain" />
 </div>
 </Modal>
 </>
 );
}
