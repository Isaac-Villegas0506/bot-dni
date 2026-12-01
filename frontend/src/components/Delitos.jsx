import { useSettings } from '../context/settingsContextValue';
import { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { useLocation } from 'react-router-dom';
import { createPortal } from 'react-dom';
import { motion, AnimatePresence } from 'framer-motion';
import HelpModal from './HelpModal';
import { useCreditCosts } from '../hooks/useCredits';
import { useAuth } from '../context/AuthContext';
import { useLoading } from '../context/LoadingContext';
import AlertModal from './AlertModal';
import { getApiUrl, queryFetch, QUERY_TIMEOUTS } from '../utils/api';
import { mensajeDeError , ERRORES_CONSULTA} from '../utils/mensajes';
import PdfViewer from './PdfViewer';
import { OptionCard } from './ui/ConsultSurface';
import MedidasProteccion from './MedidasProteccion';

/**
 * Parser de denuncias para el formato de BitxData:
 *
 *   ⟨ #BITX DATA BOT ⟩ ➟ DENUNCIAS (1-3/5)
 *
 *   • DENUNCIA N.-1 ➮ 00611140
 *   • CONDICION ➮ [GP] OCURRENCIA DE CALLE NRO : 14
 *   • F. HECHO ➮ 17/01/2011 15:20:00 HRS.
 *
 * Antes solo entendía "DENUNCIA #n" del proveedor anterior, así que el
 * formato actual devolvía una lista vacía.
 */
function parseDenuncias(rawText) {
  if (!rawText) return [];

  // "{campo} ➮ {valor}" (separador del bot, con posible markdown)
  const FIELD_RE = /^[•·\-\s]*(.+?)\s*➮\s*(.*)$/;
  const ICONS = [
    [/N\.|NUMERO|NÚMERO/i, 'tag'],
    [/CONDICION|CONDICIÓN/i, 'gavel'],
    [/HECHO|FECHA/i, 'event'],
    [/LUGAR|DIRECC/i, 'location_on'],
    [/COMISAR/i, 'local_police'],
    [/TIPO/i, 'category'],
    [/DNI|NOMBRE/i, 'badge'],
    [/PLACA/i, 'directions_car'],
    [/DELITO|FALTA/i, 'report'],
  ];

  const denuncias = [];
  let actual = null;

  for (const rawLine of rawText.split('\n')) {
    // Quita emojis, markdown y el encabezado del bot
    let line = rawLine
      .replace(/[\p{Emoji_Presentation}\p{Extended_Pictographic}]/gu, '')
      .replace(/[*`_]/g, '')
      .trim();
    if (!line) continue;
    if (/^(CUENTA|USUARIO|CREDITOS|CRÉDITOS)\s*:/i.test(line)) continue;
    if (/BITX|DATA BOT/i.test(line)) continue;

    // "DENUNCIA N.-1 ➮ 00611140" abre una denuncia nueva
    const esCabecera = /DENUNCIA\s*N/i.test(line);
    const m = line.match(FIELD_RE);

    if (esCabecera) {
      if (actual) denuncias.push(actual);
      actual = { campos: [] };
      if (m) {
        // "DENUNCIA N.-1" -> "1". El prefijo del bot es fijo, así que se toma
        // el número final en lugar de recortar con un regex parcial.
        const num = m[1].match(/(\d+)\s*$/)?.[1] || '';
        actual.campos.push({
          label: num ? `Denuncia N.° ${num}` : 'Denuncia',
          value: m[2].trim(),
          icon: 'tag',
        });
      } else {
        actual.campos.push({ label: 'Denuncia', value: line, icon: 'tag' });
      }
      continue;
    }

    if (!m) continue;
    if (!actual) actual = { campos: [] };

    const label = m[1].replace(/^[•·\-\s]+/, '').trim();
    const value = m[2].trim();
    if (!value) continue;

    const icon = ICONS.find(([re]) => re.test(label))?.[1] || 'info';
    actual.campos.push({ label, value, icon });
  }

  if (actual && actual.campos.length) denuncias.push(actual);
  // El render espera un array de arrays ({label,value,icon}[] por denuncia).
  return denuncias.map(d => d.campos);
}

export default function Delitos() {
  const { isFeatureEnabled } = useSettings();
  const { user, openLoginModal } = useAuth();
  const { loading, showLoading, hideLoading, registerAbort } = useLoading();
  const [view, setView] = useState(() => sessionStorage.getItem('delitos_view') || 'selection'); // 'selection' | 'result'
  const [selectedOption, setSelectedOption] = useState(null);
  const [showInputModal, setShowInputModal] = useState(false);
  const [targetId, setTargetId] = useState('');
  const [helpModal, setHelpModal] = useState({ isOpen: false, title: '', description: '', details: [] });
  const [generatedData, setGeneratedData] = useState(() => {
    const saved = sessionStorage.getItem('delitos_data');
    return saved ? JSON.parse(saved) : null;
  });
  const [alert, setAlert] = useState({ isOpen: false, type: 'info', message: '' });

  useEffect(() => {
    sessionStorage.setItem('delitos_view', view);
  }, [view]);

  useEffect(() => {
    if (generatedData) {
      sessionStorage.setItem('delitos_data', JSON.stringify(generatedData));
    } else {
      sessionStorage.removeItem('delitos_data');
    }
  }, [generatedData]);
  const [hasDownloaded, setHasDownloaded] = useState(false);
  const [showExitModal, setShowExitModal] = useState(false);
  const [exitCountDown, setExitCountDown] = useState(5);

  const { getCost } = useCreditCosts();

  const options = useMemo(() => [
    {
      id: 'antper',
      title: 'Antecedentes Global',
      icon: 'gavel',
      color: 'bg-indigo-800',
      desc: 'Antecedentes totales de una persona',
      credits: getCost('antper', 1),
      placeholder: 'Ej: 10001088',
      helpDesc: 'Reporte completo de antecedentes de una persona a nivel nacional.',
      helpDetails: [
        'Historial de antecedentes',
        'Documento en formato PDF',
        'Detalle de tipo de registro'
      ]
    },
    {
      id: 'dni',
      title: 'Denuncias por DNI',
      icon: 'badge',
      color: 'bg-red-800',
      desc: 'Historial de denuncias registradas por DNI',
      credits: getCost('dni', 2),
      placeholder: 'Ej: 72345678',
      helpDesc: 'Reporte completo que detalla si la persona cuenta con denuncias en las comisarías del país.',
      helpDetails: [
        'Fecha y hora de los hechos',
        'Comisaría donde se registró',
        'Múltiples actas policiales (si existen)'
      ]
    },
    {
      id: 'placa',
      title: 'Denuncias por Placa',
      icon: 'directions_car',
      color: 'bg-orange-800',
      desc: 'Denuncias y reportes asociados al vehículo',
      credits: getCost('placa', 2),
      placeholder: 'Ej: ABC123',
      helpDesc: 'Reporte que detalla denuncias vehiculares como robo, choques u otros incidentes vinculados a una placa.',
      helpDetails: [
        'Historial de reportes del vehículo',
        'Fechas y jurisdicciones',
        'Formato de denuncias completas'
      ]
    },
    {
      id: 'medidas',
      title: 'Medidas de Protección',
      icon: 'shield',
      color: 'bg-violet-800',
      desc: 'Medidas de protección judicial registradas en SIDPOL',
      credits: getCost('medidas', 2),
      placeholder: 'Ej: 74733022',
      helpDesc:
        'Consulta el historial de medidas de protección dictadas por un juez y registradas en el sistema SIDPOL de la Policía Nacional del Perú.',
      helpDetails: [
        'Rol de la persona: víctima protegida o agresor denunciado',
        'Tipo de restricción ordenada por el juez',
        'Número de expediente, juzgado y comisaría a cargo',
        'Datos de los agresores vinculados a cada medida',
      ],
    },
    {
      id: 'requisitorias',
      title: 'Requisitorias PNP',
      icon: 'gavel',
      color: 'bg-red-900',
      desc: 'Verifica si una persona tiene requisitoria vigente',
      credits: getCost('requisitorias', 2),
      placeholder: 'Ej: 41018827',
      helpDesc: 'Consulta si el DNI figura en el registro de requisitorias de la Policía Nacional del Perú.',
      helpDetails: [
        'Estado de la consulta en el sistema PNP',
        'Documento oficial en PDF',
      ],
    },
  ], [getCost]);

  const location = useLocation();
  const hasAutoTriggered = useRef(false);

  useEffect(() => {
    let timer;
    if (showExitModal && exitCountDown > 0) {
      timer = setTimeout(() => setExitCountDown(prev => prev - 1), 1000);
    }
    return () => clearTimeout(timer);
  }, [showExitModal, exitCountDown]);

  useEffect(() => {
    if (location.state?.autoDni && location.state?.autoOption && !hasAutoTriggered.current) {
      const opt = options.find(o => o.id === location.state.autoOption);
      if (opt) {
        hasAutoTriggered.current = true;
        setSelectedOption(opt);
        setTargetId(location.state.autoDni);
      }
    }
  }, [location.state, options]);

  const openHelp = (e, opt) => {
    e.stopPropagation();
    setHelpModal({
      isOpen: true,
      title: opt.title,
      description: opt.helpDesc,
      details: opt.helpDetails,
      // Aviso adicional (p. ej. la nota de confidencialidad de SIDPOL).
      note: opt.helpNote,
    });
  };

  const handleOptionClick = (opt) => {
    setSelectedOption(opt);
    setTargetId('');
    setShowInputModal(true);
  };

  const handleGenerate = useCallback(async (overrideId = null) => {
    if (loading) return;
    if (!user) {
      openLoginModal();
      return;
    }
    const finalTargetId = typeof overrideId === 'string' ? overrideId : targetId;
    if (!finalTargetId) return;

    const cost = selectedOption.credits;
    const userCredits = user?.credits ?? 0;
    const isPremium = user?.is_premium ?? false;

    if (userCredits < cost && !isPremium) {
      setAlert({
        isOpen: true,
        type: 'insufficient_credits',
        message: ERRORES_CONSULTA.sinCreditos(userCredits, cost),
      });
      setShowInputModal(false);
      return;
    }

    setShowInputModal(false);
    // Mensajes de carga acordes al tipo de consulta.
    const TIPO_CARGA = {
      requisitorias: 'requisitorias',
      medidas: 'policiales',
      antper: 'delitos',
    };
    showLoading(null, TIPO_CARGA[selectedOption.id] || 'delitos');

    try {
      const token = localStorage.getItem('token');
      const res = await queryFetch('/api/delitos/search', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${token}`
        },
        body: JSON.stringify({ target: finalTargetId, type: selectedOption.id })
      }, { timeoutMs: QUERY_TIMEOUTS.delitos, registerAbort });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || 'Error al generar la búsqueda');
      }

      // El backend devuelve los PDFs en `file_paths` (plural) y el primero
      // tambien en `file_path`. El componente esperaba `archivos`, que nunca
      // llegaba: por eso decia "Esta consulta no contiene archivos adjuntos"
      // aunque el bot hubiera mandado 5 DENUNCIA-*.pdf.
      const paths = data.data?.file_paths
        || (data.data?.file_path ? [data.data.file_path] : []);

      setGeneratedData({
        ...data.data,
        archivos: paths,
        parsedDenuncias: parseDenuncias(data.data.raw_text),
        queryTarget: finalTargetId,
        queryType: selectedOption.id
      });
      setHasDownloaded(false);
      setExitCountDown(5);
      setView('result');

    } catch (error) {
      setAlert({
        isOpen: true,
        type: mensajeDeError(error, 'dni').type,
        title: mensajeDeError(error, 'dni').title,
        message: mensajeDeError(error, 'dni').message
      });
    } finally {
      hideLoading();
    }
  }, [user, openLoginModal, targetId, selectedOption, loading, showLoading, hideLoading, registerAbort]);

  useEffect(() => {
    if (hasAutoTriggered.current && selectedOption && targetId && view === 'selection') {
      const isDniValid = (selectedOption.id === 'dni' || selectedOption.id === 'antper' || selectedOption.id === 'medidas') && targetId.length === 8;
      const isPlacaValid = selectedOption.id === 'placa' && /^[A-Z0-9]{6}$/i.test(targetId);
      if (isDniValid || isPlacaValid) {
        handleGenerate(targetId);
        hasAutoTriggered.current = false;
      }
    }
  }, [selectedOption, targetId, view, handleGenerate]);

  const downloadPdf = async (filePath, index) => {
    try {
      const token = localStorage.getItem('token');
      const res = await fetch(getApiUrl(`/api/static/${filePath}`), {
        headers: {
          'Authorization': `Bearer ${token}`
        }
      });
      if (!res.ok) throw new Error("Error descargando el archivo");
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.style.display = 'none';
      a.href = url;
      const ext = filePath.split('.').pop() || 'pdf';
      a.download = `DOCUMENTO_${index + 1}.${ext}`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
      setHasDownloaded(true);
    } catch {
      setAlert({ isOpen: true, type: 'error', title: 'Descarga fallida', message: ERRORES_CONSULTA.archivoNoDisponible });
    }
  };

  const handleBackClick = () => {
    // En medidas el PDF lo genera el frontend, así que `archivos` viene vacío
    // pero el aviso de "no has descargado" debe salir igual.
    const tieneAlgoQueDescargar = generatedData?.archivos?.length > 0
      || (generatedData?.medidas?.length > 0);
    if (!hasDownloaded && tieneAlgoQueDescargar) {
      setShowExitModal(true);
    } else {
      setView('selection');
      setGeneratedData(null);
      sessionStorage.removeItem('delitos_view');
      sessionStorage.removeItem('delitos_data');
    }
  };

  const confirmExit = () => {
    if (exitCountDown > 0) return;
    setShowExitModal(false);
    setView('selection');
    setGeneratedData(null);
    sessionStorage.removeItem('delitos_view');
    sessionStorage.removeItem('delitos_data');
  };

  return (
    <div className="w-full max-w-5xl mx-auto p-4 flex flex-col items-center ">
      {view === 'selection' && (
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          className="w-full grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 max-w-5xl"
        >
          {options.filter(opt => isFeatureEnabled('option_' + opt.id)).map((opt) => (
            <OptionCard
              key={opt.id}
              option={opt}
              onSelect={handleOptionClick}
              onHelp={openHelp}
              creditsLabel={`${opt.credits} Creditos`}
              badge={opt.isNew ? 'Nuevo' : undefined}
            />
          ))}
        </motion.div>
      )}

      {view === 'result' && generatedData && (
        <motion.div
          initial={{ opacity: 0, scale: 0.95 }}
          animate={{ opacity: 1, scale: 1 }}
          className={selectedOption?.id === 'antper' ? "w-full max-w-3xl relative" : "w-full max-w-5xl"}
        >
          {selectedOption?.id === 'medidas' ? (
            <MedidasProteccion
              datos={generatedData}
              onBack={handleBackClick}
              onDownload={() => setHasDownloaded(true)}
            />
          ) : selectedOption?.id === 'antper' ? (
            <div className="p-1 sm:p-2 flex flex-col items-center relative">
              {/* Back button (Arrow) */}
              <button
                onClick={handleBackClick}
                className="self-start mb-4 flex min-h-[44px] min-w-[44px] items-center justify-center shrink-0 rounded-lg border border-slate-200 bg-white text-slate-500 transition-colors hover:bg-slate-50 hover:text-slate-900 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700 dark:hover:text-white"
                title="Volver"
              >
                <span className="material-icons-round text-[20px]">arrow_back</span>
              </button>

              <h3 className="text-xl font-bold text-emerald-600 dark:text-emerald-400 mb-6 tracking-wide text-center">
                ANTECEDENTES GENERADOS CON ÉXITO
              </h3>

              {/* Display Data Table */}
              <div className="w-full bg-slate-50 dark:bg-slate-800/50 rounded-xl p-4 mb-6 border border-slate-100 dark:border-slate-700">
                <div className="grid grid-cols-1 gap-2">
                  {generatedData.parsedDenuncias && generatedData.parsedDenuncias[0] && generatedData.parsedDenuncias[0].map((item, idx) => (
                    <div key={idx} className="flex items-start text-sm">
                      <span className="font-bold text-slate-500 dark:text-slate-400 w-24 shrink-0">{item.label}</span>
                      <span className="text-slate-400 mx-2">:</span>
                      <span className="font-bold text-slate-800 dark:text-white truncate">{item.value}</span>
                    </div>
                  ))}
                </div>
              </div>

              {/* Document Preview */}
              {generatedData.archivos && generatedData.archivos.length > 0 && (
                <PdfViewer
                  url={getApiUrl(`/api/static/${generatedData.archivos[0]}`)}
                  height="420px"
                  className="mb-8 w-full"
                />
              )}

              {/* Buttons */}
              <div className="flex flex-col sm:flex-row w-full gap-3 mt-6">
                {generatedData.archivos && generatedData.archivos.length > 0 && (
                  <button
                    onClick={() => downloadPdf(generatedData.archivos[0], 0)}
                    className="btn-primary-minimal flex-1 px-4 text-lg"
                  >
                    <span className="material-icons-round">download</span>
                    Descargar Antecedentes
                  </button>
                )}
                <button
                  onClick={handleBackClick}
                  className="btn-secondary-minimal flex-1 px-4 text-sm"
                >
                  Volver
                </button>
              </div>
            </div>
          ) : (
            <>
              <div className="flex items-center justify-between mb-8 pb-6 border-b border-slate-200 dark:border-slate-800">
                <button
                  onClick={handleBackClick}
                  className="min-h-[44px] rounded-lg border border-slate-200 bg-white px-4 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-white dark:hover:bg-slate-700 flex items-center justify-center gap-2"
                >
                  <span className="material-icons-round text-slate-400 text-[18px]">arrow_back</span>
                  <span>Regresar</span>
                </button>
                <h2 className="hidden sm:flex text-xl font-black text-slate-800 dark:text-white items-center gap-2">
                  <span className="material-icons-round text-green-500">check_circle</span>
                  Resultados de Búsqueda
                </h2>
              </div>

              {/* List of PDFs */}
              <div className="mb-8">
                <h3 className="text-sm font-bold text-slate-500 dark:text-slate-400 mb-4">
                  Archivos de Denuncias Generados
                </h3>
                {generatedData.archivos && generatedData.archivos.length > 0 ? (
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
                    {generatedData.archivos.map((filePath, idx) => (
                      <div key={idx} className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 shadow-sm flex flex-col">
                        <div className="flex items-center gap-3 mb-3">
                          <div className="w-10 h-10 rounded-xl bg-red-100 dark:bg-red-900/30 flex items-center justify-center shrink-0">
                            <span className="material-icons-round text-red-600 dark:text-red-400">picture_as_pdf</span>
                          </div>
                          <div className="flex-1 truncate">
                            <span className="text-sm font-bold text-slate-800 dark:text-white block truncate">
                              DENUNCIA_{idx + 1}-{generatedData.queryTarget}.pdf
                            </span>
                          </div>
                        </div>
                        {/* Preview PDF */}
                        <PdfViewer
                          url={getApiUrl(`/api/static/${filePath}`)}
                          height="300px"
                          className="mb-3"
                        />

                        {/* Texto parseado */}
                        {generatedData.parsedDenuncias && generatedData.parsedDenuncias[idx] && (
                          <div className="mb-4 bg-slate-50 dark:bg-slate-800/50 rounded-xl p-3 border border-slate-100 dark:border-slate-700 flex-1 ">
                            <div className="flex flex-col gap-2.5">
                              {generatedData.parsedDenuncias[idx].map((item, i) => (
                                <div key={i} className="flex items-start gap-2">
                                  <span className="material-icons-round text-blue-500 dark:text-blue-400 text-[18px] mt-0.5 shrink-0">{item.icon}</span>
                                  <div className="flex flex-col w-full min-w-0">
                                    <span className="font-bold text-slate-500 dark:text-slate-400 uppercase text-[10px] tracking-wider leading-tight">{item.label}</span>
                                    <span className="font-semibold text-sm text-slate-800 dark:text-white break-words leading-snug">{item.value}</span>
                                  </div>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                        <button
                          onClick={() => downloadPdf(filePath, idx)}
                          className="mt-auto w-full py-3 bg-slate-900 hover:bg-slate-800 dark:bg-white dark:hover:bg-slate-200 text-white dark:text-slate-900 font-bold rounded-xl transition-colors flex items-center justify-center gap-2 text-sm shadow-md"
                        >
                          <span className="material-icons-round text-base">download</span>
                          Descargar PDF
                        </button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="p-6 bg-slate-50 dark:bg-slate-800/50 rounded-2xl border border-slate-200 dark:border-slate-700 text-center">
                    <span className="material-icons-round text-slate-400 text-3xl mb-2">description</span>
                    <p className="text-slate-600 dark:text-slate-400 font-medium text-sm">
                      Esta consulta no contiene archivos adjuntos.
                    </p>
                  </div>
                )}
              </div>
            </>
          )}
        </motion.div>
      )}
      {/* INPUT MODAL (PORTAL) */}
      {createPortal(
        <AnimatePresence>
          {showInputModal && selectedOption && (
            <div className="fixed inset-0 z-[100] flex items-center justify-center px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))] bg-black/50 backdrop-blur-sm">
              <motion.div
                initial={{ scale: 0.9, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                exit={{ scale: 0.9, opacity: 0 }}
                className="bg-white dark:bg-slate-900 p-6 rounded-2xl shadow-2xl max-w-sm w-full border border-slate-200 dark:border-slate-700 relative z-10"
              >
                <div className="flex items-center gap-3 mb-6">
                  <div className={`w-10 h-10 rounded-lg ${selectedOption.color} flex items-center justify-center text-white shrink-0`}>
                    <span className="material-icons-round">{selectedOption.icon}</span>
                  </div>
                  <div>
                    <h3 className="font-bold text-slate-900 dark:text-white leading-tight">
                      {selectedOption.title}
                    </h3>
                    <p className="text-xs text-slate-500">
                      Ingrese {selectedOption.id === 'placa' ? 'la Placa' : 'el DNI'} a consultar
                    </p>
                  </div>
                </div>

                <input
                  inputMode={selectedOption.id === 'placa' ? 'text' : 'numeric'}
                  maxLength={selectedOption.id === 'placa' ? 6 : 8}
                  placeholder={selectedOption.placeholder}
                  className="w-full px-4 py-3 rounded-xl bg-slate-50 dark:bg-slate-800 border-none ring-1 ring-slate-200 dark:ring-slate-700 focus:ring-2 focus:ring-primary outline-none transition-colors font-mono text-lg text-center mb-6 text-slate-900 dark:text-white"
                  type="text"
                  value={targetId}
                  onChange={(e) => {
                    const val = e.target.value.toUpperCase();
                    setTargetId(val);
                    const isDniValid = (selectedOption.id === 'dni' || selectedOption.id === 'antper' || selectedOption.id === 'medidas') && val.length === 8;
                    const isPlacaValid = selectedOption.id === 'placa' && /^[A-Z0-9]{6}$/i.test(val);
                    if (isDniValid || isPlacaValid) {
                      handleGenerate(val);
                    }
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      const isDniValid = (selectedOption.id === 'dni' || selectedOption.id === 'medidas') && targetId.length === 8;
                      const isPlacaValid = selectedOption.id === 'placa' && /^[A-Z0-9]{6}$/i.test(targetId);
                      if (isDniValid || isPlacaValid) handleGenerate();
                    }
                  }}
                  autoFocus
                />
                <div className="flex gap-3">
                  <button
                    onClick={() => setShowInputModal(false)}
                    className="flex-1 py-2.5 rounded-xl text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 font-medium transition-colors"
                  >
                    Cancelar
                  </button>
                  <button
                    onClick={handleGenerate}
                    disabled={!targetId || (selectedOption.id === 'dni' && targetId.length !== 8) || (selectedOption.id === 'placa' && !/^[A-Z0-9]{6}$/i.test(targetId))}
                    className={`flex-1 py-2.5 rounded-xl font-bold text-white transition-colors shadow-lg flex items-center justify-center gap-2 ${!targetId || (selectedOption.id === 'dni' && targetId.length !== 8) || (selectedOption.id === 'placa' && !/^[A-Z0-9]{6}$/i.test(targetId))
                        ? 'bg-slate-300 dark:bg-slate-700 cursor-not-allowed'
                        : 'bg-primary hover:bg-primary-hover shadow-primary/30'
                      }`}
                  >
                    <span className="material-icons-round text-sm">search</span>Consultar
                  </button>
                </div>
              </motion.div>
            </div>
          )}
        </AnimatePresence>,
        document.body
      )}

      {/* Exit Confirmation Modal */}
      <AnimatePresence>
        {showExitModal && (
          <div className="fixed inset-0 z-[110] flex items-center justify-center px-[max(1rem,var(--safe-left))] pr-[max(1rem,var(--safe-right))] py-[max(1rem,var(--safe-top))] pb-[max(1rem,var(--safe-bottom))]">
            <div className="absolute inset-0 bg-slate-900/60 backdrop-blur-sm" onClick={() => setShowExitModal(false)}></div>
            <motion.div
              initial={{ scale: 0.9, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              exit={{ scale: 0.9, opacity: 0 }}
              className="bg-white dark:bg-slate-900 p-6 rounded-2xl shadow-2xl max-w-sm w-full border border-slate-200 dark:border-slate-700 z-10"
            >
              <div className="flex items-center gap-3 mb-4">
                <div className="w-10 h-10 rounded-xl bg-amber-100 dark:bg-amber-900/30 flex items-center justify-center">
                  <span className="material-icons-round text-amber-600 dark:text-amber-400">warning</span>
                </div>
                <h3 className="font-bold text-slate-900 dark:text-white text-base">¿Salir sin descargar?</h3>
              </div>
              <p className="text-sm text-slate-600 dark:text-slate-400 mb-6">
                Hay PDFs de resultados sin descargar. Si sales, perderás los datos y <strong>no se reembolsarán los créditos</strong>.
              </p>
              <div className="flex gap-3">
                <button
                  onClick={() => setShowExitModal(false)}
                  className="flex-1 py-3 rounded-xl border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 font-bold hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors text-sm"
                >
                  Quedarse
                </button>
                <button
                  onClick={confirmExit}
                  disabled={exitCountDown > 0}
                  className={`flex-1 py-3 rounded-xl font-bold text-white text-sm transition-colors flex items-center justify-center gap-2 ${exitCountDown > 0 ? 'bg-slate-400 cursor-not-allowed' : 'bg-red-500 hover:bg-red-600'}`}
                >
                  {exitCountDown > 0 ? (
                    <>
                      <span className="material-icons-round text-base animate-spin">sync</span>
                      Salir ({exitCountDown}s)
                    </>
                  ) : (
                    <>
                      <span className="material-icons-round text-base">exit_to_app</span>
                      Sí, salir
                    </>
                  )}
                </button>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>

      <HelpModal
        isOpen={helpModal.isOpen}
        onClose={() => setHelpModal({ ...helpModal, isOpen: false })}
        {...helpModal}
      />

      <AlertModal
        isOpen={alert.isOpen}
        onClose={() => setAlert({ ...alert, isOpen: false })}
        type={alert.type}
        message={alert.message}
      />
    </div>
  );
}
