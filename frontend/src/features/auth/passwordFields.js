export function passwordErrors({ username, password, confirmation }, registering) {
  const errors = {}
  if (/[\u0080-\u{10ffff}]/u.test(username) || !/^[a-z0-9_]{3,32}$/i.test(username.trim())) {
    errors.username = 'Use 3–32 English letters, numbers or underscores.'
  }
  // Count Unicode characters, not UTF-16 code units. Never trim a password.
  const length = [...password].length
  if (registering && (!password.trim() || length < 15 || length > 128)) {
    errors.password = 'Use 15–128 characters. Spaces alone won’t work.'
  } else if (!length || length > 128) {
    errors.password = 'Enter your password (up to 128 characters).'
  }
  if (registering && confirmation !== password) {
    errors.confirmation = 'The passwords don’t match. Please try again.'
  }
  return errors
}
