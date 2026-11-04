// Web Worker: loads the speech model from local files and transcribes, one job at a time.
// Everything it needs is downloaded by `npm run fetch-model`; nothing is fetched from the internet.
import { env, pipeline } from '@huggingface/transformers'
import config from '../../voice-model.json'
import { wasmPathsFrom } from './config.js'
import { createTranscriber } from './transcriber.js'

env.allowRemoteModels = false
env.allowLocalModels = true
env.localModelPath = config.modelsPath
// The library's default loads its WebAssembly runtime from a CDN, which would break offline use.
env.backends.onnx.wasm.wasmPaths = wasmPathsFrom(config)

const transcriber = createTranscriber({
  loadPipeline: (modelId = config.modelId) => pipeline('automatic-speech-recognition', modelId, { dtype: config.dtype, device: config.device }),
})

self.onmessage = async ({ data }) => {
  self.postMessage(await transcriber.handle(data))
}
