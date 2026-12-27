import test from 'node:test'
import assert from 'node:assert/strict'
import { cashAmount, selectedUnit, summaryRows, units, validName } from '../src/features/onboarding/answers.js'

test('names require non-whitespace and respect the backend character limit', () => {
  for (const name of ['', '   ', 'a'.repeat(121)]) assert.equal(validName(name), false)
  for (const name of ['ఆవకాయ', 'अचार', '🍋'.repeat(120)]) assert.equal(validName(name), true)
})

test('units require an explicit selection and Other requires a valid custom name', () => {
  assert.equal(selectedUnit({ unit: '', customUnit: 'boxes' }), '')
  for (const unit of units.slice(0, -1)) {
    assert.equal(selectedUnit({ unit, customUnit: 'boxes' }), unit)
  }
  assert.equal(selectedUnit({ unit: 'Other', customUnit: ' boxes ' }), 'boxes')
  assert.equal(validName(selectedUnit({ unit: 'Other', customUnit: ' ' })), false)
})

test('opening cash preserves precision without floating-point conversion', () => {
  assert.equal(cashAmount('0'), '0.00')
  assert.equal(cashAmount('000.1'), '0.10')
  assert.equal(cashAmount('9999999999999999.99'), '9999999999999999.99')
  for (const invalid of ['', ' ', '-1', '1e2', '1.234', '1.00.1', '12345678901234567', 'NaN']) {
    assert.equal(cashAmount(invalid), null)
  }
})

test('summary uses only confirmed cash, even when a skipped draft contains zero', () => {
  const answers = { business: ' Shop ', product: ' Pickle ', unit: 'Other', customUnit: 'Boxes',
    cash: '0', confirmed: null }
  assert.deepEqual(summaryRows(answers).map(row => row[1]), ['Shop', 'Pickle', 'Boxes', 'Not provided'])
  assert.equal(summaryRows({ ...answers, confirmed: '0.00' }).at(-1)[1], '₹0.00')
})
