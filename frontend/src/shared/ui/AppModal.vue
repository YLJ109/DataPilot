<script setup lang="ts">
import { NModal } from 'naive-ui'
withDefaults(defineProps<{ show: boolean; title: string; width?: number; busy?: boolean }>(), {
  width: 600,
  busy: false,
})
const emit = defineEmits<{ 'update:show': [value: boolean] }>()
</script>
<template>
  <NModal
    :show="show"
    preset="card"
    :title="title"
    class="app-modal"
    role="dialog"
    aria-modal="true"
    :aria-label="title"
    :style="{ width: `${width}px` }"
    :mask-closable="!busy"
    :close-on-esc="!busy"
    :closable="!busy"
    @update:show="(value) => !busy && emit('update:show', value)"
  >
    <slot />
    <template v-if="$slots.footer" #footer
      ><div class="modal-actions"><slot name="footer" /></div
    ></template>
  </NModal>
</template>
<style>
.app-modal.n-card {
  max-width: calc(100vw - 32px);
  max-height: calc(100dvh - 32px);
  display: flex;
  flex-direction: column;
  border-radius: var(--radius-lg);
}
.app-modal > .n-card-header {
  flex-shrink: 0;
  border-bottom: 1px solid var(--line-soft);
}
.app-modal > .n-card-content {
  min-height: 0;
  overflow: auto;
  padding-top: 20px;
}
.app-modal > .n-card__footer {
  flex-shrink: 0;
  border-top: 1px solid var(--line-soft);
  padding-top: 16px;
}
.modal-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  flex-wrap: wrap;
}
.app-modal .form-stack {
  margin: 0;
  gap: 16px;
  max-width: none;
}
</style>
