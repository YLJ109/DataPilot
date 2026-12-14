<script setup lang="ts">
import BrandMark from '@/shared/ui/BrandMark.vue'
</script>

<template>
  <main class="account-shell">
    <section class="account-panel">
      <header class="account-brand">
        <BrandMark />
        <span>DataPilot · 数智领航</span>
      </header>
      <section class="account-form"><slot /></section>
    </section>
  </main>
</template>

<style scoped>
.account-shell {
  display: grid;
  place-items: center;
  min-height: 100dvh;
  padding: 32px 24px;
  background: var(--canvas);
}
.account-panel {
  width: min(420px, calc(100vw - 48px));
  min-height: auto;
  padding: 36px;
  display: flex;
  flex-direction: column;
  gap: 28px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
}
.account-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 22px;
  font-weight: 600;
}
.account-brand :deep(img) {
  width: 32px;
  height: 32px;
}
.account-form {
  width: 100%;
}
</style>
