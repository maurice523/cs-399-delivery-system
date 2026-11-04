// Turning a recording into what the model needs (mono, 16 kHz), and deciding whether
// it holds anything worth transcribing.

export const TARGET_RATE = 16000

// A clip shorter than this, or with no loud stretch, skips the model: Whisper-style models can
// invent text such as "Thank you." from near-silence. Both numbers are starting points to
// tune with real recordings (build steps 3 and 4).
export const MIN_SECONDS = 0.7
export const MIN_LOUD_RMS = 0.01 // about -40 dBFS
const WINDOW_SECONDS = 0.05
const LOUD_PERCENTILE = 0.9 // "loud" means the 90th-percentile window, so pauses and one click don't count

const RECORDING_FORMATS = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']

const browserSupports = (type) => typeof MediaRecorder !== 'undefined' && Boolean(MediaRecorder.isTypeSupported?.(type))

/** The first format this browser can record, or '' to let the browser choose. */
export function chooseRecordingFormat(isSupported = browserSupports) {
  return RECORDING_FORMATS.find((type) => isSupported(type)) ?? ''
}

/** Averages channels into one. Always returns a copy, so it is safe to hand to a worker. */
export function mixToMono(channels) {
  const mono = new Float32Array(channels[0].length)
  for (const channel of channels) {
    for (let i = 0; i < mono.length; i++) mono[i] += channel[i] / channels.length
  }
  return mono
}

/** Changes the sample rate. Downsampling averages the samples in each step (a simple low-pass); upsampling interpolates. */
export function resample(samples, fromRate, toRate) {
  if (fromRate === toRate) return samples
  const length = Math.floor((samples.length * toRate) / fromRate)
  const out = new Float32Array(length)
  const ratio = fromRate / toRate
  for (let i = 0; i < length; i++) {
    if (ratio > 1) {
      const start = Math.floor(i * ratio)
      const end = Math.min(samples.length, Math.max(start + 1, Math.floor((i + 1) * ratio)))
      let sum = 0
      for (let j = start; j < end; j++) sum += samples[j]
      out[i] = sum / (end - start)
    } else {
      const position = i * ratio
      const lower = Math.floor(position)
      const upper = Math.min(lower + 1, samples.length - 1)
      out[i] = samples[lower] + (samples[upper] - samples[lower]) * (position - lower)
    }
  }
  return out
}

/** { ok: true } or { ok: false, reason: 'too-short' | 'too-quiet' }, plus the measured loudness. */
export function checkClip(samples, rate = TARGET_RATE) {
  if (samples.length / rate < MIN_SECONDS) return { ok: false, reason: 'too-short', loudness: 0 }
  const size = Math.round(rate * WINDOW_SECONDS)
  const levels = []
  for (let start = 0; start + size <= samples.length; start += size) {
    let sum = 0
    for (let i = start; i < start + size; i++) sum += samples[i] * samples[i]
    levels.push(Math.sqrt(sum / size))
  }
  levels.sort((a, b) => a - b)
  const loudness = levels[Math.min(levels.length - 1, Math.floor(levels.length * LOUD_PERCENTILE))]
  return loudness >= MIN_LOUD_RMS ? { ok: true, loudness } : { ok: false, reason: 'too-quiet', loudness }
}

function createBrowserContext(sampleRate) {
  const Context = globalThis.AudioContext ?? globalThis.webkitAudioContext
  try {
    return new Context({ sampleRate })
  } catch {
    return new Context() // some browsers refuse a custom rate; resample() copes with whatever we get
  }
}

/** Decodes a recording (webm, mp4, ...) into mono 16 kHz samples. */
export async function decodeToMono16k(arrayBuffer, { createContext = createBrowserContext } = {}) {
  const context = createContext(TARGET_RATE)
  try {
    const buffer = await context.decodeAudioData(arrayBuffer)
    const channels = Array.from({ length: buffer.numberOfChannels }, (_, i) => buffer.getChannelData(i))
    return resample(mixToMono(channels), buffer.sampleRate, TARGET_RATE)
  } finally {
    context.close?.()
  }
}
