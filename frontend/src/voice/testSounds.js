// Sounds for tests, built in code so no audio files are needed. Not shipped with the app.
export const RATE = 16000

export const tone = (seconds, amplitude, { rate = RATE, hz = 220 } = {}) =>
  Float32Array.from({ length: Math.round(seconds * rate) }, (_, i) => amplitude * Math.sin((2 * Math.PI * hz * i) / rate))

export const silence = (seconds, rate = RATE) => new Float32Array(Math.round(seconds * rate))

/** Steady background noise with a fixed seed, so tests are repeatable. */
export function hiss(seconds, amplitude) {
  let seed = 7
  return Float32Array.from({ length: Math.round(seconds * RATE) }, () => {
    seed = (seed * 1664525 + 1013904223) % 4294967296
    return amplitude * (seed / 4294967296 - 0.5) * 2
  })
}

export function join(...parts) {
  const out = new Float32Array(parts.reduce((n, p) => n + p.length, 0))
  let at = 0
  for (const part of parts) {
    out.set(part, at)
    at += part.length
  }
  return out
}
