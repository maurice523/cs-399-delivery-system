// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { silence, tone } from '../voice/testSounds.js'
import { createVoiceNote } from '../voice/voiceNote.js'
import DeclineForm from './DeclineForm.jsx'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

function fakeVoice({ audio = tone(2, 0.3), transcript = 'Nobody was home.', record, load } = {}) {
  const handle = { stop: vi.fn(async () => ({ arrayBuffer: async () => new ArrayBuffer(8) })), cancel: vi.fn() }
  const transcriber = {
    load: vi.fn(load ?? (async () => {})),
    transcribe: vi.fn(async () => transcript),
    terminate: vi.fn(),
  }
  const deps = {
    startRecording: vi.fn(record ?? (async () => handle)),
    decode: vi.fn(async () => audio),
    createTranscriber: vi.fn(() => transcriber),
  }
  const createNote = (onText) => createVoiceNote({ ...deps, onText })
  return { handle, transcriber, deps, voice: { checkAvailable: async () => true, createNote } }
}

const mounted = []
async function mount(props) {
  const container = document.createElement('div')
  document.body.append(container) // attached, so focus and the cursor position work
  const root = createRoot(container)
  await act(async () => root.render(createElement(DeclineForm, { busy: false, onConfirm: vi.fn(), onCancel: vi.fn(), ...props })))
  mounted.push({ root, container })
  const button = (label) => [...container.querySelectorAll('button')].find((b) => b.textContent === label)
  return {
    container,
    textarea: container.querySelector('textarea'),
    button,
    status: () => container.querySelector('[role="status"]')?.textContent ?? null,
    select: container.querySelector('select'),
    click: (label) => act(async () => button(label).click()),
    choose: (code) =>
      act(async () => {
        const select = container.querySelector('select')
        Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(select, code)
        select.dispatchEvent(new Event('change', { bubbles: true }))
      }),
    type: (text) =>
      act(async () => {
        const textarea = container.querySelector('textarea')
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(textarea, text)
        textarea.dispatchEvent(new Event('input', { bubbles: true }))
      }),
    unmount: () => act(async () => root.unmount()),
  }
}

afterEach(async () => {
  while (mounted.length) {
    const { root, container } = mounted.pop()
    await act(async () => root.unmount())
    container.remove()
  }
})

const noVoice = { checkAvailable: async () => false }

describe('DeclineForm reason dropdown', () => {
  it('offers every reason the backend accepts, and starts with none picked', async () => {
    const view = await mount({ voice: noVoice })
    const options = [...view.select.options].map((o) => [o.value, o.textContent])
    expect(options).toEqual([
      ['', 'Choose a reason'],
      ['nobody_home', 'Nobody home'],
      ['wrong_address', 'Wrong address'],
      ['damaged', 'Damaged'],
      ['refused', 'Refused'],
      ['other', 'Other'],
    ])
    expect(view.select.value).toBe('')
    expect(view.select.required).toBe(true)
    expect(view.container.querySelector(`label[for="${view.select.id}"]`).textContent).toBe('Reason')
  })

  it('will not confirm without a reason: it says so and moves focus to the list', async () => {
    const onConfirm = vi.fn()
    const view = await mount({ onConfirm, voice: noVoice })
    await view.type('Gate locked')
    await view.click('Confirm not delivered')
    expect(onConfirm).not.toHaveBeenCalled()
    expect(view.container.querySelector('[role="alert"]').textContent).toBe('Choose a reason first.')
    expect(view.select.getAttribute('aria-invalid')).toBe('true')
    expect(document.activeElement).toBe(view.select)
  })

  it('clears the message once a reason is picked, then sends the code and the words', async () => {
    const onConfirm = vi.fn()
    const view = await mount({ onConfirm, voice: noVoice })
    await view.click('Confirm not delivered')
    await view.choose('damaged')
    expect(view.container.querySelector('[role="alert"]')).toBeNull()
    expect(view.select.getAttribute('aria-invalid')).toBeNull()
    await view.type('Box crushed')
    await view.click('Confirm not delivered')
    expect(onConfirm).toHaveBeenCalledWith('damaged', 'Box crushed')
  })

  it('keeps the message optional', async () => {
    const onConfirm = vi.fn()
    const view = await mount({ onConfirm, voice: noVoice })
    await view.choose('nobody_home')
    await view.click('Confirm not delivered')
    expect(onConfirm).toHaveBeenCalledWith('nobody_home', '')
  })
})

describe('DeclineForm without voice', () => {
  it('has no Record button when voice input is not available, and typing still works', async () => {
    const onConfirm = vi.fn()
    const view = await mount({ onConfirm, voice: noVoice })
    expect(view.button('Record message')).toBeUndefined()
    await view.choose('refused')
    await view.type('Gate locked')
    await view.click('Confirm not delivered')
    expect(onConfirm).toHaveBeenCalledWith('refused', 'Gate locked')
  })

  it('has no Record button when the model cannot load', async () => {
    const f = fakeVoice({ load: async () => Promise.reject(new Error('files missing')) })
    const view = await mount({ voice: f.voice })
    expect(view.button('Record message')).toBeUndefined()
  })

  it('calls Cancel and does not submit', async () => {
    const onCancel = vi.fn()
    const onConfirm = vi.fn()
    const view = await mount({ onCancel, onConfirm, voice: { checkAvailable: async () => false } })
    await view.click('Cancel')
    expect(onCancel).toHaveBeenCalledTimes(1)
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('limits the box to 500 characters, as the API does', async () => {
    const view = await mount({ voice: { checkAvailable: async () => false } })
    expect(view.textarea.maxLength).toBe(500)
  })
})

describe('DeclineForm with voice', () => {
  it('offers Record message once the model is ready', async () => {
    const view = await mount({ voice: fakeVoice().voice })
    expect(view.button('Record message').disabled).toBe(false)
    expect(view.status()).toBe('')
  })

  it('shows the ready message and a disabled button while the model loads', async () => {
    let finish
    const f = fakeVoice({ load: () => new Promise((resolve) => (finish = resolve)) })
    const view = await mount({ voice: f.voice })
    expect(view.status()).toBe('Getting voice input ready…')
    expect(view.button('Record message').disabled).toBe(true)
    await act(async () => finish())
    expect(view.button('Record message').disabled).toBe(false)
  })

  it('records, then puts the text in the box with the check-it note, and confirm sends it', async () => {
    const onConfirm = vi.fn()
    const f = fakeVoice()
    const view = await mount({ onConfirm, voice: f.voice })
    await view.click('Record message')
    expect(view.status()).toBe("Recording. Press Stop when you're done.")
    expect(view.button('Stop recording')).toBeDefined()
    await view.click('Stop recording')
    expect(view.textarea.value).toBe('Nobody was home.')
    expect(view.status()).toBe('Transcribed on this device. Check it before confirming.')
    await view.choose('nobody_home')
    await view.click('Confirm not delivered')
    expect(onConfirm).toHaveBeenCalledWith('nobody_home', 'Nobody was home.')
  })

  it('adds the spoken text after what was already typed', async () => {
    const view = await mount({ voice: fakeVoice().voice })
    await view.type('Gate locked.')
    await view.click('Record message')
    await view.click('Stop recording')
    expect(view.textarea.value).toBe('Gate locked. Nobody was home.')
  })

  it('moves the cursor to the end of the new text', async () => {
    const view = await mount({ voice: fakeVoice().voice })
    await view.type('Gate locked.')
    const placeCursor = vi.spyOn(view.textarea, 'setSelectionRange') // browsers also do this on their own, so check the call itself
    await view.click('Record message')
    await view.click('Stop recording')
    const end = view.textarea.value.length
    expect(document.activeElement).toBe(view.textarea)
    expect(placeCursor).toHaveBeenCalledWith(end, end)
    expect(view.textarea.selectionStart).toBe(end)
  })

  it('keeps the driver able to edit the text before confirming', async () => {
    const onConfirm = vi.fn()
    const view = await mount({ onConfirm, voice: fakeVoice().voice })
    await view.click('Record message')
    await view.click('Stop recording')
    await view.type('Nobody was home. I left a note.')
    await view.choose('nobody_home')
    await view.click('Confirm not delivered')
    expect(onConfirm).toHaveBeenCalledWith('nobody_home', 'Nobody was home. I left a note.')
  })

  it('holds back Confirm while recording and while turning the message into text', async () => {
    let finish
    const f = fakeVoice()
    f.transcriber.transcribe.mockImplementation(() => new Promise((resolve) => (finish = resolve)))
    const view = await mount({ voice: f.voice })
    expect(view.button('Confirm not delivered').disabled).toBe(false)
    await view.click('Record message')
    expect(view.button('Confirm not delivered').disabled).toBe(true)
    await view.click('Stop recording')
    expect(view.status()).toBe('Turning your message into text…')
    expect(view.button('Confirm not delivered').disabled).toBe(true)
    await act(async () => finish('Done now.'))
    expect(view.button('Confirm not delivered').disabled).toBe(false)
  })

  it('tells the driver when nothing was heard, and leaves the box alone', async () => {
    const view = await mount({ voice: fakeVoice({ audio: silence(2) }).voice })
    await view.type('Typed')
    await view.click('Record message')
    await view.click('Stop recording')
    expect(view.status()).toBe("We didn't hear anything. Try again, or type the reason.")
    expect(view.textarea.value).toBe('Typed')
  })

  it('tells the driver when the microphone is blocked', async () => {
    const f = fakeVoice({ record: async () => Promise.reject(Object.assign(new Error('denied'), { name: 'NotAllowedError' })) })
    const view = await mount({ voice: f.voice })
    await view.click('Record message')
    expect(view.status()).toBe('Microphone access is blocked. Allow it in your browser settings, or type the reason.')
    expect(view.button('Record message').disabled).toBe(false) // they can try again after allowing it
  })

  it('tells the driver when it could not be turned into text', async () => {
    const f = fakeVoice()
    f.transcriber.transcribe.mockRejectedValue(new Error('out of memory'))
    const view = await mount({ voice: f.voice })
    await view.click('Record message')
    await view.click('Stop recording')
    expect(view.status()).toBe("Couldn't turn that into text. Type the reason instead.")
  })

  it('says when the text was cut to 500 characters', async () => {
    const view = await mount({ voice: fakeVoice({ transcript: 'word '.repeat(200) }).voice })
    await view.click('Record message')
    await view.click('Stop recording')
    expect(view.textarea.value.length).toBeLessThanOrEqual(500)
    expect(view.status()).toContain('The text was cut to fit 500 characters.')
  })

  it('stops at 30 seconds and says so', async () => {
    vi.useFakeTimers()
    try {
      const view = await mount({ voice: fakeVoice().voice })
      await view.click('Record message')
      await act(async () => vi.advanceTimersByTimeAsync(30_000))
      await vi.waitFor(() => expect(view.status()).toContain('Reached the 30-second limit.'))
      expect(view.textarea.value).toBe('Nobody was home.')
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows a timer while recording', async () => {
    vi.useFakeTimers()
    try {
      const view = await mount({ voice: fakeVoice().voice })
      await view.click('Record message')
      await act(async () => vi.advanceTimersByTimeAsync(7200))
      expect(view.container.querySelector('.voice-timer').textContent).toBe('0:07 of 0:30')
    } finally {
      vi.useRealTimers()
    }
  })

  it('closing the form mid-recording releases the microphone', async () => {
    const f = fakeVoice()
    const view = await mount({ voice: f.voice })
    await view.click('Record message')
    await view.unmount()
    expect(f.handle.cancel).toHaveBeenCalledTimes(1)
    expect(f.transcriber.terminate).toHaveBeenCalledTimes(1)
  })

  it('keeps Record disabled while a delivery is being saved', async () => {
    const view = await mount({ busy: true, voice: fakeVoice().voice })
    expect(view.button('Record message').disabled).toBe(true)
    expect(view.button('Confirm not delivered').disabled).toBe(true)
  })
})
