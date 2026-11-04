import { chooseRecordingFormat } from './audio.js'

/**
 * Starts recording from the microphone.
 * Resolves with { stop, cancel }: stop() ends the recording and gives back the audio as a Blob,
 * cancel() ends it and throws the audio away. Both release the microphone.
 * Rejects with the browser's own error, e.g. NotAllowedError when permission is refused.
 */
export async function startMicrophone({ mediaDevices = navigator.mediaDevices, Recorder = globalThis.MediaRecorder } = {}) {
  const stream = await mediaDevices.getUserMedia({ audio: true })
  const release = () => stream.getTracks().forEach((track) => track.stop())

  let recorder
  const chunks = []
  try {
    const mimeType = chooseRecordingFormat((type) => Recorder.isTypeSupported?.(type) ?? false)
    recorder = mimeType ? new Recorder(stream, { mimeType }) : new Recorder(stream)
    recorder.ondataavailable = (event) => {
      if (event.data?.size) chunks.push(event.data)
    }
    recorder.start()
  } catch (error) {
    release() // never leave the microphone on if the recorder could not start
    throw error
  }

  return {
    stop: () =>
      new Promise((resolve, reject) => {
        recorder.onstop = () => {
          release()
          resolve(new Blob(chunks, { type: recorder.mimeType }))
        }
        recorder.onerror = (event) => {
          release()
          reject(event.error ?? new Error('The recording failed'))
        }
        if (recorder.state === 'inactive') recorder.onstop()
        else recorder.stop()
      }),
    cancel() {
      recorder.ondataavailable = null
      recorder.onstop = null
      recorder.onerror = null
      if (recorder.state !== 'inactive') recorder.stop()
      release()
    },
  }
}
