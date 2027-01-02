export function codeDigits(text, length) {
  return text.replace(/\D/g, '').slice(0, length)
}

export function maskedMobile(number) {
  return `+91 ••• ••• ${number.slice(-4)}`
}

// The caller supplies an absolute time in milliseconds when a cooldown applies.
export function remainingSeconds(resendAt, now) {
  return Math.max(0, Math.ceil((resendAt - now) / 1000))
}
