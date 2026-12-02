import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
    includeAssets: ['favicon-32x32.png', 'apple-touch-icon.png'],
      manifest: {
 id: '/',
 start_url: '/',
 scope: '/',
 lang: 'es',
        name: 'Bot DNI Web App',
        short_name: 'Bot DNI',
 description: 'Consulta datos del DNI, familiares, teléfonos, vehículos y más desde una sola plataforma.',
 theme_color: '#0B0B0D',
 background_color: '#0B0B0D',
        display: 'standalone',
 icons: [
 {
 src: 'pwa-192x192.png',
 sizes: '192x192',
 type: 'image/png',
 purpose: 'any',
 },
 {
 src: 'pwa-512x512.png',
 sizes: '512x512',
 type: 'image/png',
 purpose: 'any',
 },
 {
 src: 'pwa-maskable-512x512.png',
 sizes: '512x512',
 type: 'image/png',
 purpose: 'maskable',
 },
 ]
 },
    // Los chunks de PDF se cargan bajo demanda; no engordar la instalación.
    workbox: {
      globIgnores: [
        '**/jspdf*.js',
        '**/html2canvas*.js',
        '**/PdfViewer*.js',
        '**/purify*.js',
        '**/index.es-*.js',
        '**/pdf.worker*.mjs',
        '**/logo.png',
        '**/og-image.png',
        '**/yape-qr.png',
      ],
      cleanupOutdatedCaches: true,
    },
    })
  ],
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/images': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/files': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      }
    }
  }
})
