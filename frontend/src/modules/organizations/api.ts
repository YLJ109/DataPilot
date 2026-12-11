import { http, responseData as data } from '@/shared/http'
export type Role = 'owner' | 'admin' | 'member'
export interface Team {
  id: string
  name: string
  role: Role
  created_at: string
}
export interface Member {
  user_id: string
  email: string
  role: Role
  created_at: string
}
export interface TeamDetail extends Team {
  members: Member[]
}
export interface Invite {
  can_revoke: boolean
  id: string
  role: 'admin' | 'member'
  created_at: string
  expires_at: string
  status: 'pending' | 'expired' | 'revoked' | 'accepted'
}
export interface InvitePreview {
  organization: { id: string; name: string }
  role: 'admin' | 'member'
  expires_at: string
}
export interface SharedReport {
  can_revoke: boolean
  id: string
  title: string
  created_at: string
  status: 'ready' | 'unavailable'
}
export interface SharedContent {
  id: string
  title: string
  created_at: string
  analysis_kind: 'sales' | 'analytics'
  claims: { text: string; kind: string }[]
  calculation: Record<string, unknown>
  summary: {
    metric_kind?: string
    parameters?: Record<string, unknown>
    unit?: string
    metric?: string
    currency?: string
    baseline?: { start: string; end: string }
    comparison?: { start: string; end: string }
    operation?: string
  }
}
export interface Audit {
  id: string
  actor_id: string
  action: string
  target_id: string
  created_at: string
  request_id: string
}
const base = '/organizations'
export const listTeams = () => data(http.get<Team[]>(base))
export const createTeam = (name: string) => data(http.post<Team>(base, { name }))
export const getTeam = (id: string) => data(http.get<TeamDetail>(`${base}/${id}`))
export const listInvites = (id: string) => data(http.get<Invite[]>(`${base}/${id}/invites`))
export const createInvite = (id: string, role: 'admin' | 'member') =>
  data(http.post<Invite & { token: string }>(`${base}/${id}/invites`, { role }))
export const revokeInvite = (id: string, invite: string) =>
  data(http.delete<void>(`${base}/${id}/invites/${invite}`))
export const previewInvite = (token: string) =>
  data(http.post<InvitePreview>(`${base}/preview-invite`, { token }))
export const acceptInvite = (token: string) =>
  data(http.post<Team>(`${base}/accept-invite`, { token }))
export const updateMember = (id: string, user: string, role: 'admin' | 'member') =>
  data(http.patch<Member>(`${base}/${id}/members/${user}`, { role }))
export const removeMember = (id: string, user: string) =>
  data(http.delete<void>(`${base}/${id}/members/${user}`))
export const listShares = (id: string) => data(http.get<SharedReport[]>(`${base}/${id}/reports`))
export const shareReport = (id: string, report_id: string) =>
  data(http.post<SharedReport>(`${base}/${id}/reports`, { report_id }))
export const getSharedReport = (id: string, share: string) =>
  data(http.get<SharedContent>(`${base}/${id}/reports/${share}`))
export const revokeShare = (id: string, share: string) =>
  data(http.delete<void>(`${base}/${id}/reports/${share}`))
export const exportSharedReport = (id: string, share: string) =>
  data(http.get<SharedContent>(`${base}/${id}/reports/${share}/export`))
export const listAudit = (id: string) => data(http.get<Audit[]>(`${base}/${id}/audit`))
