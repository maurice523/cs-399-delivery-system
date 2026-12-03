// Same-origin by default (the dev server and, later, the Cloudflare route forward /api).
// Set VITE_API_BASE_URL only if the API lives on another domain.
const BASE = import.meta.env.VITE_API_BASE_URL || ''

// `code` and `body` carry what the backend added to an error: e.g. a 409 on a case write has
// code "version_conflict" and body.conflict (who changed the case, and when).
export class ApiError extends Error {
  constructor(status, message, body = null) {
    super(message)
    this.status = status
    this.code = body?.code ?? null
    this.body = body
  }
}

function messageFrom(data, status) {
  const detail = data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail.length) return detail[0].msg
  if (status === 401) return 'Please sign in again.'
  return 'Something went wrong. Try again.'
}

// The full address of an API path, for a plain link (e.g. a file to download).
export function apiUrl(path) {
  return BASE + path
}

// `body` is sent as JSON, except a FormData (a file upload), which the browser encodes itself.
export async function api(path, { method = 'GET', body } = {}) {
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData
  let response
  try {
    response = await fetch(BASE + path, {
      method,
      credentials: BASE ? 'include' : 'same-origin',
      headers: body && !isForm ? { 'content-type': 'application/json' } : undefined,
      body: body ? (isForm ? body : JSON.stringify(body)) : undefined,
    })
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection.")
  }
  let data = null
  try {
    data = await response.json()
  } catch {
    // no body
  }
  if (!response.ok) throw new ApiError(response.status, messageFrom(data, response.status), data)
  return data
}
