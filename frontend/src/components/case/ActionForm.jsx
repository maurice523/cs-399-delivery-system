import {
  ADDRESS_MAX,
  FIELD_IDS,
  NOTE_MAX,
  actionLabel,
  citiesByState,
  findCity,
  isNoteOnly,
  statusOptionLabel,
  submitLabel,
  waitingOnLabel,
} from '../../cases/actionForm.js'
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

function cityLabel(c) {
  return c.carrier_kind === 'contract' ? `${c.city} · ${c.route_code} (${c.carrier_name})` : `${c.city} · ${c.route_code}`
}

/**
 * "Confirmed the address" may also correct it: a street address and a served city (GET /api/cities).
 * The order's route and state follow the city. Only while the order is pending or held under review.
 */
function AddressFix({ form, errors, permissions, cities, onChange }) {
  if (!permissions.can_correct_address) {
    return <p className="muted form-hint">The address can only be corrected while the order is pending or held under review.</p>
  }
  const known = !cities || findCity(cities, form.city) || !form.city
  return (
    <div className="field address-fix">
      <label className="radio address-toggle">
        <input type="checkbox" checked={Boolean(form.fix_address)} onChange={(e) => onChange('fix_address', e.target.checked)} />
        Correct the address
      </label>
      {form.fix_address && (
        <>
          <div className="field">
            <label htmlFor={FIELD_IDS.address}>Street address</label>
            <input
              id={FIELD_IDS.address}
              type="text"
              autoComplete="off"
              value={form.address}
              maxLength={ADDRESS_MAX + 20}
              onChange={(e) => onChange('address', e.target.value)}
              {...invalid(errors, 'address')}
            />
            <FieldError id={`${FIELD_IDS.address}-error`} message={errors.address} />
          </div>
          <div className="field">
            <label htmlFor={FIELD_IDS.city}>City</label>
            {cities ? (
              <select id={FIELD_IDS.city} value={form.city} onChange={(e) => onChange('city', e.target.value)} {...invalid(errors, 'city')}>
                <option value="">Choose…</option>
                {!known && <option value={form.city}>{form.city} (not served)</option>}
                {citiesByState(cities).map(([state, list]) => (
                  <optgroup key={state} label={state}>
                    {list.map((c) => (
                      <option key={c.city} value={c.city}>
                        {cityLabel(c)}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            ) : (
              <input id={FIELD_IDS.city} type="text" value={form.city} onChange={(e) => onChange('city', e.target.value)} {...invalid(errors, 'city')} />
            )}
            <p className="muted form-hint">The order&apos;s route follows the city. Schedule the redelivery afterwards to send it there.</p>
            <FieldError id={`${FIELD_IDS.city}-error`} message={errors.city} />
          </div>
        </>
      )}
    </div>
  )
}

/**
 * One submit: what was done, a note, and optionally a status change (POST .../actions).
 * Only what the viewer's permissions allow is offered; customer service gets a note box.
 */
export default function ActionForm({ form, errors, permissions, caseStatus, dirty, busy, onChange, onSubmit, onClear, headingRef, cities = null }) {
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

        {form.action_type === 'confirmed_address' && !noteOnly && (
          <AddressFix form={form} errors={errors} permissions={permissions} cities={cities} onChange={onChange} />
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
