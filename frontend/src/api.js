// Same-origin by default (the dev server and, later, the Cloudflare route forward /api).
// Set VITE_API_BASE_URL only if the API lives on another domain.
const BASE = import.meta.env.VITE_API_BASE_URL || ''

export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

function messageFrom(data, status) {
  const detail = data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail.length) return detail[0].msg
  if (status === 401) return 'Please sign in again.'
  return 'Something went wrong. Try again.'
}

export async function api(path, { method = 'GET', body } = {}) {
  let response
  try {
    response = await fetch(BASE + path, {
      method,
      credentials: BASE ? 'include' : 'same-origin',
      headers: body ? { 'content-type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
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
  if (!response.ok) throw new ApiError(response.status, messageFrom(data, response.status))
  return data
}
