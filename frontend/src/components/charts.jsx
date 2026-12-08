// Small, dependency-free charts for the dashboard: a bar list, a heat grid, stat tiles, a shared
// tooltip and a table view for each chart. Every mark is a link to the cases behind it, so a
// keyboard or screen-reader user gets the same drill-down as a mouse user, and every value is
// printed (or in the table view), so the tooltip only adds detail.

import { useState } from 'react'
import { Link } from 'react-router-dom'
import { barPercent, heatStep } from '../cases/analytics.js'
import { useTooltip } from './useTooltip.jsx'

/**
 * A chart card with a title, an optional note, and a "Show as table" switch (the accessible twin).
 * `table` is { caption, columns: [label], rows: [{ key, cells: [text], to }] }.
 */
export function ChartCard({ id, title, note, table, children, className = '' }) {
  const [asTable, setAsTable] = useState(false)
  return (
    <section className={`viz-card ${className}`} aria-labelledby={`${id}-title`}>
      <div className="viz-head">
        <h2 id={`${id}-title`}>{title}</h2>
        {table && (
          <button type="button" className="btn btn-quiet btn-small" aria-pressed={asTable} onClick={() => setAsTable((v) => !v)}>
            {asTable ? 'Show chart' : 'Show as table'}
          </button>
        )}
      </div>
      {note && <p className="muted viz-note">{note}</p>}
      {asTable && table ? <DataTable table={table} /> : children}
    </section>
  )
}

export function DataTable({ table }) {
  return (
    <div className="viz-table-wrap">
      <table className="viz-table">
        <caption className="sr-only">{table.caption}</caption>
        <thead>
          <tr>
            {table.columns.map((column, i) => (
              <th key={column} scope="col" className={i > 0 ? 'num' : undefined}>
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row) => (
            <tr key={row.key}>
              {row.cells.map((cell, i) =>
                i === 0 ? (
                  <th key={i} scope="row">
                    {row.to ? <Link to={row.to}>{cell}</Link> : cell}
                  </th>
                ) : (
                  <td key={i} className="num">
                    {cell}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/**
 * Horizontal bars on one baseline, one hue, each row a link: name, bar, value.
 * rows: [{ key, label, sub, value, valueText, to, tip: [lines], faint, flag }]
 */
export function BarList({ rows, label, max }) {
  const { tipProps, element } = useTooltip()
  const top = max ?? Math.max(0, ...rows.map((r) => r.value ?? 0))
  return (
    <>
      <ul className="bar-list" aria-label={label}>
        {rows.map((row) => (
          <li key={row.key}>
            <Link to={row.to} className="bar-row" {...(row.tip ? tipProps(row.tip) : {})}>
              <span className="bar-name">
                <span className="bar-label">{row.label}</span>
                {row.sub && <span className="bar-sub muted">{row.sub}</span>}
              </span>
              <span className="bar-track" aria-hidden="true">
                <span className="bar-fill" data-faint={row.faint ? 'true' : undefined} style={{ width: `${barPercent(row.value, top)}%` }} />
              </span>
              <span className="bar-value">
                {row.valueText}
                {row.flag && <span className="bar-flag">{row.flag}</span>}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {element}
    </>
  )
}

/**
 * A grid of cells shaded by value (one hue, light to dark), each cell a link.
 * rows: [{ key, label, cells: [{ key, value, text, to, tip, label }] }], columns: [{ key, label, short }]
 * (`short`, optional: the column's header on a phone).
 */
export function HeatGrid({ caption, rowHeader, columns, rows, max }) {
  const { tipProps, element } = useTooltip()
  return (
    <div className="heat-wrap">
      <table className="heat">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            <th scope="col" className="heat-corner">
              {rowHeader}
            </th>
            {columns.map((column) =>
              column.short ? (
                // On a phone the short label shows; screen readers always get the full one.
                <th key={column.key} scope="col" data-short="">
                  <span className="heat-col-long">{column.label}</span>
                  <span className="heat-col-short" aria-hidden="true">
                    {column.short}
                  </span>
                </th>
              ) : (
                <th key={column.key} scope="col">
                  {column.label}
                </th>
              ),
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <th scope="row">{row.label}</th>
              {row.cells.map((cell) => {
                const step = heatStep(cell.value, max)
                return (
                  <td key={cell.key} data-step={step}>
                    {cell.value ? (
                      <Link to={cell.to} className="heat-cell" aria-label={cell.label} {...tipProps(cell.tip)}>
                        {cell.text}
                      </Link>
                    ) : (
                      <span className="heat-cell heat-empty" aria-label={cell.label}>
                        <span aria-hidden="true">·</span>
                      </span>
                    )}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {element}
    </div>
  )
}

// The shades and what each covers, so the colour never carries the number alone.
export function HeatLegend({ legend, unit }) {
  if (!legend.length) return null
  return (
    <div className="heat-legend">
      <span className="muted">{unit}:</span>
      <ul>
        {legend.map((item) => (
          <li key={item.step}>
            <span className="heat-swatch" data-step={item.step} aria-hidden="true" />
            {item.low === item.high ? item.low : `${item.low}–${item.high}`}
          </li>
        ))}
      </ul>
    </div>
  )
}

// A headline number that links to its cases.
export function StatTile({ label, value, sub, to }) {
  return (
    <li className="stat">
      <Link to={to} className="stat-link">
        <span className="stat-label">{label}</span>
        <span className="stat-value">{value}</span>
        {sub && <span className="stat-sub muted">{sub}</span>}
      </Link>
    </li>
  )
}
