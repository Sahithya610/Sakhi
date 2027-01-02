import { useEffect, useState } from 'react'
import VoiceInput from '../features/voice/VoiceInput'
import Button from '../components/ui/Button'
import MessageBubble from '../components/ui/MessageBubble'
import TypingReply from '../components/ui/TypingReply'

const sample = 'I made a fresh batch of mango pickle today.'

function simulator(problem) {
  return {
    capture(_, { signal, listening, level, done, fail }) {
      let animation, cutoff
      const permission = setTimeout(() => {
        if (problem === 'permission') return fail('Simulated microphone permission denied. Try typing instead.')
        listening()
        animation = setInterval(() => level(Math.random()), 130)
        cutoff = setTimeout(stop, 29000)
      }, 500)
      function clean() {
        clearTimeout(permission)
        clearInterval(animation)
        clearTimeout(cutoff)
      }
      function stop() {
        clean()
        done()
      }
      signal.addEventListener('abort', clean, { once: true })
      return stop
    },
    transcribe(_, signal) {
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => {
          if (problem === 'provider') reject({ status: 503 })
          else resolve({ transcript: sample, language_code: 'en-IN' })
        }, 1300)
        signal.addEventListener('abort', () => {
          clearTimeout(timer)
          reject(signal.reason)
        }, { once: true })
      })
    },
  }
}

function Demo() {
  const [problem, setProblem] = useState('')
  const [stage, setStage] = useState('ready')
  const [text, setText] = useState('')
  const [voice, setVoice] = useState(true)
  useEffect(() => {
    const next = { processing: 'starting', starting: 'speaking', speaking: 'ready' }[stage]
    if (!next) return
    const timer = setTimeout(() => setStage(next), stage === 'speaking' ? 6000 : 1200)
    return () => clearTimeout(timer)
  }, [stage])
  return <>
    <label className="flex flex-wrap items-center gap-2">Simulation
      <select className="min-h-12 rounded-xl bg-white px-3" value={problem} onChange={e => {
        setProblem(e.target.value)
        setStage('ready')
      }}>
        <option value="">Normal</option>
        <option value="permission">Permission denied</option>
        <option value="provider">Provider unavailable</option>
      </select>
    </label>
    {voice ? <>
      {text && <MessageBubble role="user" text={text} />}
      {stage === 'processing' && <TypingReply text="" log={{ current: null }} />}
      {['starting', 'speaking'].includes(stage) && <MessageBubble role="assistant" text="How many jars did you make?" />}
      <VoiceInput key={problem} simulation={simulator(problem)} locale="en-IN"
        playback={stage} processing={stage === 'processing'} stopPlayback={() => setStage('ready')}
        submitLabel="Send reviewed message" onUse={value => { setText(value); setStage('processing') }}
        onExit={action => { setStage(action); setVoice(false) }} />
    </> : <>
      {stage === 'end' && <p role="status">Voice ended.</p>}
      <textarea aria-label="Type a message" className="rounded-xl bg-white p-4" value={text} onChange={e => setText(e.target.value)} />
      <Button onClick={() => { setStage('ready'); setVoice(true) }}>Open voice</Button>
    </>}
  </>
}

export default function VoicePreview() {
  const [version, reset] = useState(0)
  return <main className="mx-auto grid max-w-2xl gap-4 p-4 sm:p-8">
    <h1 className="text-2xl">Sakhi · Voice preview</h1>
    <div className="rounded-panel bg-highlight p-4">
      Simulated microphone, levels, transcript and playback. No audio, Sarvam Aarti voice or business writes.
      <button className="block min-h-12 cursor-pointer font-bold text-action" onClick={() => reset(version + 1)}>Reset preview</button>
    </div>
    <Demo key={version} />
  </main>
}
