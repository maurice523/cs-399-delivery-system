import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import config from '../../voice-model.json'
import { isModelId, onnxFilesFor } from '../../scripts/fetch-model.mjs'
import { wasmPathsFrom } from './config.js'

describe('wasmPathsFrom', () => {
  it('points at the runtime files in the ort folder', () => {
    expect(wasmPathsFrom({ ortPath: '/ort/', ortFiles: ['a.mjs', 'a.wasm'] })).toEqual({ mjs: '/ort/a.mjs', wasm: '/ort/a.wasm' })
  })

  it('does not depend on the order of the files', () => {
    expect(wasmPathsFrom({ ortPath: '/x/', ortFiles: ['a.wasm', 'a.mjs'] })).toEqual({ mjs: '/x/a.mjs', wasm: '/x/a.wasm' })
  })

  it('refuses a config without both files', () => {
    expect(() => wasmPathsFrom({ ortPath: '/ort/', ortFiles: ['a.wasm'] })).toThrow(/one \.mjs file and one \.wasm file/)
  })
})

// These tie voice-model.json to the things that read it, so a typo or a library upgrade fails here.
describe('voice-model.json', () => {
  it('names a model id and an 8-bit setting the download script understands', () => {
    expect(isModelId(config.modelId)).toBe(true)
    expect(() => onnxFilesFor(config.dtype)).not.toThrow()
  })

  it('lists runtime files that really exist in the installed library', () => {
    const dist = join(fileURLToPath(new URL('../..', import.meta.url)), 'node_modules/onnxruntime-web/dist')
    for (const name of config.ortFiles) expect(existsSync(join(dist, name)), name).toBe(true)
  })

  it('uses paths that start and end with a slash', () => {
    expect(config.modelsPath).toMatch(/^\/.*\/$/)
    expect(config.ortPath).toMatch(/^\/.*\/$/)
  })
})
