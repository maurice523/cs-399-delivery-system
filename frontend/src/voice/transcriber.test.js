import { describe, expect, it, vi } from 'vitest'
import { createTranscriber } from './transcriber.js'

const AUDIO = new Float32Array(16000)
const deferred = () => {
  const d = {}
  d.promise = new Promise((resolve, reject) => Object.assign(d, { resolve, reject }))
  return d
}

describe('createTranscriber', () => {
  it('loads the model once, however many jobs ask for it', async () => {
    const loadPipeline = vi.fn(async () => async () => ({ text: 'ok' }))
    const transcriber = createTranscriber({ loadPipeline })
    await transcriber.handle({ type: 'load', id: 1 })
    await transcriber.handle({ type: 'load', id: 2 })
    await transcriber.handle({ type: 'transcribe', id: 3, audio: AUDIO })
    expect(loadPipeline).toHaveBeenCalledTimes(1)
  })

  it('answers a load with ready and the same id', async () => {
    const transcriber = createTranscriber({ loadPipeline: async () => async () => ({ text: '' }) })
    expect(await transcriber.handle({ type: 'load', id: 7 })).toEqual({ type: 'ready', id: 7 })
  })

  it('answers a transcription with the text and the same id', async () => {
    const recognize = vi.fn(async () => ({ text: ' Nobody home. ' }))
    const transcriber = createTranscriber({ loadPipeline: async () => recognize })
    const reply = await transcriber.handle({ type: 'transcribe', id: 4, audio: AUDIO })
    expect(reply).toEqual({ type: 'result', id: 4, text: ' Nobody home. ' })
    expect(recognize).toHaveBeenCalledWith(AUDIO)
  })

  it('loads on its own if the first job is a transcription', async () => {
    const loadPipeline = vi.fn(async () => async () => ({ text: 'hi' }))
    const reply = await createTranscriber({ loadPipeline }).handle({ type: 'transcribe', id: 1, audio: AUDIO })
    expect(reply.text).toBe('hi')
    expect(loadPipeline).toHaveBeenCalledTimes(1)
  })

  it('treats a missing text as an empty string', async () => {
    const transcriber = createTranscriber({ loadPipeline: async () => async () => ({}) })
    expect((await transcriber.handle({ type: 'transcribe', id: 1, audio: AUDIO })).text).toBe('')
  })

  it('runs one job at a time, in the order they arrived', async () => {
    const gates = [deferred(), deferred()]
    const events = []
    let call = 0
    const recognize = vi.fn(async () => {
      const n = call++
      events.push(`start ${n}`)
      await gates[n].promise
      events.push(`end ${n}`)
      return { text: `job ${n}` }
    })
    const transcriber = createTranscriber({ loadPipeline: async () => recognize })

    const first = transcriber.handle({ type: 'transcribe', id: 1, audio: AUDIO })
    const second = transcriber.handle({ type: 'transcribe', id: 2, audio: AUDIO })
    await vi.waitFor(() => expect(events).toEqual(['start 0']))
    gates[0].resolve()
    await first
    gates[1].resolve()
    await second
    expect(events).toEqual(['start 0', 'end 0', 'start 1', 'end 1'])
  })

  it('turns a failure into an error reply and keeps working afterwards', async () => {
    let fail = true
    const recognize = async () => {
      if (fail) throw new Error('out of memory')
      return { text: 'fine' }
    }
    const transcriber = createTranscriber({ loadPipeline: async () => recognize })
    expect(await transcriber.handle({ type: 'transcribe', id: 1, audio: AUDIO })).toEqual({ type: 'error', id: 1, message: 'out of memory' })
    fail = false
    expect(await transcriber.handle({ type: 'transcribe', id: 2, audio: AUDIO })).toMatchObject({ type: 'result', text: 'fine' })
  })

  it('tries loading again after a failed load', async () => {
    const loadPipeline = vi
      .fn()
      .mockRejectedValueOnce(new Error('files missing'))
      .mockResolvedValueOnce(async () => ({ text: 'ok' }))
    const transcriber = createTranscriber({ loadPipeline })
    expect(await transcriber.handle({ type: 'load', id: 1 })).toEqual({ type: 'error', id: 1, message: 'files missing' })
    expect(await transcriber.handle({ type: 'load', id: 2 })).toEqual({ type: 'ready', id: 2 })
    expect(loadPipeline).toHaveBeenCalledTimes(2)
  })

  it('loads the model a load request names, and transcribes with it afterwards', async () => {
    const loadPipeline = vi.fn(async (modelId) => async () => ({ text: `heard by ${modelId}` }))
    const transcriber = createTranscriber({ loadPipeline })
    await transcriber.handle({ type: 'load', id: 1, modelId: 'owner/one' })
    expect(loadPipeline).toHaveBeenCalledWith('owner/one')
    expect((await transcriber.handle({ type: 'transcribe', id: 2, audio: AUDIO })).text).toBe('heard by owner/one')
  })

  it('uses the default model (no id passed on) when none is named', async () => {
    const loadPipeline = vi.fn(async () => async () => ({ text: 'ok' }))
    await createTranscriber({ loadPipeline }).handle({ type: 'load', id: 1 })
    expect(loadPipeline).toHaveBeenCalledWith(undefined)
  })

  it('keeps each model it has loaded, so switching back does not load again', async () => {
    const loadPipeline = vi.fn(async (modelId) => async () => ({ text: modelId }))
    const transcriber = createTranscriber({ loadPipeline })
    await transcriber.handle({ type: 'load', id: 1, modelId: 'a/a' })
    await transcriber.handle({ type: 'load', id: 2, modelId: 'b/b' })
    expect((await transcriber.handle({ type: 'transcribe', id: 3, audio: AUDIO })).text).toBe('b/b')
    await transcriber.handle({ type: 'load', id: 4, modelId: 'a/a' })
    expect((await transcriber.handle({ type: 'transcribe', id: 5, audio: AUDIO })).text).toBe('a/a')
    expect(loadPipeline).toHaveBeenCalledTimes(2)
  })

  it('reports an unknown message instead of ignoring it', async () => {
    const reply = await createTranscriber({ loadPipeline: async () => async () => ({}) }).handle({ type: 'dance', id: 9 })
    expect(reply).toEqual({ type: 'error', id: 9, message: 'Unknown message type "dance"' })
  })
})
