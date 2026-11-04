// The states of the Record control (see "Screen states" in docs/plans/voice-message.md),
// as a small state machine with no React in it so it can be tested on its own.
//
//   getting-ready -> idle -> recording -> transcribing -> done
//                              |               |-> too-quiet | failed
//                              |-> mic-blocked | failed (when the microphone can't start)
//   unavailable: the model could not be loaded, so the button should not be shown.
import { checkClip } from './audio.js'

export const MAX_SECONDS = 30
const TICK_MS = 200
const CAN_START = new Set(['idle', 'done', 'too-quiet', 'failed', 'mic-blocked'])

export const isPermissionError = (error) => ['NotAllowedError', 'SecurityError', 'PermissionDeniedError'].includes(error?.name)

/**
 * deps:
 *   startRecording()   -> Promise<{ stop(): Promise<Blob>, cancel() }>   (recorder.js)
 *   decode(arrayBuffer) -> Promise<Float32Array>, mono 16 kHz            (audio.js)
 *   createTranscriber() -> { load(), transcribe(audio), terminate() }    (workerClient.js)
 *   onText(text)       called with the transcribed text when it is ready
 */
export function createVoiceNote({ startRecording, decode, createTranscriber, onText, maxSeconds = MAX_SECONDS }) {
  let snapshot = { status: 'getting-ready', seconds: 0, limitReached: false, reason: null }
  const listeners = new Set()
  let transcriber = null
  let recording = null
  let timer = null
  let startedAt = 0
  let disposed = false

  function set(patch) {
    snapshot = { ...snapshot, ...patch }
    for (const listener of listeners) listener()
  }

  function clearTimer() {
    clearInterval(timer)
    timer = null
  }

  /** Starts loading the model. Call once, when the form opens. */
  async function prepare() {
    transcriber = createTranscriber()
    set({ status: 'getting-ready' })
    try {
      await transcriber.load()
      if (!disposed) set({ status: 'idle' })
    } catch {
      if (!disposed) set({ status: 'unavailable' })
    }
  }

  function tick() {
    const elapsed = Date.now() - startedAt
    const seconds = Math.min(maxSeconds, Math.floor(elapsed / 1000))
    if (seconds !== snapshot.seconds) set({ seconds })
    if (elapsed >= maxSeconds * 1000) {
      set({ limitReached: true })
      stop()
    }
  }

  async function start() {
    if (!CAN_START.has(snapshot.status)) return
    set({ status: 'getting-ready', seconds: 0, limitReached: false, reason: null }) // also covers the permission prompt
    let handle
    try {
      handle = await startRecording()
    } catch (error) {
      if (!disposed) set({ status: isPermissionError(error) ? 'mic-blocked' : 'failed' })
      return
    }
    if (disposed) {
      handle.cancel()
      return
    }
    recording = handle
    startedAt = Date.now()
    set({ status: 'recording' })
    timer = setInterval(tick, TICK_MS)
  }

  async function stop() {
    if (snapshot.status !== 'recording' || !recording) return
    const handle = recording
    recording = null
    clearTimer()
    set({ status: 'transcribing' })
    try {
      const blob = await handle.stop()
      if (disposed) return
      const audio = await decode(await blob.arrayBuffer())
      if (disposed) return
      const check = checkClip(audio)
      if (!check.ok) {
        set({ status: 'too-quiet', reason: check.reason }) // too short and too quiet read the same to the driver
        return
      }
      const text = (await transcriber.transcribe(audio)).trim()
      if (disposed) return
      if (!text) {
        set({ status: 'too-quiet', reason: 'no-speech' })
        return
      }
      onText(text)
      set({ status: 'done' })
    } catch {
      if (!disposed) set({ status: 'failed' })
    }
  }

  /** Call when the form closes: stops the microphone, drops the audio and the model. */
  function dispose() {
    disposed = true
    clearTimer()
    recording?.cancel()
    recording = null
    transcriber?.terminate()
    listeners.clear()
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener) {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    prepare,
    start,
    stop,
    dispose,
  }
}
