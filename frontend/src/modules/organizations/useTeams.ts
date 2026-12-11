import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useSessionStore } from '@/modules/identity/session'
import { listReports, type Report } from '@/modules/reports/api'
import { takeInvitation } from './invitation'
import * as api from './api'
export function useTeams() {
  const session = useSessionStore()
  const teams = ref<api.Team[]>([]),
    selected = ref<api.TeamDetail | null>(null),
    shares = ref<api.SharedReport[]>([]),
    invites = ref<api.Invite[]>([]),
    audit = ref<api.Audit[]>([])
  const loading = ref(false),
    busy = ref(false),
    error = ref(''),
    notice = ref('')
  let teamSerial = 0,
    detailSerial = 0,
    reportSerial = 0,
    previewSerial = 0
  const createOpen = ref(false),
    teamName = ref(''),
    manageOpen = ref(false),
    inviteOpen = ref(false),
    inviteRole = ref<'member' | 'admin'>('member'),
    inviteLink = ref(''),
    acceptOpen = ref(false),
    inviteToken = ref(''),
    invitePreview = ref<api.InvitePreview | null>(null),
    previewLoading = ref(false),
    shareOpen = ref(false),
    reportId = ref<string | null>(null),
    reports = ref<Report[]>([]),
    reportPage = ref(1),
    reportTotal = ref(0),
    reportSearch = ref(''),
    reportsLoading = ref(false),
    detailOpen = ref(false),
    shared = ref<api.SharedContent | null>(null),
    sharedLoading = ref(false),
    auditOpen = ref(false)
  const canManage = computed(
    () => selected.value?.role === 'owner' || selected.value?.role === 'admin',
  )
  const canChange = (member: api.Member) =>
    member.role !== 'owner' &&
    (selected.value?.role === 'owner' ||
      (selected.value?.role === 'admin' && member.role === 'member'))
  const canRemove = (member: api.Member) =>
    member.role !== 'owner' && (member.user_id === session.user?.id || canChange(member))
  const text = (e: unknown) => (e instanceof Error ? e.message : '操作失败，请重试')
  async function act(operation: () => Promise<void>) {
    if (busy.value) return
    busy.value = true
    error.value = ''
    notice.value = ''
    try {
      await operation()
    } catch (e) {
      error.value = text(e)
    } finally {
      busy.value = false
    }
  }
  async function load() {
    const seq = ++teamSerial
    loading.value = true
    error.value = ''
    try {
      const rows = await api.listTeams()
      if (seq === teamSerial) teams.value = rows
    } catch (e) {
      if (seq === teamSerial) error.value = text(e)
    } finally {
      if (seq === teamSerial) loading.value = false
    }
  }
  async function select(id: string) {
    const seq = ++detailSerial
    selected.value = null
    shares.value = []
    invites.value = []
    audit.value = []
    shared.value = null
    detailOpen.value = false
    inviteLink.value = ''
    loading.value = true
    error.value = ''
    try {
      const row = await api.getTeam(id)
      const reports = await api.listShares(id)
      if (seq !== detailSerial) return
      selected.value = row
      shares.value = reports
    } catch (e) {
      if (seq === detailSerial) error.value = text(e)
    } finally {
      if (seq === detailSerial) loading.value = false
    }
  }
  async function refreshSelected() {
    if (busy.value) return
    if (selected.value) await select(selected.value.id)
    await load()
  }
  const create = () =>
    act(async () => {
      await api.createTeam(teamName.value.trim())
      createOpen.value = false
      teamName.value = ''
      await load()
    })
  async function openMembers() {
    if (!selected.value) return
    manageOpen.value = true
    await act(async () => {
      selected.value = await api.getTeam(selected.value!.id)
      if (canManage.value) invites.value = await api.listInvites(selected.value!.id)
    })
  }
  const changeRole = (member: api.Member, role: 'member' | 'admin') =>
    act(async () => {
      if (!selected.value || !canChange(member)) return
      const id = selected.value.id
      await api.updateMember(id, member.user_id, role)
      const result = await api.getTeam(id)
      if (selected.value?.id === id) selected.value = result
    })
  const remove = (member: api.Member) =>
    act(async () => {
      if (!selected.value || !canRemove(member)) return
      const id = selected.value.id
      await api.removeMember(id, member.user_id)
      if (member.user_id === session.user?.id) {
        manageOpen.value = false
        selected.value = null
        shares.value = []
        await load()
      } else selected.value = await api.getTeam(id)
    })
  const generateInvite = () =>
    act(async () => {
      if (!selected.value) return
      inviteLink.value = ''
      const result = await api.createInvite(selected.value.id, inviteRole.value)
      inviteLink.value = `${window.location.origin}${import.meta.env.BASE_URL}teams#invite=${encodeURIComponent(result.token)}`
      invites.value = await api.listInvites(selected.value.id)
    })
  function closeInvite() {
    inviteOpen.value = false
    inviteLink.value = ''
  }
  const revokeInvitation = (id: string) =>
    act(async () => {
      if (!selected.value) return
      await api.revokeInvite(selected.value.id, id)
      invites.value = await api.listInvites(selected.value.id)
    })
  function openAccept() {
    acceptOpen.value = true
    invitePreview.value = null
    error.value = ''
  }
  async function preview() {
    const seq = ++previewSerial
    invitePreview.value = null
    previewLoading.value = true
    error.value = ''
    try {
      const result = await api.previewInvite(inviteToken.value)
      if (seq === previewSerial) invitePreview.value = result
    } catch (e) {
      if (seq === previewSerial) error.value = text(e)
    } finally {
      if (seq === previewSerial) previewLoading.value = false
    }
  }
  function changeToken(value: string) {
    inviteToken.value = value
    invitePreview.value = null
    previewSerial++
    previewLoading.value = false
  }
  const accept = () =>
    act(async () => {
      if (!invitePreview.value) return
      const team = await api.acceptInvite(inviteToken.value)
      inviteToken.value = ''
      invitePreview.value = null
      acceptOpen.value = false
      await load()
      await select(team.id)
      notice.value = '已加入团队。'
    })
  async function loadReports(reset = false) {
    if (reset) reportPage.value = 1
    const seq = ++reportSerial
    reportsLoading.value = true
    try {
      const result = await listReports(reportPage.value, reportSearch.value.trim())
      if (seq === reportSerial) {
        reports.value = result.items.filter((r) => r.status === 'published')
        reportTotal.value = result.total
      }
    } catch (e) {
      if (seq === reportSerial) error.value = text(e)
    } finally {
      if (seq === reportSerial) reportsLoading.value = false
    }
  }
  function openShare() {
    shareOpen.value = true
    reportId.value = null
    reportSearch.value = ''
    void loadReports(true)
  }
  const share = () =>
    act(async () => {
      if (!selected.value || !reportId.value) return
      await api.shareReport(selected.value.id, reportId.value)
      shares.value = await api.listShares(selected.value.id)
      shareOpen.value = false
      notice.value = '报告已分享，团队成员可查看授权结果。'
    })
  async function viewShare(id: string) {
    if (!selected.value) return
    const team = selected.value.id
    const seq = ++detailSerial
    shared.value = null
    detailOpen.value = true
    sharedLoading.value = true
    error.value = ''
    try {
      const result = await api.getSharedReport(team, id)
      if (seq === detailSerial) shared.value = result
    } catch (e) {
      if (seq === detailSerial) error.value = text(e)
    } finally {
      if (seq === detailSerial) sharedLoading.value = false
    }
  }
  const unshare = (id: string) =>
    act(async () => {
      if (!selected.value) return
      await api.revokeShare(selected.value.id, id)
      shares.value = await api.listShares(selected.value.id)
      if (shared.value?.id === id) {
        detailOpen.value = false
        shared.value = null
      }
    })
  const exportReport = () =>
    act(async () => {
      if (!selected.value || !shared.value) return
      const result = await api.exportSharedReport(selected.value.id, shared.value.id)
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' }),
      )
      const link = document.createElement('a')
      link.href = url
      link.download = '团队报告.json'
      link.click()
      URL.revokeObjectURL(url)
    })
  const showAudit = () =>
    act(async () => {
      if (!selected.value) return
      audit.value = await api.listAudit(selected.value.id)
      auditOpen.value = true
    })
  onMounted(() => {
    void load()
    const token = takeInvitation()
    if (token) {
      inviteToken.value = token
      openAccept()
      void preview()
    }
  })
  onBeforeUnmount(() => {
    teamSerial++
    detailSerial++
    reportSerial++
    previewSerial++
    inviteToken.value = ''
    inviteLink.value = ''
  })
  return {
    teams,
    selected,
    shares,
    invites,
    audit,
    loading,
    busy,
    error,
    notice,
    createOpen,
    teamName,
    manageOpen,
    inviteOpen,
    inviteRole,
    inviteLink,
    acceptOpen,
    inviteToken,
    invitePreview,
    previewLoading,
    shareOpen,
    reportId,
    reports,
    reportPage,
    reportTotal,
    reportSearch,
    reportsLoading,
    detailOpen,
    shared,
    sharedLoading,
    auditOpen,
    canManage,
    canChange,
    canRemove,
    load,
    select,
    refreshSelected,
    create,
    openMembers,
    changeRole,
    remove,
    generateInvite,
    closeInvite,
    revokeInvitation,
    openAccept,
    preview,
    changeToken,
    accept,
    loadReports,
    openShare,
    share,
    viewShare,
    unshare,
    exportReport,
    showAudit,
  }
}
