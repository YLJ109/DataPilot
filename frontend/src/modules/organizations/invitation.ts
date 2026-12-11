let pendingToken = ''
export function captureInvitation(hash: string) {
  if (!hash.startsWith('#invite=')) return false
  const raw = hash.slice(8)
  pendingToken = /^[A-Za-z0-9_-]{32,200}$/.test(raw) ? raw : ''
  if (typeof window !== 'undefined')
    window.history.replaceState(
      window.history.state,
      '',
      window.location.pathname + window.location.search,
    )
  return true
}
export const hasPendingInvitation = () => !!pendingToken
export function takeInvitation() {
  const token = pendingToken
  pendingToken = ''
  return token
}
export const loginDestination = () => (hasPendingInvitation() ? '/teams' : '/analysis')
