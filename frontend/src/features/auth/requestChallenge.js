import { ApiError } from '../../services/api.js'
import { requestOtp } from '../../services/auth.js'

export async function requestChallenge(number, signal) {
  const challenge = await requestOtp('+91' + number, signal)
  if (!challenge?.challenge_id || !Number.isFinite(Date.parse(challenge.resend_at)) ||
      !Number.isFinite(Date.parse(challenge.expires_at)) || challenge.delivery !== 'simulated' ||
      typeof challenge.sms_sent !== 'boolean' || typeof challenge.whatsapp_sent !== 'boolean') {
    throw new ApiError(200, 'invalid_response', 'Incomplete verification challenge.')
  }
  return challenge
}

export function requestErrorMessage(error) {
  if (error instanceof ApiError) {
    switch (error.status) {
      case 422: return 'Please check your mobile number and try again.'
      case 429: return 'Too many requests. Please wait before trying again.'
      case 503: return 'The code service is unavailable. Please try again later.'
      case 0:
      case 403: return 'Unable to connect. Check your connection and the local demo address, then try again.'
    }
  }
  return 'Something went wrong requesting your code. Please try again.'
}
