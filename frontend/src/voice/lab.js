// Logic for the voice lab (/voice-lab), the development page that runs the same clips through
// several speech models and compares them.
import { TARGET_RATE } from './audio.js'

export const CANDIDATES = [
  { id: 'onnx-community/moonshine-tiny-ONNX', label: 'Moonshine tiny' },
  { id: 'onnx-community/moonshine-base-ONNX', label: 'Moonshine base' },
  { id: 'onnx-community/whisper-tiny.en', label: 'Whisper tiny.en' },
  { id: 'onnx-community/whisper-base.en', label: 'Whisper base.en' },
]

// Models differ on whether they write "9" or "nine", so small numbers are compared as words.
const NUMBER_WORDS = Object.fromEntries(
  'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'
    .split(' ')
    .map((word, number) => [String(number), word])
    .concat([['30', 'thirty'], ['40', 'forty'], ['50', 'fifty'], ['60', 'sixty'], ['70', 'seventy'], ['80', 'eighty'], ['90', 'ninety']]),
)

/** Lower-case words with punctuation removed. "617-555-0142" becomes three words; "9" becomes "nine". */
export function toWords(text) {
  return text
    .toLowerCase()
    .replace(/[’‘]/g, "'")
    .replace(/[^a-z0-9' ]+/g, ' ')
    .split(/\s+/)
    .filter(Boolean)
    .map((word) => NUMBER_WORDS[word] ?? word)
}

/** Word error rate: word-level edit distance divided by the length of the reference. Null if there is no reference. */
export function wordErrorRate(reference, hypothesis) {
  const a = toWords(reference)
  const b = toWords(hypothesis)
  if (!a.length) return null
  const d = Array.from({ length: a.length + 1 }, (_, i) => [i, ...Array(b.length).fill(0)])
  for (let j = 1; j <= b.length; j++) d[0][j] = j
  for (let i = 1; i <= a.length; i++) {
    for (let j = 1; j <= b.length; j++) {
      d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1))
    }
  }
  return d[a.length][b.length] / a.length
}

/** manifest.json: a list of { file, text, condition? }. Returns a Map from file name to its entry. */
export function parseManifest(json) {
  let list
  try {
    list = JSON.parse(json)
  } catch {
    throw new Error('manifest.json is not valid JSON')
  }
  if (!Array.isArray(list) || list.some((entry) => typeof entry?.file !== 'string' || typeof entry?.text !== 'string')) {
    throw new Error('manifest.json must be a list of { "file": "...", "text": "..." }')
  }
  return new Map(list.map((entry) => [entry.file, entry]))
}

const mean = (numbers) => (numbers.length ? numbers.reduce((sum, n) => sum + n, 0) / numbers.length : null)

export function summarize({ modelId, loadMs, warmUpMs, runs }) {
  const scored = runs.filter((run) => run.wer !== null)
  const conditions = [...new Set(scored.map((run) => run.condition).filter(Boolean))]
  return {
    modelId,
    loadMs,
    warmUpMs,
    meanMs: mean(runs.map((run) => run.ms)),
    meanRealTimeFactor: mean(runs.map((run) => run.ms / 1000 / run.seconds)),
    meanWer: mean(scored.map((run) => run.wer)),
    werByCondition: Object.fromEntries(conditions.map((c) => [c, mean(scored.filter((run) => run.condition === c).map((run) => run.wer))])),
    runs,
  }
}

/**
 * Runs every clip through every model, each model in its own worker.
 * clips: [{ id, name, arrayBuffer(), expected?, condition? }]
 * Returns one summary per model, or { modelId, error } if a model failed to load or run.
 * The first transcription is an untimed warm-up, because it is slower than the rest.
 */
export async function runBakeOff({ modelIds, clips, decode, createClient, now = () => performance.now(), onProgress = () => {} }) {
  const results = []
  for (const modelId of modelIds) {
    const client = createClient()
    try {
      onProgress({ modelId, step: 'loading' })
      let started = now()
      await client.load(modelId)
      const loadMs = now() - started

      started = now()
      await client.transcribe(await decode(await clips[0].arrayBuffer()))
      const warmUpMs = now() - started

      const runs = []
      for (const [index, clip] of clips.entries()) {
        onProgress({ modelId, step: 'transcribing', done: index, total: clips.length })
        const audio = await decode(await clip.arrayBuffer())
        const seconds = audio.length / TARGET_RATE // before transcribe: sending the audio to the worker empties it
        started = now()
        const heard = (await client.transcribe(audio)).trim()
        const ms = now() - started
        runs.push({
          clipId: clip.id,
          name: clip.name,
          condition: clip.condition ?? null,
          expected: clip.expected ?? '',
          seconds,
          ms,
          heard,
          wer: clip.expected ? wordErrorRate(clip.expected, heard) : null,
        })
      }
      results.push(summarize({ modelId, loadMs, warmUpMs, runs }))
    } catch (error) {
      results.push({ modelId, error: error.message, runs: [] })
    } finally {
      client.terminate()
    }
  }
  return results
}

const percent = (value) => (value === null || value === undefined ? 'n/a' : `${Math.round(value * 100)}%`)
const seconds = (ms) => (ms === null || ms === undefined ? 'n/a' : `${(ms / 1000).toFixed(2)} s`)

/** A Markdown table of the summaries, ready to paste into the plan. */
export function resultsToMarkdown(results) {
  const conditions = [...new Set(results.filter((r) => !r.error).flatMap((r) => Object.keys(r.werByCondition)))]
  const label = (id) => CANDIDATES.find((c) => c.id === id)?.label ?? id
  const header = ['Model', 'Load', 'Mean time per clip', 'Real-time factor', 'Word error rate', ...conditions]
  const row = (cells) => `| ${cells.join(' | ')} |`
  const lines = [row(header), `|${header.map(() => '---|').join('')}`]
  for (const r of results) {
    if (r.error) {
      lines.push(row([label(r.modelId), `failed: ${r.error}`, ...Array(header.length - 2).fill('')]))
    } else {
      lines.push(
        row([
          label(r.modelId),
          seconds(r.loadMs),
          seconds(r.meanMs),
          r.meanRealTimeFactor.toFixed(2),
          percent(r.meanWer),
          ...conditions.map((c) => percent(r.werByCondition[c])),
        ]),
      )
    }
  }
  return lines.join('\n')
}
