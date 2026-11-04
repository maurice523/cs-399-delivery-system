import { describe, expect, it, vi } from 'vitest'
import { startMicrophone } from './recorder.js'

function fakeEnvironment({ supported = ['audio/webm;codecs=opus'], failOnStart = false } = {}) {
  const track = { stop: vi.fn() }
  const stream = { getTracks: () => [track] }
  const mediaDevices = { getUserMedia: vi.fn(async () => stream) }
  const made = []

  class FakeRecorder {
    static isTypeSupported = (type) => supported.includes(type)
    constructor(givenStream, options) {
      this.stream = givenStream
      this.options = options
      this.state = 'inactive'
      this.mimeType = options?.mimeType ?? 'audio/webm'
      made.push(this)
    }
    start() {
      if (failOnStart) throw new Error('recorder cannot start')
      this.state = 'recording'
    }
    stop() {
      this.state = 'inactive'
      this.ondataavailable?.({ data: new Blob(['abc']) })
      this.ondataavailable?.({ data: new Blob([]) }) // browsers send empty chunks too
      this.ondataavailable?.({ data: new Blob(['def']) })
      this.onstop?.()
    }
  }
  return { mediaDevices, Recorder: FakeRecorder, track, made }
}

describe('startMicrophone', () => {
  it('asks for audio and records in the first format the browser supports', async () => {
    const env = fakeEnvironment()
    await startMicrophone(env)
    expect(env.mediaDevices.getUserMedia).toHaveBeenCalledWith({ audio: true })
    expect(env.made[0].options).toEqual({ mimeType: 'audio/webm;codecs=opus' })
    expect(env.made[0].state).toBe('recording')
  })

  it('lets the browser choose when none of the listed formats is supported', async () => {
    const env = fakeEnvironment({ supported: [] })
    await startMicrophone(env)
    expect(env.made[0].options).toBeUndefined()
  })

  it('stop() gives back the recorded audio, without empty chunks, and releases the microphone', async () => {
    const env = fakeEnvironment()
    const recording = await startMicrophone(env)
    const blob = await recording.stop()
    expect(await blob.text()).toBe('abcdef')
    expect(blob.type).toBe('audio/webm;codecs=opus')
    expect(env.track.stop).toHaveBeenCalledTimes(1)
  })

  it('stop() on a recorder that already ended still resolves', async () => {
    const env = fakeEnvironment()
    const recording = await startMicrophone(env)
    env.made[0].state = 'inactive'
    await expect(recording.stop()).resolves.toBeInstanceOf(Blob)
    expect(env.track.stop).toHaveBeenCalled()
  })

  it('cancel() releases the microphone and never delivers audio', async () => {
    const env = fakeEnvironment()
    const recording = await startMicrophone(env)
    recording.cancel()
    expect(env.made[0].state).toBe('inactive')
    expect(env.track.stop).toHaveBeenCalledTimes(1)
    expect(env.made[0].onstop).toBeNull()
    expect(env.made[0].ondataavailable).toBeNull()
  })

  it('passes on the browser error when permission is refused', async () => {
    const env = fakeEnvironment()
    env.mediaDevices.getUserMedia.mockRejectedValue(Object.assign(new Error('denied'), { name: 'NotAllowedError' }))
    await expect(startMicrophone(env)).rejects.toMatchObject({ name: 'NotAllowedError' })
    expect(env.made).toHaveLength(0)
  })

  it('turns the microphone back off if the recorder cannot start', async () => {
    const env = fakeEnvironment({ failOnStart: true })
    await expect(startMicrophone(env)).rejects.toThrow('recorder cannot start')
    expect(env.track.stop).toHaveBeenCalledTimes(1)
  })

  it('rejects when the recorder reports an error, and releases the microphone', async () => {
    const env = fakeEnvironment()
    const recording = await startMicrophone(env)
    env.made[0].stop = function () {
      this.onerror?.({ error: new Error('disk full') })
    }
    await expect(recording.stop()).rejects.toThrow('disk full')
    expect(env.track.stop).toHaveBeenCalled()
  })
})
