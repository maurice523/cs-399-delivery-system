import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Forward API calls to FastAPI so the browser sees one origin (no CORS).
    proxy: { '/api': 'http://localhost:8000' },
  },
  test: {
    environment: 'node', // files that need a DOM say so with `// @vitest-environment jsdom`
    include: ['src/**/*.test.{js,jsx}'],
  },
})
