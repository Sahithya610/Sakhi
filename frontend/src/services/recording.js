import { maxBytes, audioFormats } from './sarvam.js'

export const cutoff = 29000
export function recordingFormat(Recorder) {
  return ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4;codecs=mp4a.40.2', 'audio/mp4']
    .find(type => Recorder?.isTypeSupported?.(type))
}

function meter(browser, stream, level) {
  if (!browser.AudioContext || browser.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
  let context, frame
  function close() {
    browser.cancelAnimationFrame(frame)
    context?.close().catch(() => {})
  }
  try {
    context = new browser.AudioContext()
    const analyser = context.createAnalyser()
    context.createMediaStreamSource(stream).connect(analyser)
    const data = new Uint8Array(analyser.fftSize)
    function sample() {
      analyser.getByteTimeDomainData(data)
      let peak = 0
      for (const value of data) peak = Math.max(peak, Math.abs(value - 128))
      level(Math.min(1, peak / 64))
      frame = browser.requestAnimationFrame(sample)
    }
    sample()
    return close
  } catch {
    close() // Recording still works when analysis is unavailable.
  }
}

export function capture(browser, { signal, listening, level, done, fail }) {
  let recorder, stream, timer, closeMeter, started
  let ended = false
  let stopping = false
  const chunks = []

  function release() {
    clearTimeout(timer)
    closeMeter?.()
    closeMeter = null
    stream?.getTracks().forEach(track => track.stop())
    stream = null
  }
  function finish(message) {
    if (ended) return
    ended = true
    signal.removeEventListener('abort', cancel)
    if (recorder?.state === 'recording') {
      try { recorder.stop() } catch { /* Tracks are released below. */ }
    }
    release()
    chunks.length = 0
    if (message) fail(message)
  }
  function cancel() { finish() }
  function stop() {
    if (ended || stopping || !recorder) return
    stopping = true
    try {
      recorder.stop()
      release()
      if (Date.now() - started > 30000) finish('Recording exceeded 30 seconds. Please record a shorter clip.')
    } catch { finish('Recording stopped unexpectedly. Please try again.') }
  }
  async function start() {
    try {
      const type = recordingFormat(browser.MediaRecorder)
      if (!type || !browser.navigator.mediaDevices?.getUserMedia) {
        return finish('Recording is unsupported here. Use a secure browser or type instead.')
      }
      stream = await browser.navigator.mediaDevices.getUserMedia({
        audio: { channelCount: { ideal: 1 }, sampleRate: { ideal: 16000 } },
      })
      if (ended) return release()
      recorder = new browser.MediaRecorder(stream, { mimeType: type })
      recorder.ondataavailable = event => { if (!ended && event.data.size) chunks.push(event.data) }
      recorder.onerror = () => finish('Microphone interrupted. Please try again.')
      recorder.onstop = () => {
        if (ended) return
        if (!stopping) return finish('Recording interrupted. Please record again.')
        const blob = new Blob(chunks, { type: chunks[0]?.type || recorder.mimeType })
        if (!blob.size) return finish('No audio captured. Please try again.')
        if (blob.size > maxBytes) return finish('Recording exceeds 5 MiB. Please record a shorter clip.')
        if (!audioFormats[blob.type.split(';')[0]]) return finish('Unsupported audio format. Please type instead.')
        finish()
        done(blob)
      }
      started = Date.now()
      recorder.start()
      timer = setTimeout(stop, cutoff)
      listening()
      closeMeter = meter(browser, stream, level)
    } catch (error) {
      finish(error.name === 'NotAllowedError'
        ? 'Microphone permission denied. Allow microphone access in browser settings or type instead.'
        : 'Microphone unavailable. Check your device or type instead.')
    }
  }
  if (!signal.aborted) {
    signal.addEventListener('abort', cancel, { once: true })
    start()
  }
  return stop
}
