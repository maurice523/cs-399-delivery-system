import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5174,
    // Forward API calls to FastAPI so the browser sees one origin (no CORS).
    // API_PROXY_TARGET=http://localhost:8010 npm run dev points it at a backend on another port.
    proxy: { '/api': process.env.API_PROXY_TARGET || 'http://localhost:8000' },
  },
})
