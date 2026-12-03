import { chipText, hasQuote, sentimentScores, sentimentSource } from '../cases/format.js'

/**
 * The factor chips that explain a score ("Overdue +30"). A sentiment chip is a button that opens
 * the quoted words and the model's scores (see SentimentDetail); the others are plain text, with
 * the rule behind them as a tooltip.
 */
export function FactorChips({ factors, openKey, onToggle, detailId }) {
  if (!factors.length) return <span className="muted">No scoring factors</span>
  return (
    <ul className="chips">
      {factors.map((factor) => (
        <li key={factor.key}>
          {hasQuote(factor) ? (
            <button
              type="button"
              className="chip chip-button"
              data-kind="sentiment"
              data-analysis={factor.status ?? undefined}
              aria-expanded={openKey === factor.key}
              aria-controls={openKey === factor.key ? detailId : undefined}
              onClick={() => onToggle(factor.key)}
            >
              {chipText(factor)}
              <span className="chip-caret" aria-hidden="true" />
            </button>
          ) : (
            <span className="chip" title={factor.detail}>
              {chipText(factor)}
            </span>
          )}
        </li>
      ))}
    </ul>
  )
}

// What the sentiment model read, and every label's score.
export function SentimentDetail({ factor, id }) {
  const scores = sentimentScores(factor)
  return (
    <div className="sentiment" id={id}>
      <p className="sentiment-source">{sentimentSource(factor)}</p>
      <blockquote className="sentiment-quote">{factor.text}</blockquote>
      {scores.length > 0 && (
        <table className="sentiment-scores">
          <caption className="sr-only">Model scores for each label</caption>
          <tbody>
            {scores.map((s) => (
              <tr key={s.label}>
                <th scope="row">{s.label}</th>
                <td className="sentiment-bar" aria-hidden="true">
                  <span style={{ width: `${s.percent}%` }} />
                </td>
                <td className="sentiment-pct">{s.percent}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="muted sentiment-detail">{factor.detail}</p>
    </div>
  )
}
