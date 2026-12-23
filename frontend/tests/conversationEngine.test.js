import assert from 'node:assert/strict'
import test from 'node:test'
import { initialState, respond } from '../src/mocks/conversationEngine.js'
import { parseAmount, proposedSale, validateEdit } from '../src/utils/transactionReview.js'

const sale = 'I sold something today'
const direct = 'I sold 5 pickle jars today for 500 rupees.'
const expense = 'I spent money on my business'
const payment = 'Someone paid me today'

function conversation(...messages) {
  return messages.reduce((reply, text) => respond(reply.state, text), { state: initialState })
}

const receipt = 'Nandini paid me 1000 for 5 pickle jars'

test('a partial payment is not a competing product when Sakhi asks for the sale total', () => {
  const question = conversation(receipt, 'New sale', 'partial payment')
  assert.equal(question.state.step, 'saleTotal')
  assert.match(question.text, /total sale amount/i)
  assert.deepEqual(question.state.details, {
    customer: 'Nandini', amount: 1000, description: '5 pickle jars',
    product: 'pickle jars', quantity: 5, paymentStatus: 'newSale', partialReceipt: true,
  })
  for (const invalid of ['900', '1000', 'not sure', 'some other amount']) {
    assert.equal(respond(question.state, invalid).state.step, 'saleTotal')
  }
  const { state } = respond(question.state, '₹1,500')
  assert.equal(state.ready, true)
  assert.deepEqual(proposedSale(state.type, state.details), { paid: 1000, due: 500 })
})

test('payment phrases stay separate from customer, item and expense labels', () => {
  for (const phrase of ['partial payment', 'partially paid', 'paid in full', 'fully paid', 'not paid yet']) {
    for (const [start, step] of [[[sale], 'details'], [[expense], 'details'],
      [['A customer paid 1000'], 'customer'], [['Nandini paid 1000'], 'status']]) {
      const { state } = conversation(...start, phrase)
      assert.equal(state.step, step, phrase)
      assert.equal(state.details.product, undefined)
      assert.equal(state.details.description, undefined)
      assert.equal(state.details.customer, step === 'status' ? 'Nandini' : undefined)
    }
  }
})

test('status answers fill only supported payment fields', () => {
  for (const phrase of ['fully paid', 'paid in full']) {
    const { state } = conversation(receipt, 'New sale', phrase)
    assert.deepEqual(proposedSale(state.type, state.details), { paid: 1000, due: 0 })
    assert.equal(conversation(direct, phrase).state.details.paymentStatus, 'full')
    assert.equal(conversation('I spent 300 on packaging', phrase).state.details.paymentStatus, 'paid')
  }
  for (const phrase of ['partial payment', 'partially paid']) {
    assert.equal(conversation(receipt, 'New sale', phrase).state.step, 'saleTotal')
    assert.equal(conversation(direct, phrase).state.step, 'received')
    const pending = conversation('I spent 300 on packaging', phrase)
    assert.equal(pending.state.step, 'status')
    assert.deepEqual(pending.state.details, { description: 'packaging', amount: 300 })
  }
  assert.equal(conversation(receipt, 'New sale', 'not paid yet').state.step, 'saleTotal')
  assert.equal(conversation(direct, 'not paid yet').state.details.paymentStatus, 'later')
  assert.equal(conversation('I spent 300 on packaging', 'not paid yet').state.details.paymentStatus, 'unpaid')
})

test('unrecognized replies at numeric steps do not replace earlier labels', () => {
  const customer = conversation('Nandini paid me').state
  assert.equal(customer.step, 'amount')
  assert.deepEqual(respond(customer, 'checking my notes').state, customer)
  for (const messages of [[sale, 'pickle jars'], [sale, '5 pickle jars'], [expense, 'packaging'], [direct, 'partial payment']]) {
    const { state } = conversation(...messages)
    assert.deepEqual(respond(state, 'let me check').state, state)
  }
})

for (const messages of [[direct], [sale, direct], [sale, '5 pickle jars for ₹500'], [sale, 'pickle jars', direct], [sale, '5 pickle jars', direct]]) {
  test('sale goes straight to payment: ' + messages.join(' / '), () => {
    const reply = conversation(...messages)
    assert.deepEqual(reply.state.details, { product: 'pickle jars', quantity: 5, amount: 500 })
    assert.equal(reply.state.step, 'status')
    assert.equal(reply.text, 'Did you receive the ₹500, or will your customer pay you later?')
    assert.equal(reply.options.length, 3)
  })
}

test('incomplete replies collect only the missing fields', () => {
  assert.equal(conversation(sale, 'pickle jars for ₹500').state.step, 'quantity')
  assert.equal(conversation(sale, '5 for ₹500').state.step, 'product')
  assert.equal(conversation(sale, '5 pickle jars for 500 or 600').state.step, 'amount')
  assert.equal(conversation(sale, '5 pickle jars for 500 each').state.step, 'amount')
  assert.deepEqual(conversation(sale, '500 rupees').state.details, { amount: 500 })
  assert.deepEqual(conversation(sale, 'pickle jars', '5', '500').state, conversation(direct).state)
})

test('full, deferred and partial payment paths validate amounts', () => {
  const question = conversation(sale, direct)
  const [full, later, partial] = question.options
  for (const [answer, expected] of [[full, 'full'], [later, 'later']]) {
    const { state } = respond(question.state, answer)
    assert.equal(state.ready, true)
    assert.equal(state.details.paymentStatus, expected)
  }
  const waiting = respond(question.state, partial).state
  for (const invalid of ['0', '-1', '₹500', '600']) {
    assert.deepEqual(respond(waiting, invalid).state, waiting)
  }
  const { state } = respond(waiting, '₹200')
  assert.equal(state.ready, true)
  assert.equal(state.details.received, 200)
  assert.deepEqual(respond(state, 'change it').state, state)
})

test('explicit payment information can accompany a complete follow-up', () => {
  const { state } = conversation(sale, 'I sold 5 pickle jars today for 500 rupees and I received ₹200')
  assert.equal(state.ready, true)
  assert.equal(state.details.received, 200)
  assert.equal(state.details.paymentStatus, 'partial')
})

test('expense and customer payment introductions work on any turn', () => {
  for (const [start, short, full, expected, status] of [
    [expense, 'packaging', 'I spent 100 rupees on packaging', { description: 'packaging', amount: 100 }, 'paid'],
    [payment, 'Rani', 'Rani paid me ₹500 today', { customer: 'Rani', amount: 500 }, 'earlier'],
  ]) {
    const first = conversation(full)
    assert.deepEqual(first.state.details, expected)
    assert.equal(first.state.step, 'status')
    assert.deepEqual(conversation(start, full), first)
    assert.deepEqual(conversation(start, short, full), first)
    const final = respond(first.state, first.options[0])
    assert.equal(final.state.details.paymentStatus, status)
    assert.equal(final.state.ready, true)
  }
})

test('conflicts preserve existing details and require explicit selection', () => {
  for (const [messages, key, original, proposed] of [
    [[sale, '4 pickle jars', direct], 'quantity', 4, 5],
    [[sale, '5 jam jars', direct], 'product', 'jam jars', 'pickle jars'],
    [[direct, 'I sold 5 pickle jars for ₹600'], 'amount', 500, 600],
    [[expense, 'packaging', 'I spent 100 on supplies'], 'description', 'packaging', 'supplies'],
    [[payment, 'Rani', 'Meena paid me ₹500'], 'customer', 'Rani', 'Meena'],
  ]) {
    const conflict = conversation(...messages)
    assert.equal(conflict.state.step, 'conflict')
    assert.equal(conflict.state.details[key], original)
    assert.deepEqual(respond(conflict.state, 'unsure').state, conflict.state)
    for (const [index, expected] of [original, proposed].entries()) {
      const reply = respond(conflict.state, conflict.options[index])
      assert.equal(reply.state.details[key], expected)
      assert.equal(reply.state.step, 'status')
    }
  }
})

test('a different transaction cannot change the pending sale', () => {
  assert.deepEqual(conversation(direct, 'Rani paid me ₹500').state, conversation(direct).state)
})

test('supported currency formats work across payment, sale and expense sentences', () => {
  for (const [text, value] of [
    ['500', 500], ['₹500', 500], ['₹ 500', 500], ['500 rupees', 500], ['Rs 500', 500],
    ['Rs. 500', 500], ['INR 500', 500], ['1,500', 1500], ['1500.50', 1500.5], ['1,20,000', 120000],
  ]) {
    assert.equal(parseAmount(text), value)
    assert.equal(conversation('Lakshmi paid me ' + text).state.details.amount, value)
    assert.deepEqual(conversation('I sold 5 jars for ' + text).state.details, { product: 'jars', quantity: 5, amount: value })
    assert.deepEqual(conversation('I spent ' + text + ' on packaging materials').state.details,
      { description: 'packaging materials', amount: value })
  }
})

test('invalid amounts and ambiguous numbers do not become money', () => {
  for (const value of ['-5', '0', 'Infinity', 'NaN', '1e8', '1,50', '4.567', '500 or 600', '9'.repeat(40)]) {
    assert.equal(parseAmount(value), null)
    assert.equal(conversation('Lakshmi paid ' + value).state.step, 'amount')
  }
  assert.deepEqual(conversation(sale, '5').state.details, {})
})

test('missing and explicitly unknown customers retain the amount and purpose', () => {
  const first = conversation('A customer paid 500')
  assert.equal(first.state.step, 'customer')
  assert.deepEqual(first.state.details, { amount: 500 })
  const anonymous = respond(first.state, first.options[0])
  assert.equal(anonymous.state.details.customer, 'Name unknown')
  assert.equal(anonymous.state.details.amount, 500)
  assert.equal(anonymous.state.step, 'status')
  assert.equal(conversation('A customer paid 500 for an advance', "I don't know the name").state.ready, true)
  assert.equal(conversation('A customer paid 500', 'Lakshmi').text, "What was Lakshmi's payment for?")
})

test('a past purchase needs confirmation of an actual debt', () => {
  const payment = 'Lakshmi paid 500'
  const purpose = 'For the pickle jars she bought last week.'
  const question = conversation(payment, purpose)
  assert.equal(question.state.step, 'owed')
  assert.equal(respond(question.state, 'No').state.ready, false)
  const { state } = respond(question.state, 'Yes.')
  assert.equal(state.ready, true)
  assert.equal(state.details.paymentStatus, 'earlier')
  assert.equal(state.details.description, 'the pickle jars she bought last week')
  assert.equal(proposedSale(state.type, state.details), null)
})

test('explicit payment purposes skip confirmation and unclear ones stay unresolved', () => {
  for (const [purpose, status] of [['an earlier unpaid sale', 'earlier'], ['an advance for a future order', 'advance']]) {
    const { state } = conversation('Lakshmi paid me ₹500 for ' + purpose)
    assert.equal(state.ready, true)
    assert.equal(state.details.paymentStatus, status)
    assert.equal(proposedSale(state.type, state.details), null)
  }
  const unclear = conversation('Lakshmi paid 500', 'Other or unclear')
  assert.equal(unclear.state.ready, false)
  assert.equal(unclear.state.details.paymentStatus, 'unclear')
  assert.equal(respond(unclear.state, 'Advance for a future order').state.ready, true)
})

test('new sale uses the existing receipt once and asks for the total', () => {
  const lines = ['Lakshmi paid 500', 'New sale', '5 pickle jars']
  assert.equal(conversation(...lines).state.step, 'saleTotal')
  assert.equal(conversation(...lines, '400').state.ready, false)
  for (const [answer, due] of [['Paid in full', 0], ['750', 250]]) {
    const { state } = conversation(...lines, answer)
    assert.equal(state.ready, true)
    assert.deepEqual(proposedSale(state.type, state.details), { paid: 500, due })
  }
  const { state } = conversation('Lakshmi paid 500', 'New sale', 'I sold 5 jars for 600')
  assert.equal(state.ready, true)
  assert.equal(state.details.product, 'jars')
})

test('early classification keeps payer and sale details separate', () => {
  const first = 'A customer paid 500 for a new sale of 5 jars'
  assert.equal(conversation(first).state.step, 'customer')
  const named = conversation(first, 'Lakshmi')
  assert.equal(named.state.details.customer, 'Lakshmi')
  assert.equal(named.state.details.product, 'jars')
  assert.equal(named.state.step, 'saleTotal')
  const question = conversation('Lakshmi paid for a new sale', '500')
  assert.equal(question.state.step, 'saleTotal')
  assert.equal(respond(question.state, 'Paid in full').state.step, 'product')
})

test('new sale offers exactly two payment choices before asking for missing items', () => {
  const question = conversation('Lakshmi paid 1000', 'New sale')
  assert.equal(question.text, 'Did Lakshmi pay the full amount, or is some payment still pending?')
  assert.deepEqual(question.options, ['Paid in full', 'Partially paid'])
  const full = respond(question.state, question.options[0])
  assert.equal(full.state.details.saleTotal, 1000)
  assert.equal(full.state.step, 'product')
  const quantity = respond(full.state, 'pickle jars')
  assert.equal(quantity.state.step, 'quantity')
  const { state } = respond(quantity.state, '5')
  assert.equal(state.ready, true)
  assert.deepEqual(proposedSale(state.type, state.details), { paid: 1000, due: 0 })
})

test('partial choice keeps the receipt and requires a higher total before collecting items', () => {
  const question = conversation('A customer paid 1000', 'Name unknown', 'New sale')
  assert.equal(question.text, 'Did the customer pay the full amount, or is some payment still pending?')
  const partial = respond(question.state, question.options[1])
  assert.match(partial.text, /total sale amount/i)
  assert.deepEqual(partial.options, [])
  for (const invalid of ['900', '1000', '-1', 'unsure']) {
    assert.deepEqual(respond(partial.state, invalid).state, partial.state)
  }
  const product = respond(partial.state, '₹1,500')
  assert.equal(product.state.step, 'product')
  const { state } = respond(product.state, '5 pickle jars')
  assert.equal(state.ready, true)
  assert.deepEqual(proposedSale(state.type, state.details), { paid: 1000, due: 500 })
})

test('typed answers and explicit totals skip redundant payment questions', () => {
  for (const answer of ['fully paid', 'full amount', 'full payment']) {
    assert.equal(conversation(receipt, 'New sale', answer).state.details.saleTotal, 1000)
  }
  for (const answer of ['partial payment', 'some payment is still pending', 'part paid']) {
    const reply = conversation(receipt, 'New sale', answer, '1250')
    assert.equal(reply.state.ready, true)
    assert.deepEqual(proposedSale(reply.state.type, reply.state.details), { paid: 1000, due: 250 })
  }
  const known = conversation('Lakshmi paid 1000 for 5 jars for 1500', 'New sale')
  assert.equal(known.state.ready, true)
  assert.deepEqual(known.options, [])
  for (const purpose of ['Earlier unpaid sale', 'Advance for a future order']) {
    const reply = conversation('Lakshmi paid 1000', purpose)
    assert.equal(reply.state.ready, true)
    assert.equal(reply.state.details.saleTotal, undefined)
    assert.deepEqual(reply.options, [])
  }
})

test('a conflicting receipt requires a choice and keeps the original payer', () => {
  const question = conversation('Lakshmi paid 500', 'Lakshmi paid me Rs. 600')
  assert.equal(question.state.step, 'conflict')
  assert.equal(question.state.details.amount, 500)
  const selected = respond(question.state, 'INR 600')
  assert.deepEqual(selected.state.details, { customer: 'Lakshmi', amount: 600 })
  assert.equal(selected.state.ready, false)
})

test('payment edits validate reclassification and clear obsolete sale fields', () => {
  const { details } = conversation('Lakshmi paid 500 for an advance').state
  const snapshot = { ...details }
  assert.ok(validateEdit('payment', { ...details, paymentStatus: 'unclear' }).errors.paymentStatus)
  const sale = { ...details, paymentStatus: 'newSale', description: 'New sale' }
  assert.deepEqual(Object.keys(validateEdit('payment', sale).errors).sort(), ['product', 'quantity', 'saleTotal'])
  const draft = { ...sale, product: 'jars', quantity: '5', saleTotal: '750' }
  assert.ok(validateEdit('payment', { ...draft, saleTotal: '400' }).errors.saleTotal)
  const updated = validateEdit('payment', draft)
  assert.deepEqual(updated.errors, {})
  assert.deepEqual(proposedSale('payment', updated.details), { paid: 500, due: 250 })
  const changed = validateEdit('payment', { ...draft, paymentStatus: 'earlier', description: 'Earlier unpaid sale' })
  assert.equal(changed.details.quantity, undefined)
  assert.equal(changed.details.saleTotal, undefined)
  assert.deepEqual(details, snapshot)
})
