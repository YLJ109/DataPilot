import { hasPendingInvitation } from '@/modules/organizations/invitation'
const hasUnsafeCharacters = (value: string) =>
  value.includes('\\') || Array.from(value).some((character) => character.charCodeAt(0) < 32)
// Only registered workspace routes may be a post-login destination.
export function safeReturnPath(value: unknown): string | null {
  if (
    typeof value !== 'string' ||
    !value.startsWith('/') ||
    value.startsWith('//') ||
    value.includes(' ') ||
    hasUnsafeCharacters(value)
  )
    return null
  try {
    const url = new URL(value, 'https://datapilot.invalid')
    if (url.origin !== 'https://datapilot.invalid') return null
    const decoded = decodeURIComponent(value)
    if (hasUnsafeCharacters(decoded)) return null
    if (
      !/^\/(?:analysis|chat|reports|runs|evaluations|dashboards)(?:\/[A-Za-z0-9_-]+)?\/?$/.test(
        url.pathname,
      ) &&
      !/^\/(?:datasets|sources|knowledge|workflows|teams|settings)\/?$/.test(url.pathname)
    )
      return null
    return url.pathname + url.search + url.hash
  } catch {
    return null
  }
}
export const postLoginDestination = (value: unknown) =>
  hasPendingInvitation() ? '/teams' : safeReturnPath(value) || '/analysis'
