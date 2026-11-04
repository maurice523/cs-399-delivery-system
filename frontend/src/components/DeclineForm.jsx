import { useId, useRef, useState } from 'react'
import { MAX_REASON_LENGTH } from '../voice/transcript.js'
import { useVoiceAvailable } from '../voice/useVoiceAvailable.js'
import VoiceRecorder from './VoiceRecorder.jsx'

/**
 * The "Not delivered" form: an optional reason, typed or spoken. Mounted only while it is open,
 * so closing it releases the microphone.
 * `voice` is for tests: { checkAvailable, createNote }.
 */
export default function DeclineForm({ busy, onConfirm, onCancel, voice = {} }) {
  const id = useId()
  const textareaRef = useRef(null)
  const [reason, setReason] = useState('')
  const [voiceBusy, setVoiceBusy] = useState(false)
  const voiceAvailable = useVoiceAvailable(voice.checkAvailable)

  return (
    <div className="decline">
      <label htmlFor={id}>What happened? (optional)</label>
      <textarea
        id={id}
        ref={textareaRef}
        rows={3}
        maxLength={MAX_REASON_LENGTH}
        value={reason}
        onChange={(event) => setReason(event.target.value)}
      />
      {voiceAvailable && (
        <VoiceRecorder
          reason={reason}
          onReason={setReason}
          textareaRef={textareaRef}
          onBusyChange={setVoiceBusy}
          disabled={busy}
          createNote={voice.createNote}
        />
      )}
      <div className="stop-actions">
        <button className="btn btn-danger btn-big" disabled={busy || voiceBusy} onClick={() => onConfirm(reason)}>
          Confirm not delivered
        </button>
        <button className="btn btn-quiet btn-big" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  )
}
