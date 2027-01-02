import assert from 'node:assert/strict'
import test from 'node:test'
import { createTurns, pausesVoice } from '../src/features/voice/turns.js'
import { createPlayer } from '../src/services/voiceChannel.js'

const failure = { id: 3, role: 'assistant', failed: true, utteranceId: 'saved',
  text: 'I could not understand that message.' }

const first = { id: 1, role: 'assistant', text: 'What happened?' }
const reply = { id: 3, role: 'assistant', text: 'What else happened?' }
const idle = { status: 'idle' }
const done = { status: 'idle', completedId: reply.id }
function session() {
  const turns = createTurns()
  const next = (changes = {}) => turns.next({
    message: reply, mode: 'ready', visible: true, playback: idle, ...changes,
  })
  return { turns, next }
}

test('only explicit sessions send once per clip, preserving language and repeated spoken words', () => {
  const { turns } = session()
  const sent = []
  const submit = (...args) => { sent.push(args); return true }
  const recording = { clip: {}, text: 'Five jars', language: 'en-IN' }
  assert.equal(turns.submitTranscript(recording, submit), false)
  turns.begin()
  assert.equal(turns.submitTranscript(recording, submit), false)
  const next = { ...recording, clip: {} }
  assert.equal(turns.submitTranscript(next, submit), true)
  assert.equal(turns.submitTranscript({ ...next }, submit), false)
  assert.equal(turns.submitTranscript({ ...next, clip: {} }, submit), true)
  assert.deepEqual(sent, [['Five jars', 'en-IN'], ['Five jars', 'en-IN']])
})

test('empty, blocked, oversized, cancelled and late clips never submit or replay', () => {
  const { turns, next } = session()
  const submit = () => assert.fail('unsafe submission')
  const clip = text => ({ clip: {}, text, language: 'en-IN' })
  turns.begin()
  for (const text of ['', '   ', 'a'.repeat(4001)]) turns.submitTranscript(clip(text), submit)
  const blocked = clip('not now')
  turns.submitTranscript(blocked, submit, true)
  turns.submitTranscript(blocked, submit)
  assert.equal(next(), 'speak')
  turns.submitTranscript(clip('during playback'), submit)
  turns.pause()
  turns.submitTranscript(clip('late'), submit)
  turns.begin()
  next({ mode: 'error' })
  turns.submitTranscript(clip('failed'), submit)
})

test('selecting another draft stops stale narration and never resumes the mic in review', () => {
  const { turns, next } = session()
  turns.begin(first)
  const review = { blocked: true, selectedReview: 'first-draft' }
  assert.equal(next(review), 'speak')
  assert.equal(next({ ...review, playback: done }), undefined)
  assert.equal(next(review), undefined)
  const second = { ...review, selectedReview: 'second-draft' }
  assert.equal(next(second), 'speak')
  assert.equal(next({ ...second, playback: { status: 'speaking', id: reply.id } }), undefined)
  assert.equal(next({ ...review, playback: { status: 'speaking', id: reply.id } }), 'stop')
  assert.equal(next(review), 'speak')
  assert.equal(next({ ...review, busy: true, playback: { status: 'starting', id: reply.id } }), 'stop')
  assert.equal(next({ ...review, message: { ...reply, id: 4 } }), 'speak')
  assert.equal(next({ ...review, message: { ...reply, id: 4 }, playback: { status: 'idle', completedId: 4 } }), undefined)
})

test('explicit session skips history and waits for completed turns', () => {
  const { turns, next } = session()
  assert.equal(next(), undefined)
  turns.begin(first)
  assert.equal(next({ message: first }), undefined)
  for (const mode of ['requesting', 'listening', 'transcribing', 'review']) {
    assert.equal(next({ mode }), undefined)
  }
  assert.equal(next({ busy: true }), undefined)
  assert.equal(next(), 'speak')
  for (const status of ['starting', 'speaking', 'speaking']) {
    assert.equal(next({ playback: { status, id: reply.id } }), undefined)
  }
  assert.equal(next({ playback: done }), 'listen')
  assert.equal(next({ playback: done }), undefined)
  assert.equal(next({ message: { ...reply, id: 5 } }), 'speak')
})

test('mute, errors, hidden page, supersession and cancellation disarm listening', () => {
  for (const changes of [{ mode: 'muted' }, { mode: 'error' }, { visible: false },
    { playback: { status: 'error' } }, { playback: { status: 'speaking', id: 7 } },
    { playback: idle }, { playback: { ...done, completedId: 1 } }]) {
    const { turns, next } = session()
    turns.begin(first)
    assert.equal(next(), 'speak')
    next(changes)
    assert.equal(next({ playback: done }), undefined)
    assert.equal(next({ message: { ...reply, id: 5 } }), undefined)
  }
})

test('saved extraction errors speak once only in an active session and never open the mic', () => {
  const { turns, next } = session()
  const message = failure
  assert.equal(next({ message }), undefined)
  turns.begin(first)
  assert.equal(next({ message, busy: true }), undefined)
  assert.equal(next({ message }), 'speak')
  assert.equal(next({ message, playback: { status: 'speaking', id: message.id } }), undefined)
  assert.equal(next({ message, playback: done }), undefined)
  assert.equal(next({ message: { ...message }, playback: done }), undefined)
  assert.equal(next({ message: { ...reply, id: 5 } }), 'speak')
})

test('retry during error playback releases audio and waits for the new reply', () => {
  const { turns, next } = session()
  turns.begin(first)
  assert.equal(next({ message: failure }), 'speak')
  const message = { ...reply, id: 'retry-1', utteranceId: failure.utteranceId }
  assert.equal(next({ message, busy: true, playback: { status: 'starting', id: failure.id } }), 'stop')
  assert.equal(next({ message, busy: true }), undefined)
  assert.equal(next({ message }), 'speak')
  assert.equal(next({ message, playback: { status: 'idle', completedId: message.id } }), 'listen')
})

test('mute, hidden page and end prevent automatic error playback', () => {
  for (const changes of [{ mode: 'muted' }, { visible: false }]) {
    const { turns, next } = session()
    turns.begin(first)
    assert.equal(next({ message: failure, ...changes }), 'pause')
    assert.equal(next({ message: failure }), undefined)
  }
  const { turns, next } = session()
  turns.begin(first)
  turns.pause()
  assert.equal(next({ message: failure }), undefined)
})

test('a lock during playback prevents listening even when released before completion', () => {
  const { turns, next } = session()
  turns.begin(first)
  assert.equal(next(), 'speak')
  assert.equal(next({ blocked: true, playback: { status: 'speaking', id: reply.id } }), undefined)
  assert.equal(next({ playback: done }), undefined)
  assert.equal(next({ message: { ...failure, id: 5, utteranceId: undefined } }), 'speak')
  assert.equal(next({ message: { ...failure, id: 5 }, playback: { status: 'idle', completedId: 5 } }), undefined)
})

test('a receipt supersedes pending review audio without ending voice consent', () => {
  const { turns, next } = session()
  turns.begin(first)
  assert.equal(next({ blocked: true }), 'speak')
  const receipt = { ...reply, id: 4, event: {}, text: 'This activity has been recorded.' }
  const state = { message: receipt, blocked: true }
  assert.equal(next({ ...state, busy: true, playback: { status: 'starting', id: 3 } }), 'stop')
  assert.equal(next({ ...state, busy: true }), undefined)
  assert.equal(next(state), 'speak')
  assert.equal(next({ ...state, playback: { status: 'idle', completedId: 4 } }), undefined)
})

test('ending or leaving ignores late completion and skips previous replies on re-entry', () => {
  const { turns, next } = session()
  turns.begin(first)
  assert.equal(next(), 'speak')
  turns.pause()
  assert.equal(next({ playback: done }), undefined)
  turns.begin(reply)
  assert.equal(next({ playback: done }), undefined)
})

test('financial decisions and unsupported questions never open the microphone', () => {
  for (const fields of [{ event: {} }, { closing: true }, { batch: { status: 'review_required' } },
    { batch: { proposals: [{}] } }, { batch: { drafts: [{}] } }]) {
    assert.equal(pausesVoice({ ...reply, ...fields }), true)
  }
  const { turns, next } = session()
  const message = { ...reply, question: { field: 'quantity' }, batch: { drafts: [{}] } }
  assert.equal(pausesVoice(message), true)
  turns.begin(first)
  assert.equal(next({ message }), 'speak')
  assert.equal(next({ message, playback: done }), undefined)
})

test('a supported question reopens listening once after its own audio finishes', () => {
  const { turns, next } = session()
  const draft = { id: 'd', status: 'pending', missing_fields: ['amount'] }
  const message = { ...reply, question: { field: 'amount', draft },
    batch: { status: 'clarification_required', drafts: [draft] } }
  turns.begin(first)
  assert.equal(pausesVoice(message), false)
  assert.equal(next({ message }), 'speak')
  assert.equal(next({ message, playback: { status: 'speaking', id: reply.id } }), undefined)
  assert.equal(next({ message, playback: done }), 'listen')
  assert.equal(next({ message, playback: done }), undefined)
  assert.equal(pausesVoice(message, true), true)
  assert.equal(pausesVoice({ ...message, batch: { ...message.batch, status: 'review_required' } }), true)
})

test('only natural playback completion releases audio and authorizes the next recording', async () => {
  let audio, playback
  const events = []
  const browser = { confirm: () => assert.fail('Already consented'), Audio: class {
    play() { audio = this; this.onplaying() }
    pause() { events.push('pause') }
    load() {}
    removeAttribute() {}
  }, URL: { createObjectURL: () => 'blob:mock', revokeObjectURL: () => events.push('released') } }
  const player = createPlayer(browser, state => { playback = state }, 'en-IN', async () => ({}))
  const { turns, next } = session()
  turns.begin(first)
  assert.equal(next(), 'speak')
  await player.speak(reply.id, reply.text, { session: true })
  assert.equal(next({ playback }), undefined)
  audio.onended()
  events.push(next({ playback }))
  assert.deepEqual(events, ['pause', 'released', 'listen'])
  await player.speak(5, 'Hello', { session: true })
  const late = audio.onended
  player.stop()
  late()
  assert.deepEqual(playback, idle)
})

test('a receipt locks its own draft but another selected question can resume listening', () => {
  const draft = { id: 'b', status: 'pending', missing_fields: ['amount'] }
  const message = { ...reply, selectedId: 'b', event: { draft_id: 'a' },
    batch: { drafts: [{ id: 'a', status: 'confirmed' }, draft], status: 'clarification_required' },
    question: { field: 'amount', draft } }
  assert.equal(pausesVoice({ ...message, selectedId: 'a' }), true)
  assert.equal(pausesVoice(message), false)
  const { turns, next } = session()
  turns.begin(first)
  assert.equal(next({ message }), 'speak')
  assert.equal(next({ message, playback: done }), 'listen')
})
