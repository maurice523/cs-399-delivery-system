import { describe, expect, it, vi } from 'vitest'
import { browserSupportsVoice, checkVoiceAvailable, modelFilesPresent } from './availability.js'

const config = { modelsPath: '/models/', modelId: 'owner/model' }

const goodBrowser = () => ({
  navigator: { mediaDevices: { getUserMedia: () => {} } },
  MediaRecorder: function MediaRecorder() {},
  Worker: function Worker() {},
  WebAssembly: {},
  AudioContext: function AudioContext() {},
})

const json = (body, status = 200) => ({ ok: status < 400, status, json: async () => body })
const homePage = () => ({ ok: true, status: 200, json: async () => Promise.reject(new SyntaxError('Unexpected token <')) })

describe('browserSupportsVoice', () => {
  it('accepts a browser that can record, run workers and run WebAssembly', () => {
    expect(browserSupportsVoice(goodBrowser())).toBe(true)
  })

  it('accepts the older prefixed AudioContext', () => {
    const env = goodBrowser()
    env.webkitAudioContext = env.AudioContext
    delete env.AudioContext
    expect(browserSupportsVoice(env)).toBe(true)
  })

  it.each([
    ['microphone access (not https, or not allowed to ask)', (env) => delete env.navigator.mediaDevices],
    ['getUserMedia', (env) => delete env.navigator.mediaDevices.getUserMedia],
    ['MediaRecorder', (env) => delete env.MediaRecorder],
    ['Web Workers', (env) => delete env.Worker],
    ['WebAssembly', (env) => delete env.WebAssembly],
    ['AudioContext', (env) => delete env.AudioContext],
    ['navigator', (env) => delete env.navigator],
  ])('refuses a browser without %s', (_name, remove) => {
    const env = goodBrowser()
    remove(env)
    expect(browserSupportsVoice(env)).toBe(false)
  })
})

describe('modelFilesPresent', () => {
  it('asks for the model config in the models folder', async () => {
    const fetchFn = vi.fn(async () => json({ model_type: 'moonshine' }))
    expect(await modelFilesPresent(config, fetchFn)).toBe(true)
    expect(fetchFn).toHaveBeenCalledWith('/models/owner/model/config.json')
  })

  it('is false when Vite answers with the home page and a 200', async () => {
    expect(await modelFilesPresent(config, async () => homePage())).toBe(false)
  })

  it('is false when the file is missing', async () => {
    expect(await modelFilesPresent(config, async () => json({}, 404))).toBe(false)
  })

  it('is false when the request fails', async () => {
    expect(await modelFilesPresent(config, async () => Promise.reject(new TypeError('Failed to fetch')))).toBe(false)
  })

  it('is false when the file is JSON but not an object', async () => {
    expect(await modelFilesPresent(config, async () => json(null))).toBe(false)
    expect(await modelFilesPresent(config, async () => json('text'))).toBe(false)
  })
})

describe('checkVoiceAvailable', () => {
  it('is true when the browser and the files are both fine', async () => {
    expect(await checkVoiceAvailable({ config, env: goodBrowser(), fetchFn: async () => json({}) })).toBe(true)
  })

  it('is false when the model has not been downloaded', async () => {
    expect(await checkVoiceAvailable({ config, env: goodBrowser(), fetchFn: async () => homePage() })).toBe(false)
  })

  it('does not even look for the files when the browser cannot do voice', async () => {
    const env = goodBrowser()
    delete env.MediaRecorder
    const fetchFn = vi.fn()
    expect(await checkVoiceAvailable({ config, env, fetchFn })).toBe(false)
    expect(fetchFn).not.toHaveBeenCalled()
  })
})
