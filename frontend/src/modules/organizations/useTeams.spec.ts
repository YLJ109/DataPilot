import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { useSessionStore } from '@/modules/identity/session'
import { listReports } from '@/modules/reports/api'
import * as api from './api'
import { useTeams } from './useTeams'
import { takeInvitation } from './invitation'
vi.mock('./api', () => ({
  listTeams: vi.fn<typeof api.listTeams>(),
  updateMember: vi.fn<typeof api.updateMember>(),
  getTeam: vi.fn<typeof api.getTeam>(),
  listShares: vi.fn<typeof api.listShares>(),
  previewInvite: vi.fn<typeof api.previewInvite>(),
  acceptInvite: vi.fn<typeof api.acceptInvite>(),
  createInvite: vi.fn<typeof api.createInvite>(),
  listInvites: vi.fn<typeof api.listInvites>(),
  shareReport: vi.fn<typeof api.shareReport>(),
  getSharedReport: vi.fn<typeof api.getSharedReport>(),
}))
vi.mock('@/modules/reports/api', () => ({ listReports: vi.fn<typeof listReports>() }))
let wrapper: VueWrapper, state: ReturnType<typeof useTeams>
const member = {
  user_id: 'me',
  email: 'me@example.com',
  role: 'member' as const,
  created_at: '2026-01-01',
}
const team = {
  id: 'team',
  name: '真实团队',
  role: 'owner' as const,
  created_at: '2026-01-01',
  members: [
    { ...member, role: 'owner' as const },
    member,
    { ...member, user_id: 'admin', role: 'admin' as const },
  ],
}
beforeEach(async () => {
  vi.resetAllMocks()
  takeInvitation()
  setActivePinia(createPinia())
  useSessionStore().user = { id: 'me', email: 'me@example.com', created_at: '2026-01-01' }
  vi.mocked(api.listTeams).mockResolvedValue([team])
  vi.mocked(api.getTeam).mockResolvedValue(team)
  vi.mocked(api.listShares).mockResolvedValue([])
  vi.mocked(api.listInvites).mockResolvedValue([])
  wrapper = mount(
    defineComponent({
      setup() {
        state = useTeams()
        return () => h('div')
      },
    }),
  )
  await flushPromises()
})
afterEach(() => wrapper.unmount())
it('权限尊重owner不可移除降级，admin只管理member', async () => {
  await state.select('team')
  expect(state.canChange(team.members[0]!)).toBe(false)
  expect(state.canRemove(team.members[0]!)).toBe(false)
  state.selected.value = { ...team, role: 'admin' }
  expect(state.canChange(member)).toBe(true)
  expect(state.canChange(team.members[2]!)).toBe(false)
  state.selected.value = { ...team, role: 'member' }
  expect(state.canManage.value).toBe(false)
  expect(state.canChange(member)).toBe(false)
  expect(state.canRemove(member)).toBe(true)
})
it('预览必须显式确认才加入，修改token清除旧预览，接受后清内存', async () => {
  vi.mocked(api.previewInvite).mockResolvedValue({
    organization: { id: 'team', name: '真实团队' },
    role: 'member',
    expires_at: '2027-01-01',
  })
  state.changeToken('abcdefghijklmnop')
  await state.preview()
  expect(api.acceptInvite).not.toHaveBeenCalled()
  state.changeToken('differenttoken123')
  expect(state.invitePreview.value).toBeNull()
  await state.accept()
  expect(api.acceptInvite).not.toHaveBeenCalled()
  await state.preview()
  vi.mocked(api.acceptInvite).mockResolvedValue(team)
  await state.accept()
  expect(api.acceptInvite).toHaveBeenCalledWith('differenttoken123')
  expect(state.inviteToken.value).toBe('')
  expect(state.acceptOpen.value).toBe(false)
})
it('邀请生成仅fragment且关闭立即清链接', async () => {
  await state.select('team')
  vi.mocked(api.createInvite).mockResolvedValue({
    id: 'invite',
    role: 'member',
    status: 'pending',
    created_at: '2026-01-01',
    expires_at: '2027-01-01',
    can_revoke: true,
    token: 'abcdefghijklmnop',
  })
  await state.generateInvite()
  expect(state.inviteLink.value).toContain('/teams#invite=abcdefghijklmnop')
  expect(state.inviteLink.value).not.toContain('?')
  state.closeInvite()
  expect(state.inviteLink.value).toBe('')
})
it('共享报告读取失败清旧内容，不生成替代结果', async () => {
  await state.select('team')
  state.shared.value = { id: 'old' } as api.SharedContent
  vi.mocked(api.getSharedReport).mockRejectedValue(new Error('共享报告已失效'))
  await state.viewShare('share')
  expect(state.shared.value).toBeNull()
  expect(state.error.value).toBe('共享报告已失效')
})
it('本人报告选择用服务端搜索分页，实际分享只发送选中报告标识', async () => {
  await state.select('team')
  vi.mocked(listReports).mockResolvedValue({ items: [], total: 45, page: 2, page_size: 20 })
  state.reportSearch.value = '汇总'
  state.reportPage.value = 2
  await state.loadReports()
  expect(listReports).toHaveBeenLastCalledWith(2, '汇总')
  expect(state.reportTotal.value).toBe(45)
  state.reportId.value = 'own-report'
  vi.mocked(api.shareReport).mockResolvedValue({
    id: 'share',
    title: '真实共享',
    created_at: '2026-01-01',
    status: 'ready',
    can_revoke: true,
  })
  await state.share()
  expect(api.shareReport).toHaveBeenCalledWith('team', 'own-report')
})
it('较晚邀请预览响应不能覆盖新输入', async () => {
  let finish!: (v: api.InvitePreview) => void
  vi.mocked(api.previewInvite).mockReturnValue(new Promise((resolve) => (finish = resolve)))
  state.changeToken('abcdefghijklmnop')
  const pending = state.preview()
  state.changeToken('differenttoken123')
  finish({ organization: { id: 'old', name: '旧团队' }, role: 'member', expires_at: '2027-01-01' })
  await pending
  expect(state.invitePreview.value).toBeNull()
  expect(state.previewLoading.value).toBe(false)
})

it('成员更新处理中刷新不清空团队，完成后仍读取原团队', async () => {
  await state.select('team')
  let finish!: (m: api.Member) => void
  vi.mocked(api.updateMember).mockReturnValue(new Promise((resolve) => (finish = resolve)))
  const action = state.changeRole(member, 'admin')
  expect(state.busy.value).toBe(true)
  vi.mocked(api.getTeam).mockClear()
  await state.refreshSelected()
  expect(state.selected.value?.id).toBe('team')
  expect(api.getTeam).not.toHaveBeenCalled()
  finish({ ...member, role: 'admin' })
  await action
  expect(api.getTeam).toHaveBeenLastCalledWith('team')
  expect(state.error.value).toBe('')
})
it('快速切换团队旧响应不得覆盖新团队', async () => {
  let old!: (v: api.TeamDetail) => void
  vi.mocked(api.getTeam).mockReturnValueOnce(new Promise((resolve) => (old = resolve)))
  const pending = state.select('old')
  vi.mocked(api.getTeam).mockResolvedValueOnce({ ...team, id: 'new', name: '新团队' })
  await state.select('new')
  old({ ...team, id: 'old', name: '旧团队' })
  await pending
  expect(state.selected.value?.id).toBe('new')
})
