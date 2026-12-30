import { useCallback, useEffect, useRef, useState } from 'react'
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

  function speak(id, text, options) {
    return service.current?.speak(id, text, options)
  }

  const stop = useCallback(() => {
    service.current?.stop()
    setPlayback(previous => previous.status === 'error' ? { status: 'idle' } : previous)
  }, [])
  return { playback, speak, stop }
}
