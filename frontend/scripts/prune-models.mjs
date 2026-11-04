// After `vite build`: keep only the voice model named in voice-model.json inside dist/models.
// Cloudflare Pages allows 25 MiB per file and 20,000 files, and the other models in
// public/models/ (downloaded for the voice lab) would only add weight.
import { readFileSync, readdirSync, rmSync, existsSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const config = JSON.parse(readFileSync(join(root, 'voice-model.json'), 'utf8'))
const modelsDir = join(root, 'dist', config.modelsPath.replace(/^\/|\/$/g, ''))
if (!existsSync(modelsDir)) process.exit(0)

const keep = config.modelId // e.g. "onnx-community/moonshine-tiny-ONNX"
const [keepOrg, keepName] = keep.split('/')
for (const org of readdirSync(modelsDir)) {
  for (const name of readdirSync(join(modelsDir, org))) {
    if (org === keepOrg && name === keepName) continue
    rmSync(join(modelsDir, org, name), { recursive: true, force: true })
    console.log(`Removed dist/models/${org}/${name}`)
  }
}
