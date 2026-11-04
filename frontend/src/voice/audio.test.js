import { describe, expect, it, vi } from 'vitest'
import { checkClip, chooseRecordingFormat, decodeToMono16k, mixToMono, resample } from './audio.js'
import { hiss, join, silence, tone } from './testSounds.js'

const peak = (samples) => samples.reduce((max, x) => Math.max(max, Math.abs(x)), 0)

describe('chooseRecordingFormat', () => {
  it('prefers webm with opus, which Chrome and Firefox record', () => {
    expect(chooseRecordingFormat(() => true)).toBe('audio/webm;codecs=opus')
  })

  it('falls back to mp4 for Safari', () => {
    expect(chooseRecordingFormat((type) => type === 'audio/mp4')).toBe('audio/mp4')
  })

  it('returns an empty string when nothing is listed, so the browser picks', () => {
    expect(chooseRecordingFormat(() => false)).toBe('')
  })

  it('returns an empty string where MediaRecorder does not exist', () => {
    expect(chooseRecordingFormat()).toBe('')
  })
})

describe('mixToMono', () => {
  it('averages the channels', () => {
    const mono = mixToMono([Float32Array.of(1, 0.5, -1), Float32Array.of(0, 0.5, 1)])
    expect(Array.from(mono)).toEqual([0.5, 0.5, 0])
  })

  it('copies a single channel instead of sharing its memory', () => {
    const channel = Float32Array.of(0.25, 0.5)
    const mono = mixToMono([channel])
    expect(Array.from(mono)).toEqual([0.25, 0.5])
    mono[0] = 9
    expect(channel[0]).toBe(0.25)
  })
})

describe('resample', () => {
  it('returns the samples untouched when the rate already matches', () => {
    const samples = tone(0.1, 0.5)
    expect(resample(samples, 16000, 16000)).toBe(samples)
  })

  it('gives a third of the samples going from 48 kHz to 16 kHz', () => {
    expect(resample(silence(1, 48000), 48000, 16000)).toHaveLength(16000)
  })

  it('handles rates that do not divide evenly (44.1 kHz)', () => {
    const out = resample(tone(1, 0.5, { rate: 44100 }), 44100, 16000)
    expect(out).toHaveLength(16000)
    expect(out.every(Number.isFinite)).toBe(true)
  })

  it('keeps a steady level steady', () => {
    const out = resample(new Float32Array(4800).fill(0.3), 48000, 16000)
    expect(out.every((x) => Math.abs(x - 0.3) < 1e-6)).toBe(true)
  })

  it('keeps the loudness of a speech-range tone when downsampling', () => {
    const out = resample(tone(0.5, 0.8, { rate: 48000, hz: 300 }), 48000, 16000)
    expect(peak(out)).toBeGreaterThan(0.7)
    expect(peak(out)).toBeLessThanOrEqual(0.8)
  })

  it('smooths away a tone above the new rate limit instead of folding it back', () => {
    // 20 kHz cannot exist at 16 kHz sampling (limit 8 kHz); averaging should crush it.
    const out = resample(tone(0.2, 0.8, { rate: 48000, hz: 20000 }), 48000, 16000)
    expect(peak(out)).toBeLessThan(0.3)
  })

  it('doubles the samples going from 8 kHz to 16 kHz, interpolating between them', () => {
    const out = resample(Float32Array.of(0, 1, 0, -1), 8000, 16000)
    expect(Array.from(out)).toEqual([0, 0.5, 1, 0.5, 0, -0.5, -1, -1])
  })

  it('copes with an empty recording', () => {
    expect(resample(new Float32Array(0), 48000, 16000)).toHaveLength(0)
  })
})

describe('checkClip', () => {
  it('accepts two seconds of a clear voice-level sound', () => {
    expect(checkClip(tone(2, 0.3))).toMatchObject({ ok: true })
  })

  it('refuses a clip shorter than 0.7 seconds, however loud', () => {
    expect(checkClip(tone(0.5, 0.9))).toMatchObject({ ok: false, reason: 'too-short' })
  })

  it('accepts a clip just over the minimum length', () => {
    expect(checkClip(tone(0.75, 0.3)).ok).toBe(true)
  })

  it('refuses pure silence', () => {
    expect(checkClip(silence(3))).toMatchObject({ ok: false, reason: 'too-quiet', loudness: 0 })
  })

  it('refuses a quiet room: faint background hiss', () => {
    expect(checkClip(hiss(3, 0.004))).toMatchObject({ ok: false, reason: 'too-quiet' })
  })

  it('accepts speech with long pauses around it', () => {
    expect(checkClip(join(silence(1), tone(0.8, 0.2), silence(1))).ok).toBe(true)
  })

  it('ignores a single click in an otherwise silent recording', () => {
    expect(checkClip(join(silence(1), tone(0.05, 0.9), silence(1)))).toMatchObject({ ok: false, reason: 'too-quiet' })
  })

  it('measures at other sample rates too', () => {
    expect(checkClip(tone(1, 0.3, { rate: 48000 }), 48000).ok).toBe(true)
  })
})

describe('decodeToMono16k', () => {
  const fakeContext = ({ sampleRate, channels }) => {
    const context = {
      requestedRate: null,
      closed: false,
      decodeAudioData: vi.fn(async () => ({
        sampleRate,
        numberOfChannels: channels.length,
        getChannelData: (i) => channels[i],
      })),
      close: vi.fn(() => (context.closed = true)),
    }
    return context
  }

  it('asks for a 16 kHz context, mixes stereo to mono and closes the context', async () => {
    const context = fakeContext({ sampleRate: 16000, channels: [Float32Array.of(1, 1, 0, 0), Float32Array.of(0, 0, 1, 1)] })
    const createContext = vi.fn(() => context)
    const out = await decodeToMono16k(new ArrayBuffer(8), { createContext })
    expect(createContext).toHaveBeenCalledWith(16000)
    expect(Array.from(out)).toEqual([0.5, 0.5, 0.5, 0.5])
    expect(context.close).toHaveBeenCalled()
  })

  it('resamples when the browser could not give a 16 kHz context', async () => {
    const context = fakeContext({ sampleRate: 48000, channels: [new Float32Array(4800)] })
    const out = await decodeToMono16k(new ArrayBuffer(8), { createContext: () => context })
    expect(out).toHaveLength(1600)
  })

  it('closes the context even when decoding fails', async () => {
    const context = fakeContext({ sampleRate: 16000, channels: [new Float32Array(10)] })
    context.decodeAudioData.mockRejectedValue(new Error('bad data'))
    await expect(decodeToMono16k(new ArrayBuffer(8), { createContext: () => context })).rejects.toThrow('bad data')
    expect(context.close).toHaveBeenCalled()
  })

  it('hands back memory it owns, so it can be transferred to a worker', async () => {
    const channel = Float32Array.of(0.1, 0.2, 0.3)
    const context = fakeContext({ sampleRate: 16000, channels: [channel] })
    const out = await decodeToMono16k(new ArrayBuffer(8), { createContext: () => context })
    expect(out.buffer).not.toBe(channel.buffer)
  })
})
