import { useEffect, useRef, useState } from 'react'
import { appendTranscript } from '../voice/transcript.js'
import { useVoiceNote } from '../voice/useVoiceNote.js'
import { MAX_SECONDS } from '../voice/voiceNote.js'

const MESSAGES = {
  'getting-ready': 'Getting voice input ready…',
  recording: "Recording. Press Stop when you're done.",
  transcribing: 'Turning your message into text…',
  'too-quiet': "We didn't hear anything. Try again, or type the reason.",
  'mic-blocked': 'Microphone access is blocked. Allow it in your browser settings, or type the reason.',
  failed: "Couldn't turn that into text. Type the reason instead.",
}
const CAN_PRESS = new Set(['idle', 'done', 'too-quiet', 'failed', 'mic-blocked'])

const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`

/**
 * Record message / Stop recording, for the reason box. Mount it when the form opens (that starts
 * loading the model) and unmount it when the form closes (that releases the microphone).
 */
export default function VoiceRecorder({ reason, onReason, textareaRef, onBusyChange, disabled, createNote }) {
  const caretRef = useRef(null)
  const [cut, setCut] = useState(false)

  const voice = useVoiceNote({
    createNote,
    onText: (heard) => {
      const result = appendTranscript(reason, heard)
      setCut(result.cut)
      if (result.text !== reason) caretRef.current = result.caret
      onReason(result.text)
    },
  })

  // After the new text is in the box, put the cursor at the end of it.
  useEffect(() => {
    const textarea = textareaRef.current
    if (caretRef.current === null || !textarea) return
    textarea.focus()
    textarea.setSelectionRange(caretRef.current, caretRef.current)
    caretRef.current = null
  }, [reason, textareaRef])

  // The parent holds back "Confirm not delivered" while a message is being recorded or turned into text.
  const working = voice.status === 'recording' || voice.status === 'transcribing'
  useEffect(() => {
    onBusyChange(working)
    return () => onBusyChange(false)
  }, [working, onBusyChange])

  if (voice.status === 'unavailable') return null

  const recording = voice.status === 'recording'
  const messages = []
  if (voice.limitReached) messages.push(`Reached the ${MAX_SECONDS}-second limit.`)
  if (MESSAGES[voice.status]) messages.push(MESSAGES[voice.status])
  if (voice.status === 'done') {
    messages.push('Transcribed on this device. Check it before confirming.')
    if (cut) messages.push('The text was cut to fit 500 characters.')
  }

  return (
    <div className="voice">
      <div className="voice-row">
        <button
          type="button"
          className="btn btn-quiet btn-big btn-record"
          data-recording={recording}
          disabled={disabled || !(recording || CAN_PRESS.has(voice.status))}
          onClick={() => (recording ? voice.stop() : voice.start())}
        >
          {recording ? 'Stop recording' : 'Record message'}
        </button>
        {recording && (
          <span className="voice-timer" aria-hidden="true">
            {clock(voice.seconds)} of {clock(MAX_SECONDS)}
          </span>
        )}
      </div>
      <p className="voice-status" role="status">
        {messages.join(' ')}
      </p>
    </div>
  )
}
