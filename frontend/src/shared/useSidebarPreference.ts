import { ref } from 'vue'

const key = 'datapilot:sidebar-collapsed'
function read() {
  try {
    return localStorage.getItem(key) === '1'
  } catch {
    return false
  }
}
const collapsed = ref(read())
export function useSidebarPreference() {
  function setCollapsed(value: boolean) {
    collapsed.value = value
    try {
      localStorage.setItem(key, value ? '1' : '0')
      return true
    } catch {
      return false
    }
  }
  return { collapsed, setCollapsed }
}
