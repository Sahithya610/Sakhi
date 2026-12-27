// Keep the requested page and entry mode intact while access is unresolved.
export function resolveDestination(destination, session) {
  if (destination.page === 'Home') return destination
  if (session.status === 'guest') return { page: 'Login' }
  if (session.status !== 'authenticated') return { page: 'Session' }
  if (session.identity?.onboarding_required !== false) return { page: 'Setup' }
  return destination
}
