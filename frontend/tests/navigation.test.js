import test from 'node:test'
import assert from 'node:assert/strict'
import { resolveDestination } from '../src/features/auth/navigation.js'
import { createAuthFlow } from '../src/features/auth/authFlow.js'

const complete = { status: 'authenticated', identity: { onboarding_required: false } }
const incomplete = { status: 'authenticated', identity: { onboarding_required: true } }
const guest = { status: 'guest' }

test('Home stays public in every session state', () => {
  const home = { page: 'Home' }
  for (const session of [guest, complete, incomplete, { status: 'checking' }, { status: 'check-error' }]) {
    assert.equal(resolveDestination(home, session), home)
  }
})

for (const destination of [
  { page: 'Understand', entry: 'voice' },
  { page: 'Understand', entry: 'text' },
  { page: 'Understand' },
  { page: 'Stock' },
  { page: 'Stock', entry: 'review' },
  { page: 'Decide' },
  { page: 'My Business' },
]) {
  test(`${destination.page} ${destination.entry ?? ''} waits for session and onboarding eligibility`, () => {
    const intended = Object.freeze({ ...destination })
    for (const status of ['checking', 'check-error']) {
      assert.equal(resolveDestination(intended, { status }).page, 'Session')
    }
    assert.equal(resolveDestination(intended, guest).page, 'Login')
    assert.equal(resolveDestination(intended, incomplete).page, 'Setup')
    assert.equal(resolveDestination(intended, { status: 'authenticated' }).page, 'Setup')
    assert.deepEqual(resolveDestination(intended, complete), destination)
  })
}

test('logout clears the intended destination only once the session is gone', async t => {
  const replies = [
    Response.json({ user_id: 'test', expires_at: '2030-01-01T00:00:00Z', csrf_token: 'mock', onboarding_required: false }),
    new Response(null, { status: 503 }),
    new Response(null, { status: 204 }),
  ]
  t.mock.method(globalThis, 'fetch', async () => replies.shift())
  let destination = { page: 'Understand', entry: 'voice' }
  let session
  const flow = createAuthFlow(next => { session = next }, () => { destination = { page: 'Home' } })
  await flow.restore()
  await flow.signOut()
  assert.equal(resolveDestination(destination, session).entry, 'voice')
  await flow.signOut()
  assert.deepEqual(resolveDestination(destination, session), { page: 'Home' })
})
