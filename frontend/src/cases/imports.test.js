import { describe, expect, it } from 'vitest'
import {
  ERROR_CODE_LABELS,
  batchErrorsNote,
  caseChangeText,
  checkFile,
  errorsHint,
  errorCodeLabel,
  formatBytes,
  importSentimentText,
  linesText,
  parseBatchId,
  reportCounts,
  reportHeadline,
} from './imports.js'

const file = (name, size, type = 'text/csv') => ({ name, size, type })

describe('checkFile', () => {
  it('lets a CSV file through', () => {
    expect(checkFile(file('keystone.csv', 900))).toBeNull()
    expect(checkFile(file('KEYSTONE.CSV', 900, ''))).toBeNull()
    // Windows browsers label .csv files as Excel's
    expect(checkFile(file('export', 900, 'application/vnd.ms-excel'))).toBeNull()
  })

  it('says what is wrong before uploading', () => {
    expect(checkFile(null)).toBe('Choose a CSV file first.')
    expect(checkFile(file('photo.png', 900, 'image/png'))).toBe("photo.png isn't a CSV file. Choose a .csv file.")
    expect(checkFile(file('empty.csv', 0))).toBe('empty.csv is empty.')
    expect(checkFile(file('big.csv', 300 * 1024))).toBe(
      'big.csv is 300 KB: the most one import takes is 256 KB. Split it into smaller files.',
    )
    expect(checkFile(file('limit.csv', 256 * 1024))).toBeNull()
  })
})

describe('formatBytes', () => {
  it('reads sizes in bytes and KB', () => {
    expect(formatBytes(1)).toBe('1 byte')
    expect(formatBytes(812)).toBe('812 bytes')
    expect(formatBytes(4300)).toBe('4.2 KB')
    expect(formatBytes(256 * 1024)).toBe('256 KB')
  })
})

describe('linesText', () => {
  it('lists the lines that touched a case', () => {
    expect(linesText([4])).toBe('Line 4')
    expect(linesText([2, 3])).toBe('Lines 2 and 3')
    expect(linesText([2, 3, 8])).toBe('Lines 2, 3 and 8')
    expect(linesText([])).toBe('')
  })
})

const report = (overrides = {}) => ({
  rows_total: 9,
  rows_imported: 9,
  rows_rejected: 0,
  events_added: 6,
  tickets_added: 3,
  orders_completed: 1,
  cases_created: 4,
  cases_updated: 2,
  ...overrides,
})

describe('reportHeadline', () => {
  it('says how many rows went in', () => {
    expect(reportHeadline(report())).toBe('All 9 rows imported.')
    expect(reportHeadline(report({ rows_total: 14, rows_imported: 1, rows_rejected: 13 }))).toBe('1 of 14 rows imported, 13 turned down.')
    expect(reportHeadline(report({ rows_imported: 0, rows_rejected: 9 }))).toBe('Nothing imported: all 9 rows were turned down.')
    expect(reportHeadline(report({ rows_total: 1, rows_imported: 0, rows_rejected: 1 }))).toBe('Nothing imported: the row was turned down.')
    expect(reportHeadline(report({ rows_total: 1, rows_imported: 1 }))).toBe('All 1 row imported.')
  })
})

describe('reportCounts', () => {
  it('lists every count in order', () => {
    expect(reportCounts(report()).map((c) => `${c.label} ${c.value}`)).toEqual([
      'Rows imported 9',
      'Rows turned down 0',
      'Carrier events 6',
      'Tickets 3',
      'Cases opened 4',
      'Cases updated 2',
      'Orders delivered 1',
    ])
  })
})

describe('importSentimentText', () => {
  it('says nothing when the file had no tickets', () => {
    expect(importSentimentText({ enabled: true, analyzed: 0, failed: 0, not_analyzed: 0 }, 0)).toBeNull()
  })

  it('says when sentiment is off', () => {
    expect(importSentimentText({ enabled: false, analyzed: 0, failed: 0, not_analyzed: 3 }, 3)).toBe(
      "Sentiment analysis is turned off, so the customer's tone on the 3 imported tickets counts as 0 until it is analyzed.",
    )
  })

  it('counts what was analyzed and points to Analyze again for the rest', () => {
    expect(importSentimentText({ enabled: true, analyzed: 3, failed: 0, not_analyzed: 0 }, 3)).toBe(
      "Customer's tone on the 3 imported tickets: 3 analyzed.",
    )
    expect(importSentimentText({ enabled: true, analyzed: 1, failed: 1, not_analyzed: 1 }, 3)).toBe(
      "Customer's tone on the 3 imported tickets: 1 analyzed, 1 failed, 1 not analyzed yet. Use Analyze again on the case page for the rest.",
    )
    expect(importSentimentText({ enabled: true, analyzed: 1, failed: 0, not_analyzed: 0 }, 1)).toBe(
      "Customer's tone on the 1 imported ticket: 1 analyzed.",
    )
  })
})

describe('row errors', () => {
  it('has a label for every backend code', () => {
    const codes = [
      'wrong_columns',
      'missing_tracking_number',
      'unknown_tracking_number',
      'unknown_source',
      'unknown_event_type',
      'bad_date',
      'future_date',
      'old_date',
      'text_too_long',
      'missing_category',
      'unknown_category',
      'missing_text',
      'category_not_allowed',
      'fleet_order',
      'duplicate_in_file',
      'already_imported',
      'conflict',
    ]
    expect(Object.keys(ERROR_CODE_LABELS).sort()).toEqual([...codes].sort())
    expect(errorCodeLabel('already_imported')).toBe('Already imported')
    expect(errorCodeLabel('something_new')).toBe('something_new')
  })
})

describe('errorsHint', () => {
  it('says there is nothing to fix when every row was a repeat', () => {
    expect(errorsHint([{ code: 'already_imported' }, { code: 'duplicate_in_file' }])).toBe(
      'These rows are already saved (or repeat an earlier line), so there is nothing to fix.',
    )
    expect(errorsHint([{ code: 'already_imported' }, { code: 'bad_date' }])).toMatch(/^Nothing from these rows was saved\. Fix them/)
  })

  it('says the orders must exist first when every row names an unknown tracking number', () => {
    const hint = errorsHint([{ code: 'unknown_tracking_number' }, { code: 'unknown_tracking_number' }])
    expect(hint).toMatch(/no order has these tracking numbers/)
    expect(hint).not.toMatch(/Fix them/)
    expect(errorsHint([{ code: 'unknown_tracking_number' }, { code: 'bad_date' }])).toMatch(/Fix them/)
  })
})

describe('batch detail', () => {
  it('explains a seeded import whose errors were not kept', () => {
    expect(batchErrorsNote({ errors: null, rows_failed: 2 })).toBe(
      "2 rows were turned down, but this import is older than the error list, so the rows aren't shown.",
    )
    expect(batchErrorsNote({ errors: null, rows_failed: 1 })).toMatch(/^1 row was turned down/)
    expect(batchErrorsNote({ errors: null, rows_failed: 0 })).toBe('No rows were turned down.')
    expect(batchErrorsNote({ errors: [], rows_failed: 0 })).toBe('No rows were turned down.')
    expect(batchErrorsNote({ errors: [{ line: 2 }], rows_failed: 1 })).toBeNull()
  })

  it('reads the batch id from the address', () => {
    expect(parseBatchId('12')).toBe(12)
    expect(parseBatchId(null)).toBeNull()
    expect(parseBatchId('0')).toBeNull()
    expect(parseBatchId('abc')).toBeNull()
    expect(parseBatchId('1.5')).toBeNull()
  })

  it('says whether the import opened a case or added to one', () => {
    expect(caseChangeText({ created: true })).toBe('Opened by this import')
    expect(caseChangeText({ created: false })).toBe('Added to the open case')
  })
})
