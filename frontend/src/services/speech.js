const defaults = { rate: 0.95, pitch: 1, volume: 1 }
const unavailable = "Voice playback isn't available right now. You can still read Sakhi's response."

function language(locale) {
  return locale.toLowerCase().split(/[-_]/)[0]
}

export function selectVoice(voices, responseLocale, selectedLocale) {
  const target = language(responseLocale)
  const preferred = language(selectedLocale) === target ? selectedLocale : responseLocale
  const local = voices.filter(voice => voice.localService === true && language(voice.lang) === target)
  const exact = local.filter(voice => voice.lang.replace('_', '-').toLowerCase() === preferred.toLowerCase())
  const candidates = exact.length ? exact : local
  return candidates.find(voice => voice.default) ?? candidates[0]
}

// Accept only visible response text, never a message object or serialized transaction.
function spokenText(text) {
  if (typeof text !== 'string') return ''
  const plain = text.replace(/\x60{3}[\s\S]*?\x60{3}/g, '')
    .replace(/!?\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/^[#> -]+\s/gm, '')
    .replace(/[*_\x60~]/g, '').trim()
  return plain.startsWith('[') || plain.includes('{') ? '' : plain
}

export function createSpeechService(browser, onChange, settings = {}) {
  const synth = browser?.speechSynthesis
  const Utterance = browser?.SpeechSynthesisUtterance
  const supported = Boolean(synth?.getVoices && synth.speak && synth.cancel && Utterance)
  let current = null
  let disposed = false

  // Ignore callbacks from a previously stopped or replaced utterance.
  function finish(request, outcome, error = '', cancel = false) {
    if (request !== current) return
    current = null
    clearTimeout(request.timer)
    if (cancel && request.utterance) {
      try {
        synth.cancel()
      } catch {
        outcome = 'error'
        error = unavailable
      }
    }
    if (!disposed) onChange(error ? { id: request.id, status: 'error', error } : { status: 'idle' })
    request.resolve(outcome)
    return outcome
  }

  function stop() {
    if (current) return finish(current, 'cancelled', '', true)
    if (!disposed) onChange({ status: 'idle' })
  }

  function startWhenReady() {
    const request = current
    if (!request || request.utterance) return
    try {
      const voices = synth.getVoices()
      // Some browsers publish their voice list after the initial page load.
      if (!voices.length) return
      const voice = selectVoice(voices, request.responseLocale, request.selectedLocale)
      if (!voice) {
        finish(request, 'unavailable', 'No compatible local voice is available for this response. You can still read it here.')
        return
      }
      clearTimeout(request.timer)
      const utterance = new Utterance(request.text)
      request.utterance = utterance
      Object.assign(utterance, defaults, settings, { voice, lang: voice.lang })
      utterance.onstart = () => {
        if (current !== request) return
        clearTimeout(request.timer)
        onChange({ id: request.id, status: 'speaking' })
      }
      utterance.onend = () => finish(request, 'completed')
      utterance.onerror = event => {
        const interrupted = ['interrupted', 'canceled'].includes(event.error)
        finish(request, interrupted ? 'interrupted' : 'error',
          interrupted ? 'Playback was interrupted. You can listen again.' : unavailable)
      }
      request.timer = setTimeout(() => finish(request, 'error', unavailable, true), 5000)
      synth.speak(utterance)
    } catch {
      finish(request, 'error', unavailable)
    }
  }

  function speak({ id, text, responseLocale = 'en-IN', selectedLocale = responseLocale }) {
    if (disposed) return Promise.resolve('cancelled')
    if (current && stop() === 'error') return Promise.resolve('error')
    return new Promise(resolve => {
      const request = { id, text: spokenText(text), responseLocale, selectedLocale, resolve }
      current = request
      if (!supported || !request.text) {
        finish(request, 'unavailable', unavailable)
        return
      }
      onChange({ id, status: 'starting' })
      request.timer = setTimeout(() => finish(request, 'unavailable', 'No local voice is ready. Please try again in a moment.'), 2500)
      startWhenReady()
    })
  }

  if (supported) synth.addEventListener?.('voiceschanged', startWhenReady)
  function dispose() {
    disposed = true
    if (supported) synth.removeEventListener?.('voiceschanged', startWhenReady)
    stop()
  }
  return { speak, stop, dispose, supported }
}
