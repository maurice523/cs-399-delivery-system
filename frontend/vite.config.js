import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// transformers.js points at its own 26.9 MB copy of the WebAssembly runtime, so Vite copies that file
// into the build. The app loads the smaller one from /ort/ (see voice-model.json), so the copy is
// dead weight, and over Cloudflare Pages' 25 MiB file limit.
const dropBundledOrtWasm = () => ({
  name: 'drop-bundled-ort-wasm',
  apply: 'build',
  generateBundle(_options, bundle) {
    for (const name of Object.keys(bundle)) {
      if (/ort-wasm[^/]*\.wasm$/.test(name)) delete bundle[name]
    }
  },
})

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), dropBundledOrtWasm()],
  worker: { format: 'es' }, // the voice worker is a module worker
  server: {
    port: 5173,
    // Forward API calls to FastAPI so the browser sees one origin (no CORS).
    // API_PROXY_TARGET=http://localhost:8010 npm run dev points it at a backend on another port.
    proxy: { '/api': process.env.API_PROXY_TARGET || 'http://localhost:8000' },
  },
  test: {
    environment: 'node', // files that need a DOM say so with `// @vitest-environment jsdom`
    include: ['src/**/*.test.{js,jsx}'],
  },
})
