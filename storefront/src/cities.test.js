import assert from 'node:assert/strict'
import { test } from 'node:test'

import { citiesByState, findCity, stateName } from './cities.js'

// As GET /api/intake/cities sends them (by state code, then city).
const CITIES = [
  { city: 'Wilmington', state: 'DE', route_code: 'DE-1' },
  { city: 'Newark', state: 'NJ', route_code: 'NJ-7' },
  { city: 'Edison', state: 'NJ', route_code: 'NJ-3' },
  { city: 'Yonkers', state: 'NY', route_code: 'NY-5' },
  { city: 'Allentown', state: 'PA', route_code: 'PA-3' },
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
