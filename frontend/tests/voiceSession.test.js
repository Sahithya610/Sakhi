import assert from 'node:assert/strict'
import test from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { initialVoiceMode, voiceSession } from '../src/features/voice/voiceSession.js'

test('only the explicit voice entry opens the ready panel', () => {
  assert.equal(initialVoiceMode(), 'text')
  assert.equal(initialVoiceMode('text'), 'text')
  assert.equal(initialVoiceMode('voice'), 'ready')
  assert.equal(voiceSession('text', 'open'), 'ready')
})

test('mute and unmute never enter an active audio state', () => {
  assert.equal(voiceSession('ready', 'toggleMute'), 'muted')
  assert.equal(voiceSession('muted', 'toggleMute'), 'ready')
  assert.equal(voiceSession('text', 'toggleMute'), 'text')
  for (const action of ['listening', 'processing', 'speaking']) {
    assert.equal(voiceSession('ready', action), 'ready')
  }
})

test('both exit actions and reset discard mute state', () => {
  for (const action of ['end', 'type', 'reset']) {
    const result = voiceSession('muted', action)
    assert.equal(result, 'text')
    assert.equal(voiceSession(result, 'open'), 'ready')
  }
})

test('isolated voice panel states render with accessible controls and the prototype disclosure', async () => {
  const server = await createServer({
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  })
  try {
    const { default: VoicePanel } = await server.ssrLoadModule('/src/features/voice/VoicePanel.jsx')
    const states = {
      ready: 'Ready when you are.',
      muted: 'Microphone muted.',
      listening: 'listening...',
      processing: 'Understanding you...',
      speaking: 'Sakhi is speaking...',
      error: 'Voice is unavailable.',
    }
    for (const [mode, title] of Object.entries(states)) {
      const html = renderToStaticMarkup(createElement(VoicePanel, { mode, compact: true }))
      assert.ok(html.includes(title), mode)
      assert.match(html, /Voice preview/)
      assert.match(html, /Type instead/)
      assert.match(html, /End voice/)
      assert.ok(html.includes(mode === 'muted' ? 'Unmute' : 'Mute'))
      assert.equal(html.match(/bg-canvas/g)?.length >= 5, mode === 'speaking')
    }
  } finally {
    await server.close()
  }
})
