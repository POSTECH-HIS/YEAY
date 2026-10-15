import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev server binds to loopback only. Phones reach it via SSH tunnel / private HTTPS (see README).
// /api (including the Live Voice WebSocket) is proxied to the FastAPI backend so the browser only talks to
// one origin. The backend also serves the built app itself (npm run build) at :8000.
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false, ws: true },
    },
  },
  preview: { host: '127.0.0.1', port: 4173, strictPort: true },
})
