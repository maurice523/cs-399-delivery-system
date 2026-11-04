// Reads the settings in voice-model.json (the same file scripts/fetch-model.mjs uses).

/** Where transformers.js should load its WebAssembly runtime from: { mjs, wasm }. */
export function wasmPathsFrom(config) {
  const mjs = config.ortFiles.find((name) => name.endsWith('.mjs'))
  const wasm = config.ortFiles.find((name) => name.endsWith('.wasm'))
  if (!mjs || !wasm) throw new Error('voice-model.json: ortFiles needs one .mjs file and one .wasm file')
  return { mjs: config.ortPath + mjs, wasm: config.ortPath + wasm }
}
