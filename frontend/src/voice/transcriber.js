// The logic inside the worker, kept apart from the model library so it can be tested:
// load once, run one job at a time, and turn every failure into a reply instead of a crash.

export function createTranscriber({ loadPipeline }) {
  let loading = null
  let queue = Promise.resolve()

  function load() {
    loading ??= loadPipeline().catch((error) => {
      loading = null // let the next job try again
      throw error
    })
    return loading
  }

  async function run(message) {
    if (message.type === 'load') {
      await load()
      return { type: 'ready', id: message.id }
    }
    if (message.type === 'transcribe') {
      const recognize = await load()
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
