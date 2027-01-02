import { translate } from '../../i18n/translate.js'

// The API sends a list, not a field-to-question map. Only use known templates
// for this field and locale. Never speak arbitrary unresolved provider notes.
const templates = {
  'hi-IN': {
    occurred_at: 'लेनदेन किस तारीख को हुआ?',
    product_id: 'कौन सा उत्पाद और पंजीकृत इकाई सही है?',
    quantity: 'मात्रा कितनी थी?',
    amount: 'कुल राशि कितनी थी?',
    event_type: 'पूरी रकम मिली, पूरी उधार है या कुछ रकम मिली?',
  },
  'kn-IN': {
    occurred_at: 'ವಹಿವಾಟು ಯಾವ ದಿನಾಂಕದಂದು ನಡೆಯಿತು?',
    product_id: 'ಯಾವ ಉತ್ಪನ್ನ ಮತ್ತು ನೋಂದಾಯಿತ ಘಟಕ ಸರಿಯಾಗಿದೆ?',
    quantity: 'ಪ್ರಮಾಣ ಎಷ್ಟು?',
    amount: 'ಒಟ್ಟು ಮೊತ್ತ ಎಷ್ಟು?',
    event_type: 'ಪೂರ್ಣ ಹಣ ಸಿಕ್ಕಿದೆಯೇ, ಸಂಪೂರ್ಣ ಸಾಲವೇ ಅಥವಾ ಭಾಗಶಃ ಪಾವತಿಯೇ?',
  },
}

export function questionText(question, locale) {
  const { help, field, draft, text } = question
  if (field === 'stock_count') return translate(locale, text, question.inventory)
  if (field === 'product_id' && text.includes('{unit}')) {
    return translate(locale, text, { product: help.suggested_product_name, unit: help.suggested_unit })
  }
  if (field === 'amount' && text.includes('{product}') && help?.resolved_product_name) {
    const quantity = String(draft.fields.quantity).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
    return translate(locale, text, { quantity, product: help.resolved_product_name })
  }
  const prompt = templates[locale]?.[field]
  if (prompt && help?.draft_id === draft?.id && draft?.missing_fields?.includes(field) &&
      !draft.contradictions?.length && ['edit', 'review_payment'].includes(help.action) &&
      Array.isArray(help.questions) && help.questions.includes(prompt)) return prompt
  return translate(locale, text)
}
