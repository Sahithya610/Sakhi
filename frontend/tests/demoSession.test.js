import test from 'node:test'
import assert from 'node:assert/strict'
import { beginConfirmation, completeConfirmation, newSession, submitMessage } from '../src/mocks/demoSession.js'
import { proposedSale } from '../src/utils/transactionReview.js'

const send = (session, text) => submitMessage(session, session.messages.length, text, true)
const start = (...messages) => messages.reduce(send, newSession())
const confirm = session => {
  const loading = beginConfirmation(session, session.reviewId)
  return completeConfirmation(loading, loading.pending, true)
}
const sale = 'I sold 5 pickle jars for 500'
const expense = 'I spent 300 on packaging'

for (const [lines, status, due] of [
  [[sale, 'full'], 'full', 0],
  [[sale, 'partial', '200'], 'partial', 300],
  [[sale, 'later'], 'later', 500],
  [[expense, 'yes'], 'paid'],
  [[expense, 'no'], 'unpaid'],
  [['Lakshmi paid 500', 'Earlier unpaid sale'], 'earlier'],
  [['Lakshmi paid 500', 'Advance for a future order'], 'advance'],
  [['Lakshmi paid 500', 'New sale', '5 jars for 700'], 'newSale', 200],
]) {
  test('confirms one immutable demo snapshot: ' + status, () => {
    const review = start(...lines)
    const session = confirm(review)
    const { snapshot } = session.messages.at(-1)
    assert.equal(snapshot.id, review.reviewId)
    assert.equal(snapshot.details.paymentStatus, status)
    assert.notEqual(snapshot.details, review.state.details)
    assert.ok(Object.isFrozen(snapshot))
    assert.throws(() => { snapshot.details.amount = 1 }, TypeError)
    assert.equal(proposedSale(snapshot.type, snapshot.details)?.due, due)
    assert.equal(session.messages.filter(m => m.confirmed).length, 1)
    assert.equal(session.messages.filter(m => m.review).length, 0)
    assert.equal(session.state.ready, false)
  })
}

test('validates the latest edits and rejects invalid or unfinished reviews', () => {
  const session = start(sale, 'partial', '200')
  session.state.details.received = 600
  assert.ok(beginConfirmation(session, session.reviewId).error)
  session.state.details.received = 150
  assert.equal(confirm(session).messages.at(-1).snapshot.details.received, 150)
  const incomplete = start(sale)
  assert.equal(beginConfirmation(incomplete, undefined), incomplete)
})

test('rapid or stale events cannot duplicate a confirmation or revive a reset session', () => {
  const review = start(sale, 'full')
  const pending = beginConfirmation(review, review.reviewId)
  assert.equal(beginConfirmation(pending, review.reviewId), pending)
  assert.equal(send(pending, expense), pending)
  const completed = completeConfirmation(pending, pending.pending, true)
  assert.equal(completeConfirmation(completed, pending.pending, true), completed)
  assert.equal(beginConfirmation(completed, review.reviewId), completed)
  const fresh = newSession()
  assert.equal(completeConfirmation(fresh, pending.pending, true), fresh)
  const another = beginConfirmation(review, review.reviewId)
  assert.equal(completeConfirmation(another, pending.pending, true), another)
})

test('continuation, direct input, stale options and closing preserve the history', () => {
  const first = confirm(start(sale, 'full'))
  const [again, done] = first.options
  const next = send(first, again)
  assert.equal(submitMessage(next, first.messages.length, done, true), next)
  const second = confirm(send(send(next, expense), 'no'))
  const third = confirm(send(send(second, sale), 'later'))
  const closed = send(third, done)
  const snapshots = closed.messages.filter(m => m.snapshot).map(m => m.snapshot)
  assert.equal(snapshots.length, 3)
  assert.equal(new Set(snapshots.map(s => s.id)).size, 3)
  assert.equal(snapshots[0], first.messages.at(-1).snapshot)
  assert.equal(closed.messages.at(-1).closing, true)
  assert.equal(newSession().messages.length, 0)
})
