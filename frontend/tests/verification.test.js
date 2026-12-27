import test from 'node:test'
import assert from 'node:assert/strict'
import { codeDigits, maskedMobile, remainingSeconds } from '../src/utils/verification.js'

test('code input keeps leading zeros and filters separators and letters', () => {
  assert.equal(codeDigits('00 1-2x34', 6), '001234')
  assert.equal(codeDigits('012345', 4), '0123')
  assert.equal(codeDigits('abc', 6), '')
})

test('only the last four domestic digits are shown', () => {
  assert.equal(maskedMobile('9876543210'), '+91 ••• ••• 3210')
})

test('resend rounds up until the supplied timestamp and never goes negative', () => {
  assert.equal(remainingSeconds(2001, 1000), 2)
  assert.equal(remainingSeconds(2001, 2001), 0)
  assert.equal(remainingSeconds(2001, 5000), 0)
})
