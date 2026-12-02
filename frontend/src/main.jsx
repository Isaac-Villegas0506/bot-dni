import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { Toaster } from 'sonner'
import { AuthProvider } from './context/AuthContext'
import { LoadingProvider } from './context/LoadingContext'
import { SettingsProvider } from './context/SettingsContext'
import ErrorBoundary from './components/ErrorBoundary'
import './index.css'
// Analytics mide visitas; SpeedInsights mide rendimiento real (FCP, LCP, CLS,
// INP). Este proyecto es React + Vite, así que se usa el import `/react`:
// las instrucciones de Next.js (`/next`) no aplican aquí.
import ScrollProvider from './components/ScrollProvider'
import { Analytics } from '@vercel/analytics/react'
import { SpeedInsights } from '@vercel/speed-insights/react'
import App from './App.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ErrorBoundary>
      <BrowserRouter>
 <ScrollProvider>
        <AuthProvider>
          <LoadingProvider>
            <SettingsProvider>
              <Toaster
          position="top-right"
          closeButton
          theme="system"
          toastOptions={{
            classNames: {
              toast: 'rounded-xl border border-slate-200 bg-white text-slate-900 shadow-none dark:border-slate-700 dark:bg-slate-900 dark:text-white',
              title: 'text-[13px] font-medium',
              description: 'text-[12px] text-slate-500 dark:text-slate-400',
              closeButton: 'border-slate-200 bg-white text-slate-500 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400',
            },
          }}
        />
              <App />
              <Analytics />
              <SpeedInsights />
            </SettingsProvider>
          </LoadingProvider>
        </AuthProvider>
 </ScrollProvider>
      </BrowserRouter>
    </ErrorBoundary>
  </StrictMode>,
)
