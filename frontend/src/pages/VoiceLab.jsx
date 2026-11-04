// Development only (see App.jsx). Runs the same clips through several speech models on this
// device and compares speed and accuracy. Nothing here is uploaded anywhere.
import { useEffect, useRef, useState } from 'react'
import config from '../../voice-model.json'
import { decodeToMono16k } from '../voice/audio.js'
import { modelFilesPresent } from '../voice/availability.js'
import { CANDIDATES, parseManifest, resultsToMarkdown, runBakeOff } from '../voice/lab.js'
import { startMicrophone } from '../voice/recorder.js'
import { createWorkerClient } from '../voice/workerClient.js'

const label = (id) => CANDIDATES.find((c) => c.id === id)?.label ?? id
const seconds = (ms) => `${(ms / 1000).toFixed(2)} s`
const percent = (value) => (value === null ? 'n/a' : `${Math.round(value * 100)}%`)

export default function VoiceLab() {
  const [downloaded, setDownloaded] = useState({})
  const [chosen, setChosen] = useState(new Set())
  const [clips, setClips] = useState([])
  const [message, setMessage] = useState(null)
  const [progress, setProgress] = useState(null)
  const [results, setResults] = useState(null)
  const [microphone, setMicrophone] = useState(null)
  const nextId = useRef(1)

  useEffect(() => {
    let current = true
    Promise.all(
      CANDIDATES.map(async (c) => [c.id, await modelFilesPresent({ modelsPath: config.modelsPath, modelId: c.id })]),
    ).then((pairs) => {
      if (!current) return
      setDownloaded(Object.fromEntries(pairs))
      setChosen(new Set(pairs.filter(([, present]) => present).map(([id]) => id)))
    })
    return () => {
      current = false
    }
  }, [])

  const addClip = (file, entry) =>
    setClips((existing) => [
      ...existing,
      { id: nextId.current++, name: file.name, file, url: URL.createObjectURL(file), expected: entry?.text ?? '', condition: entry?.condition ?? null },
    ])

  async function addFiles(fileList) {
    const files = [...fileList]
    const manifestFile = files.find((file) => file.name === 'manifest.json')
    let manifest = new Map()
    if (manifestFile) {
      try {
        manifest = parseManifest(await manifestFile.text())
      } catch (error) {
        setMessage(error.message)
        return
      }
    }
    setMessage(null)
    for (const file of files) if (file !== manifestFile) addClip(file, manifest.get(file.name))
  }

  async function toggleRecording() {
    if (microphone) {
      const blob = await microphone.stop()
      setMicrophone(null)
      addClip(new File([blob], `recording-${nextId.current}.${blob.type.includes('mp4') ? 'm4a' : 'webm'}`, { type: blob.type }))
      return
    }
    try {
      setMicrophone(await startMicrophone())
    } catch (error) {
      setMessage(`Could not use the microphone (${error.name}).`)
    }
  }

  async function run() {
    setResults(null)
    setMessage(null)
    const modelIds = CANDIDATES.map((c) => c.id).filter((id) => chosen.has(id) && downloaded[id])
    try {
      setResults(
        await runBakeOff({
          modelIds,
          clips: clips.map((c) => ({ id: c.id, name: c.name, expected: c.expected, condition: c.condition, arrayBuffer: () => c.file.arrayBuffer() })),
          decode: decodeToMono16k,
          createClient: () => createWorkerClient(),
          onProgress: setProgress,
        }),
      )
    } catch (error) {
      setMessage(error.message)
    } finally {
      setProgress(null)
    }
  }

  const running = progress !== null
  const selectedCount = CANDIDATES.filter((c) => chosen.has(c.id) && downloaded[c.id]).length

  return (
    <main className="page lab">
      <h1>Voice lab</h1>
      <p className="muted">
        Development only. Runs clips through speech models on this device (nothing is uploaded). Add a <code>manifest.json</code> next to
        your clips, as a list of <code>{'{ "file": "a.wav", "text": "what was said", "condition": "car" }'}</code>, to score accuracy.
      </p>

      <section className="section">
        <h2>Models</h2>
        <ul className="lab-list">
          {CANDIDATES.map((c) => (
            <li key={c.id}>
              <label>
                <input
                  type="checkbox"
                  checked={chosen.has(c.id) && Boolean(downloaded[c.id])}
                  disabled={!downloaded[c.id]}
                  onChange={(event) =>
                    setChosen((current) => {
                      const next = new Set(current)
                      if (event.target.checked) next.add(c.id)
                      else next.delete(c.id)
                      return next
                    })
                  }
                />{' '}
                {c.label}
              </label>
              {downloaded[c.id] === false && <span className="muted"> not downloaded: run <code>npm run fetch-model -- --model {c.id}</code></span>}
            </li>
          ))}
        </ul>
      </section>

      <section className="section">
        <h2>
          Clips <span className="count">{clips.length}</span>
        </h2>
        <div className="lab-row">
          <label className="btn btn-quiet">
            Add audio files
            <input type="file" multiple accept="audio/*,.json,.wav,.webm,.m4a,.mp3" onChange={(event) => addFiles(event.target.files)} hidden />
          </label>
          <button type="button" className="btn btn-quiet" onClick={toggleRecording}>
            {microphone ? 'Stop recording' : 'Record a clip'}
          </button>
        </div>
        <ul className="lab-clips">
          {clips.map((clip) => (
            <li key={clip.id}>
              <strong>{clip.name}</strong>
              {clip.condition && <span className="muted"> ({clip.condition})</span>}
              <audio controls src={clip.url} />
              <input
                aria-label={`What was said in ${clip.name}`}
                placeholder="What was said (optional, scores accuracy)"
                value={clip.expected}
                onChange={(event) => setClips((all) => all.map((c) => (c.id === clip.id ? { ...c, expected: event.target.value } : c)))}
              />
              <button type="button" className="btn btn-quiet" onClick={() => setClips((all) => all.filter((c) => c.id !== clip.id))}>
                Remove
              </button>
            </li>
          ))}
        </ul>
      </section>

      <div className="lab-row">
        <button type="button" className="btn btn-primary btn-big" disabled={running || !clips.length || !selectedCount || Boolean(microphone)} onClick={run}>
          Run {selectedCount} {selectedCount === 1 ? 'model' : 'models'} on {clips.length} {clips.length === 1 ? 'clip' : 'clips'}
        </button>
        <p role="status">
          {running && (progress.step === 'loading' ? `Loading ${label(progress.modelId)}…` : `${label(progress.modelId)}: clip ${progress.done + 1} of ${progress.total}`)}
        </p>
      </div>
      {message && <p className="banner" data-kind="error" role="alert">{message}</p>}

      {results && (
        <section className="section">
          <h2>Results</h2>
          <div className="lab-scroll">
            <table className="lab-table" aria-label="Summary">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Load</th>
                  <th>Per clip</th>
                  <th>Real-time factor</th>
                  <th>Word error rate</th>
                </tr>
              </thead>
              <tbody>
                {results.map((r) =>
                  r.error ? (
                    <tr key={r.modelId}>
                      <td>{label(r.modelId)}</td>
                      <td colSpan={4}>failed: {r.error}</td>
                    </tr>
                  ) : (
                    <tr key={r.modelId}>
                      <td>{label(r.modelId)}</td>
                      <td>{seconds(r.loadMs)}</td>
                      <td>{seconds(r.meanMs)}</td>
                      <td>{r.meanRealTimeFactor.toFixed(2)}</td>
                      <td>{percent(r.meanWer)}</td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          </div>

          <h3>Clip by clip</h3>
          <div className="lab-scroll">
            <table className="lab-table" aria-label="Clip by clip">
              <thead>
                <tr>
                  <th>Clip</th>
                  {results.filter((r) => !r.error).map((r) => (
                    <th key={r.modelId}>{label(r.modelId)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {clips.map((clip, index) => (
                  <tr key={clip.id}>
                    <td>
                      <strong>{clip.name}</strong>
                      {clip.expected && <div className="muted">said: {clip.expected}</div>}
                    </td>
                    {results.filter((r) => !r.error).map((r) => {
                      const run = r.runs[index]
                      return (
                        <td key={r.modelId}>
                          {run.heard || <em>nothing</em>}
                          <div className="muted">
                            {seconds(run.ms)}
                            {run.wer !== null && `, ${percent(run.wer)} wrong`}
                          </div>
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <label htmlFor="lab-markdown">Summary as a table for the plan</label>
          <textarea id="lab-markdown" readOnly rows={Math.min(10, results.length + 3)} value={resultsToMarkdown(results)} />
        </section>
      )}
    </main>
  )
}
