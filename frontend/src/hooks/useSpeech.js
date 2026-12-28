import { useEffect, useRef, useState } from 'react'
import { createPlayer } from '../services/voiceChannel'

export default function useSpeech(selectedLocale) {
  const service = useRef(null)
  const [playback, setPlayback] = useState({ status: 'idle' })

  useEffect(() => {
    const player = createPlayer(window, setPlayback, selectedLocale)
    service.current = player
    window.addEventListener('pagehide', player.stop)
    return () => {
      window.removeEventListener('pagehide', player.stop)
      player.stop()
      service.current = null
    }
  }, [selectedLocale])

  function speak(id, text) {
    return service.current?.speak(id, text)
  }

  return { playback, speak, stop: () => service.current?.stop() }
}
