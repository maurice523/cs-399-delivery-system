// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { fakeServer, mountApp, unmountAll } from './testing.js'

afterEach(unmountAll)

describe('Login', () => {
  it('links to the architecture diagrams in its footer', async () => {
    const page = await mountApp('/login', fakeServer(null, () => undefined))
    const link = page.link('Look at our architecture')
    expect(link).not.toBeNull()
    expect(link.getAttribute('href')).toBe('/docs/')
    expect(link.closest('footer')).not.toBeNull()
  })
})
