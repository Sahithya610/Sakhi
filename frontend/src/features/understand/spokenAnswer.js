import { activityDates, validAnswer } from './clarifications.js'

export function canAnswerQuestion(message) {
  const { question, batch, selectedId } = message ?? {}
  const draft = question?.draft
  return Boolean(batch?.status === 'clarification_required' && draft?.id &&
    draft.status === 'pending' && draft.missing_fields?.includes(question.field) &&
    !draft.contradictions?.length && batch.drafts.includes(draft) &&
    (batch.drafts.length === 1 || selectedId === draft.id))
}

const normalize = text => text.normalize('NFC').trim().toLowerCase().replace(/\s+/g, ' ')
const payments = new Map([
  ...['paid in full', 'fully paid', 'cash', 'full payment', 'paid in cash', 'పూర్తిగా చెల్లించారు', 'నగదు'].map(x => [x, 'cash_sale']),
  ...['credit', 'on credit', 'udhaar', 'udhar', 'unpaid', 'not paid yet', 'రావాల్సిన బాకీ', 'అరువు'].map(x => [x, 'credit_sale']),
  ...['partial', 'partial payment', 'partially paid', 'కొంత చెల్లించారు'].map(x => [x, 'partial']),
])

// Match whole answers only. Never select a number from a longer sentence.
const small = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(' ')
const tens = 'twenty thirty forty fifty sixty seventy eighty ninety'.split(' ')
function decimal(text) {
  if (/^\d+(\.\d+)?$/.test(text)) return text
  const words = text.split(' ')
  let hundreds = 0
  if (words[1] === 'hundred') {
    const count = small.indexOf(words[0])
    if (count < 1 || count > 9) return null
    hundreds = count * 100
    words.splice(0, 2)
    if (!words.length) return String(hundreds)
    if (words[0] === 'and') words.shift()
  }
  const number = small.indexOf(words[0])
  if (words.length === 1 && number >= (hundreds ? 1 : 0)) return String(hundreds + number)
  const ten = tens.indexOf(words[0])
  const unit = words.length === 1 ? 0 : small.indexOf(words[1])
  if (ten < 0 || words.length > 2 || (words.length === 2 && (unit < 1 || unit > 9))) return null
  return String(hundreds + (ten + 2) * 10 + unit)
}

export function spokenValue(question, transcript, products) {
  const { field, draft } = question
  const text = normalize(transcript).replace(/[.!।]$/, '').trim()
  const active = products?.filter(item => item.is_active === true) ?? []
  let value
  switch (field) {
    case 'event_type':
      return payments.get(text) ?? null
    case 'occurred_at': {
      const [today, yesterday] = activityDates()
      if (['today', 'ఈ రోజు', 'ఈరోజు', 'నేడు'].includes(text)) return today
      if (['yesterday', 'నిన్న'].includes(text)) return yesterday
      value = text
      break
    }
    case 'product_id': {
      const matches = active.filter(item => normalize(item.name) === text)
      return matches.length === 1 ? matches[0].id : null
    }
    case 'quantity': {
      const product = active.find(item => item.id === draft.fields.product_id)
      if (!product?.unit) return null
      const unit = ' ' + normalize(product.unit)
      value = decimal(text.endsWith(unit) ? text.slice(0, -unit.length) : text)
      break
    }
    case 'amount':
      value = decimal(text.replace(/^₹\s*/, '').replace(/ (rupees?|రూపాయలు)$/, ''))
      break
    default:
      return null
  }
  return validAnswer(field, value) ? value : null
}
