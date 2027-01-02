import { activityStatus } from './activities.js'
import { selectedDraft } from './review.js'
import { translate } from '../../i18n/translate.js'
import { responseLanguage } from '../../services/sarvam.js'

// Derive narration only for the current selection, never from a previous turn.
export function reviewNarration(message, locale) {
  const draft = selectedDraft(message)
  if (!draft || message.question || draft.status !== 'pending') return
  const { batch } = message
  if (activityStatus(batch, draft) !== 'Ready for review') return
  const inventory = batch.inventory?.[draft.id]
  if (inventory?.review_id) return translate(locale,
    'Review the stock change and sale together. Neither has been recorded yet.')
  const text = batch.read_backs?.[draft.id]
  if (typeof text === 'string' && text.trim() && responseLanguage(text, locale) === locale) {
    return text
  }
  return translate(locale, 'Please check these details before you confirm.')
}
