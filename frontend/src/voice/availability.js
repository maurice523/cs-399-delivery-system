// Everything that has to be true before the Record button may appear. If any of it is
// missing, the button simply isn't shown and typing works as before.

/** The browser can record, run a worker and run WebAssembly. */
export function browserSupportsVoice(env = globalThis) {
  return Boolean(
    env.navigator?.mediaDevices?.getUserMedia && // only exists on https and localhost
      typeof env.MediaRecorder === 'function' &&
      typeof env.Worker === 'function' &&
      typeof env.WebAssembly === 'object' &&
      (env.AudioContext || env.webkitAudioContext),
  )
}

/**
 * The model's config.json can be fetched and really is JSON. A plain status check is not enough:
 * the Vite dev server answers an unknown path with the home page and a 200.
 */
export async function modelFilesPresent(config, fetchFn = globalThis.fetch) {
  try {
    const response = await fetchFn(`${config.modelsPath}${config.modelId}/config.json`)
    if (!response.ok) return false
    const body = await response.json()
    return body !== null && typeof body === 'object'
  } catch {
    return false
  }
}

export async function checkVoiceAvailable({ config, env = globalThis, fetchFn = env.fetch?.bind(env) }) {
  return browserSupportsVoice(env) && (await modelFilesPresent(config, fetchFn))
}
