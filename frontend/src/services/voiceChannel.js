import { translate } from '../i18n/translate.js'
import { playbackWarning, synthesize, voiceError } from './sarvam.js'

// Capture, transcription and playback share one owner. Replacing it cancels
// the previous operation synchronously, even while permission is pending.
let owner
export function takeChannel() {
  owner?.abort()
  owner = new AbortController()
  return owner
}

export function createPlayer(browser, change, locale, load = synthesize) {
  let current
  function stop() { current?.abort() }

  async function speak(id, text, { session = false } = {}) {
    if (current?.id === id) return
    const warning = playbackWarning(text, locale)
    if (warning) {
      stop()
      change({ status: 'error', id, error: warning })
      return
    }
    if (!session && !browser.confirm(translate(locale, 'Send this visible response to Sarvam for voice playback? It may contain business information.'))) return
    const job = takeChannel()
    current = job
    job.id = id
    let audio, url, completed = false
    job.signal.addEventListener('abort', () => {
      current = null
      if (audio) {
        audio.onended = audio.onerror = audio.onplaying = null
        audio.pause()
        audio.removeAttribute('src')
        audio.load()
      }
      if (url) browser.URL.revokeObjectURL(url)
      change(completed ? { status: 'idle', completedId: id } : { status: 'idle' })
    }, { once: true })

    function fail(error) {
      if (job.signal.aborted) return
      stop()
      change({ status: 'error', id, error: error.name === 'NotAllowedError'
        ? 'Playback blocked. Allow audio and tap Listen again.' : voiceError(error) })
    }
    change({ status: 'starting', id })
    try {
      const blob = await load(text, locale, job.signal)
      if (job.signal.aborted) return
      audio = new browser.Audio()
      url = browser.URL.createObjectURL(blob)
      audio.onplaying = () => {
        if (!job.signal.aborted) change({ status: 'speaking', id })
      }
      audio.onended = () => {
        if (job.signal.aborted) return
        completed = true
        job.abort()
      }
      audio.onerror = fail
      audio.src = url
      await audio.play()
    } catch (error) { fail(error) }
  }
  return { speak, stop }
}
