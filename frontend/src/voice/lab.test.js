import { describe, expect, it, vi } from 'vitest'
import { CANDIDATES, parseManifest, resultsToMarkdown, runBakeOff, summarize, toWords, wordErrorRate } from './lab.js'

describe('toWords', () => {
  it('ignores case and punctuation', () => {
    expect(toWords('Nobody was home, I knocked twice!')).toEqual(['nobody', 'was', 'home', 'i', 'knocked', 'twice'])
  })

  it('splits phone numbers written with dashes', () => {
    expect(toWords('617-555-0142')).toEqual(['617', '555', '0142'])
  })

  it('reads small numbers as words, so "9" and "nine" match', () => {
    expect(toWords('after 9')).toEqual(['after', 'nine'])
    expect(toWords('about 40 kilograms')).toEqual(['about', 'forty', 'kilograms'])
  })

  it('treats curly and straight apostrophes the same', () => {
    expect(toWords('didn’t')).toEqual(toWords("didn't"))
  })
})

describe('wordErrorRate', () => {
  it('is 0 for the same words', () => {
    expect(wordErrorRate('The gate was locked.', 'the gate was locked')).toBe(0)
  })

  it('counts a substitution', () => {
    expect(wordErrorRate('one two three four', 'one two three five')).toBe(0.25)
  })

  it('counts a missing word and an extra word', () => {
    expect(wordErrorRate('one two three four', 'one two four')).toBe(0.25)
    expect(wordErrorRate('one two', 'one two three')).toBe(0.5)
  })

  it('is 1 when nothing matches, and can go over 1 for rambling', () => {
    expect(wordErrorRate('a b', 'c d')).toBe(1)
    expect(wordErrorRate('a', 'b c d')).toBe(3)
  })

  it('treats "9" and "nine" as the same word', () => {
    expect(wordErrorRate('come back after nine', 'come back after 9')).toBe(0)
  })

  it('is null when there is no reference text', () => {
    expect(wordErrorRate('', 'anything')).toBeNull()
    expect(wordErrorRate('  ...  ', 'anything')).toBeNull()
  })

  it('is 1 when the model heard nothing', () => {
    expect(wordErrorRate('one two', '')).toBe(1)
  })
})

describe('parseManifest', () => {
  it('maps file names to their entries', () => {
    const map = parseManifest('[{"file":"a.wav","text":"hello","condition":"car"},{"file":"b.wav","text":"bye"}]')
    expect(map.get('a.wav')).toEqual({ file: 'a.wav', text: 'hello', condition: 'car' })
    expect([...map.keys()]).toEqual(['a.wav', 'b.wav'])
  })

  it('rejects text that is not JSON', () => {
    expect(() => parseManifest('nope')).toThrow('not valid JSON')
  })

  it('rejects JSON of the wrong shape', () => {
    expect(() => parseManifest('{"file":"a.wav"}')).toThrow('must be a list')
    expect(() => parseManifest('[{"file":"a.wav"}]')).toThrow('must be a list')
  })
})

describe('summarize', () => {
  const run = (over) => ({ seconds: 2, ms: 1000, wer: 0, condition: null, ...over })

  it('averages time, real-time factor and word error rate', () => {
    const s = summarize({ modelId: 'm', loadMs: 800, warmUpMs: 2000, runs: [run({ ms: 1000, wer: 0 }), run({ ms: 3000, wer: 0.5 })] })
    expect(s).toMatchObject({ modelId: 'm', loadMs: 800, warmUpMs: 2000, meanMs: 2000, meanRealTimeFactor: 1, meanWer: 0.25 })
  })

  it('leaves out clips with no expected text when scoring', () => {
    const s = summarize({ modelId: 'm', loadMs: 1, warmUpMs: 1, runs: [run({ wer: 0.4 }), run({ wer: null })] })
    expect(s.meanWer).toBe(0.4)
  })

  it('has no word error rate when no clip has expected text', () => {
    expect(summarize({ modelId: 'm', loadMs: 1, warmUpMs: 1, runs: [run({ wer: null })] }).meanWer).toBeNull()
  })

  it('splits the word error rate by recording condition', () => {
    const s = summarize({
      modelId: 'm',
      loadMs: 1,
      warmUpMs: 1,
      runs: [run({ condition: 'clean', wer: 0 }), run({ condition: 'car', wer: 0.2 }), run({ condition: 'car', wer: 0.4 })],
    })
    expect(s.werByCondition.clean).toBe(0)
    expect(s.werByCondition.car).toBeCloseTo(0.3)
  })
})

describe('runBakeOff', () => {
  const clipFor = (name, expected, condition) => ({ id: name, name, expected, condition, arrayBuffer: async () => new ArrayBuffer(8) })
  const decode = vi.fn(async () => new Float32Array(32000)) // 2 seconds at 16 kHz

  function fakeClients(replies = {}) {
    const made = []
    const createClient = vi.fn(() => {
      const client = {
        loaded: null,
        load: vi.fn(async (modelId) => {
          if (replies[modelId]?.loadError) throw new Error(replies[modelId].loadError)
          client.loaded = modelId
        }),
        transcribe: vi.fn(async (audio) => {
          audio.buffer.transfer?.() // a real worker takes the audio's memory
          return replies[client.loaded]?.text ?? 'the gate was locked'
        }),
        terminate: vi.fn(),
      }
      made.push(client)
      return client
    })
    return { createClient, made }
  }

  it('gives each model its own worker, loads it, and closes it afterwards', async () => {
    const { createClient, made } = fakeClients()
    await runBakeOff({ modelIds: ['a/a', 'b/b'], clips: [clipFor('c1.wav', 'the gate was locked')], decode, createClient })
    expect(made).toHaveLength(2)
    expect(made.map((c) => c.load.mock.calls[0][0])).toEqual(['a/a', 'b/b'])
    expect(made.every((c) => c.terminate.mock.calls.length === 1)).toBe(true)
  })

  it('does a warm-up transcription that is not counted among the runs', async () => {
    const { createClient, made } = fakeClients()
    const results = await runBakeOff({ modelIds: ['a/a'], clips: [clipFor('c1.wav', 'x'), clipFor('c2.wav', 'y')], decode, createClient })
    expect(made[0].transcribe).toHaveBeenCalledTimes(3) // 1 warm-up + 2 clips
    expect(results[0].runs).toHaveLength(2)
  })

  it('records time with the clock it is given, the clip length, what was heard and the word error rate', async () => {
    let t = 0
    const now = () => (t += 500)
    const { createClient } = fakeClients({ 'a/a': { text: ' the gate was open ' } })
    const [result] = await runBakeOff({ modelIds: ['a/a'], clips: [clipFor('c1.wav', 'the gate was locked', 'car')], decode, createClient, now })
    expect(result.loadMs).toBe(500)
    expect(result.runs[0]).toMatchObject({ name: 'c1.wav', seconds: 2, ms: 500, heard: 'the gate was open', expected: 'the gate was locked', condition: 'car', wer: 0.25 })
    expect(result.werByCondition).toEqual({ car: 0.25 })
  })

  it('leaves the word error rate empty for a clip with no expected text', async () => {
    const { createClient } = fakeClients()
    const [result] = await runBakeOff({ modelIds: ['a/a'], clips: [clipFor('c1.wav', '')], decode, createClient })
    expect(result.runs[0].wer).toBeNull()
  })

  it('reports a model that fails to load and carries on with the next one', async () => {
    const { createClient, made } = fakeClients({ 'a/a': { loadError: 'files missing' } })
    const results = await runBakeOff({ modelIds: ['a/a', 'b/b'], clips: [clipFor('c1.wav', 'x')], decode, createClient })
    expect(results[0]).toEqual({ modelId: 'a/a', error: 'files missing', runs: [] })
    expect(results[1].error).toBeUndefined()
    expect(made[0].terminate).toHaveBeenCalled()
  })

  it('reports progress', async () => {
    const { createClient } = fakeClients()
    const onProgress = vi.fn()
    await runBakeOff({ modelIds: ['a/a'], clips: [clipFor('c1.wav', 'x'), clipFor('c2.wav', 'y')], decode, createClient, onProgress })
    expect(onProgress).toHaveBeenCalledWith({ modelId: 'a/a', step: 'loading' })
    expect(onProgress).toHaveBeenCalledWith({ modelId: 'a/a', step: 'transcribing', done: 1, total: 2 })
  })
})

describe('resultsToMarkdown', () => {
  const summary = (modelId, over = {}) =>
    summarize({
      modelId,
      loadMs: 800,
      warmUpMs: 1000,
      runs: [{ seconds: 2, ms: 400, wer: 0.1, condition: 'clean' }, { seconds: 2, ms: 600, wer: 0.3, condition: 'car' }],
      ...over,
    })

  it('makes a table with one row per model and a column per recording condition', () => {
    const table = resultsToMarkdown([summary(CANDIDATES[0].id)])
    const [header, divider, row] = table.split('\n')
    expect(header).toBe('| Model | Load | Mean time per clip | Real-time factor | Word error rate | clean | car |')
    expect(divider).toBe('|---|---|---|---|---|---|---|')
    expect(row).toBe('| Moonshine tiny | 0.80 s | 0.50 s | 0.25 | 20% | 10% | 30% |')
  })

  it('shows a failed model as a row of its own', () => {
    const table = resultsToMarkdown([summary(CANDIDATES[0].id), { modelId: CANDIDATES[1].id, error: 'files missing', runs: [] }])
    expect(table.split('\n')[3]).toContain('Moonshine base | failed: files missing')
  })

  it('works when no clip had expected text', () => {
    const table = resultsToMarkdown([summarize({ modelId: CANDIDATES[0].id, loadMs: 1000, warmUpMs: 1, runs: [{ seconds: 1, ms: 100, wer: null, condition: null }] })])
    expect(table.split('\n')[0]).toBe('| Model | Load | Mean time per clip | Real-time factor | Word error rate |')
    expect(table).toContain('n/a')
  })
})
