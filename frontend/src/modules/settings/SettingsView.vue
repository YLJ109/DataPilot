<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { useSidebarPreference } from '@/shared/useSidebarPreference'
import AppIcon from '@/shared/ui/AppIcon.vue'
import WorkspaceLayout from '@/shared/layouts/WorkspaceLayout.vue'
import { useSessionStore } from '@/modules/identity/session'

const session = useSessionStore()
const router = useRouter()

const { collapsed: sidebarCollapsed, setCollapsed } = useSidebarPreference()
let hintTimer: ReturnType<typeof setTimeout> | undefined
const savedHint = ref('')

const email = computed(() => session.user?.email || '—')
const initial = computed(() => session.user?.email.charAt(0).toUpperCase() || '—')
const accountName = computed(() => {
  const value = session.user?.email || ''
  return value.includes('@') ? value.split('@')[0] : value || '—'
})

function saveSidebarPreference() {
  savedHint.value = setCollapsed(sidebarCollapsed.value)
    ? '已保存'
    : '本次已生效，浏览器禁止保存偏好'
  clearTimeout(hintTimer)
  hintTimer = setTimeout(() => (savedHint.value = ''), 2600)
}
onBeforeUnmount(() => clearTimeout(hintTimer))

async function signOut() {
  await session.signOut()
  if (session.phase === 'ready') await router.replace('/login')
}
</script>

<template>
  <WorkspaceLayout section="设置" section-icon="settings" section-path="/settings">
    <template #context><strong>账户与偏好</strong></template>

    <div class="settings-grid">
      <section class="panel settings-card">
        <header class="card-head">
          <h2>账户</h2>
          <span class="badge reference">已登录</span>
        </header>
        <div class="profile">
          <span class="profile-avatar" aria-hidden="true">{{ initial }}</span>
          <div class="profile-body">
            <p class="profile-name">{{ accountName }}</p>
            <p class="profile-email" :title="email">{{ email }}</p>
          </div>
        </div>
        <dl class="profile-meta">
          <div>
            <dt>登录方式</dt>
            <dd>邮箱与密码</dd>
          </div>
          <div>
            <dt>会话状态</dt>
            <dd>{{ session.phase === 'ready' ? '正常' : session.phase }}</dd>
          </div>
        </dl>
        <p v-if="session.phase === 'error'" class="notice error" role="alert">
          {{ session.message }}
        </p>
        <button
          class="native-button secondary danger-text"
          type="button"
          :disabled="session.loggingOut"
          @click="signOut"
        >
          <AppIcon name="logout" /> {{ session.loggingOut ? '退出中…' : '退出登录' }}
        </button>
      </section>

      <section class="panel settings-card">
        <header class="card-head">
          <h2>外观</h2>
        </header>
        <label class="setting-row">
          <span class="setting-copy">
            <span class="setting-title">收起侧栏</span>
            <span class="setting-desc">只显示图标，为内容区腾出横向空间。</span>
          </span>
          <input
            v-model="sidebarCollapsed"
            type="checkbox"
            class="native-control switch"
            @change="saveSidebarPreference"
          />
        </label>
        <p v-if="savedHint" class="setting-hint" role="status">{{ savedHint }}</p>
        <div class="setting-row static">
          <span class="setting-copy">
            <span class="setting-title">主题</span>
            <span class="setting-desc">当前使用亮色主题，跟随统一设计变量。</span>
          </span>
          <span class="badge">亮色</span>
        </div>
      </section>

      <section class="panel settings-card">
        <header class="card-head"><h2>成员与共享</h2></header>
        <p class="setting-desc">管理团队成员、邀请及已分享的报告。</p>
        <RouterLink class="settings-link" to="/teams"
          >进入成员与共享<AppIcon name="chevron-right"
        /></RouterLink>
      </section>

      <details class="panel settings-card advanced-tools">
        <summary>高级工具</summary>
        <p class="setting-desc">评测中心用于分析质量评估。</p>
        <RouterLink class="settings-link" to="/evaluations"
          >进入评测中心<AppIcon name="chevron-right"
        /></RouterLink>
      </details>

      <section class="panel settings-card">
        <header class="card-head">
          <h2>关于</h2>
        </header>
        <dl class="profile-meta">
          <div>
            <dt>产品</dt>
            <dd>DataPilot · 数智领航</dd>
          </div>
          <div>
            <dt>定位</dt>
            <dd>数据分析与知识检索平台</dd>
          </div>
        </dl>
      </section>
    </div>
  </WorkspaceLayout>
</template>

<style scoped>
.settings-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--section-gap);
  align-items: start;
}
.settings-card {
  padding: var(--panel-padding);
}
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}
.card-head h2 {
  margin: 0;
  font-size: var(--text-base);
  font-weight: 600;
}
.settings-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
  font-size: var(--text-sm);
}
.advanced-tools summary {
  cursor: pointer;
  color: var(--ink-1);
  font-size: var(--text-base);
  font-weight: 600;
}
.advanced-tools summary:focus-visible {
  outline: 2px solid var(--brand-500);
  outline-offset: 4px;
}
.profile {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 14px;
  margin-bottom: 16px;
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  background: var(--subtle);
}
.profile-avatar {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  flex-shrink: 0;
  border-radius: var(--radius-pill);
  background: var(--brand-100);
  color: var(--brand-700);
  font-size: var(--text-lg);
  font-weight: 700;
}
.profile-body {
  min-width: 0;
}
.profile-name {
  margin: 0;
  font-size: var(--text-base);
  font-weight: 600;
}
.profile-email {
  margin: 2px 0 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--ink-3);
  font-size: var(--text-sm);
}
.profile-meta {
  display: grid;
  gap: 10px;
  margin: 0 0 18px;
}
.profile-meta div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--line-soft);
}
.profile-meta div:last-child {
  border-bottom: 0;
  padding-bottom: 0;
}
.profile-meta dt {
  color: var(--ink-3);
  font-size: var(--text-sm);
}
.profile-meta dd {
  margin: 0;
  color: var(--ink-1);
  font-size: var(--text-sm);
  font-weight: 500;
  text-align: right;
  overflow-wrap: anywhere;
}
.danger-text {
  color: var(--danger-text);
  border-color: var(--danger-line);
  background: var(--surface);
}
.danger-text:hover:not(:disabled) {
  background: var(--danger-bg);
  border-color: #fda29b;
  color: var(--danger-text);
}
.setting-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 0;
  border-bottom: 1px solid var(--line-soft);
}
.setting-row:last-of-type {
  border-bottom: 0;
}
.setting-row.static {
  cursor: default;
}
.setting-copy {
  display: grid;
  gap: 2px;
  min-width: 0;
}
.setting-title {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--ink-1);
}
.setting-desc {
  color: var(--ink-3);
  font-size: var(--text-xs);
  line-height: 1.5;
}
.setting-hint {
  margin: 6px 0 0;
  color: var(--success);
  font-size: var(--text-xs);
}
.switch {
  appearance: none;
  width: 40px;
  height: 22px;
  min-height: 22px;
  padding: 0;
  flex-shrink: 0;
  border: 0;
  border-radius: var(--radius-pill);
  background: #d5dde8;
  cursor: pointer;
  position: relative;
  transition: background-color var(--dur) var(--ease);
}
.switch::after {
  content: '';
  position: absolute;
  top: 3px;
  left: 3px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #fff;
  box-shadow: var(--shadow-sm);
  transition: transform var(--dur) var(--ease);
}
.switch:checked {
  background: var(--brand-600);
}
.switch:checked::after {
  transform: translateX(18px);
}
.switch:focus-visible {
  outline: 2px solid var(--brand-500);
  outline-offset: 2px;
}

@media (max-width: 860px) {
  .settings-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
