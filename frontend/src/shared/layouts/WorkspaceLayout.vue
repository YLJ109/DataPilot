<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { useSessionStore } from '@/modules/identity/session'
import { useSidebarPreference } from '@/shared/useSidebarPreference'
import BrandMark from '@/shared/ui/BrandMark.vue'
import AppIcon from '@/shared/ui/AppIcon.vue'

type IconName =
  | 'database'
  | 'file'
  | 'dashboard'
  | 'user'
  | 'chat'
  | 'book'
  | 'chart'
  | 'activity'
  | 'clipboard'
  | 'settings'
  | 'plug'
  | 'workflow'
  | 'team'

const props = withDefaults(
  defineProps<{
    section?: string
    sectionIcon?: IconName
    sectionPath?: string
    /** 让内容区填满视口高度，由页面内部自行滚动（主从双栏布局用） */
    fill?: boolean
  }>(),
  { section: '数据集', sectionIcon: 'database', sectionPath: '/datasets', fill: false },
)

const session = useSessionStore()
const router = useRouter()

const navigationGroups: {
  label: string
  path: string
  icon: IconName
  pages: { label: string; path: string }[]
}[] = [
  { label: '智能体对话', path: '/analysis', icon: 'chat', pages: [] },
  {
    label: '数据管理',
    path: '/datasets',
    icon: 'database',
    pages: [
      { label: '数据集', path: '/datasets' },
      { label: '数据库连接', path: '/sources' },
    ],
  },
  { label: '知识库', path: '/knowledge', icon: 'book', pages: [] },
  {
    label: '分析成果',
    path: '/reports',
    icon: 'chart',
    pages: [
      { label: '报告', path: '/reports' },
      { label: '业务看板', path: '/dashboards' },
    ],
  },
  {
    label: '自动化',
    path: '/workflows',
    icon: 'workflow',
    pages: [
      { label: '分析工作流', path: '/workflows' },
      { label: '执行历史', path: '/runs' },
    ],
  },
  {
    label: '设置',
    path: '/settings',
    icon: 'settings',
    pages: [
      { label: '账户与偏好', path: '/settings' },
      { label: '成员与共享', path: '/teams' },
    ],
  },
]
const primaryNav = navigationGroups.slice(0, 5)
const activeGroup = computed(
  () =>
    navigationGroups.find(
      (group) =>
        group.path === props.sectionPath ||
        group.pages.some((page) => page.path === props.sectionPath),
    ) || (props.sectionPath === '/evaluations' ? navigationGroups[5] : undefined),
)
const secondaryNav = computed(() =>
  props.sectionPath === '/evaluations'
    ? [
        { label: '返回设置', path: '/settings' },
        { label: '评测中心', path: '/evaluations' },
      ]
    : activeGroup.value?.pages || [],
)

const { collapsed, setCollapsed } = useSidebarPreference()
const mobileOpen = ref(false)
function toggleCollapse() {
  setCollapsed(!collapsed.value)
}

const initial = computed(() => session.user?.email.charAt(0).toUpperCase() || '—')

async function signOut() {
  await session.signOut()
  if (session.phase === 'ready') await router.replace('/login')
}
</script>

<template>
  <div
    class="workspace"
    :class="{
      'is-collapsed': collapsed,
      'is-mobile-open': mobileOpen,
      'is-fill': props.fill,
    }"
  >
    <button
      v-if="mobileOpen"
      class="native-button workspace-scrim"
      type="button"
      aria-label="关闭导航"
      @click="mobileOpen = false"
    />

    <aside class="workspace-sidebar">
      <div class="sidebar-head">
        <RouterLink
          class="workspace-brand"
          to="/"
          title="DataPilot · 数智领航"
          aria-label="DataPilot · 数智领航"
        >
          <BrandMark />
          <span class="brand-text"><strong>DataPilot</strong><small>数智领航</small></span>
        </RouterLink>
        <button
          class="native-button sidebar-collapse"
          type="button"
          :aria-label="collapsed ? '展开侧栏' : '收起侧栏'"
          :title="collapsed ? '展开侧栏' : '收起侧栏'"
          @click="toggleCollapse"
        >
          <AppIcon :name="collapsed ? 'chevron-right' : 'chevron-left'" />
        </button>
      </div>

      <nav class="sidebar-nav" aria-label="主导航">
        <p class="nav-group-label">工作台</p>
        <RouterLink
          v-for="item in primaryNav"
          :key="item.path"
          :to="item.path"
          :title="item.label"
          :class="{ 'is-current': activeGroup?.path === item.path }"
          :aria-current="activeGroup?.path === item.path ? 'page' : undefined"
        >
          <AppIcon :name="item.icon" />
          <span class="nav-text">{{ item.label }}</span>
        </RouterLink>
        <p class="nav-group-label">账户</p>
        <RouterLink
          to="/settings"
          title="设置"
          :class="{ 'is-current': activeGroup?.path === '/settings' }"
          :aria-current="activeGroup?.path === '/settings' ? 'page' : undefined"
        >
          <AppIcon name="settings" />
          <span class="nav-text">设置</span>
        </RouterLink>
      </nav>

      <div class="workspace-account">
        <div class="account-person">
          <span class="avatar" aria-hidden="true">{{ initial }}</span>
          <span class="account-info">
            <span class="account-email" :title="session.user?.email">
              {{ session.user?.email || '账户' }}
            </span>
            <span class="account-sub">已登录</span>
          </span>
        </div>
        <button
          class="native-button secondary account-logout"
          :disabled="session.loggingOut"
          @click="signOut"
        >
          <AppIcon name="logout" />
          <span class="nav-text">{{ session.loggingOut ? '退出中…' : '退出登录' }}</span>
        </button>
        <p v-if="session.phase === 'error'" class="notice error" role="alert">
          {{ session.message }}
          <button class="native-button text-button" @click="signOut">重试</button>
        </p>
      </div>
    </aside>

    <div class="workspace-body">
      <header class="workspace-topbar">
        <button
          class="native-button topbar-menu"
          type="button"
          aria-label="打开导航"
          @click="mobileOpen = true"
        >
          <AppIcon name="menu" />
        </button>
        <div class="workspace-location">
          <AppIcon :name="activeGroup?.icon || props.sectionIcon" />
          <span class="location-section">{{ activeGroup?.label || props.section }}</span>
          <template v-if="$slots.context">
            <span class="location-divider">/</span>
            <slot name="context" />
          </template>
        </div>
        <div v-if="$slots.search" class="workspace-topbar-search"><slot name="search" /></div>
        <div class="workspace-topbar-actions"><slot name="actions" /></div>
      </header>
      <nav
        v-if="secondaryNav.length"
        class="workspace-subnav"
        :aria-label="`${activeGroup?.label || props.section}导航`"
      >
        <RouterLink
          v-for="page in secondaryNav"
          :key="page.path"
          :to="page.path"
          :class="{ 'is-current': props.sectionPath === page.path }"
          :aria-current="props.sectionPath === page.path ? 'page' : undefined"
          >{{ page.label }}</RouterLink
        >
      </nav>
      <main class="workspace-main">
        <div class="workspace-content"><slot /></div>
      </main>
    </div>
  </div>
</template>

<style scoped>
.workspace-subnav {
  display: flex;
  flex-shrink: 0;
  gap: 8px;
  margin: 0 var(--page-padding, 24px);
  padding: 0 0 8px;
  border-bottom: 1px solid var(--line);
}
.workspace-subnav a {
  padding: 9px 16px;
  border-radius: 8px;
  color: var(--ink-3);
  font-size: var(--text-sm);
  text-decoration: none;
}
.workspace-subnav a.is-current {
  background: var(--brand-50);
  color: var(--brand-700);
  font-weight: 600;
}
.workspace-subnav a:focus-visible {
  outline: 2px solid var(--brand-500);
  outline-offset: 2px;
}

.workspace {
  display: grid;
  grid-template-columns: var(--sidebar-w) minmax(0, 1fr);
  min-height: 100dvh;
  transition: grid-template-columns var(--dur-slow) var(--ease);
}
.workspace.is-collapsed {
  grid-template-columns: 92px minmax(0, 1fr);
}

/* 填满视口：页面内部滚动，整页不出现滚动条 */
.workspace.is-fill {
  height: 100dvh;
  min-height: 0;
  overflow: hidden;
}
.workspace.is-fill .workspace-body {
  min-height: 0;
}
.workspace.is-fill .workspace-main {
  min-height: 0;
  overflow: hidden;
}
.workspace.is-fill .workspace-content {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}
.workspace.chat-layout.is-fill .workspace-main {
  display: flex;
  flex-direction: column;
}
.workspace.chat-layout.is-fill .workspace-content {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
  height: auto;
  max-width: none;
}

/* ---------- 侧栏 ---------- */
.workspace-sidebar {
  position: sticky;
  top: 20px;
  display: flex;
  flex-direction: column;
  height: calc(100dvh - 40px);
  margin: 20px 0 20px 20px;
  padding: 16px 12px;
  background: rgba(255, 255, 255, 0.94);
  border: 1px solid rgba(255, 255, 255, 0.95);
  border-radius: var(--radius-xl);
  box-shadow: 0 8px 32px rgba(58, 88, 144, 0.04);
  overflow: hidden;
}
.sidebar-head {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 18px;
  min-width: 0;
}
.workspace-brand {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
  height: 40px;
  padding: 0 6px;
  font-size: 19px;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: var(--ink-1);
  text-decoration: none;
  border-radius: var(--radius);
  flex: 1;
}
.workspace-brand:hover {
  color: var(--ink-1);
  background: var(--subtle);
}
.workspace-brand :deep(.brand-icon) {
  width: 28px;
  height: 28px;
}
.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.25;
  overflow: hidden;
  white-space: nowrap;
  transition: opacity var(--dur) var(--ease);
}
.brand-text strong {
  font-size: 17px;
}
.brand-text small {
  font-size: 11px;
  font-weight: 400;
  color: var(--ink-3);
}
.sidebar-collapse {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  min-height: 28px;
  padding: 0;
  flex-shrink: 0;
  background: transparent;
  border: 1px solid var(--line);
  color: var(--ink-3);
  border-radius: var(--radius-sm);
}
.sidebar-collapse:hover:not(:disabled) {
  background: var(--subtle);
  color: var(--ink-1);
}

.sidebar-nav {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.nav-group-label {
  margin: 14px 0 4px;
  padding: 0 8px;
  color: var(--ink-4);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
  white-space: nowrap;
}
.sidebar-nav a {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  height: 42px;
  padding: 0 12px;
  border-radius: 12px;
  color: var(--ink-3);
  font-size: var(--text-base);
  font-weight: 500;
  text-decoration: none;
  white-space: nowrap;
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}
.sidebar-nav a:hover {
  background: var(--subtle);
  color: var(--ink-1);
}
.sidebar-nav a.is-current {
  background: linear-gradient(105deg, #eef4ff, #e5edff);
  color: var(--brand-700);
  font-weight: 600;
  box-shadow:
    inset 0 0 0 1px #e0e9fb,
    0 3px 8px rgba(71, 109, 188, 0.04);
}
.sidebar-nav a:focus-visible {
  outline: 2px solid var(--brand-500);
  outline-offset: 1px;
}
.nav-text {
  overflow: hidden;
  transition: opacity var(--dur) var(--ease);
}

/* ---------- 账户区 ---------- */
.workspace-account {
  margin-top: auto;
  display: grid;
  gap: 10px;
  min-width: 0;
  padding-top: 14px;
  border-top: 1px solid var(--line-soft);
}
.account-person {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
  padding: 4px 6px;
  border-radius: var(--radius);
}
.avatar {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  flex-shrink: 0;
  border-radius: var(--radius-pill);
  background: var(--brand-100);
  color: var(--brand-700);
  font-size: var(--text-sm);
  font-weight: 600;
}
.account-info {
  display: grid;
  min-width: 0;
  line-height: 1.35;
}
.account-email {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--text-sm);
  color: var(--ink-2);
}
.account-sub {
  font-size: 11px;
  color: var(--ink-4);
}
.account-logout {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  min-height: 34px;
  font-size: var(--text-sm);
}

/* ---------- 折叠态 ---------- */
.workspace.is-collapsed .brand-text,
.workspace.is-collapsed .nav-text,
.workspace.is-collapsed .nav-group-label,
.workspace.is-collapsed .account-info {
  display: none;
}
.workspace.is-collapsed .sidebar-head {
  flex-direction: column;
  gap: 6px;
}
.workspace.is-collapsed .workspace-brand {
  justify-content: center;
  padding: 0;
  flex: none;
}
.workspace.is-collapsed .sidebar-nav a,
.workspace.is-collapsed .account-logout {
  justify-content: center;
  padding: 0;
}
.workspace.is-collapsed .account-person {
  justify-content: center;
}
.workspace.is-collapsed .workspace-sidebar {
  padding-left: 10px;
  padding-right: 10px;
}
.workspace.is-collapsed .sidebar-nav a.is-current::before {
  left: -10px;
}

/* ---------- 主体 ---------- */
.workspace-body {
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.workspace-topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  height: var(--topbar-h);
  min-height: var(--topbar-h);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  padding: 0 var(--page-padding);
  background: transparent;
}
.topbar-menu {
  display: none;
  width: 34px;
  height: 34px;
  min-height: 34px;
  padding: 0;
  background: transparent;
  color: var(--ink-2);
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
}
.topbar-menu:hover:not(:disabled) {
  background: var(--subtle);
}
.workspace-location {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
  max-width: 340px;
  font-size: 16px;
  color: var(--ink-3);
}
.workspace-location :deep(strong) {
  font-weight: 600;
  color: var(--ink-1);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.location-section {
  font-weight: 600;
  color: var(--ink-1);
  white-space: nowrap;
}
.location-divider {
  color: var(--ink-4);
}
.workspace-topbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.workspace-topbar-search {
  flex: 1;
  min-width: 160px;
  max-width: 400px;
  margin-left: auto;
}
.workspace-topbar-search :deep(form) {
  width: 100%;
}
.workspace-topbar-search :deep(.toolbar-search) {
  width: 100%;
  max-width: 100%;
  background: rgba(255, 255, 255, 0.8);
}
.workspace-main {
  flex: 1;
  min-width: 0;
  padding: var(--page-padding);
}
.workspace-content {
  width: 100%;
  margin: 0;
  min-width: 0;
}
.workspace-scrim {
  display: none;
}

/* ---------- 平板与手机：抽屉式侧栏 ---------- */
@media (max-width: 1023px) {
  .workspace.chat-layout.is-fill {
    display: flex;
    flex-direction: column;
    height: 100dvh;
    min-height: 0;
    overflow: hidden;
  }
  .workspace.chat-layout.is-fill .workspace-body {
    flex: 1;
    min-height: 0;
    height: 100%;
  }
  .workspace,
  .workspace.is-collapsed {
    display: block;
  }
  .workspace.is-fill {
    height: auto;
    min-height: 100dvh;
    overflow: visible;
  }
  .workspace.is-fill .workspace-main {
    overflow: visible;
  }
  .workspace.is-fill .workspace-content {
    display: block;
    height: auto;
  }
  .workspace-sidebar {
    position: fixed;
    top: 0;
    left: 0;
    z-index: 60;
    width: var(--sidebar-w);
    transform: translateX(-100%);
    transition: transform var(--dur-slow) var(--ease-out);
    box-shadow: var(--shadow-xl);
  }
  .workspace.is-mobile-open .workspace-sidebar {
    transform: translateX(0);
  }
  .workspace.is-collapsed .brand-text,
  .workspace.is-collapsed .nav-text,
  .workspace.is-collapsed .nav-group-label,
  .workspace.is-collapsed .account-info {
    display: revert;
  }
  .workspace.is-collapsed .sidebar-head {
    flex-direction: row;
  }
  .workspace.is-collapsed .workspace-brand {
    justify-content: flex-start;
    padding: 0 6px;
    flex: 1;
  }
  .workspace.is-collapsed .sidebar-nav a,
  .workspace.is-collapsed .account-logout {
    justify-content: flex-start;
    padding: 0 10px;
  }
  .workspace.is-collapsed .account-person {
    justify-content: flex-start;
  }
  .workspace.is-collapsed .workspace-sidebar {
    padding: 14px 12px;
  }
  .sidebar-collapse {
    display: none;
  }
  .workspace-scrim {
    display: block;
    position: fixed;
    inset: 0;
    z-index: 50;
    padding: 0;
    min-height: 0;
    border: 0;
    background: rgba(15, 23, 42, 0.42);
    cursor: pointer;
  }
  .topbar-menu {
    display: grid;
    place-items: center;
  }
  .workspace-topbar {
    padding: 0 16px;
    gap: 12px;
  }
  .workspace-main {
    padding: 16px;
  }
}
</style>
