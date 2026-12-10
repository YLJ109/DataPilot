<script setup lang="ts">
import { nextTick } from 'vue'
import { NButton, NInput } from 'naive-ui'
import AppIcon from './AppIcon.vue'
defineProps<{ modelValue: string; label: string; placeholder?: string; maxlength?: number }>()
const emit = defineEmits<{ 'update:modelValue': [value: string]; search: [] }>()
async function clear() {
  await nextTick()
  emit('search')
}
</script>
<template>
  <NInput
    class="toolbar-search"
    :value="modelValue"
    clearable
    :placeholder="placeholder || label"
    :input-props="{ 'aria-label': label, type: 'search', maxlength: maxlength || 200 }"
    @update:value="emit('update:modelValue', $event)"
    @keydown.enter.prevent="emit('search')"
    @clear="clear"
  >
    <template #prefix
      ><NButton text :aria-label="label" @click="emit('search')"><AppIcon name="search" /></NButton
    ></template>
  </NInput>
</template>
<style scoped>
.toolbar-search {
  width: 320px;
  max-width: 100%;
  min-width: 180px;
  flex: 0 1 320px;
}
</style>
