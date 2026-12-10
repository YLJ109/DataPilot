<script setup lang="ts">
// 用运行时拼接，避免 Vite 在测试环境把 public 路径当文件 URL 解析。
const logoUrl = `${import.meta.env.BASE_URL}brand/shuxi-logo.png`
</script>
<template>
  <img
    class="brand-icon"
    :src="logoUrl"
    alt=""
    aria-hidden="true"
    width="34"
    height="34"
  />
</template>
