import { describe, expect, it } from 'vitest'
import { createWorkerClient } from './workerClient.js'

class FakeWorker {
  sent = []
  terminated = false
  postMessage(message, transfer) {
    this.sent.push({ message, transfer })
  }
  terminate() {
    this.terminated = true
  }
  reply(data) {
    this.onmessage({ data })
  }
}

function setup() {
  const worker = new FakeWorker()
  return { worker, client: createWorkerClient({ createWorker: () => worker }) }
}

describe('createWorkerClient', () => {
  it('sends a load request with an id, and resolves when the worker says ready', async () => {
    const { worker, client } = setup()
    const loading = client.load()
    expect(worker.sent[0].message).toEqual({ type: 'load', id: 1 })
    worker.reply({ type: 'ready', id: 1 })
    await expect(loading).resolves.toBeUndefined()
  })

  it('can ask for a particular model', async () => {
    const { worker, client } = setup()
    const loading = client.load('owner/other-model')
    expect(worker.sent[0].message).toEqual({ type: 'load', modelId: 'owner/other-model', id: 1 })
    worker.reply({ type: 'ready', id: 1 })
    await loading
  })

  it('sends audio and moves its memory to the worker, then resolves with the text', async () => {
    const { worker, client } = setup()
    const audio = new Float32Array(100)
    const result = client.transcribe(audio)
    const { message, transfer } = worker.sent[0]
    expect(message).toMatchObject({ type: 'transcribe', audio })
    expect(transfer).toEqual([audio.buffer])
    worker.reply({ type: 'result', id: message.id, text: 'Nobody home' })
    await expect(result).resolves.toBe('Nobody home')
  })

  it('matches each reply to its own request, even out of order', async () => {
    const { worker, client } = setup()
    const first = client.transcribe(new Float32Array(1))
    const second = client.transcribe(new Float32Array(1))
    worker.reply({ type: 'result', id: 2, text: 'two' })
    worker.reply({ type: 'result', id: 1, text: 'one' })
    expect(await first).toBe('one')
    expect(await second).toBe('two')
  })

  it('rejects with the worker message when it reports an error', async () => {
    const { worker, client } = setup()
    const loading = client.load()
    worker.reply({ type: 'error', id: 1, message: 'files missing' })
    await expect(loading).rejects.toThrow('files missing')
  })

  it('ignores replies it was not waiting for', async () => {
    const { worker, client } = setup()
    const loading = client.load()
    worker.reply({ type: 'result', id: 99, text: 'stray' })
    worker.reply({ type: 'ready', id: 1 })
    await expect(loading).resolves.toBeUndefined()
  })

  it('rejects everything waiting if the worker script fails to load', async () => {
    const { worker, client } = setup()
    const loading = client.load()
    const transcribing = client.transcribe(new Float32Array(1))
    worker.onerror({ message: 'Failed to fetch module' })
    await expect(loading).rejects.toThrow('Failed to fetch module')
    await expect(transcribing).rejects.toThrow('Failed to fetch module')
  })

  it('terminate() stops the worker and rejects anything still waiting', async () => {
    const { worker, client } = setup()
    const loading = client.load()
    client.terminate()
    expect(worker.terminated).toBe(true)
    await expect(loading).rejects.toThrow('stopped')
  })
})
