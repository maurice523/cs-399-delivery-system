// Run with: npm run test:scripts  (Node's built-in test runner; no extra packages)
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { createServer } from 'node:http'
import { mkdir, mkdtemp, readdir, readFile, rm, stat, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { after, before, describe, test } from 'node:test'
import { copyOrtFiles, fetchModel, isModelId, onnxFilesFor, parseArgs, selectFiles, UnreachableError } from './fetch-model.mjs'

const REPO = 'someone/tiny-asr'
const ONNX = onnxFilesFor('q8')
const FILES = {
  'config.json': '{"a":1}',
  'tokenizer.json': '{"t":true}',
  'README.md': 'readme',
  '.gitattributes': '*.onnx filter=lfs',
  'quantize_config.json': '{}',
  'onnx/encoder_model_quantized.onnx': 'E'.repeat(5000),
  'onnx/decoder_model_merged_quantized.onnx': 'D'.repeat(7000),
  'onnx/decoder_model.onnx': 'X'.repeat(9000), // a bigger variant we must not download
}

const sha256 = (text) => createHash('sha256').update(text).digest('hex')
const gitBlobId = (text) => createHash('sha1').update(`blob ${Buffer.byteLength(text)}\0${text}`).digest('hex')

function listingFor(files) {
  return Object.entries(files).map(([path, text]) => {
    const entry = { type: 'file', path, size: Buffer.byteLength(text) }
    if (path.endsWith('.onnx')) entry.lfs = { oid: sha256(text), size: entry.size }
    else entry.oid = gitBlobId(text)
    return entry
  })
}

// A stand-in for huggingface.co. `served` can differ from what the listing promises.
function startFakeHub(files, served = {}) {
  const requests = []
  const server = createServer((req, res) => {
    requests.push(req.url)
    if (req.url.startsWith(`/api/models/${REPO}/tree/main`)) {
      res.setHeader('content-type', 'application/json')
      return res.end(JSON.stringify(listingFor(files)))
    }
    const prefix = `/${REPO}/resolve/main/`
    if (req.url.startsWith(prefix)) {
      const path = decodeURIComponent(req.url.slice(prefix.length))
      if (path in files) return res.end(served[path] ?? files[path])
    }
    res.statusCode = 404
    res.end('not found')
  })
  return new Promise((resolve) =>
    server.listen(0, '127.0.0.1', () =>
      resolve({
        baseUrl: `http://127.0.0.1:${server.address().port}`,
        downloads: () => requests.filter((url) => url.includes('/resolve/')),
        close: () => server.close(),
      }),
    ),
  )
}

const filesIn = async (dir) => (await readdir(dir, { recursive: true, withFileTypes: true })).filter((e) => e.isFile()).map((e) => join(e.parentPath, e.name).slice(dir.length + 1)).sort()

let work
before(async () => {
  work = await mkdtemp(join(tmpdir(), 'fetch-model-test-'))
})
after(() => rm(work, { recursive: true, force: true }))

let counter = 0
const freshDir = async () => {
  const dir = join(work, `run${counter++}`)
  await mkdir(dir, { recursive: true })
  return dir
}

describe('fetchModel', () => {
  test('downloads the config, tokenizer and the two 8-bit files, and nothing else', async () => {
    const hub = await startFakeHub(FILES)
    const outRoot = await freshDir()
    const result = await fetchModel({ repo: REPO, onnxFiles: ONNX, outRoot, baseUrl: hub.baseUrl })
    hub.close()
    assert.deepEqual(result, { downloaded: 4, skipped: 0 })
    assert.deepEqual(await filesIn(join(outRoot, REPO)), [
      'config.json',
      'onnx/decoder_model_merged_quantized.onnx',
      'onnx/encoder_model_quantized.onnx',
      'tokenizer.json',
    ])
    assert.equal(await readFile(join(outRoot, REPO, 'config.json'), 'utf8'), '{"a":1}')
  })

  test('running it again downloads nothing', async () => {
    const hub = await startFakeHub(FILES)
    const outRoot = await freshDir()
    await fetchModel({ repo: REPO, onnxFiles: ONNX, outRoot, baseUrl: hub.baseUrl })
    const before = hub.downloads().length
    const again = await fetchModel({ repo: REPO, onnxFiles: ONNX, outRoot, baseUrl: hub.baseUrl })
    hub.close()
    assert.deepEqual(again, { downloaded: 0, skipped: 4 })
    assert.equal(hub.downloads().length, before)
  })

  test('a damaged file with the right size is downloaded again', async () => {
    const hub = await startFakeHub(FILES)
    const outRoot = await freshDir()
    await fetchModel({ repo: REPO, onnxFiles: ONNX, outRoot, baseUrl: hub.baseUrl })
    await writeFile(join(outRoot, REPO, 'onnx/encoder_model_quantized.onnx'), 'Z'.repeat(5000))
    await writeFile(join(outRoot, REPO, 'config.json'), '{"a":2}')
    const again = await fetchModel({ repo: REPO, onnxFiles: ONNX, outRoot, baseUrl: hub.baseUrl })
    hub.close()
    assert.deepEqual(again, { downloaded: 2, skipped: 2 })
    assert.equal(await readFile(join(outRoot, REPO, 'config.json'), 'utf8'), '{"a":1}')
    assert.equal(await readFile(join(outRoot, REPO, 'onnx/encoder_model_quantized.onnx'), 'utf8'), 'E'.repeat(5000))
  })

  test('a download that does not match the listing is rejected and leaves nothing behind', async () => {
    const hub = await startFakeHub(FILES, { 'onnx/encoder_model_quantized.onnx': 'Z'.repeat(5000) })
    const outRoot = await freshDir()
    await assert.rejects(
      fetchModel({ repo: REPO, onnxFiles: ONNX, outRoot, baseUrl: hub.baseUrl }),
      /encoder_model_quantized\.onnx: the download does not match/,
    )
    hub.close()
    const left = await filesIn(join(outRoot, REPO))
    assert.ok(!left.some((name) => name.includes('encoder_model_quantized')), left.join(', '))
  })

  test('a file that vanishes during the download is reported with its name', async () => {
    const hub = await startFakeHub({ ...FILES })
    const outRoot = await freshDir()
    const original = globalThis.fetch
    globalThis.fetch = (url, ...rest) => (String(url).endsWith('tokenizer.json') ? Promise.resolve(new Response('gone', { status: 404 })) : original(url, ...rest))
    try {
      await assert.rejects(fetchModel({ repo: REPO, onnxFiles: ONNX, outRoot, baseUrl: hub.baseUrl }), /tokenizer\.json: Hugging Face answered HTTP 404/)
    } finally {
      globalThis.fetch = original
      hub.close()
    }
  })

  test('says so when the model has no 8-bit files', async () => {
    const hub = await startFakeHub({ 'config.json': '{}', 'onnx/model.onnx': 'x' })
    await assert.rejects(
      fetchModel({ repo: REPO, onnxFiles: ONNX, outRoot: await freshDir(), baseUrl: hub.baseUrl }),
      /has no onnx\/encoder_model_quantized\.onnx/,
    )
    hub.close()
  })

  test('says so when the model does not exist', async () => {
    const hub = await startFakeHub(FILES)
    await assert.rejects(
      fetchModel({ repo: 'someone/other', onnxFiles: ONNX, outRoot: await freshDir(), baseUrl: hub.baseUrl }),
      /was not found/,
    )
    hub.close()
  })

  test('a 401 for an unknown model reads as "not found", like the real service sends', async () => {
    const server = createServer((req, res) => {
      res.statusCode = 401
      res.end('Repository not found')
    })
    await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
    await assert.rejects(
      fetchModel({ repo: REPO, onnxFiles: ONNX, outRoot: await freshDir(), baseUrl: `http://127.0.0.1:${server.address().port}` }),
      /was not found on Hugging Face \(or it is private\)/,
    )
    server.close()
  })

  test('reports an unreachable host as UnreachableError', async () => {
    await assert.rejects(
      fetchModel({ repo: REPO, onnxFiles: ONNX, outRoot: await freshDir(), baseUrl: 'http://127.0.0.1:1' }),
      (error) => error instanceof UnreachableError && /Can't reach 127\.0\.0\.1:1/.test(error.message),
    )
  })
})

describe('selectFiles', () => {
  test('skips docs and git metadata but keeps tokenizer files', () => {
    const picked = selectFiles(listingFor(FILES), ONNX, REPO).map((e) => e.path)
    assert.deepEqual(picked.sort(), ['config.json', 'onnx/decoder_model_merged_quantized.onnx', 'onnx/encoder_model_quantized.onnx', 'tokenizer.json'])
  })

  test('a repo without config.json is refused', () => {
    const { 'config.json': _, ...rest } = FILES
    assert.throws(() => selectFiles(listingFor(rest), ONNX, REPO), /has no config\.json/)
  })
})

describe('arguments', () => {
  test('no arguments means the default model', () => assert.deepEqual(parseArgs([]), { models: [] }))
  test('--model can be repeated', () => {
    assert.deepEqual(parseArgs(['--model', 'a/b', '--model', 'c/d.e']), { models: ['a/b', 'c/d.e'] })
  })
  test('unknown arguments are refused', () => assert.throws(() => parseArgs(['--all']), /Unknown argument "--all"/))
  test('a missing or malformed id is refused', () => {
    assert.throws(() => parseArgs(['--model']), /needs a Hugging Face id/)
    assert.throws(() => parseArgs(['--model', 'noslash']), /needs a Hugging Face id/)
  })
  test('ids that could escape the models folder are refused', () => {
    for (const bad of ['../x', 'a/..', './x', 'a/b/c', '/etc/passwd', 'a b/c']) assert.equal(isModelId(bad), false, bad)
    assert.equal(isModelId('onnx-community/moonshine-tiny-ONNX'), true)
  })
  test('only the 8-bit file names are known', () => {
    assert.deepEqual(ONNX, ['onnx/encoder_model_quantized.onnx', 'onnx/decoder_model_merged_quantized.onnx'])
    assert.throws(() => onnxFilesFor('fp32'), /Unsupported dtype "fp32"/)
  })
})

describe('copyOrtFiles', () => {
  test('copies the runtime files, and skips them next time', async () => {
    const from = await freshDir()
    const to = join(await freshDir(), 'ort')
    await writeFile(join(from, 'a.mjs'), 'export {}')
    await writeFile(join(from, 'a.wasm'), 'wasm-bytes')
    const log = []
    await copyOrtFiles({ files: ['a.mjs', 'a.wasm'], fromDir: from, toDir: to, log: (line) => log.push(line) })
    await copyOrtFiles({ files: ['a.mjs', 'a.wasm'], fromDir: from, toDir: to, log: (line) => log.push(line) })
    assert.deepEqual(log.map((line) => line.trim().split(/\s+/)[0]), ['copy', 'copy', 'have', 'have'])
    assert.equal((await stat(join(to, 'a.wasm'))).size, 10)
  })

  test('tells you to run npm install when the runtime is missing', async () => {
    await assert.rejects(copyOrtFiles({ files: ['nope.wasm'], fromDir: await freshDir(), toDir: await freshDir() }), /Run npm install first/)
  })
})
