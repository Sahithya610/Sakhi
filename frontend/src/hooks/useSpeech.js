import { useEffect, useRef, useState } from 'react'
import { createSpeechService } from '../services/speech'

export default function useSpeech(selectedLocale) {
  const service = useRef(null)
  const [playback, setPlayback] = useState({ status: 'idle' })

  useEffect(() => {
    const player = createSpeechService(window, setPlayback)
    service.current = player
    window.addEventListener('pagehide', player.stop)
    return () => {
      window.removeEventListener('pagehide', player.stop)
      player.dispose()
      service.current = null
    }
  }, [])

  function speak(id, text, responseLocale = 'en-IN') {
    return service.current?.speak({ id, text, selectedLocale, responseLocale })
  }

  return { playback, speak, stop: () => service.current?.stop() }
}
