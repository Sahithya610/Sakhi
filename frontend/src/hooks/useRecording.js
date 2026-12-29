import { translate } from '../i18n/translate'
import { useCallback, useEffect, useRef, useState } from 'react'
import { capture } from '../services/recording'
import { transcribe, voiceError } from '../services/sarvam'
import { takeChannel } from '../services/voiceChannel'

export default function useRecording(locale, simulation) {
  const [state, set] = useState({ mode: 'ready' })
  const job = useRef(null)
  const bars = useRef(null)

  const cancel = useCallback(() => job.current?.abort(), [])
  useEffect(() => {
    window.addEventListener('pagehide', cancel)
    return () => {
      window.removeEventListener('pagehide', cancel)
      cancel()
    }
  }, [cancel])

  function start() {
    if (job.current || locale?.startsWith('hi')) return
    if (!simulation && !window.confirm(translate(locale, 'Record up to 29 seconds and send the audio to Sarvam when you stop or time runs out? Audio may contain private business details. Cancel with End voice before upload.'))) return
    listenAfterConsent()
  }
  function listenAfterConsent(answerFor) {
    if (job.current || locale?.startsWith('hi') || document.hidden) return
    const task = takeChannel()
    // A failed replacement must not destroy the founder's edits.
    const previous = state.mode === 'review' ? state : state.previous
    job.current = task
    const signal = task.signal
    let timer
    signal.addEventListener('abort', () => {
      clearInterval(timer)
      job.current = null
      set(previous ?? { mode: 'ready' })
    }, { once: true })
    function finish(next) {
      if (signal.aborted) return
      task.abort()
      set(next)
    }
    set({ mode: 'requesting' })
    task.stop = (simulation?.capture ?? capture)(window, {
      signal,
      listening() {
        if (signal.aborted) return
        const began = Date.now()
        function tick() {
          set({ mode: 'listening', seconds: Math.floor((Date.now() - began) / 1000) })
        }
        tick()
        timer = setInterval(tick, 1000)
      },
      level(value) { bars.current?.style.setProperty('--level', String(value)) },
      fail(error) { finish({ mode: 'error', error, previous }) },
      async done(blob) {
        if (signal.aborted || task.transcribing) return
        task.transcribing = true
        clearInterval(timer)
        set({ mode: 'transcribing' })
        try {
          const result = await (simulation?.transcribe ?? transcribe)(blob, signal)
          finish({ mode: 'review', text: result.transcript, language: result.language_code, clip: {}, answerFor })
        } catch (error) {
          finish({ mode: 'error', error: voiceError(error), previous })
        }
      },
    })
  }
  function reset(mode = 'ready') {
    cancel()
    set({ mode })
  }
  return { ...state, bars: node => { bars.current = node }, start, reset, stop: () => job.current?.stop?.(),
    cancel, listenAfterConsent, restore: () => set(state.previous),
    edit: text => set({ ...state, text }) }
}
