import test from 'node:test'
import assert from 'node:assert/strict'
import { createSpeechService, selectVoice } from '../src/services/speech.js'

const english = { lang: 'en-IN', localService: true }
const telugu = { lang: 'te-IN', localService: true }
const hindi = { lang: 'hi-IN', localService: true }
const remote = { lang: 'en-IN', localService: false }
const first = { id: 1, text: 'Hello, **friend**!' }

function setup(voices = [english]) {
  const events = []
  const calls = []
  const listeners = new Set()
  const synth = {
    getVoices: () => voices,
    addEventListener(name, listener) {
      assert.equal(name, 'voiceschanged')
      listeners.add(listener)
    },
    removeEventListener(name, listener) { listeners.delete(listener) },
    speak(utterance) { calls.push(utterance) },
    cancel() { calls.push('cancel') },
  }
  class Utterance {
    constructor(text) { this.text = text }
  }
  const player = createSpeechService({ speechSynthesis: synth, SpeechSynthesisUtterance: Utterance },
    state => events.push(state))
  return { player, events, calls, listeners, synth }
}

test('prefers a matching local voice without changing the response language', () => {
  const us = { lang: 'en-US', localService: true, default: true }
  assert.equal(selectVoice([us, english], 'en-IN', 'hi-IN'), english)
  assert.equal(selectVoice([remote, us, telugu], 'en-IN', 'te-IN'), us)
  assert.equal(selectVoice([english, telugu], 'te-IN', 'te-IN'), telugu)
  assert.equal(selectVoice([english, hindi], 'hi-IN', 'en-IN'), hindi)
  assert.equal(selectVoice([remote, telugu], 'en-IN', 'te-IN'), undefined)
})

test('silent until requested, speaks plain text only after start, completes and replays', async () => {
  const { player, events, calls } = setup()
  assert.equal(calls.length, 0)
  const result = player.speak(first)
  assert.equal(calls[0].text, 'Hello, friend!')
  assert.equal(calls[0].rate, 0.95)
  assert.equal(events.at(-1).status, 'starting')
  calls[0].onstart()
  assert.deepEqual(events.at(-1), { status: 'speaking', id: 1 })
  calls[0].onend()
  assert.equal(await result, 'completed')
  assert.equal(events.at(-1).status, 'idle')
  const replay = player.speak(first)
  calls[1].onstart()
  player.stop()
  assert.equal(await replay, 'cancelled')
  assert.equal(calls.at(-1), 'cancel')
  assert.equal(events.at(-1).status, 'idle')
})

test('rapid replacements cancel first and ignore stale callbacks', async () => {
  const { player, calls, events } = setup()
  const pending = player.speak(first)
  calls[0].onstart()
  const second = player.speak({ id: 2, text: 'Next' })
  assert.equal(calls[1], 'cancel')
  assert.equal(await pending, 'cancelled')
  calls[2].onstart()
  calls[0].onend()
  calls[0].onerror({ error: 'interrupted' })
  assert.deepEqual(events.at(-1), { id: 2, status: 'speaking' })
  player.dispose()
  assert.equal(await second, 'cancelled')
  assert.equal(calls.at(-1), 'cancel')
})

test('late voices start once and cleanup prevents late playback', async () => {
  const voices = []
  const { player, calls, listeners } = setup(voices)
  const pending = player.speak(first)
  assert.equal(calls.length, 0)
  voices.push(english)
  listeners.forEach(listener => { listener(); listener() })
  assert.equal(calls.length, 1)
  calls[0].onend()
  assert.equal(await pending, 'completed')
  voices.length = 0
  const waiting = player.speak(first)
  player.dispose()
  assert.equal(await waiting, 'cancelled')
  assert.equal(listeners.size, 0)
  assert.equal(calls.length, 1)
})

test('unsupported devices, remote-only voices and structured data never trigger speech', async () => {
  const unsupported = createSpeechService({}, () => {})
  assert.equal(unsupported.supported, false)
  assert.equal(await unsupported.speak(first), 'unavailable')
  const { player, calls, events } = setup([remote, hindi])
  assert.equal(await player.speak(first), 'unavailable')
  assert.match(events.at(-1).error, /local voice/)
  assert.equal(calls.length, 0)
  const local = setup()
  for (const text of [{ id: 4 }, '{"id":4}', '[1,2]']) {
    assert.equal(await local.player.speak({ id: 1, text }), 'unavailable')
  }
  assert.equal(local.calls.length, 0)
})

test('failures and unexpected interruptions return accessible error state', async () => {
  const { player, events, calls, synth } = setup()
  const failed = player.speak(first)
  calls[0].onerror({ error: 'synthesis-failed' })
  assert.equal(await failed, 'error')
  assert.equal(events.some(event => event.status === 'speaking'), false)
  const interrupted = player.speak(first)
  calls[1].onstart()
  calls[1].onerror({ error: 'interrupted' })
  assert.equal(await interrupted, 'interrupted')
  assert.equal(events.at(-1).status, 'error')
  synth.speak = () => { throw Error('Unavailable') }
  assert.equal(await player.speak(first), 'error')
  assert.equal(events.at(-1).status, 'error')
})

test('a failed cancellation does not queue another response', async () => {
  const { player, calls, synth, events } = setup()
  const pending = player.speak(first)
  calls[0].onstart()
  synth.cancel = () => { throw Error('Could not stop') }
  assert.equal(await player.speak({ id: 2, text: 'Next' }), 'error')
  assert.equal(await pending, 'error')
  assert.equal(calls.length, 1)
  assert.equal(events.at(-1).status, 'error')
})
