import assert from 'node:assert/strict'
import test from 'node:test'
import { readFile } from 'node:fs/promises'
import { setApiSession, hasApiSession, watchSessionIssues } from '../src/services/api.js'
import { transcribe, synthesize, responseLanguage, playbackWarning, maxBytes, voiceError } from '../src/services/sarvam.js'
import { capture, cutoff, recordingFormat } from '../src/services/recording.js'
import { createPlayer, takeChannel } from '../src/services/voiceChannel.js'

const clip = new Blob(['audio'], { type: 'audio/webm;codecs=opus' })
const transcript = { transcript: 'నేను 12 jars అమ్మాను.', language_code: 'te-IN', language_probability: null }
const signal = new AbortController().signal
function mock(t, fetch) {
  setApiSession('test-token')
  t.mock.method(globalThis, 'fetch', fetch)
  t.after(() => setApiSession(null))
}

test('Sarvam transport preserves CSRF, credentials, no-store, timezone, browser boundaries and exact text', async t => {
  const calls = []
  mock(t, async (url, init) => {
    calls.push([new URL(url).pathname, init])
    return calls.length === 1 ? Response.json(transcript) :
      new Response('bytes', { headers: { 'Content-Type': 'audio/mpeg' } })
  })
  assert.deepEqual(await transcribe(clip, signal), transcript)
  assert.equal(await (await synthesize(transcript.transcript, 'en-IN', signal)).text(), 'bytes')
  assert.deepEqual(calls.map(([path]) => path), ['/api/v1/speech/stt', '/api/v1/speech/tts'])
  for (const [, init] of calls) {
    assert.equal(init.credentials, 'include')
    assert.equal(init.cache, 'no-store')
    assert.equal(init.method, 'POST')
    assert.equal(init.headers['X-CSRF-Token'], 'test-token')
    assert.equal(init.headers['X-Timezone'], 'Asia/Kolkata')
    assert.equal(init.headers.Origin, undefined)
    assert.ok(init.signal)
  }
  const upload = calls[0][1]
  assert.equal(upload.headers['Content-Type'], undefined)
  assert.deepEqual([...upload.body.keys()], ['file', 'language_code'])
  assert.equal(upload.body.get('language_code'), 'unknown')
  assert.equal(upload.body.get('file').type, clip.type)
  assert.deepEqual(JSON.parse(calls[1][1].body), { text: transcript.transcript, language_code: 'te-IN' })
})

test('language follows response script, blocks private records and excessive text', () => {
  assert.equal(responseLanguage('Hello', 'te-IN'), 'en-IN')
  assert.equal(responseLanguage('తెలుగు and English', 'en-IN'), 'te-IN')
  assert.equal(responseLanguage('Hello', 'hi-IN'), 'en-IN')
  assert.equal(responseLanguage('नमस्ते', 'en-IN'), 'hi-IN')
  assert.ok(playbackWarning('{"amount":1}', 'en-IN'))
  assert.ok(playbackWarning('OTP', 'en-IN'))
  assert.ok(!playbackWarning('🌸'.repeat(1000), 'en-IN'))
  assert.ok(playbackWarning('🌸'.repeat(1001), 'en-IN'))
})

for (const [locale, text] of [
  ['en-IN', 'I sold 5 jars.'], ['te-IN', 'నేను 5 jars అమ్మాను.'],
  ['hi-IN', 'आज मैंने 5 jars बेचे।'], ['kn-IN', 'ಇಂದು 5 jars ಮಾರಿದೆ.'],
]) {
  test(locale + ' sends the speech hint and plays the exact mixed response once', async t => {
    const calls = []
    mock(t, async (url, { body }) => {
      calls.push(new URL(url).pathname)
      if (url.endsWith('/stt')) {
        assert.equal(body.get('language_code'), locale)
        return Response.json({ transcript: text, language_code: locale, language_probability: null })
      }
      assert.deepEqual(JSON.parse(body), { text, language_code: locale })
      return new Response('audio', { headers: { 'Content-Type': 'audio/mpeg' } })
    })
    assert.equal((await transcribe(clip, signal, locale)).transcript, text)
    const states = []
    const player = createPlayer({
      URL: { createObjectURL: () => 'blob:mock', revokeObjectURL() {} },
      Audio: class {
        play() { this.onplaying(); this.onended() }
        pause() {}
        removeAttribute() {}
        load() {}
      },
    }, state => states.push(state), locale)
    await player.speak(7, text, { session: true })
    assert.deepEqual(calls, ['/api/v1/speech/stt', '/api/v1/speech/tts'])
    assert.deepEqual(states.map(state => state.status), ['starting', 'speaking', 'idle'])
    assert.equal(states.at(-1).completedId, 7)
  })
}

for (const status of [401, 403, 422, 502, 503, 504]) {
  test('binary request handles JSON failure ' + status + ' without replay', async t => {
    let calls = 0, issue
    t.after(watchSessionIssues(value => { issue = value }))
    mock(t, async () => {
      calls++
      return Response.json({ error: { code: 'failed', message: 'private' } }, { status })
    })
    await assert.rejects(synthesize('Hello', 'te-IN', signal), error =>
      error.status === status && error.code === 'failed' && !voiceError(error).includes('private'))
    assert.equal(calls, 1)
    const expired = [401, 403].includes(status)
    assert.equal(hasApiSession(), !expired)
    assert.equal(issue, expired ? status : undefined)
  })
}

test('speech errors distinguish unavailable services and broken playback', () => {
  assert.match(voiceError({ status: 503, code: 'transcription_unavailable' }), /Type your message/)
  assert.match(voiceError({ status: 503, code: 'speech_unavailable' }), /Read the response/)
  assert.match(voiceError({ status: 200, code: 'invalid_audio' }), /interrupted/)
})

test('invalid or empty MP3 is never played', async t => {
  mock(t, async () => Response.json({}))
  await assert.rejects(synthesize('Hello', 'en-IN', signal), { code: 'invalid_audio' })
})

test('recording format selection and clip validation fail closed', async t => {
  assert.equal(recordingFormat({ isTypeSupported: () => true }), 'audio/webm;codecs=opus')
  assert.equal(recordingFormat({ isTypeSupported: type => type.includes('ogg') }), 'audio/ogg;codecs=opus')
  assert.equal(recordingFormat(null), undefined)
  mock(t, () => assert.fail('Should not send'))
  for (const data of [new Blob(), new Blob(['x']), new Blob([new Uint8Array(maxBytes+1)], { type: 'audio/webm' })]) {
    await assert.rejects(transcribe(data, signal), { status: 422 })
  }
  await assert.rejects(transcribe(clip, signal, 'mixed'), { status: 422 })
})

function recording(data = clip) {
  const events = []
  const channel = takeChannel()
  class Recorder {
    static isTypeSupported() { return true }
    start() { this.state = 'recording' }
    stop() {
      this.state = 'inactive'
      this.ondataavailable({ data })
      queueMicrotask(() => this.onstop())
    }
  }
  const stream = { getTracks: () => [{ stop: () => events.push('released') }] }
  const browser = { MediaRecorder: Recorder, navigator: { mediaDevices: { getUserMedia: async () => stream } } }
  const stop = capture(browser, { signal: channel.signal, listening: () => events.push('listening'),
    fail: error => events.push(error), done: blob => events.push(blob.type) })
  return { stop, events, channel }
}

test('29 second cutoff releases tracks before delivering a single clip', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { events, stop } = recording()
  await Promise.resolve()
  assert.equal(cutoff, 29000)
  t.mock.timers.tick(cutoff)
  stop()
  await Promise.resolve()
  assert.deepEqual(events, ['listening', 'released', clip.type])
})

test('late permission and navigation cleanup discard recordings', async () => {
  const late = recording()
  late.channel.abort()
  await Promise.resolve()
  assert.deepEqual(late.events, ['released'])
  const active = recording()
  await Promise.resolve()
  takeChannel()
  await Promise.resolve()
  assert.deepEqual(active.events, ['listening', 'released'])
})

test('empty recording reports failure after cleanup', async () => {
  const { stop, events } = recording(new Blob())
  await Promise.resolve()
  stop()
  await Promise.resolve()
  assert.match(events[2], /No audio/)
})

test('one playback owner, no duplicate fetch, ignores late audio, releases URL on end', async () => {
  const states = [], jobs = [], revoked = []
  let audio
  const browser = { confirm: () => true, URL: {
    createObjectURL: () => 'blob:test', revokeObjectURL: value => revoked.push(value),
  }, Audio: class {
    play() { audio = this; this.onplaying() }
    pause() {}
    load() {}
    removeAttribute() {}
  } }
  const player = createPlayer(browser, value => states.push(value.status), 'en-IN',
    (_, __, signal) => new Promise(resolve => jobs.push({ resolve, signal })))
  const first = player.speak(1, 'First')
  await player.speak(1, 'First')
  const second = player.speak(2, 'Second')
  assert.equal(jobs.length, 2)
  assert.ok(jobs[0].signal.aborted)
  jobs[0].resolve(clip)
  await first
  assert.equal(audio, undefined)
  jobs[1].resolve(clip)
  await second
  assert.equal(states.at(-1), 'speaking')
  audio.onended()
  assert.deepEqual(revoked, ['blob:test'])
  assert.equal(states.at(-1), 'idle')
})

test('transcription returns editable evidence without creating an utterance or financial record', async t => {
  const paths = []
  mock(t, async url => {
    paths.push(new URL(url).pathname)
    return Response.json(transcript)
  })
  const review = await transcribe(clip, signal)
  review.transcript = 'Edited before sending'
  assert.deepEqual(paths, ['/api/v1/speech/stt'])
})

test('stale transcription is rejected after the authenticated session changes', async t => {
  mock(t, async () => {
    setApiSession(null)
    return Response.json(transcript)
  })
  await assert.rejects(transcribe(clip, signal), { code: 'stale_session' })
})

test('denied microphone permission leaves no recording or upload', async () => {
  const denied = new DOMException('Denied', 'NotAllowedError')
  const browser = { MediaRecorder: { isTypeSupported: () => true },
    navigator: { mediaDevices: { getUserMedia: async () => { throw denied } } } }
  const result = await new Promise(resolve => capture(browser, {
    signal, fail: resolve, done: assert.fail, listening: assert.fail,
  }))
  assert.match(result, /permission denied/)
})

test('429 blocks subsequent requests during Retry-After', async t => {
  let count = 0
  mock(t, async () => {
    count++
    return Response.json({ error: { code: 'rate_limited' } }, { status: 429, headers: { 'Retry-After': '10' } })
  })
  for (let i = 0; i < 2; i++) await assert.rejects(transcribe(clip, signal), { status: 429, retryAfter: '10' })
  assert.equal(count, 1)
})

test('preview supplies simulated capture and transcription without API imports or financial actions', async () => {
  const source = await readFile('src/previews/VoicePreview.jsx', 'utf8')
  assert.match(source, /simulation=\{simulator/)
  assert.doesNotMatch(source, /fetch\(|getUserMedia|services\/|createUtterance|confirmDraft/)
})
