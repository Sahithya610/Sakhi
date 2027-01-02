import { activityDates, validAnswer } from './clarifications.js'

export function canAnswerQuestion(message) {
  const { question, batch, selectedId } = message ?? {}
  const draft = question?.draft
  const correctingReceipt = question?.field === 'received' && draft?.fields?.received != null &&
    draft.contradictions?.length && batch?.status === 'clarification_required'
  return Boolean(draft?.id && draft.status === 'pending' &&
    (correctingReceipt || (batch?.status === 'clarification_required' && draft.missing_fields?.includes(question.field)) ||
      (question.field === 'stock_count' && batch?.inventory?.[draft.id] === question.inventory)) &&
    (correctingReceipt || !draft.contradictions?.length) && batch.drafts.includes(draft) &&
    (batch.drafts.length === 1 || selectedId === draft.id))
}

const normalize = text => text.normalize('NFC').trim().toLowerCase().replace(/\s+/g, ' ')
const payments = new Map([
  ...['paid in full', 'fully paid', 'cash', 'full payment', 'paid in cash', 'పూర్తిగా చెల్లించారు', 'నగదు',
    'पूरा भुगतान मिला', 'पूरे पैसे मिले', 'पूरी रकम मिली', 'नकद', 'नकद भुगतान', 'पूरा पैसा मिला',
    'ಪೂರ್ಣ ಹಣ ಬಂದಿದೆ', 'ಪೂರ್ಣ ಹಣ ಸಿಕ್ಕಿದೆ', 'ಪೂರ್ತಿ ಹಣ ಬಂದಿದೆ', 'ಪೂರ್ತಿ ಹಣ ಸಿಕ್ಕಿದೆ', 'ನಗದು'].map(x => [x, 'cash_sale']),
  ...['credit', 'on credit', 'udhaar', 'udhar', 'unpaid', 'not paid yet', 'రావాల్సిన బాకీ', 'అరువు',
    'उधार', 'पूरी उधार', 'उधार पर', 'पैसे नहीं मिले', 'सारा पैसा बाकी है',
    'ಸಾಲ', 'ಉಧಾರ', 'ಸಂಪೂರ್ಣ ಸಾಲ', 'ಪೂರ್ತಿ ಬಾಕಿ', 'ಹಣ ಬಂದಿಲ್ಲ'].map(x => [x, 'credit_sale']),
  ...['partial', 'partial payment', 'partially paid', 'కొంత చెల్లించారు',
    'कुछ पैसे मिले', 'आंशिक भुगतान', 'कुछ रकम मिली', 'आधा भुगतान मिला',
    'ಸ್ವಲ್ಪ ಹಣ ಬಂದಿದೆ', 'ಭಾಗಶಃ ಪಾವತಿ', 'ಸ್ವಲ್ಪ ಹಣ ಸಿಕ್ಕಿದೆ', 'ಅರ್ಧ ಹಣ ಬಂದಿದೆ'].map(x => [x, 'partial']),
])

const days = [
  ['today', 'ఈ రోజు', 'ఈరోజు', 'నేడు', 'eeroju', 'आज', 'aaj', 'ಇಂದು', 'ಇವತ್ತು', 'indu', 'ivattu', 'ivaththu'],
  ['yesterday', 'నిన్న', 'ninna', 'बीता कल', 'बीते कल', 'beeta kal', 'ನಿನ್ನೆ', 'ninne'],
  ['day before yesterday', 'మొన్న', 'ಮೊನ್ನೆ', 'monne'],
]

// Match registered units by spelling only. Never convert sizes or infer a product.
const units = [
  'jar jars जार जारों ಜಾರ್ ಜಾರ್‌ಗಳು ಜಾರ್ಗಳು జార్ జార్లు జార్లను',
  'bottle bottles बोतल बोतलें ಬಾಟಲಿ ಬಾಟಲಿಗಳು సీసా సీసాలు',
  'packet packets पैकेट ಪ್ಯಾಕೆಟ್ ಪ್ಯಾಕೆಟ್‌ಗಳು', 'piece pieces पीस ಪೀಸ್ పీసులు',
  'kilogram kilograms kg किलो किलोग्राम ಕಿಲೋ ಕಿಲೋಗ್ರಾಂ కిలో కిలోలు కిలోగ్రాము కిలోగ్రాములు',
  'gram grams g ग्राम ಗ್ರಾಂ', 'litre litres liter liters लीटर ಲೀಟರ್',
].map(group => group.split(' ').map(normalize))

function unitNames(product) {
  const unit = normalize(product.unit)
  return units.find(group => group.includes(unit)) ?? [unit]
}

function digits(text) {
  return text.replace(/[०-९೦-೯౦-౯]/gu, digit => {
    const zero = digit >= '೦' ? '೦' : digit >= '౦' ? '౦' : '०'
    return String(digit.charCodeAt(0) - zero.charCodeAt(0))
  })
}

const regionalNumbers = new Map()
for (const words of [
  'సున్నా ఒకటి రెండు మూడు నాలుగు ఐదు ఆరు ఏడు ఎనిమిది తొమ్మిది పది పదకొండు పన్నెండు పదమూడు పద్నాలుగు పదిహేను పదహారు పదిహేడు పద్దెనిమిది పంతొమ్మిది ఇరవై',
  'शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस',
  'ಸೊನ್ನೆ ಒಂದು ಎರಡು ಮೂರು ನಾಲ್ಕು ಐದು ಆರು ಏಳು ಎಂಟು ಒಂಬತ್ತು ಹತ್ತು ಹನ್ನೊಂದು ಹನ್ನೆರಡು ಹದಿಮೂರು ಹದಿನಾಲ್ಕು ಹದಿನೈದು ಹದಿನಾರು ಹದಿನೇಳು ಹದಿನೆಂಟು ಹತ್ತೊಂಬತ್ತು ಇಪ್ಪತ್ತು',
]) {
  words.split(' ').forEach((word, i) => regionalNumbers.set(normalize(word), String(i)))
}
for (const [value, words] of [
  ['0', ['ಶೂನ್ಯ']], ['5', ['पांच']], ['6', ['छः']], ['25', ['पच्चीस', 'ಇಪ್ಪತ್ತೈದು']],
  ['50', ['पचास', 'ಐವತ್ತು']], ['100', ['सौ', 'ನೂರು']], ['200', ['ಇನ್ನೂರು']],
  ['300', ['ಮುನ್ನೂರು']], ['500', ['ಐನೂರು']], ['1000', ['हज़ार', 'हजार', 'ಸಾವಿರ']],
]) {
  for (const word of words) regionalNumbers.set(normalize(word), value)
}

// Match whole answers only. Never select a number from a longer sentence.
const small = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(' ')
const tens = 'twenty thirty forty fifty sixty seventy eighty ninety'.split(' ')
function decimal(text) {
  text = digits(text)
  if (/^\d{1,2}(,\d{2})*,\d{3}(\.\d+)?$/.test(text)) text = text.replaceAll(',', '')
  if (/^\d+(\.\d+)?$/.test(text)) return text
  if (regionalNumbers.has(text)) return regionalNumbers.get(text)
  const hundred = /^(\S+) (सौ|ನೂರು)$/.exec(text)
  if (hundred && /^[1-9]$/.test(regionalNumbers.get(hundred[1])) &&
      (/\p{Script=Kannada}/u.test(hundred[1]) === (hundred[2] === 'ನೂರು'))) {
    return regionalNumbers.get(hundred[1]) + '00'
  }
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

export function spokenCount(transcript, product) {
  const text = normalize(transcript).replace(/[.!।]$/, '').trim()
  const name = normalize(product.name)
  const suffixes = unitNames(product).slice()
  if (suffixes.includes('piece')) {
    suffixes.push(name)
    if (/^[a-z]+$/.test(name)) suffixes.push(name + 's')
    const saree = 'saree sarees sari saris చీర చీరలు cheera cheeralu साड़ी साड़ियाँ साड़ियां साडी saadi saadiyan ಸೀರೆ ಸೀರೆಗಳು seere seeregalu'.split(' ').map(normalize)
    if (saree.includes(name)) suffixes.push(...saree)
  }
  const suffix = suffixes.find(word => text.endsWith(' ' + word))
  return decimal(suffix ? text.slice(0, -suffix.length - 1) : text)
}

// A bare assent or a choice between alternatives must never modify a draft.
export function contextualSpeech(transcript) {
  const text = normalize(transcript).replace(/[.!।]$/, '').trim()
  return Boolean(text) && !/^(yes|ok|okay|confirm|हाँ|हां|जी|ಹೌದು|ಸರಿ|అవును)$| (or|या|ಅಥವಾ|లేదా) /u.test(text)
}

export function spokenValue(question, transcript, products) {
  const { field, draft } = question
  const text = normalize(transcript).replace(/[.!।]$/, '').trim()
  if (!text || ['yes', 'ok', 'okay', 'हाँ', 'हां', 'जी', 'ಹೌದು', 'ಸರಿ', 'అవును'].includes(text)) return null
  const active = products?.filter(item => item.is_active === true && item.id && item.name && item.unit) ?? []
  let value
  switch (field) {
    case 'event_type':
      return payments.get(text) ?? null
    case 'occurred_at': {
      // Bare कल and परसों have both past and future meanings.
      const offset = days.findIndex(group => group.includes(text))
      value = offset < 0 ? digits(text) : activityDates(Date.now() - offset * 86400000)[0]
      break
    }
    case 'product_id': {
      const matches = active.filter(item => {
        const name = normalize(item.name)
        return name === text || unitNames(item).some(unit => text === name + ' ' + unit)
      })
      return matches.length === 1 ? matches[0].id : null
    }
    case 'quantity': {
      const matches = active.filter(item => item.id === draft.fields.product_id)
      if (matches.length !== 1) return null
      const unit = unitNames(matches[0]).find(name => text.endsWith(' ' + name))
      value = decimal(unit ? text.slice(0, -unit.length - 1) : text)
      break
    }
    case 'received':
    case 'amount':
      value = decimal(text.replace(/^₹\s*/, '').replace(/ (rupees?|రూపాయలు|रुपये|रुपए|रुपया|ರೂಪಾಯಿ|ರೂಪಾಯಿಗಳು|ರೂ)$/, ''))
      break
    default:
      return null
  }
  return validAnswer(field, value) ? value : null
}
