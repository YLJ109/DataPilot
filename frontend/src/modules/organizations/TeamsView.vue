<script setup lang="ts">
import { computed, watch, ref } from 'vue'
import {
  NAlert,
  NButton,
  NDrawer,
  NDrawerContent,
  NInput,
  NPagination,
  NSelect,
  NPopconfirm,
} from 'naive-ui'
import WorkspaceLayout from '@/shared/layouts/WorkspaceLayout.vue'
import AppModal from '@/shared/ui/AppModal.vue'
import AnalyticsResult from '@/modules/reports/AnalyticsResult.vue'
import type { AnalyticsCalculation } from '@/modules/reports/api'
import { useTeams } from './useTeams'
const {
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
} = useTeams()
const auditLabels: Record<string, string> = {
  organization_created: '创建团队',
  invite_created: '生成邀请',
  invite_revoked: '撤销邀请',
  invite_accepted: '接受邀请',
  member_removed: '移除或退出成员',
  member_role_changed: '调整成员身份',
  report_shared: '分享报告',
  report_read: '查看共享报告',
  report_exported: '导出共享报告',
  report_share_revoked: '撤销报告分享',
}
const scopeRows = computed(() => {
  const s = shared.value?.summary
  if (!s) return []
  const rows: [string, string][] = []
  if (s.metric) rows.push(['指标', s.metric])
  if (s.metric_kind)
    rows.push([
      '口径',
      (
        { net: '净额', gross: '销售额', quantity: '数量', orders: '订单数' } as Record<
          string,
          string
        >
      )[s.metric_kind] || s.metric_kind,
    ])
  if (s.currency || s.unit) rows.push(['单位', s.currency || s.unit || ''])
  if (s.baseline) rows.push(['基期', s.baseline.start + ' 至 ' + s.baseline.end])
  if (s.comparison) rows.push(['对比期', s.comparison.start + ' 至 ' + s.comparison.end])
  const p = s.parameters || {}
  for (const [key, label] of [
    ['columns', '统计字段'],
    ['x_column', '变量 X'],
    ['y_column', '变量 Y'],
    ['column', '分析字段'],
    ['date_column', '日期字段'],
    ['value_column', '数值字段'],
    ['frequency', '频率'],
    ['horizon', '预测步数'],
  ]) {
    const v = p[key!]
    if (v !== undefined)
      rows.push([
        label!,
        Array.isArray(v)
          ? v.join('、')
          : key === 'frequency'
            ? ({ day: '日', week: '周', month: '月' } as Record<string, string>)[String(v)] ||
              String(v)
            : String(v),
      ])
  }
  return rows
})
const sharedLimitations = computed(() =>
  Array.isArray(shared.value?.calculation.limitations)
    ? (shared.value.calculation.limitations as string[])
    : [],
)
const percent = (value: unknown) =>
  value === null || value === undefined || !Number.isFinite(Number(value))
    ? '不适用'
    : (Number(value) * 100).toFixed(2) + '%'
const groups = computed(() =>
  Array.isArray(shared.value?.calculation.groups)
    ? (shared.value.calculation.groups as {
        name: string
        baseline: string | null
        comparison: string | null
        delta: string | null
        contribution: string | null
      }[])
    : [],
)
const roles = { owner: '所有者', admin: '管理员', member: '成员' }
const statuses = { pending: '待接受', expired: '已过期', revoked: '已撤销', accepted: '已接受' }
const date = (value: string) => new Date(value).toLocaleString('zh-CN', { hour12: false })
const reportOptions = computed(() => reports.value.map((r) => ({ label: r.title, value: r.id })))
const analytics = computed(() =>
  shared.value?.analysis_kind === 'analytics' && shared.value.summary.operation !== 'anomalies'
    ? ({
        ...shared.value.calculation,
        operation: shared.value.summary.operation,
      } as AnalyticsCalculation)
    : null,
)
const sales = computed(() =>
  shared.value
    ? Object.entries(shared.value.calculation).filter(([key]) =>
        ['baseline_total', 'comparison_total', 'delta', 'growth_rate', 'currency', 'unit'].includes(
          key,
        ),
      )
    : [],
)
const statNames: Record<string, string> = {
  baseline_total: '基期值',
  comparison_total: '对比期值',
  delta: '变化值',
  growth_rate: '变化率',
  currency: '币种',
  unit: '单位',
}
const anomalyStats = computed<[string, unknown][]>(() =>
  shared.value
    ? [
        ['有效样本数', shared.value.calculation.sample_count],
        ['异常候选数', shared.value.calculation.total],
        ['下界', (shared.value.calculation.thresholds as Record<string, unknown> | null)?.lower],
        ['上界', (shared.value.calculation.thresholds as Record<string, unknown> | null)?.upper],
      ]
    : [],
)
const copied = computed(() => inviteLink.value)
const copyError = computed(() => !copied.value)
const clipboardNotice = ref('')
async function copyLink() {
  try {
    await navigator.clipboard.writeText(inviteLink.value)
    clipboardNotice.value = '邀请链接已复制。'
  } catch {
    clipboardNotice.value = '无法自动复制，请选中邀请链接后手动复制。'
  }
}
watch(inviteOpen, (open) => {
  if (!open) {
    closeInvite()
    clipboardNotice.value = ''
  }
})
watch(acceptOpen, (open) => {
  if (!open) {
    changeToken('')
  }
})
</script>
<template>
  <WorkspaceLayout section="团队" section-icon="team" section-path="/teams">
    <div class="workspace-page teams-page">
      <div class="page-toolbar">
        <NSelect
          :value="selected?.id"
          :options="teams.map((t) => ({ label: t.name, value: t.id }))"
          placeholder="选择已加入的团队"
          class="team-picker"
          :disabled="busy"
          @update:value="select"
        /><span class="grow" /><NButton
          :loading="loading"
          :disabled="busy"
          @click="selected ? refreshSelected() : load()"
          >刷新</NButton
        ><NButton :disabled="busy" @click="openAccept">接受邀请</NButton
        ><NButton type="primary" :disabled="busy" @click="createOpen = true">创建团队</NButton>
      </div>
      <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert
      ><NAlert v-if="notice" type="success" role="status">{{ notice }}</NAlert>
      <template v-if="selected"
        ><div class="page-toolbar">
          <div>
            <h1>{{ selected.name }}</h1>
            <p class="muted">{{ roles[selected.role] }} · 团队共享报告</p>
          </div>
          <span class="grow" /><NButton @click="openMembers">成员与邀请</NButton
          ><NButton v-if="canManage" @click="showAudit">操作记录</NButton
          ><NButton type="primary" @click="openShare">分享我的报告</NButton>
        </div>
        <div class="content-panel">
          <table v-if="shares.length" class="data-table" aria-label="团队共享报告">
            <thead>
              <tr>
                <th>报告名称</th>
                <th>分享时间</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in shares" :key="item.id">
                <td>{{ item.title }}</td>
                <td>{{ date(item.created_at) }}</td>
                <td>{{ item.status === 'ready' ? '可查看' : '已不可用' }}</td>
                <td>
                  <NButton text :disabled="item.status !== 'ready'" @click="viewShare(item.id)"
                    >查看</NButton
                  ><NButton
                    v-if="item.can_revoke"
                    text
                    type="error"
                    :disabled="busy"
                    @click="unshare(item.id)"
                    >撤销分享</NButton
                  >
                </td>
              </tr>
            </tbody>
          </table>
          <p v-else class="empty-state">此团队尚无共享报告。</p>
        </div>
      </template>
      <div v-else-if="!loading" class="content-panel empty-state">
        {{ teams.length ? '请选择团队查看共享报告。' : '尚未加入团队，可以创建团队或接受邀请。' }}
      </div>
    </div>
    <AppModal v-model:show="createOpen" title="创建团队" :busy="busy"
      ><form id="team-create" class="form-stack" @submit.prevent="create">
        <label
          >团队名称<NInput
            v-model:value="teamName"
            :maxlength="120"
            :disabled="busy"
            :input-props="{ 'aria-label': '团队名称' }" /></label
        ><NAlert v-if="error" type="error">{{ error }}</NAlert>
      </form>
      <template #footer
        ><NButton :disabled="busy" @click="createOpen = false">取消</NButton
        ><NButton type="primary" :loading="busy" :disabled="!teamName.trim()" @click="create"
          >创建</NButton
        ></template
      ></AppModal
    >
    <AppModal v-model:show="acceptOpen" title="接受团队邀请" :busy="busy"
      ><div class="form-stack">
        <label
          >邀请令牌<NInput
            :value="inviteToken"
            :disabled="busy"
            :maxlength="512"
            type="password"
            show-password-on="click"
            :input-props="{ 'aria-label': '邀请令牌' }"
            @update:value="changeToken"
        /></label>
        <p class="muted">
          邀请仅保留在当前页面内存中，刷新后请重新打开邀请链接。预览不会加入团队。
        </p>
        <NButton :loading="previewLoading" :disabled="busy || !inviteToken" @click="preview"
          >预览邀请</NButton
        ><NAlert v-if="error" type="error">{{ error }}</NAlert>
        <div v-if="invitePreview" class="content-panel">
          <strong>{{ invitePreview.organization.name }}</strong>
          <p>加入身份：{{ roles[invitePreview.role] }}</p>
          <p>有效期至 {{ date(invitePreview.expires_at) }}</p>
        </div>
      </div>
      <template #footer
        ><NButton :disabled="busy" @click="acceptOpen = false">取消</NButton
        ><NButton
          type="primary"
          :disabled="!invitePreview || previewLoading"
          :loading="busy"
          @click="accept"
          >确认加入团队</NButton
        ></template
      ></AppModal
    >
    <AppModal v-model:show="manageOpen" title="团队成员与邀请" :width="900" :busy="busy"
      ><NAlert v-if="error" type="error">{{ error }}</NAlert>
      <div class="page-toolbar">
        <span>团队成员</span><span class="grow" /><NButton
          v-if="canManage"
          @click="inviteOpen = true"
          >生成邀请</NButton
        >
      </div>
      <table class="data-table" aria-label="团队成员">
        <thead>
          <tr>
            <th>邮箱</th>
            <th>身份</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="member in selected?.members" :key="member.user_id">
            <td>{{ member.email }}</td>
            <td>{{ roles[member.role] }}</td>
            <td>
              <NSelect
                v-if="canChange(member) && selected?.role === 'owner'"
                :value="member.role"
                :disabled="busy"
                :options="[
                  { label: '管理员', value: 'admin' },
                  { label: '成员', value: 'member' },
                ]"
                @update:value="(value) => changeRole(member, value)"
              /><NPopconfirm v-if="canRemove(member)" @positive-click="remove(member)"
                ><template #trigger
                  ><NButton text type="error" :disabled="busy">移除或退出</NButton></template
                >确认移出该成员？离开后将无法访问团队共享报告。</NPopconfirm
              >
            </td>
          </tr>
        </tbody>
      </table>
      <template v-if="canManage"
        ><h3>邀请记录</h3>
        <table v-if="invites.length" class="data-table">
          <thead>
            <tr>
              <th>身份</th>
              <th>有效期</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in invites" :key="item.id">
              <td>{{ roles[item.role] }}</td>
              <td>{{ date(item.expires_at) }}</td>
              <td>{{ statuses[item.status] }}</td>
              <td>
                <NButton
                  v-if="item.status === 'pending' && item.can_revoke"
                  text
                  type="error"
                  :disabled="busy"
                  @click="revokeInvitation(item.id)"
                  >撤销</NButton
                >
              </td>
            </tr>
          </tbody>
        </table>
        <p v-else class="muted">尚无邀请。</p></template
      ></AppModal
    >
    <AppModal v-model:show="inviteOpen" title="生成团队邀请" :busy="busy"
      ><div class="form-stack">
        <label
          >加入身份<NSelect
            v-model:value="inviteRole"
            :disabled="busy || !!inviteLink"
            :options="
              selected?.role === 'owner'
                ? [
                    { label: '成员', value: 'member' },
                    { label: '管理员', value: 'admin' },
                  ]
                : [{ label: '成员', value: 'member' }]
            "
        /></label>
        <p class="muted">
          链接仅本次显示，请手动复制给受邀人，不会发送邮件。关闭后可撤销并重新生成。
        </p>
        <NAlert v-if="error" type="error">{{ error }}</NAlert
        ><template v-if="inviteLink"
          ><label
            >邀请链接<NInput
              :value="inviteLink"
              readonly
              :input-props="{ 'aria-label': '邀请链接' }" /></label
          ><NButton :disabled="copyError" @click="copyLink">复制邀请链接</NButton>
          <p role="status">{{ clipboardNotice }}</p></template
        >
      </div>
      <template #footer
        ><NButton :disabled="busy" @click="closeInvite">关闭</NButton
        ><NButton v-if="!inviteLink" type="primary" :loading="busy" @click="generateInvite"
          >生成一次性链接</NButton
        ></template
      ></AppModal
    >
    <AppModal v-model:show="shareOpen" title="分享我的报告" :busy="busy"
      ><div class="form-stack">
        <p class="muted">
          分享报告标题、结论正文与汇总统计，正文可能包含业务信息，请确认共享范围。不授予原始数据、SQL及知识附件访问权限。服务端会再次核验报告。
        </p>
        <label
          >搜索报告<NInput
            v-model:value="reportSearch"
            :disabled="busy"
            @keyup.enter="loadReports(true)" /></label
        ><NButton :loading="reportsLoading" @click="loadReports(true)">搜索</NButton
        ><label
          >我的已发布报告<NSelect
            v-model:value="reportId"
            :options="reportOptions"
            :disabled="busy"
            :loading="reportsLoading" /></label
        ><NPagination
          v-if="reportTotal > 20"
          v-model:page="reportPage"
          :page-count="Math.ceil(reportTotal / 20)"
          :disabled="busy || reportsLoading"
          @update:page="loadReports(false)"
        /><NAlert v-if="error" type="error">{{ error }}</NAlert>
      </div>
      <template #footer
        ><NButton :disabled="busy" @click="shareOpen = false">取消</NButton
        ><NButton type="primary" :loading="busy" :disabled="!reportId" @click="share"
          >确认分享</NButton
        ></template
      ></AppModal
    >
    <NDrawer v-model:show="detailOpen" :width="940"
      ><NDrawerContent title="团队共享报告" closable
        ><p v-if="sharedLoading">正在读取报告…</p>
        <NAlert v-if="error" type="error">{{ error }}</NAlert
        ><template v-if="shared"
          ><div class="page-toolbar">
            <h2>{{ shared.title }}</h2>
            <span class="grow" /><NButton :loading="busy" @click="exportReport">导出 JSON</NButton>
          </div>
          <p class="muted">报告生成于 {{ date(shared.created_at) }} · 仅显示授权共享结果</p>
          <dl class="shared-stats">
            <div v-for="[label, value] in scopeRows" :key="label">
              <dt>{{ label }}</dt>
              <dd>{{ value }}</dd>
            </div>
          </dl>
          <ul class="shared-claims">
            <li v-for="(claim, index) in shared.claims" :key="index">
              <span v-if="claim.kind !== 'observation'" class="muted"
                >{{ claim.kind === 'hypothesis' ? '待验证假设' : '限制' }} · </span
              >{{ claim.text }}
            </li>
          </ul>
          <AnalyticsResult v-if="analytics" :result="analytics" /><template
            v-else-if="shared.analysis_kind === 'analytics'"
            ><h3>异常统计</h3>
            <dl class="shared-stats">
              <div v-for="[key, value] in anomalyStats" :key="key">
                <dt>{{ key }}</dt>
                <dd>{{ key === 'growth_rate' ? percent(value) : (value ?? '不适用') }}</dd>
              </div>
            </dl>
            <p class="muted">异常候选不等于错误，团队共享不包含记录明细。</p></template
          >
          <dl v-else class="shared-stats">
            <div v-for="[key, value] in sales" :key="key">
              <dt>{{ statNames[key] }}</dt>
              <dd>{{ key === 'growth_rate' ? percent(value) : (value ?? '不适用') }}</dd>
            </div>
          </dl>
          <table v-if="shared.analysis_kind === 'sales' && groups.length" class="data-table">
            <thead>
              <tr>
                <th>分组</th>
                <th>基期</th>
                <th>对比期</th>
                <th>变化</th>
                <th>变化贡献率</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(group, index) in groups" :key="index">
                <td>{{ group.name }}</td>
                <td>{{ group.baseline ?? '不适用' }}</td>
                <td>{{ group.comparison ?? '不适用' }}</td>
                <td>{{ group.delta ?? '不适用' }}</td>
                <td>{{ percent(group.contribution) }}</td>
              </tr>
            </tbody>
          </table>
          <ul v-if="!analytics && sharedLimitations.length" class="muted">
            <li v-for="(item, index) in sharedLimitations" :key="index">{{ item }}</li>
          </ul></template
        ></NDrawerContent
      ></NDrawer
    >
    <NDrawer v-model:show="auditOpen" :width="900"
      ><NDrawerContent title="团队操作记录" closable
        ><table v-if="audit.length" class="data-table">
          <thead>
            <tr>
              <th>时间</th>
              <th>操作</th>
              <th>操作人</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in audit" :key="item.id">
              <td>{{ date(item.created_at) }}</td>
              <td>{{ auditLabels[item.action] || '其他操作' }}</td>
              <td>
                {{
                  selected?.members.find((m) => m.user_id === item.actor_id)?.email || '历史成员'
                }}
              </td>
            </tr>
          </tbody>
        </table>
        <p v-else class="empty-state">尚无操作记录。</p></NDrawerContent
      ></NDrawer
    >
  </WorkspaceLayout>
</template>
<style scoped>
.team-picker {
  width: 280px;
}
.teams-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.teams-page h1 {
  margin: 0;
  font-size: 22px;
}
.shared-claims {
  line-height: 1.9;
  padding-left: 20px;
}
.shared-stats {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
}
.shared-stats dt {
  color: var(--ink-3);
}
.shared-stats dd {
  margin: 6px 0;
  font-size: 20px;
}
</style>
