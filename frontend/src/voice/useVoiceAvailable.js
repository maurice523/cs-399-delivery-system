import { useEffect, useState } from 'react'
import config from '../../voice-model.json'
import { checkVoiceAvailable } from './availability.js'

const defaultCheck = () => checkVoiceAvailable({ config })

/** null while checking, then true or false. `check` is for tests and must keep the same identity between renders. */
export function useVoiceAvailable(check = defaultCheck) {
  const [available, setAvailable] = useState(null)
  useEffect(() => {
    let current = true
    check().then((answer) => {
      if (current) setAvailable(answer)
    })
    return () => {
      current = false
    }
  }, [check])
  return available
}
