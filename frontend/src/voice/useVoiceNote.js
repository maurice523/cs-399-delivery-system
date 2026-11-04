import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { decodeToMono16k } from './audio.js'
import { startMicrophone } from './recorder.js'
import { createVoiceNote } from './voiceNote.js'
import { createWorkerClient } from './workerClient.js'

const WAITING = Object.freeze({ status: 'getting-ready', seconds: 0, limitReached: false, reason: null })
const noSubscribe = () => () => {}
const getWaiting = () => WAITING

export function createDefaultNote(onText) {
  return createVoiceNote({ startRecording: startMicrophone, decode: decodeToMono16k, createTranscriber: createWorkerClient, onText })
}

/**
 * The Record control's state for one form. Mounting starts loading the model; unmounting
 * (closing the form) stops the microphone and discards everything.
 *
 * Returns { status, seconds, limitReached, reason, start(), stop() }.
 * `onText(text)` is called with the transcript. `createNote` is for tests.
 */
export function useVoiceNote({ onText, createNote = createDefaultNote }) {
  const onTextRef = useRef(onText)
  useEffect(() => {
    onTextRef.current = onText
  })

  const [note, setNote] = useState(null)
  useEffect(() => {
    const created = createNote((text) => onTextRef.current(text))
    setNote(created)
    created.prepare()
    return () => {
      created.dispose()
      setNote(null)
    }
  }, [createNote])

  const snapshot = useSyncExternalStore(note ? note.subscribe : noSubscribe, note ? note.getSnapshot : getWaiting)
  return { ...snapshot, start: () => note?.start(), stop: () => note?.stop() }
}
