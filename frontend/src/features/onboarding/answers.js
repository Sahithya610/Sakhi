export const units = ['Jars', 'Pieces', 'Packets', 'Kilograms', 'Litres', 'Other']

export function validName(value) {
  return value.trim().length > 0 && Array.from(value).length <= 120
}

export function selectedUnit({ unit, customUnit }) {
  if (!units.includes(unit)) return ''
  return unit === 'Other' ? customUnit.trim() : unit
}

// Keep the full precision of the backend's 16 whole and two fractional digits.
export function cashAmount(input) {
  const text = input.trim()
  if (!/^\d{1,16}(?:\.\d{1,2})?$/.test(text)) return null
  const [whole, fraction = ''] = text.split('.')
  return whole.replace(/^0+(?=\d)/, '') + '.' + fraction.padEnd(2, '0')
}

export function formatCash(amount) {
  const [whole, fraction] = amount.split('.')
  const prefix = whole.slice(0, -3).replace(/\B(?=(\d{2})+$)/g, ',')
  return '₹' + (prefix ? prefix + ',' : '') + whole.slice(-3) + '.' + fraction
}

export function summaryRows(answers) {
  return [
    ['Business name', answers.business.trim()],
    ['First product', answers.product.trim()],
    ['Unit of measurement', selectedUnit(answers)],
    ['Opening cash', answers.confirmed === null ? 'Not provided' : formatCash(answers.confirmed)],
  ]
}
