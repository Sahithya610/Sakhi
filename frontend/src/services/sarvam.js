import { speechLocales } from '../i18n/locales.js'
import { apiRequest, ApiError } from './api.js'

export const audioFormats = {
  'audio/webm': 'webm', 'audio/ogg': 'ogg', 'audio/mp4': 'm4a',
  'audio/wav': 'wav', 'audio/mpeg': 'mp3',
}
export const maxBytes = 5 * 1024 * 1024
const cooldowns = new Map()

const scripts = {
  'te-IN': /\p{Script=Telugu}/u,
  'hi-IN': /\p{Script=Devanagari}/u,
  'kn-IN': /\p{Script=Kannada}/u,
}

export function responseLanguage(text, locale) {
  // Prefer the selected regional voice when several scripts appear together.
  if (scripts[locale]?.test(text)) return locale
  return speechLocales.find(code => scripts[code]?.test(text)) ?? 'en-IN'
}

export function voiceError(error) {
  if (error.code === 'transcription_unavailable') return 'Transcription is unavailable. Type your message or try recording later.'
  if (error.code === 'speech_unavailable') return 'Voice playback is unavailable. Read the response here or try again later.'
  if (error.code === 'invalid_audio' && error.status === 200) return 'Voice was interrupted. Try again or use text.'
  if (error.code === 'unsupported_language') return 'Please speak English, Telugu, Hindi or Kannada, or type instead.'
  if (error.code === 'language_undetected') return 'Language unclear. Try recording again or type instead.'
  if (error.status === 429) return Number(error.retryAfter) > 0
    ? 'Please wait ' + error.retryAfter + ' seconds before trying again.'
    : 'Voice limit reached. Please try later.'
  return ({
    401: 'Please sign in again.',
    403: 'Your session needs refreshing. Please try again after it refreshes.',
    422: 'Check the language, length and content, or use text instead.',
    502: 'The voice service could not complete this request.',
    503: 'Voice is unavailable right now. You can still use text.',
    504: 'The voice request timed out. Try again or use text.',
    0: 'Cannot reach voice services. Check your connection.',
  })[error.status] || 'Voice was interrupted. Try again or use text.'
}

async function request(kind, body, signal) {
  const seconds = Math.ceil((cooldowns.get(kind) - Date.now()) / 1000)
  if (seconds > 0) throw new ApiError(429, 'rate_limited', '', [], String(seconds))
  try {
    return await apiRequest('/speech/' + kind, {
      method: 'POST', body, timezone: 'Asia/Kolkata',
      signal: AbortSignal.any([signal, AbortSignal.timeout(35000)]),
      responseType: kind === 'tts' ? 'mp3' : 'json',
    })
  } catch (error) {
    if (error.status === 429 && Number(error.retryAfter) > 0) {
      cooldowns.set(kind, Date.now() + Number(error.retryAfter) * 1000)
    }
    throw error
  }
}

export async function transcribe(blob, signal, hint = 'unknown') {
  const extension = audioFormats[blob.type.split(';')[0]]
  if (!extension || !blob.size || blob.size > maxBytes || (hint !== 'unknown' && !speechLocales.includes(hint))) {
    throw new ApiError(422, 'invalid_audio', 'Invalid recording.')
  }
  const form = new FormData()
  form.append('file', blob, 'recording.' + extension)
  form.append('language_code', hint)
  const result = await request('stt', form, signal)
  if (typeof result?.transcript !== 'string' || !result.transcript.trim() ||
      !speechLocales.includes(result.language_code)) throw new ApiError(502, 'invalid_response', '')
  return result
}

export function playbackWarning(text) {
  if (typeof text !== 'string' || !text.trim() || /[{}]|\b(otp|password|bearer|passcode|api[-_ ]?key)\b|^\s*\[|(?:\d[ -]?){10}|\b[\da-f]{8}-[\da-f-]{27}\b/i.test(text)) {
    return 'This message is available as text only.'
  }
  if ([...text].length > 1000) return 'This response exceeds the 1,000-character voice limit. Please read it here.'
}

export function synthesize(text, locale, signal) {
  if (playbackWarning(text, locale)) throw new ApiError(422, 'invalid_text', '')
  return request('tts', { text, language_code: responseLanguage(text, locale) }, signal)
}
