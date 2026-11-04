/**
 * The page's side of the conversation with worker.js: each request gets an id,
 * and the worker's reply with that id settles the promise.
 */
export function createWorkerClient({ createWorker = () => new Worker(new URL('./worker.js', import.meta.url), { type: 'module' }) } = {}) {
  const worker = createWorker()
  const pending = new Map()
  let nextId = 1

  function rejectAll(error) {
    for (const job of pending.values()) job.reject(error)
    pending.clear()
  }

  worker.onmessage = ({ data }) => {
    const job = pending.get(data.id)
    if (!job) return
    pending.delete(data.id)
    if (data.type === 'error') job.reject(new Error(data.message))
    else job.resolve(data)
  }
  // The worker script failed to load or crashed, so nothing will ever answer.
  worker.onerror = (event) => rejectAll(new Error(event.message || 'The voice worker stopped'))

  const request = (message, transfer = []) =>
    new Promise((resolve, reject) => {
      const id = nextId++
      pending.set(id, { resolve, reject })
      worker.postMessage({ ...message, id }, transfer)
    })

  return {
    /** Loads the model (resolves when it is ready). Without an id, the model in voice-model.json. */
    load: async (modelId) => {
      await request({ type: 'load', modelId })
    },
    /** Transcribes mono 16 kHz samples. The array's memory moves to the worker, so don't reuse it. */
    transcribe: async (audio) => (await request({ type: 'transcribe', audio }, [audio.buffer])).text,
    terminate() {
      worker.terminate()
      rejectAll(new Error('The voice worker was stopped'))
    },
  }
}
