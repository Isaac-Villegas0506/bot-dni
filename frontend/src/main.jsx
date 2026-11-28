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
import { Analytics } from '@vercel/analytics/react'
import { SpeedInsights } from '@vercel/speed-insights/react'
import App from './App.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ErrorBoundary>
      <BrowserRouter>
        <AuthProvider>
          <LoadingProvider>
            <SettingsProvider>
              <Toaster position="top-right" richColors closeButton theme="system" />
              <App />
              <Analytics />
              <SpeedInsights />
            </SettingsProvider>
          </LoadingProvider>
        </AuthProvider>
      </BrowserRouter>
    </ErrorBoundary>
  </StrictMode>,
)
