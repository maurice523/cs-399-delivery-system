// The Import page (POST /api/import/events and the history): checking a file before it goes, and
// the report in words. Pure functions, so they are easy to test. The rules mirror
// backend/src/app/exceptions/imports.py.

export const MAX_IMPORT_BYTES = 256 * 1024
export const MAX_IMPORT_ROWS = 500

// The columns a file needs (any order, extra columns ignored), as the page explains them.
export const IMPORT_COLUMNS = [
  { name: 'tracking_number', what: 'The order, e.g. TRK-TUXK3S.' },
  { name: 'source', what: 'carrier_portal for a carrier event, cs_ticket for something a customer said.' },
  {
    name: 'event_type',
    what: 'Carrier: picked_up, in_transit, delay_reported, pickup_missed, damaged or delivered. Ticket: customer_contact or customer_complaint.',
  },
  { name: 'occurred_at', what: 'When it happened, with a time: 2026-11-30T14:05:00Z. Without an offset it is read as US Eastern.' },
  { name: 'note', what: "Optional for carrier rows. For tickets, the customer's words." },
  { name: 'ticket_category', what: 'Tickets only: delay, failed_attempt, wrong_address, damaged or other. Empty on carrier rows.' },
]

// What each row error code means (import_schemas.ErrorCode); the backend's message has the details.
export const ERROR_CODE_LABELS = {
  wrong_columns: 'Wrong number of fields',
  missing_tracking_number: 'No tracking number',
  unknown_tracking_number: 'Unknown tracking number',
  unknown_source: 'Unknown source',
  unknown_event_type: 'Unknown event type',
  bad_date: 'Bad date',
  future_date: 'Date in the future',
  old_date: 'Date over a year ago',
  text_too_long: 'Note too long',
  missing_category: 'No ticket category',
  unknown_category: 'Unknown ticket category',
  missing_text: "No customer's words",
  category_not_allowed: 'Category on a carrier row',
  fleet_order: 'Company fleet order',
  duplicate_in_file: 'Repeated in this file',
  already_imported: 'Already imported',
  conflict: 'Case kept changing',
}

export function errorCodeLabel(code) {
  return ERROR_CODE_LABELS[code] ?? code
}

const CSV_TYPES = ['text/csv', 'text/plain', 'application/csv', 'application/vnd.ms-excel', '']

// A problem with the chosen file that is worth saying before uploading it, or null.
// The backend checks everything again (and the contents, which only it can).
export function checkFile(file) {
  if (!file) return 'Choose a CSV file first.'
  const csvName = /\.(csv|txt)$/i.test(file.name)
  if (!csvName && !CSV_TYPES.includes(file.type)) return `${file.name} isn't a CSV file. Choose a .csv file.`
  if (file.size === 0) return `${file.name} is empty.`
  if (file.size > MAX_IMPORT_BYTES) return `${file.name} is ${formatBytes(file.size)}: the most one import takes is ${formatBytes(MAX_IMPORT_BYTES)}. Split it into smaller files.`
  return null
}

// '812 bytes', '4.2 KB', '256 KB'.
export function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} ${bytes === 1 ? 'byte' : 'bytes'}`
  const kb = bytes / 1024
  return `${kb < 10 ? Math.round(kb * 10) / 10 : Math.round(kb)} KB`
}

export function plural(count, word, many = `${word}s`) {
  return `${count} ${count === 1 ? word : many}`
}

// 'Line 4', 'Lines 2 and 3', 'Lines 2, 3 and 8'.
export function linesText(lines) {
  if (!lines?.length) return ''
  if (lines.length === 1) return `Line ${lines[0]}`
  return `Lines ${lines.slice(0, -1).join(', ')} and ${lines[lines.length - 1]}`
}

// The report's first sentence.
export function reportHeadline(report) {
  const { rows_total: total, rows_imported: ok, rows_rejected: bad } = report
  if (bad === 0) return `All ${plural(total, 'row')} imported.`
  if (ok === 0) return `Nothing imported: ${total === 1 ? 'the row was' : `all ${total} rows were`} turned down.`
  return `${ok} of ${plural(total, 'row')} imported, ${bad} turned down.`
}

// The report's counts, in the order the page lists them.
export function reportCounts(report) {
  return [
    { key: 'imported', label: 'Rows imported', value: report.rows_imported },
    { key: 'rejected', label: 'Rows turned down', value: report.rows_rejected },
    { key: 'events', label: 'Carrier events', value: report.events_added },
    { key: 'tickets', label: 'Tickets', value: report.tickets_added },
    { key: 'created', label: 'Cases opened', value: report.cases_created },
    { key: 'updated', label: 'Cases updated', value: report.cases_updated },
    { key: 'completed', label: 'Orders delivered', value: report.orders_completed },
  ]
}

// What the sentiment model did with the imported tickets, or null when the file had none.
export function importSentimentText(sentiment, ticketsAdded) {
  if (!ticketsAdded) return null
  const tickets = plural(ticketsAdded, 'imported ticket')
  if (!sentiment.enabled) {
    return `Sentiment analysis is turned off, so the customer's tone on the ${tickets} counts as 0 until it is analyzed.`
  }
  const parts = []
  if (sentiment.analyzed) parts.push(`${sentiment.analyzed} analyzed`)
  if (sentiment.failed) parts.push(`${sentiment.failed} failed`)
  if (sentiment.not_analyzed) parts.push(`${sentiment.not_analyzed} not analyzed yet`)
  const summary = `Customer's tone on the ${tickets}: ${parts.join(', ')}.`
  return sentiment.failed || sentiment.not_analyzed ? `${summary} Use Analyze again on the case page for the rest.` : summary
}

// One line per case the import touched: opened, or added to.
export function caseChangeText(item) {
  return item.created ? 'Opened by this import' : 'Added to the open case'
}

// The line above the turned-down rows: nothing to fix when they were all just repeats.
export function errorsHint(errors) {
  const repeats = errors.every((e) => e.code === 'already_imported' || e.code === 'duplicate_in_file')
  if (repeats) return 'These rows are already saved (or repeat an earlier line), so there is nothing to fix.'
  if (errors.every((e) => e.code === 'unknown_tracking_number')) {
    return "Nothing from these rows was saved: no order has these tracking numbers. Rows can only add to orders that already exist, so check the numbers, or upload the file again once the orders have been placed."
  }
  return 'Nothing from these rows was saved. Fix them and upload the file again: rows already imported are turned down as repeats, so nothing is saved twice.'
}

// The detail's errors: null for imports from before turned-down rows were kept (the seeded files).
export function batchErrorsNote(batch) {
  if (batch.errors === null) {
    return batch.rows_failed
      ? `${plural(batch.rows_failed, 'row was', 'rows were')} turned down, but this import is older than the error list, so the rows aren't shown.`
      : 'No rows were turned down.'
  }
  return batch.errors.length ? null : 'No rows were turned down.'
}

// A batch id from the page's ?batch= parameter, or null.
export function parseBatchId(value) {
  const id = Number(value)
  return Number.isInteger(id) && id > 0 ? id : null
}
