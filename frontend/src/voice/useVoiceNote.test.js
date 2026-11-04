// @vitest-environment jsdom
import { act, createElement, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { tone } from './testSounds.js'
import { useVoiceNote } from './useVoiceNote.js'
import { createVoiceNote } from './voiceNote.js'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

function fakes({ load } = {}) {
  const handle = { stop: vi.fn(async () => ({ arrayBuffer: async () => new ArrayBuffer(8) })), cancel: vi.fn() }
  const transcriber = {
    load: vi.fn(load ?? (async () => {})),
    transcribe: vi.fn(async () => 'Nobody was home.'),
    terminate: vi.fn(),
  }
  const deps = {
    startRecording: vi.fn(async () => handle),
    decode: vi.fn(async () => tone(2, 0.3)),
    createTranscriber: vi.fn(() => transcriber),
  }
  const createNote = vi.fn((onText) => createVoiceNote({ ...deps, onText }))
  return { handle, transcriber, deps, createNote }
}

const mounted = []
async function mount(createNote, onText) {
  const container = document.createElement('div')
  const root = createRoot(container)
  const latest = { current: null }
  function Probe({ onText: callback }) {
    const voice = useVoiceNote({ onText: callback, createNote })
    useEffect(() => {
      latest.current = voice
    })
    return null
  }
  const render = (callback) => act(async () => root.render(createElement(Probe, { onText: callback })))
  await render(onText)
  const view = { latest, render, unmount: () => act(async () => root.unmount()) }
  mounted.push(view)
  return view
}

afterEach(async () => {
  while (mounted.length) await mounted.pop().unmount()
})

describe('useVoiceNote', () => {
  it('is getting ready first and idle once the model has loaded', async () => {
    const f = fakes()
    const view = await mount(f.createNote, vi.fn())
    expect(view.latest.current.status).toBe('idle')
    expect(f.transcriber.load).toHaveBeenCalledTimes(1)
  })

  it('reports unavailable when the model cannot load', async () => {
    const f = fakes({ load: async () => Promise.reject(new Error('files missing')) })
    const view = await mount(f.createNote, vi.fn())
    expect(view.latest.current.status).toBe('unavailable')
  })

  it('records and delivers the text to the latest onText, not the one from the first render', async () => {
    const f = fakes()
    const first = vi.fn()
    const second = vi.fn()
    const view = await mount(f.createNote, first)
    await act(async () => view.latest.current.start())
    expect(view.latest.current.status).toBe('recording')
    await view.render(second)
    await act(async () => view.latest.current.stop())
    expect(view.latest.current.status).toBe('done')
    expect(second).toHaveBeenCalledExactlyOnceWith('Nobody was home.')
    expect(first).not.toHaveBeenCalled()
  })

  it('makes one note for the form, however often it re-renders', async () => {
    const f = fakes()
    const view = await mount(f.createNote, vi.fn())
    await view.render(vi.fn())
    await view.render(vi.fn())
    expect(f.createNote).toHaveBeenCalledTimes(1)
  })

  it('closing the form while recording releases the microphone and stops the worker', async () => {
    const f = fakes()
    const view = await mount(f.createNote, vi.fn())
    await act(async () => view.latest.current.start())
    await view.unmount()
    expect(f.handle.cancel).toHaveBeenCalledTimes(1)
    expect(f.transcriber.terminate).toHaveBeenCalledTimes(1)
  })
})
