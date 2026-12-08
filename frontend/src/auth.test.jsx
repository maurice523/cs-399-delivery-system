// @vitest-environment jsdom
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AUTH_RETRY } from './authRetry.js'
import { USERS, mountApp, reply, settle, unmountAll } from './pages/testing.js'

const RETRYING = "Can't reach the server, retrying…"
const DEFAULT_DELAYS = AUTH_RETRY.delaysMs

// A fetch whose /api/auth/me answers come from `answers` in turn (the last one repeats):
// a reply(...), or 'offline' for a network failure. Everything else is a 503.
function server(...answers) {
  const me = []
  const fetch = vi.fn(async (url) => {
    if (String(url) !== '/api/auth/me') return reply({ detail: 'Service unavailable' }, 503)
    const answer = answers[Math.min(me.length, answers.length - 1)]
    me.push(answer)
    if (answer === 'offline') throw new TypeError('Failed to fetch')
    return answer
  })
  fetch.meCalls = me
  return fetch
}

const loginForm = (view) => view.q('input[type="password"]')
const wait = (ms) => act(async () => new Promise((resolve) => setTimeout(resolve, ms)))

beforeEach(() => {
  AUTH_RETRY.delaysMs = [5]
})

afterEach(async () => {
  AUTH_RETRY.delaysMs = DEFAULT_DELAYS
  await unmountAll()
})

describe('The session check', () => {
  it('shows the login page for a 401', async () => {
    const view = await mountApp('/queue', server(reply({ detail: 'Not signed in' }, 401)))
    expect(loginForm(view)).not.toBeNull()
    expect(view.container.textContent).not.toContain(RETRYING)
  })

  it('keeps asking after a 503 instead of signing out, and gets in once the server answers', async () => {
    AUTH_RETRY.delaysMs = [60_000] // stay on the first failure for now
    const fetch = server(reply({ detail: 'Service unavailable' }, 503), reply(USERS.jamal))
    const view = await mountApp('/queue', fetch)
    expect(loginForm(view)).toBeNull()
    expect(view.q('[data-unreachable]').textContent).toBe(RETRYING)
    expect(fetch.meCalls).toHaveLength(1)

    await unmountAll()
    AUTH_RETRY.delaysMs = [5]
    const again = server(reply({ detail: 'Service unavailable' }, 503), reply(USERS.jamal))
    const next = await mountApp('/queue', again)
    await wait(30)
    await settle()
    expect(again.meCalls.length).toBeGreaterThanOrEqual(2)
    expect(next.q('[data-unreachable]')).toBeNull()
    expect(loginForm(next)).toBeNull()
    expect(next.link('Queue')).not.toBeNull() // the staff pages, signed in as Jamal
  })

  it('treats a network failure the same way', async () => {
    AUTH_RETRY.delaysMs = [60_000]
    const view = await mountApp('/', server('offline'))
    expect(loginForm(view)).toBeNull()
    expect(view.q('[data-unreachable]').textContent).toBe(RETRYING)
  })

  it('shows the retrying state on the login page too, until the server answers', async () => {
    AUTH_RETRY.delaysMs = [60_000]
    const view = await mountApp('/login', server(reply({}, 502)))
    expect(loginForm(view)).toBeNull()
    expect(view.q('[data-unreachable]').textContent).toBe(RETRYING)
  })

  it('keeps a signed-in user when the pages they poll fail with a 5xx', async () => {
    const view = await mountApp('/queue', server(reply(USERS.dana)))
    await wait(10)
    await settle()
    expect(loginForm(view)).toBeNull()
    expect(view.link('Queue')).not.toBeNull()
  })
})
