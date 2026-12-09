import assert from 'node:assert/strict'
import { test } from 'node:test'

import { citiesByState, findCity, fleetCities, stateName } from './cities.js'

// As GET /api/intake/cities sends them (by state code, then city).
const CITIES = [
  { city: 'Wilmington', state: 'DE', route_code: 'DE-1', carrier_kind: 'contract' },
  { city: 'Newark', state: 'NJ', route_code: 'NJ-7', carrier_kind: 'company' },
  { city: 'Edison', state: 'NJ', route_code: 'NJ-3', carrier_kind: 'company' },
  { city: 'Yonkers', state: 'NY', route_code: 'NY-5', carrier_kind: 'company' },
  { city: 'Allentown', state: 'PA', route_code: 'PA-3', carrier_kind: 'contract' },
]

test('cities are grouped by state, by name', () => {
  assert.deepEqual(citiesByState(CITIES), [
    ['DE', ['Wilmington']],
    ['NJ', ['Edison', 'Newark']],
    ['NY', ['Yonkers']],
    ['PA', ['Allentown']],
  ])
  assert.deepEqual(citiesByState(null), [])
})

test('states get their names', () => {
  assert.equal(stateName('NJ'), 'New Jersey')
  assert.equal(stateName('CT'), 'CT')
})

test('a city is found whatever its case', () => {
  assert.equal(findCity(CITIES, ' newark ').route_code, 'NJ-7')
  assert.equal(findCity(CITIES, 'Springfield'), null)
  assert.equal(findCity(null, 'Newark'), null)
})

test('the store offers only the cities our own fleet serves', () => {
  assert.deepEqual(
    fleetCities(CITIES).map((c) => c.city),
    ['Newark', 'Edison', 'Yonkers'],
  )
  assert.deepEqual(fleetCities(null), [])
})
