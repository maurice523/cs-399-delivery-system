// How long the session check (auth.jsx) waits before asking again when it can't reach the
// server: one delay per retry, the last one repeated. Tests shorten it.
export const AUTH_RETRY = { delaysMs: [1000, 2000, 5000, 10000] }
