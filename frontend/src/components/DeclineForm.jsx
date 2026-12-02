import { useId, useRef, useState } from 'react'
import { DRIVER_REASONS } from '../cases/labels.js'
import { MAX_REASON_LENGTH } from '../voice/transcript.js'
import { useVoiceAvailable } from '../voice/useVoiceAvailable.js'
import VoiceRecorder from './VoiceRecorder.jsx'

/**
 * The "Not delivered" form: a reason picked from the list (required; it decides the case type),
 * plus the driver's own words, typed or spoken (optional). Mounted only while it is open, so
 * closing it releases the microphone.
 * onConfirm(reasonCode, reason). `voice` is for tests: { checkAvailable, createNote }.
 */
export default function DeclineForm({ busy, onConfirm, onCancel, voice = {} }) {
  const id = useId()
  const selectRef = useRef(null)
  const textareaRef = useRef(null)
  const [reasonCode, setReasonCode] = useState('')
  const [missing, setMissing] = useState(false)
  const [reason, setReason] = useState('')
  const [voiceBusy, setVoiceBusy] = useState(false)
  const voiceAvailable = useVoiceAvailable(voice.checkAvailable)

  function confirm() {
    if (!reasonCode) {
      setMissing(true)
      selectRef.current?.focus()
      return
    }
    onConfirm(reasonCode, reason)
  }

  return (
    <div className="decline">
      <label htmlFor={`${id}-code`}>Reason</label>
      <select
        id={`${id}-code`}
        ref={selectRef}
        required
        aria-invalid={missing || undefined}
        aria-describedby={missing ? `${id}-missing` : undefined}
        value={reasonCode}
        onChange={(event) => {
          setReasonCode(event.target.value)
          setMissing(false)
        }}
      >
        <option value="" disabled>
          Choose a reason
        </option>
        {DRIVER_REASONS.map((r) => (
          <option key={r.code} value={r.code}>
            {r.label}
          </option>
        ))}
      </select>
      {missing && (
        <p className="field-error" id={`${id}-missing`} role="alert">
          Choose a reason first.
        </p>
      )}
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
        <button className="btn btn-danger btn-big" disabled={busy || voiceBusy} onClick={confirm}>
          Confirm not delivered
        </button>
        <button className="btn btn-quiet btn-big" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  )
}
