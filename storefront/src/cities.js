// The delivery cities. The list comes from Routewise (GET /api/intake/cities), which turns down
// any other city, so the store offers exactly what it serves. Only the state names live here.

const STATE_NAMES = { DE: 'Delaware', NJ: 'New Jersey', NY: 'New York', PA: 'Pennsylvania' }

/** "New Jersey" for "NJ"; the code itself for a state without a name here. */
export function stateName(code) {
  return STATE_NAMES[code] ?? code
}

/** The cities by state, for the picker's groups: [[state, [city names…]], …], states and cities sorted. */
export function citiesByState(cities) {
  const groups = new Map()
  for (const c of cities ?? []) {
    if (!groups.has(c.state)) groups.set(c.state, [])
    groups.get(c.state).push(c.city)
  }
  return [...groups]
    .sort(([a], [b]) => stateName(a).localeCompare(stateName(b)))
    .map(([state, names]) => [state, [...names].sort((a, b) => a.localeCompare(b))])
}

/** The served city with this name (any case, spaces trimmed), or null. */
export function findCity(cities, name) {
  const wanted = name.trim().toLowerCase()
  return (cities ?? []).find((c) => c.city.toLowerCase() === wanted) ?? null
}
