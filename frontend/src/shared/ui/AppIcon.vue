<script setup lang="ts">
defineProps<{
  name:
    | 'search'
    | 'refresh'
    | 'plus'
    | 'database'
    | 'logout'
    | 'upload'
    | 'download'
    | 'edit'
    | 'trash'
    | 'file'
    | 'dashboard'
    | 'user'
    | 'chevron-left'
    | 'chevron-right'
    | 'close'
    | 'menu'
    | 'check'
    | 'alert'
    | 'sparkle'
    | 'chat'
    | 'book'
    | 'chart'
    | 'activity'
    | 'clipboard'
    | 'settings'
    | 'plug'
    | 'workflow'
    | 'team'
}>()
const paths: Record<string, string> = {
  team: 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75',
  workflow: 'M4 3h6v6H4V3ZM14 15h6v6h-6v-6ZM7 9v9h7M10 6h7v9',
  plug: 'M9 3v5M15 3v5M7 8h10v4a5 5 0 0 1-10 0V8ZM12 17v4M5 8h14',
  chat: 'M21 11a8 8 0 0 1-8 8H7l-5 3 2-6a8 8 0 0 1-1-5 8 8 0 0 1 8-8h2a8 8 0 0 1 8 8ZM8 10h8M8 14h5',
  book: 'M12 5C8 2 4 3 2 4v16c3-2 7-2 10 0 3-2 7-2 10 0V4c-2-1-6-2-10 1ZM12 5v15',
  chart: 'M4 3v18h17M8 16v-5M13 16V7M18 16v-8',
  activity: 'M3 12h4l3-8 4 16 3-8h4',
  clipboard: 'M9 4H5v18h14V4h-4M9 2h6v5H9V2ZM8 12l2 2 5-4M8 18h8',
  settings:
    'M9 3h6l1 3 3 1 2 5-2 5-3 1-1 3H9l-1-3-3-1-2-5 2-5 3-1 1-3ZM15 12a3 3 0 1 0-6 0 3 3 0 0 0 6 0Z',
  upload: 'M12 16V3M7 8l5-5 5 5M4 16v5h16v-5',
  download: 'M12 3v13M7 11l5 5 5-5M4 17v4h16v-4',
  edit: 'M15 4l5 5M4 20l5-1L21 7l-5-5L4 14v6Z',
  trash: 'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7',
  file: 'M14 2H5v20h14V7l-5-5ZM14 2v6h5M8 12h8M8 16h6',
  search: 'M21 21l-5-5M19 10a9 9 0 1 1-18 0 9 9 0 0 1 18 0',
  refresh: 'M20 7v5h-5M4 17v-5h5M5.5 6a8 8 0 0 1 13 1L20 12M4 12l1.5 5a8 8 0 0 0 13 1',
  plus: 'M12 5v14M5 12h14',
  database:
    'M20 6c0 2-4 4-8 4S4 8 4 6s4-4 8-4 8 2 8 4ZM4 6v12c0 2 4 4 8 4s8-2 8-4V6M4 12c0 2 4 4 8 4s8-2 8-4',
  logout: 'M9 4H4v16h5M14 8l4 4-4 4M8 12h12',
  dashboard: 'M3 3h7v7H3V3Zm0 11h7v7H3v-7Zm11-11h7v7h-7V3Zm0 11h7v7h-7v-7Z',
  user: 'M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8',
  'chevron-left': 'M15 18l-6-6 6-6',
  'chevron-right': 'M9 18l6-6-6-6',
  close: 'M18 6 6 18M6 6l12 12',
  menu: 'M3 6h18M3 12h18M3 18h18',
  check: 'M20 6 9 17l-5-5',
  alert:
    'M12 9v4M12 17h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z',
  sparkle: 'M12 2l2.2 6.2L20 10l-5.8 1.8L12 18l-2.2-6.2L4 10l5.8-1.8L12 2Z',
}
</script>
<template>
  <svg
    class="app-icon"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.7"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <path :d="paths[name]" />
  </svg>
</template>
<style scoped>
.app-icon {
  width: 16px;
  height: 16px;
  flex-shrink: 0;
  vertical-align: -3px;
}
</style>
