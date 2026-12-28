import assert from 'node:assert/strict'
import test from 'node:test'
import { createTurns, pausesVoice } from '../src/features/voice/turns.js'
import { createPlayer } from '../src/services/voiceChannel.js'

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

test('explicit session skips history and waits for approved, completed turns', () => {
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

test('mute, errors, hidden page, supersession, cancellation and financial locks disarm listening', () => {
  for (const changes of [{ mode: 'muted' }, { mode: 'error' }, { visible: false },
    { playback: { status: 'error' } }, { playback: { status: 'speaking', id: 7 } },
    { playback: idle }, { playback: { ...done, completedId: 1 } }, { blocked: true }]) {
    const { turns, next } = session()
    turns.begin(first)
    assert.equal(next(), 'speak')
    next(changes)
    assert.equal(next({ playback: done }), undefined)
    assert.equal(next({ message: { ...reply, id: 5 } }), undefined)
  }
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

test('financial decisions pause, structured questions can be read without starting an unrelated message', () => {
  for (const fields of [{ event: {} }, { closing: true }, { batch: { status: 'review_required' } },
    { batch: { proposals: [{}] } }, { batch: { drafts: [{}] } }]) {
    assert.equal(pausesVoice({ ...reply, ...fields }), true)
  }
  const { turns, next } = session()
  const message = { ...reply, question: { field: 'quantity' }, batch: { drafts: [{}] } }
  assert.equal(pausesVoice(message), false)
  turns.begin(first)
  assert.equal(next({ message }), 'speak')
  assert.equal(next({ message, playback: done }), undefined)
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
