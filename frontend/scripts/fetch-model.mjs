// Downloads the voice-input model, and copies the ONNX Runtime WebAssembly files, so the
// browser can run everything from local files (no CDN, no internet while using the app).
//
//   npm run fetch-model                        the model named in voice-model.json
//   npm run fetch-model -- --model owner/name  another model, e.g. for the bake-off
//
// Safe to run again: files that are already there and match the size and checksum
// Hugging Face lists are skipped, and anything that does not match is downloaded again.
import { createHash } from 'node:crypto'
import { createReadStream, createWriteStream } from 'node:fs'
import { copyFile, mkdir, readFile, rename, rm, stat } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { Readable } from 'node:stream'
import { pipeline } from 'node:stream/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'

export const HUGGING_FACE = 'https://huggingface.co'
const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), '..')
const SKIP = new Set(['.gitattributes', 'README.md', 'quantize_config.json'])
const DTYPE_SUFFIX = { q8: '_quantized' } // the file-name ending transformers.js looks for
const LIST_TIMEOUT_MS = 20_000
const DOWNLOAD_TIMEOUT_MS = 10 * 60_000

/** Hugging Face could not be reached at all (offline, blocked, or timed out). */
export class UnreachableError extends Error {}

export function isModelId(id) {
  return /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(id) && !id.split('/').some((part) => part === '.' || part === '..')
}

export function parseArgs(argv) {
  const models = []
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] !== '--model') throw new Error(`Unknown argument "${argv[i]}". Usage: npm run fetch-model [-- --model owner/name]`)
    const id = argv[++i]
    if (!id || !isModelId(id)) throw new Error(`--model needs a Hugging Face id like owner/name, got "${id ?? ''}"`)
    models.push(id)
  }
  return { models }
}

/** The encoder and merged decoder for one dtype. */
export function onnxFilesFor(dtype) {
  const suffix = DTYPE_SUFFIX[dtype]
  if (suffix === undefined) throw new Error(`Unsupported dtype "${dtype}". Supported: ${Object.keys(DTYPE_SUFFIX).join(', ')}`)
  return [`onnx/encoder_model${suffix}.onnx`, `onnx/decoder_model_merged${suffix}.onnx`]
}

/** Config and tokenizer files at the top of the repo, plus only the ONNX files we need. */
export function selectFiles(listing, onnxFiles, repo) {
  const files = listing.filter((entry) => entry.type === 'file')
  const wanted = files.filter((entry) => (!entry.path.includes('/') && !SKIP.has(entry.path)) || onnxFiles.includes(entry.path))
  for (const name of [...onnxFiles, 'config.json']) {
    if (!wanted.some((entry) => entry.path === name)) throw new Error(`${repo} has no ${name}. It may not publish an 8-bit version.`)
  }
  return wanted
}

async function sha256Of(path) {
  const hash = createHash('sha256')
  await pipeline(createReadStream(path), hash)
  return hash.digest('hex')
}

// Hugging Face lists small files by their git blob id: sha1 of "blob <size>\0<content>".
async function gitBlobIdOf(path, size) {
  const hash = createHash('sha1')
  hash.update(`blob ${size}\0`)
  await pipeline(createReadStream(path), hash)
  return hash.digest('hex')
}

async function matchesListing(path, entry) {
  try {
    if ((await stat(path)).size !== entry.size) return false
  } catch {
    return false
  }
  return entry.lfs ? (await sha256Of(path)) === entry.lfs.oid : (await gitBlobIdOf(path, entry.size)) === entry.oid
}

async function downloadFile({ repo, entry, outRoot, baseUrl }) {
  const target = join(outRoot, repo, entry.path)
  if (await matchesListing(target, entry)) return 'skipped'
  await mkdir(dirname(target), { recursive: true })
  const part = `${target}.part`
  try {
    const response = await fetch(`${baseUrl}/${repo}/resolve/main/${entry.path}`, { signal: AbortSignal.timeout(DOWNLOAD_TIMEOUT_MS) })
    if (!response.ok) throw new Error(`Hugging Face answered HTTP ${response.status}`)
    await pipeline(Readable.fromWeb(response.body), createWriteStream(part))
    if (!(await matchesListing(part, entry))) throw new Error('the download does not match the size or checksum Hugging Face lists')
    await rename(part, target)
  } catch (error) {
    await rm(part, { force: true })
    throw new Error(`${entry.path}: ${error.message}`, { cause: error })
  }
  return 'downloaded'
}

/** Downloads one model into outRoot/<repo>/. Returns counts of downloaded and skipped files. */
export async function fetchModel({ repo, onnxFiles, outRoot, baseUrl = HUGGING_FACE, log = () => {} }) {
  let response
  try {
    response = await fetch(`${baseUrl}/api/models/${repo}/tree/main?recursive=true`, { signal: AbortSignal.timeout(LIST_TIMEOUT_MS) })
  } catch (error) {
    throw new UnreachableError(`Can't reach ${new URL(baseUrl).host} (${error.cause?.code ?? error.message}).`, { cause: error })
  }
  // Hugging Face answers 401 for a repo that doesn't exist, as well as for a private one.
  if (response.status === 404 || response.status === 401) throw new Error(`${repo} was not found on Hugging Face (or it is private). Check the id.`)
  if (!response.ok) throw new Error(`Hugging Face could not list ${repo} (HTTP ${response.status}).`)

  const wanted = selectFiles(await response.json(), onnxFiles, repo)
  const result = { downloaded: 0, skipped: 0 }
  for (const entry of wanted) {
    const outcome = await downloadFile({ repo, entry, outRoot, baseUrl })
    result[outcome]++
    log(`  ${outcome === 'skipped' ? 'have' : 'got '}  ${entry.path} (${(entry.size / 1e6).toFixed(1)} MB)`)
  }
  return result
}

/** Copies the WebAssembly runtime next to the models, since the library otherwise loads it from a CDN. */
export async function copyOrtFiles({ files, fromDir, toDir, log = () => {} }) {
  await mkdir(toDir, { recursive: true })
  for (const name of files) {
    let source
    try {
      source = await stat(join(fromDir, name))
    } catch {
      throw new Error(`${name} is not in ${fromDir}. Run npm install first.`)
    }
    const existing = await stat(join(toDir, name)).then((s) => s.size, () => -1)
    if (existing === source.size) {
      log(`  have  ${name}`)
    } else {
      await copyFile(join(fromDir, name), join(toDir, name))
      log(`  copy  ${name}`)
    }
  }
}

async function main() {
  const config = JSON.parse(await readFile(join(FRONTEND, 'voice-model.json'), 'utf8'))
  if (!isModelId(config.modelId)) throw new Error(`voice-model.json: "${config.modelId}" is not a Hugging Face id like owner/name`)
  const { models } = parseArgs(process.argv.slice(2))
  const onnxFiles = onnxFilesFor(config.dtype)

  for (const repo of models.length ? models : [config.modelId]) {
    console.log(repo)
    const { downloaded, skipped } = await fetchModel({ repo, onnxFiles, outRoot: join(FRONTEND, 'public/models'), log: console.log })
    console.log(`  ${downloaded} downloaded, ${skipped} already there`)
  }
  console.log('ONNX Runtime')
  await copyOrtFiles({
    files: config.ortFiles,
    fromDir: join(FRONTEND, 'node_modules/onnxruntime-web/dist'),
    toDir: join(FRONTEND, 'public/ort'),
    log: console.log,
  })
  console.log('Done. Files are in frontend/public/models/ and frontend/public/ort/ (git ignores both).')
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error(`\nfetch-model: ${error.message}`)
    if (error instanceof UnreachableError) {
      console.error('If huggingface.co is blocked on this network, copy frontend/public/models/ from a teammate who has already run this.')
    }
    process.exit(1)
  })
}
