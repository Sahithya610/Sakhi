// Display only. The backend independently validates and posts the settlement.
function paise(value) {
  if (typeof value !== 'string' || !/^\d{1,16}(\.\d{1,2})?$/.test(value)) return null
  const [whole, fraction = ''] = value.split('.')
  return BigInt(whole + fraction.padEnd(2, '0'))
}

export function settlement(fields) {
  const total = paise(fields?.amount)
  const received = paise(fields?.received)
  if (total == null || received == null || received > total) return null
  const due = total - received
  return {
    partial: received > 0n && due > 0n,
    type: due === 0n ? 'cash_sale' : 'credit_sale',
    due: String(due / 100n) + '.' + String(due % 100n).padStart(2, '0'),
  }
}
