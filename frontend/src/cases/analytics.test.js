import { describe, expect, it } from 'vitest'
import {
  barPercent,
  carrierFromRows,
  carrierNames,
  countsText,
  daypartShort,
  describeFilter,
  drillPath,
  filterToQuery,
  formatRate,
  formatRatio,
  heatLegend,
  heatStep,
  parseRange,
  queryToFilter,
  timingGrid,
  timingOptions,
} from './analytics.js'

describe('filters as query strings', () => {
  it('writes the keys in a fixed order and skips blanks', () => {
    expect(filterToQuery({ type: 'missed_pickup', weekday: 4, days: 30, carrier_id: 3, city: '', route: null })).toBe(
      'days=30&type=missed_pickup&carrier_id=3&weekday=4',
    )
    expect(filterToQuery({})).toBe('')
    expect(filterToQuery(undefined)).toBe('')
  })

  it('round-trips, with numbers back as numbers and unknown keys dropped', () => {
    const filter = { days: 30, status: 'unresolved', min_age_hours: 0, max_age_hours: 2, city: 'Elizabeth', state: 'NJ' }
    const back = queryToFilter(new URLSearchParams(`${filterToQuery(filter)}&label=Open&evil=1`))
    expect(back).toEqual(filter)
  })

  it('drops a number that is not one', () => {
    expect(queryToFilter(new URLSearchParams('days=abc&type=delay'))).toEqual({ type: 'delay' })
  })

  it('builds the drill-down link with what was clicked as its title', () => {
    expect(drillPath({ days: 30, type: 'damaged', route: 'PA-3' }, 'Damaged: PA-3')).toBe(
      '/dashboard/cases?days=30&type=damaged&route=PA-3&label=Damaged%3A+PA-3',
    )
    expect(drillPath({ status: 'unresolved' })).toBe('/dashboard/cases?status=unresolved')
  })

  it('takes only 7 or 30 days', () => {
    expect(parseRange('7')).toBe(7)
    expect(parseRange('30')).toBe(30)
    expect(parseRange('14')).toBe(30)
    expect(parseRange(null)).toBe(30)
  })
})

describe('describeFilter', () => {
  it('reads a filter in words, naming carriers when known', () => {
    const filter = { days: 30, type: 'missed_pickup', carrier_id: 3, weekday: 4, daypart: 'afternoon' }
    expect(describeFilter(filter, { 3: 'Tri-State Couriers' })).toEqual([
      'Missed pickup',
      'Tri-State Couriers',
      'on Fridays',
      'in the afternoon (12–18)',
      'detected in the last 30 days',
    ])
    expect(describeFilter(filter)[1]).toBe('carrier #3')
  })

  it('reads statuses, outcomes, places, segments and ages', () => {
    expect(describeFilter({ status: 'unresolved', min_age_hours: 8 })).toEqual(['not resolved', 'open 8h or more'])
    expect(describeFilter({ status: 'unresolved', min_age_hours: 2, max_age_hours: 8 })).toEqual(['not resolved', 'open 2–8h'])
    expect(describeFilter({ status: 'unresolved', min_age_hours: 0, max_age_hours: 2 })).toEqual(['not resolved', 'open 0–2h'])
    expect(describeFilter({ resolved_days: 1 })).toEqual(['resolved today'])
    expect(describeFilter({ days: 30, status: 'resolved', outcome: 'returned_to_sender' })).toEqual([
      'resolved',
      'resolved as returned to sender',
      'detected in the last 30 days',
    ])
    expect(describeFilter({ city: 'Elizabeth', state: 'NJ', route: 'NJ-7' })).toEqual(['route NJ-7', 'Elizabeth, NJ'])
    expect(describeFilter({ segment: 'key_account' })).toEqual(['Key account'])
    expect(describeFilter({ segment: 'none', route: 'none' })).toEqual(['no route', 'no customer on file'])
  })
})

describe('carrier names', () => {
  it('come from the summary', () => {
    const summary = { causes: { by_carrier: [{ carrier: { id: 2, name: 'Keystone Freight' } }, { carrier: null }] } }
    expect(carrierNames(summary)).toEqual({ 2: 'Keystone Freight' })
    expect(carrierNames(null)).toEqual({})
  })

  it('come from the drill-down rows when the filter names a carrier', () => {
    const rows = [{ route: null }, { route: { code: 'NJ-12', carrier: 'Tri-State Couriers' } }]
    expect(carrierFromRows({ carrier_id: 3 }, rows)).toEqual({ 3: 'Tri-State Couriers' })
    expect(carrierFromRows({ carrier_id: 3 }, [])).toEqual({})
    expect(carrierFromRows({ carrier_id: 3 }, null)).toEqual({})
    expect(carrierFromRows({ type: 'delay' }, rows)).toEqual({})
  })
})

describe('numbers in words', () => {
  it('writes rates with one decimal, and none without deliveries', () => {
    expect(formatRate(53.6)).toBe('53.6 per 100')
    expect(formatRate(4)).toBe('4.0 per 100')
    expect(formatRate(null)).toBe('no deliveries')
  })

  it('shows the counts behind a rate', () => {
    expect(countsText({ exceptions: 1, deliveries: 1 })).toBe('1 case in 1 delivery')
    expect(countsText({ exceptions: 15, deliveries: 1280 })).toBe('15 cases in 1,280 deliveries')
  })

  it('writes ratios, and none elsewhere', () => {
    expect(formatRatio(21.48)).toBe('21.5×')
    expect(formatRatio(null)).toBe('none elsewhere')
  })

  it('sizes bars against the longest, within 0-100', () => {
    expect(barPercent(5, 20)).toBe(25)
    expect(barPercent(30, 20)).toBe(100)
    expect(barPercent(0, 20)).toBe(0)
    expect(barPercent(5, 0)).toBe(0)
  })
})

describe('the heatmap scale', () => {
  it('gives empty cells no shade and the largest the darkest', () => {
    expect(heatStep(0, 6)).toBe(0)
    expect(heatStep(null, 6)).toBe(0)
    expect(heatStep(6, 6)).toBe(5)
    expect(heatStep(1, 6)).toBe(1)
    expect(heatStep(3, 6)).toBe(3)
    expect(heatStep(3, 0)).toBe(0)
  })

  it('has a legend whose ranges match the steps', () => {
    const legend = heatLegend(6)
    expect(legend).toEqual([
      { step: 1, low: 1, high: 1 },
      { step: 2, low: 2, high: 2 },
      { step: 3, low: 3, high: 3 },
      { step: 4, low: 4, high: 4 },
      { step: 5, low: 5, high: 6 },
    ])
    for (const item of legend) {
      for (let value = item.low; value <= item.high; value += 1) expect(heatStep(value, 6)).toBe(item.step)
    }
  })

  it('skips shades no whole count can reach, and handles decimals', () => {
    // With a max of 2, a count of 1 is step 3 and 2 is step 5; the other shades never show.
    expect(heatLegend(2)).toEqual([
      { step: 3, low: 1, high: 1 },
      { step: 5, low: 2, high: 2 },
    ])
    expect([heatStep(1, 2), heatStep(2, 2)]).toEqual([3, 5])
    expect(heatLegend(10, { decimals: 1 })[0]).toEqual({ step: 1, low: 0.1, high: 2 })
    expect(heatLegend(0)).toEqual([])
  })
})

describe('the timing grid', () => {
  const tristate = { id: 3, name: 'Tri-State Couriers', kind: 'contract' }
  const keystone = { id: 2, name: 'Keystone Freight', kind: 'contract' }
  const timing = {
    weekdays: [
      { weekday: 0, label: 'Monday' },
      { weekday: 4, label: 'Friday' },
    ],
    dayparts: [
      { key: 'morning', label: 'Morning (6–12)' },
      { key: 'afternoon', label: 'Afternoon (12–18)' },
    ],
    cells: [
      { type: 'missed_pickup', type_label: 'Missed pickup', carrier: tristate, weekday: 4, daypart: 'afternoon', exceptions: 5, deliveries: 18, rate_per_100: 27.8, small_sample: true },
      { type: 'missed_pickup', type_label: 'Missed pickup', carrier: keystone, weekday: 4, daypart: 'afternoon', exceptions: 1, deliveries: 20, rate_per_100: 5, small_sample: true },
      { type: 'delay', type_label: 'Delay', carrier: null, weekday: 0, daypart: 'morning', exceptions: 2, deliveries: null, rate_per_100: null, small_sample: false },
    ],
  }

  it('offers every case, each type, and each type with a carrier (most cases first)', () => {
    expect(timingOptions(timing)).toEqual([
      { key: 'all', label: 'All exceptions' },
      { key: 'type:missed_pickup', label: 'Missed pickup (all carriers)' },
      { key: 'type:delay', label: 'Delay (all carriers)' },
      { key: 'pair:missed_pickup:3', label: 'Missed pickup · Tri-State Couriers' },
      { key: 'pair:missed_pickup:2', label: 'Missed pickup · Keystone Freight' },
    ])
  })

  const cell = (grid, weekday, daypart) => grid.rows.find((r) => r.weekday === weekday).cells.find((c) => c.daypart === daypart)

  it('sums every case without rates, each cell linking to its cases', () => {
    const grid = timingGrid(timing, 'all', 30)
    expect(grid.hasRate).toBe(false)
    expect(grid.max).toBe(6)
    expect(cell(grid, 4, 'afternoon')).toMatchObject({ exceptions: 6, rate: null, filter: { days: 30, weekday: 4, daypart: 'afternoon' } })
    expect(cell(grid, 0, 'morning').exceptions).toBe(2)
    expect(cell(grid, 0, 'afternoon').exceptions).toBe(0)
  })

  it('narrows to one type', () => {
    const grid = timingGrid(timing, 'type:delay', 7)
    expect(cell(grid, 4, 'afternoon').exceptions).toBe(0)
    expect(cell(grid, 0, 'morning').filter).toEqual({ days: 7, weekday: 0, daypart: 'morning', type: 'delay' })
  })

  it('shows the rate for one type and carrier', () => {
    const grid = timingGrid(timing, 'pair:missed_pickup:3', 30)
    expect(grid.hasRate).toBe(true)
    expect(cell(grid, 4, 'afternoon')).toMatchObject({
      exceptions: 5,
      deliveries: 18,
      rate: 27.8,
      small: true,
      filter: { days: 30, weekday: 4, daypart: 'afternoon', type: 'missed_pickup', carrier_id: 3 },
    })
  })

  it('falls back to every case for a selection it does not know', () => {
    expect(timingGrid(timing, 'nonsense', 30).max).toBe(6)
  })
})

describe('daypartShort', () => {
  it('abbreviates the name and puts the hours on a second line', () => {
    expect(daypartShort('Night (0–6)')).toBe('Night\n0–6')
    expect(daypartShort('Morning (6–12)')).toBe('Morn.\n6–12')
    expect(daypartShort('Afternoon (12–18)')).toBe('Aft.\n12–18')
    expect(daypartShort('Evening (18–24)')).toBe('Eve.\n18–24')
  })

  it('keeps a label it does not recognise', () => {
    expect(daypartShort('Late (22–2)')).toBe('Late\n22–2')
    expect(daypartShort('Whenever')).toBe('Whenever')
  })
})
