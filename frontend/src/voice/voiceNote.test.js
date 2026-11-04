import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { silence, tone } from './testSounds.js'
import { createVoiceNote, isPermissionError, MAX_SECONDS } from './voiceNote.js'

const deferred = () => {
  const d = {}
  d.promise = new Promise((resolve, reject) => Object.assign(d, { resolve, reject }))
  return d
}
const blobLike = { arrayBuffer: async () => new ArrayBuffer(8) }
const permissionError = () => Object.assign(new Error('denied'), { name: 'NotAllowedError' })

function setup({ audio = tone(2, 0.3), transcript = 'Nobody was home.', startRecording, load, transcribe } = {}) {
  const handle = { stop: vi.fn(async () => blobLike), cancel: vi.fn() }
  const transcriber = {
    load: vi.fn(load ?? (async () => {})),
    transcribe: vi.fn(transcribe ?? (async () => transcript)),
    terminate: vi.fn(),
  }
  const deps = {
    startRecording: vi.fn(startRecording ?? (async () => handle)),
    decode: vi.fn(async () => audio),
    createTranscriber: vi.fn(() => transcriber),
    onText: vi.fn(),
  }
  const note = createVoiceNote(deps)
  return { note, handle, transcriber, deps, status: () => note.getSnapshot().status }
}

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

describe('getting ready', () => {
  it('starts out getting ready, and is idle once the model has loaded', async () => {
    const t = setup()
    expect(t.status()).toBe('getting-ready')
    await t.note.prepare()
    expect(t.status()).toBe('idle')
    expect(t.deps.createTranscriber).toHaveBeenCalledTimes(1)
  })

  it('stays getting ready while the model is loading, and cannot record yet', async () => {
    const loading = deferred()
    const t = setup({ load: () => loading.promise })
    const preparing = t.note.prepare()
    await t.note.start()
    expect(t.status()).toBe('getting-ready')
    expect(t.deps.startRecording).not.toHaveBeenCalled()
    loading.resolve()
    await preparing
    expect(t.status()).toBe('idle')
  })

  it('is unavailable when the model cannot load, and then refuses to record', async () => {
    const t = setup({ load: async () => Promise.reject(new Error('files missing')) })
    await t.note.prepare()
    expect(t.status()).toBe('unavailable')
    await t.note.start()
    expect(t.deps.startRecording).not.toHaveBeenCalled()
  })
})

describe('recording', () => {
  it('goes through recording, transcribing and done, and hands over the text', async () => {
    const t = setup()
    const seen = []
    t.note.subscribe(() => seen.push(t.status()))
    await t.note.prepare()
    await t.note.start()
    await t.note.stop()
    expect(seen).toEqual(['getting-ready', 'idle', 'getting-ready', 'recording', 'transcribing', 'done'])
    expect(t.deps.onText).toHaveBeenCalledExactlyOnceWith('Nobody was home.')
    expect(t.transcriber.transcribe).toHaveBeenCalledWith(expect.any(Float32Array))
    expect(t.handle.stop).toHaveBeenCalledTimes(1)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('trims the text before handing it over', async () => {
    const t = setup({ transcript: '  Nobody home. \n' })
    await t.note.prepare()
    await t.note.start()
    await t.note.stop()
    expect(t.deps.onText).toHaveBeenCalledWith('Nobody home.')
  })

  it('counts the seconds while recording', async () => {
    const t = setup()
    await t.note.prepare()
    await t.note.start()
    expect(t.note.getSnapshot().seconds).toBe(0)
    await vi.advanceTimersByTimeAsync(3100)
    expect(t.note.getSnapshot().seconds).toBe(3)
  })

  it('ignores a second press of Record while the first is still starting', async () => {
    const t = setup()
    await t.note.prepare()
    const first = t.note.start()
    await t.note.start()
    await first
    expect(t.deps.startRecording).toHaveBeenCalledTimes(1)
  })

  it('ignores Stop when nothing is recording', async () => {
    const t = setup()
    await t.note.prepare()
    await t.note.stop()
    expect(t.status()).toBe('idle')
    expect(t.handle.stop).not.toHaveBeenCalled()
  })

  it('can record again after a finished recording', async () => {
    const t = setup()
    await t.note.prepare()
    await t.note.start()
    await t.note.stop()
    await t.note.start()
    expect(t.status()).toBe('recording')
    await t.note.stop()
    expect(t.deps.onText).toHaveBeenCalledTimes(2)
  })
})

describe('when something goes wrong', () => {
  it('shows microphone blocked when permission is refused, and works after it is allowed', async () => {
    const t = setup({ startRecording: vi.fn().mockRejectedValueOnce(permissionError()) })
    await t.note.prepare()
    await t.note.start()
    expect(t.status()).toBe('mic-blocked')
    t.deps.startRecording.mockResolvedValue(t.handle)
    await t.note.start()
    expect(t.status()).toBe('recording')
  })

  it('shows failed for any other microphone problem', async () => {
    const t = setup({ startRecording: async () => Promise.reject(Object.assign(new Error('none'), { name: 'NotFoundError' })) })
    await t.note.prepare()
    await t.note.start()
    expect(t.status()).toBe('failed')
  })

  it('treats silence as too quiet and does not run the model', async () => {
    const t = setup({ audio: silence(2) })
    await t.note.prepare()
    await t.note.start()
    await t.note.stop()
    expect(t.note.getSnapshot()).toMatchObject({ status: 'too-quiet', reason: 'too-quiet' })
    expect(t.transcriber.transcribe).not.toHaveBeenCalled()
    expect(t.deps.onText).not.toHaveBeenCalled()
  })

  it('treats a very short clip as too quiet too, and does not run the model', async () => {
    const t = setup({ audio: tone(0.4, 0.5) })
    await t.note.prepare()
    await t.note.start()
    await t.note.stop()
    expect(t.note.getSnapshot()).toMatchObject({ status: 'too-quiet', reason: 'too-short' })
    expect(t.transcriber.transcribe).not.toHaveBeenCalled()
  })

  it('treats an empty transcript as too quiet', async () => {
    const t = setup({ transcript: '   ' })
    await t.note.prepare()
    await t.note.start()
    await t.note.stop()
    expect(t.note.getSnapshot()).toMatchObject({ status: 'too-quiet', reason: 'no-speech' })
    expect(t.deps.onText).not.toHaveBeenCalled()
  })

  it('shows failed when transcription throws, and can try again', async () => {
    const t = setup({ transcribe: vi.fn().mockRejectedValueOnce(new Error('out of memory')).mockResolvedValue('Second try.') })
    await t.note.prepare()
    await t.note.start()
    await t.note.stop()
    expect(t.status()).toBe('failed')
    await t.note.start()
    await t.note.stop()
    expect(t.status()).toBe('done')
    expect(t.deps.onText).toHaveBeenCalledExactlyOnceWith('Second try.')
  })

  it('shows failed when the recording cannot be read', async () => {
    const t = setup()
    t.deps.decode.mockRejectedValue(new Error('unsupported format'))
    await t.note.prepare()
    await t.note.start()
    await t.note.stop()
    expect(t.status()).toBe('failed')
  })

  it('recognises the errors a refused microphone produces', () => {
    for (const name of ['NotAllowedError', 'SecurityError', 'PermissionDeniedError']) expect(isPermissionError({ name })).toBe(true)
    for (const name of ['NotFoundError', 'AbortError', undefined]) expect(isPermissionError({ name })).toBe(false)
    expect(isPermissionError(undefined)).toBe(false)
  })
})

describe('the 30-second limit', () => {
  it('keeps recording just before the limit', async () => {
    const t = setup()
    await t.note.prepare()
    await t.note.start()
    await vi.advanceTimersByTimeAsync((MAX_SECONDS - 1) * 1000)
    expect(t.status()).toBe('recording')
    expect(t.note.getSnapshot().limitReached).toBe(false)
  })

  it('stops by itself at the limit, notes it, and still transcribes what was said', async () => {
    const t = setup()
    await t.note.prepare()
    await t.note.start()
    await vi.advanceTimersByTimeAsync(MAX_SECONDS * 1000)
    await vi.waitFor(() => expect(t.status()).toBe('done'))
    expect(t.note.getSnapshot()).toMatchObject({ limitReached: true, seconds: MAX_SECONDS })
    expect(t.handle.stop).toHaveBeenCalledTimes(1)
    expect(t.deps.onText).toHaveBeenCalledTimes(1)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('forgets the limit when the next recording starts', async () => {
    const t = setup()
    await t.note.prepare()
    await t.note.start()
    await vi.advanceTimersByTimeAsync(MAX_SECONDS * 1000)
    await vi.waitFor(() => expect(t.status()).toBe('done'))
    await t.note.start()
    expect(t.note.getSnapshot()).toMatchObject({ limitReached: false, seconds: 0 })
  })
})

describe('closing the form (dispose)', () => {
  it('stops the microphone, discards the audio, and stops the worker', async () => {
    const t = setup()
    await t.note.prepare()
    await t.note.start()
    t.note.dispose()
    expect(t.handle.cancel).toHaveBeenCalledTimes(1)
    expect(t.transcriber.terminate).toHaveBeenCalledTimes(1)
    expect(vi.getTimerCount()).toBe(0)
    await t.note.stop()
    expect(t.handle.stop).not.toHaveBeenCalled()
  })

  it('drops a transcript that arrives after the form closed', async () => {
    const result = deferred()
    const t = setup({ transcribe: () => result.promise })
    await t.note.prepare()
    await t.note.start()
    const stopping = t.note.stop()
    await vi.waitFor(() => expect(t.transcriber.transcribe).toHaveBeenCalled())
    t.note.dispose()
    result.resolve('Too late.')
    await stopping
    expect(t.deps.onText).not.toHaveBeenCalled()
    expect(t.status()).toBe('transcribing')
  })

  it('releases a microphone that was granted after the form closed', async () => {
    const granted = deferred()
    const t = setup({ startRecording: () => granted.promise })
    await t.note.prepare()
    const starting = t.note.start()
    t.note.dispose()
    granted.resolve(t.handle)
    await starting
    expect(t.handle.cancel).toHaveBeenCalledTimes(1)
    expect(t.status()).not.toBe('recording')
  })

  it('does nothing if the model finishes loading after the form closed', async () => {
    const loading = deferred()
    const t = setup({ load: () => loading.promise })
    const preparing = t.note.prepare()
    t.note.dispose()
    loading.resolve()
    await preparing
    expect(t.status()).toBe('getting-ready')
  })
})

describe('subscribing', () => {
  it('gives the same snapshot until something changes, and a new one after', async () => {
    const t = setup()
    const before = t.note.getSnapshot()
    expect(t.note.getSnapshot()).toBe(before)
    await t.note.prepare()
    expect(t.note.getSnapshot()).not.toBe(before)
  })

  it('stops telling a listener that unsubscribed', async () => {
    const t = setup()
    const listener = vi.fn()
    const unsubscribe = t.note.subscribe(listener)
    unsubscribe()
    await t.note.prepare()
    expect(listener).not.toHaveBeenCalled()
  })
})
