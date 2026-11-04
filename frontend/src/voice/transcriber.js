// The logic inside the worker, kept apart from the model library so it can be tested:
// load once, run one job at a time, and turn every failure into a reply instead of a crash.

export function createTranscriber({ loadPipeline }) {
  const loaded = new Map() // model id -> promise of its pipeline. '' is the default model from voice-model.json
  let current = ''
  let queue = Promise.resolve()

  function load(modelId) {
    if (!loaded.has(modelId)) {
      const loading = loadPipeline(modelId || undefined).catch((error) => {
        loaded.delete(modelId) // let the next job try again
        throw error
      })
      loaded.set(modelId, loading)
    }
    return loaded.get(modelId)
  }

  async function run(message) {
    if (message.type === 'load') {
      current = message.modelId ?? '' // transcriptions use the model most recently asked for
      await load(current)
      return { type: 'ready', id: message.id }
    }
    if (message.type === 'transcribe') {
      const recognize = await load(current)
      const output = await recognize(message.audio)
      return { type: 'result', id: message.id, text: String(output?.text ?? '') }
    }
    throw new Error(`Unknown message type "${message.type}"`)
  }

  return {
    /** Resolves with the reply to post back. Never rejects. */
    handle(message) {
      const job = queue.then(() => run(message)).catch((error) => ({
        type: 'error',
        id: message.id,
        message: error?.message ?? String(error),
      }))
      queue = job
      return job
    },
  }
}
