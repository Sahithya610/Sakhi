import { apiRequest } from '../../services/api.js'
import { cashAmount, selectedUnit, units, validName } from './answers.js'

function request(path, signal, method = 'GET', body) {
  signal.throwIfAborted()
  return apiRequest(path, { method, body, signal, timezone: 'Asia/Kolkata' })
}

function checkBusiness(business, owner) {
  if (!business?.id || business.owner_id !== owner || !validName(business.name) ||
      (business.opening_cash !== null && cashAmount(business.opening_cash) === null)) {
    throw new Error('Unexpected business response')
  }
}

function checkProduct(product, business) {
  if (!product?.id || product.business_id !== business.id || !validName(product.name) ||
      !validName(product.unit) || typeof product.is_active !== 'boolean') {
    throw new Error('Unexpected product response')
  }
}

export async function readSetup(owner, signal) {
  let business
  try {
    business = await request('/businesses/me', signal)
  } catch (error) {
    if (error.status === 404 && error.code === 'missing_business') return {}
    throw error
  }
  checkBusiness(business, owner)
  const products = await request('/products', signal)
  for (const item of products) checkProduct(item, business)
  const active = products.filter(item => item.is_active)
  if (active.length > 1) throw new Error('Ambiguous active product')
  return { business, product: active[0] }
}

export function mergeSaved(draft, { business, product }) {
  const answers = { ...draft }
  if (business) answers.business = business.name
  if (product) {
    answers.product = product.name
    answers.unit = units.includes(product.unit) ? product.unit : 'Other'
    answers.customUnit = product.unit
  }
  if (business?.opening_cash != null) {
    answers.cash = answers.confirmed = cashAmount(business.opening_cash)
  }
  return answers
}

function matches(records, answers) {
  const { business, product } = records
  return (!business || business.name.trim() === answers.business.trim()) &&
    (!product || (product.name.trim() === answers.product.trim() && product.unit.trim() === selectedUnit(answers))) &&
    (business?.opening_cash == null || cashAmount(business.opening_cash) === answers.confirmed)
}

export async function confirmOpeningCash(business, amount, owner, signal) {
  const saved = await request('/businesses/me/opening-cash', signal, 'PUT', { opening_cash: amount })
  checkBusiness(saved, owner)
  if (saved.id !== business.id || saved.opening_cash !== amount) throw new Error('Unconfirmed opening cash')
  return saved
}

// Every explicit attempt starts with reads. No failure handler repeats a write.
export async function submitSetup(answers, owner, signal, progress) {
  progress('Checking saved details...')
  let { business, product } = await readSetup(owner, signal)
  if (!matches({ business, product }, answers)) throw new Error('Records changed')

  if (!business) {
    progress('Setting up your business...')
    business = await request('/businesses', signal, 'POST', { name: answers.business.trim() })
    checkBusiness(business, owner)
    if (!matches({ business }, answers)) throw new Error('Business changed')
  }
  if (!product) {
    progress('Registering your first product...')
    product = await request('/products', signal, 'POST', {
      name: answers.product.trim(), unit: selectedUnit(answers),
    })
    checkProduct(product, business)
    if (!product.is_active || !matches({ product }, answers)) throw new Error('Product changed')
  }
  if (answers.confirmed !== null && business.opening_cash === null) {
    progress('Saving your opening cash...')
    await confirmOpeningCash(business, answers.confirmed, owner, signal)
  }
  progress('Getting everything ready...')
  const current = await readSetup(owner, signal)
  if (current.business?.id !== business.id || current.product?.id !== product.id ||
      current.business.opening_cash !== answers.confirmed || !matches(current, answers)) {
    throw new Error('Setup could not be verified')
  }
  return current
}
