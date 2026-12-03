// Helpers for the page tests: mount the whole app at a URL with a fake API, and drive its forms.
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import App from '../App.jsx'
import { AuthProvider } from '../auth.jsx'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

export const USERS = {
  jamal: { role: 'manager', id: 1, name: 'Jamal', email: 'jamal@demo.test' },
  dana: { role: 'dispatcher', id: 2, name: 'Dana Whitfield', email: 'dana@demo.test' },
  lena: { role: 'customer_service', id: 5, name: 'Lena Ortiz', email: 'lena@demo.test' },
}

export const reply = (body, status = 200) => ({ ok: status < 400, status, json: async () => body })

// `handle(method, path, body)` answers every call but /api/auth/me: a reply(...) or undefined for a 404.
// `server.calls` lists what was sent, with JSON bodies parsed (a FormData upload is passed as it is).
export function fakeServer(user, handle) {
  const calls = []
  const server = vi.fn(async (url, options = {}) => {
    const path = String(url)
    const method = options.method ?? 'GET'
    const body = typeof options.body === 'string' ? JSON.parse(options.body) : options.body
    calls.push({ method, path, body })
    if (path === '/api/auth/me') return reply(user)
    return (await handle(method, path, body)) ?? reply({ detail: 'Not found' }, 404)
  })
  server.calls = calls
  server.sent = (method, path) => calls.filter((c) => c.method === method && c.path === path)
  return server
}

const mounted = []

export async function mountApp(path, server) {
  vi.stubGlobal('fetch', server)
  const container = document.createElement('div')
  document.body.append(container)
  const root = createRoot(container)
  await act(async () =>
    root.render(createElement(MemoryRouter, { initialEntries: [path] }, createElement(AuthProvider, null, createElement(App)))),
  )
  await settle()
  mounted.push({ root, container })
  const q = (selector) => container.querySelector(selector)
  const qa = (selector) => [...container.querySelectorAll(selector)]
  return {
    container,
    q,
    qa,
    text: (selector) => q(selector)?.textContent ?? null,
    button: (label) => qa('button').find((b) => b.textContent === label) ?? null,
    link: (label) => qa('a').find((a) => a.textContent === label) ?? null,
    banners: () => qa('.banner').map((b) => `${b.dataset.kind}: ${b.textContent}`),
    click: async (element) => {
      await act(async () => element.click())
      await settle()
    },
  }
}

export async function unmountAll() {
  while (mounted.length) {
    const { root, container } = mounted.pop()
    await act(async () => root.unmount())
    container.remove()
  }
  vi.unstubAllGlobals()
}

// Let pending fetches and the renders they cause land (and focusLater's setTimeout(0)).
export async function settle() {
  for (let i = 0; i < 3; i += 1) await act(async () => new Promise((resolve) => setTimeout(resolve, 0)))
}

// Type into an input, textarea or select the way React hears it.
export async function fill(element, value) {
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element), 'value').set
  await act(async () => {
    setter.call(element, value)
    element.dispatchEvent(new Event(element.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
  })
}

export async function submit(form) {
  await act(async () => form.requestSubmit())
  await settle()
}
