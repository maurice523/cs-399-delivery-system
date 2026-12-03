import { FIELD_IDS, NOTE_MAX, actionLabel, isNoteOnly, statusOptionLabel, submitLabel, waitingOnLabel } from '../../cases/actionForm.js'
import { CASE_STATUS_LABELS, OUTCOME_LABELS } from '../../cases/labels.js'

function FieldError({ id, message }) {
  if (!message) return null
  return (
    <p className="field-error" id={id}>
      {message}
    </p>
  )
}

function invalid(errors, name) {
  return errors[name] ? { 'aria-invalid': 'true', 'aria-describedby': `${FIELD_IDS[name]}-error` } : {}
}

/**
 * One submit: what was done, a note, and optionally a status change (POST .../actions).
 * Only what the viewer's permissions allow is offered; customer service gets a note box.
 */
export default function ActionForm({ form, errors, permissions, caseStatus, dirty, busy, onChange, onSubmit, onClear, headingRef }) {
  const noteOnly = isNoteOnly(permissions)
  const resolved = caseStatus === 'resolved'
  const types = permissions.action_types
  const statuses = permissions.statuses

  return (
    <section className="case-card action-card" aria-labelledby="action-heading">
      <h2 id="action-heading" ref={headingRef} tabIndex={-1}>
        {noteOnly ? 'Add a note' : 'Log what you did'}
      </h2>
      {noteOnly && (
        <p className="muted form-hint">
          {resolved
            ? 'This case is resolved, so it takes notes only. A manager can reopen it.'
            : 'Customer service can add notes. Status, owner and type changes are for dispatchers.'}
        </p>
      )}

      <form className="action-form" onSubmit={onSubmit} noValidate>
        {types.length > 1 && (
          <div className="field">
            <label htmlFor={FIELD_IDS.action_type}>What did you do?</label>
            <select
              id={FIELD_IDS.action_type}
              value={form.action_type}
              onChange={(e) => onChange('action_type', e.target.value)}
              {...invalid(errors, 'action_type')}
            >
              <option value="">Choose…</option>
              {types.map((type) => (
                <option key={type} value={type}>
                  {actionLabel(type)}
                </option>
              ))}
            </select>
            <FieldError id={`${FIELD_IDS.action_type}-error`} message={errors.action_type} />
          </div>
        )}

        {statuses.length > 0 && (
          <fieldset className="field status-field">
            <legend>Status</legend>
            <div className="radio-row">
              <label className="radio">
                <input
                  type="radio"
                  name="status"
                  id={FIELD_IDS.status}
                  value=""
                  checked={form.status === ''}
                  onChange={() => onChange('status', '')}
                />
                Keep {CASE_STATUS_LABELS[caseStatus]?.toLowerCase() ?? caseStatus}
              </label>
              {statuses.map((status) => (
                <label className="radio" key={status}>
                  <input
                    type="radio"
                    name="status"
                    value={status}
                    checked={form.status === status}
                    onChange={() => onChange('status', status)}
                  />
                  {statusOptionLabel(status, caseStatus)}
                </label>
              ))}
            </div>
            <FieldError id={`${FIELD_IDS.status}-error`} message={errors.status} />
          </fieldset>
        )}

        {form.status === 'resolved' && (
          <div className="field">
            <label htmlFor={FIELD_IDS.outcome}>Outcome</label>
            <select
              id={FIELD_IDS.outcome}
              value={form.outcome}
              onChange={(e) => onChange('outcome', e.target.value)}
              {...invalid(errors, 'outcome')}
            >
              <option value="">Choose…</option>
              {permissions.outcomes.map((outcome) => (
                <option key={outcome} value={outcome}>
                  {OUTCOME_LABELS[outcome] ?? outcome}
                </option>
              ))}
            </select>
            {permissions.outcomes.length < Object.keys(OUTCOME_LABELS).length && (
              <p className="muted form-hint">The order is held under review, so only outcomes that close it are offered.</p>
            )}
            <FieldError id={`${FIELD_IDS.outcome}-error`} message={errors.outcome} />
          </div>
        )}

        {form.status === 'waiting' && (
          <fieldset className="field">
            <legend>Waiting on</legend>
            <div className="radio-row">
              {['customer', 'carrier'].map((who) => (
                <label className="radio" key={who}>
                  <input
                    type="radio"
                    name="waiting_on"
                    id={who === 'customer' ? FIELD_IDS.waiting_on : undefined}
                    value={who}
                    checked={form.waiting_on === who}
                    onChange={() => onChange('waiting_on', who)}
                  />
                  {waitingOnLabel(who)}
                </label>
              ))}
            </div>
            <FieldError id={`${FIELD_IDS.waiting_on}-error`} message={errors.waiting_on} />
          </fieldset>
        )}

        <div className="field">
          <label htmlFor={FIELD_IDS.note}>
            Note{form.action_type === 'note' && !form.status ? '' : <span className="muted"> (optional)</span>}
          </label>
          <textarea
            id={FIELD_IDS.note}
            rows={3}
            value={form.note}
            maxLength={NOTE_MAX + 200}
            onChange={(e) => onChange('note', e.target.value)}
            {...invalid(errors, 'note')}
          />
          <p className="muted char-count" aria-live="polite">
            {form.note.length > NOTE_MAX * 0.8 ? `${form.note.length} of ${NOTE_MAX} characters` : ''}
          </p>
          <FieldError id={`${FIELD_IDS.note}-error`} message={errors.note} />
        </div>

        <div className="form-actions">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? 'Saving…' : submitLabel(form, caseStatus)}
          </button>
          {dirty && (
            <button type="button" className="btn btn-quiet" onClick={onClear} disabled={busy}>
              Clear
            </button>
          )}
        </div>
      </form>
    </section>
  )
}
