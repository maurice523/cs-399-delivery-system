import { sentimentSummary } from '../../cases/ticket.js'
import { actorText, sourceText, statusChangeText } from '../../cases/timeline.js'
import { formatStamp } from '../../cases/format.js'

function Entry({ entry, sentimentEnabled }) {
  const change = statusChangeText(entry)
  const source = sourceText(entry)
  const tone = entry.sentiment ? sentimentSummary(entry.sentiment, sentimentEnabled) : null
  return (
    <li className="tl-entry" data-source={entry.source}>
      <span className="tl-dot" aria-hidden="true" />
      <div className="tl-body">
        <p className="tl-head">
          <span className="tl-title">{entry.title}</span>
          {change && <span className="tl-change"> · {change}</span>}
          {entry.source === 'message' && <span className="tl-change"> · simulated, not actually delivered</span>}
        </p>
        <p className="tl-meta muted">
          <time dateTime={entry.at}>{formatStamp(entry.at)}</time> · {actorText(entry.actor)}
          {source && <> · {source}</>}
          {entry.imported_from && <> · from {entry.imported_from}</>}
        </p>
        {entry.note &&
          (entry.source === 'ticket' ? (
            <blockquote className="tl-quote">{entry.note}</blockquote>
          ) : entry.source === 'message' ? (
            <blockquote className="tl-quote tl-message">{entry.note}</blockquote>
          ) : (
            <p className="tl-note">{entry.note}</p>
          ))}
        {tone && (
          <p className="tl-tone" data-analyzed={tone.analyzed ? 'true' : 'false'}>
            Tone: {tone.text}
          </p>
        )}
      </div>
    </li>
  )
}

// Everything known about the case, from every source, oldest first (the order the API gives).
export default function Timeline({ entries, sentimentEnabled }) {
  return (
    <section className="case-card" aria-labelledby="timeline-heading">
      <div className="card-head">
        <h2 id="timeline-heading">Timeline</h2>
        <span className="muted card-sub">
          {entries.length} {entries.length === 1 ? 'entry' : 'entries'}, oldest first
        </span>
      </div>
      <ol className="timeline">
        {entries.map((entry) => (
          <Entry key={entry.id} entry={entry} sentimentEnabled={sentimentEnabled} />
        ))}
      </ol>
    </section>
  )
}
