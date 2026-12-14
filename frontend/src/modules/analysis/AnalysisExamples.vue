<script setup lang="ts">
import { NAlert, NButton } from 'naive-ui'
import type { ExampleData } from './api'
defineProps<{
  examples: ExampleData | null
  examplesLoading: boolean
  examplesError: string
  examplesNotice: string
  busy: boolean
  hasContext: boolean
}>()
const emit = defineEmits<{ load: []; choose: [question: ExampleData['questions'][number]] }>()
</script>
<template>
  <section class="example-experience" aria-label="合成示例体验">
    <NButton :loading="examplesLoading" :disabled="busy" @click="emit('load')">{{
      examples ? '重新载入示例资料' : hasContext ? '载入并切换到示例资料' : '体验示例数据'
    }}</NButton>
    <p class="example-note">使用当前账户的合成示例资料，不会自动运行分析或调用模型。</p>
    <p v-if="examples" class="example-note">
      {{
        examples.datasets
          .map(
            (item) =>
              `${item.name.replace(/^示例·/, '').replace('（合成）', '')}${item.row_count !== undefined ? ` ${item.row_count}行` : ''}`,
          )
          .join(' · ')
      }}
    </p>
    <NAlert v-if="examplesError" type="error" role="alert">{{ examplesError }}</NAlert>
    <p v-if="examplesNotice" class="example-note" role="status">{{ examplesNotice }}</p>
    <div v-if="examples" class="example-questions" aria-label="示例问题">
      <NButton
        v-for="(item, index) in examples.questions"
        :key="index"
        :disabled="examplesLoading || busy"
        @click="emit('choose', item)"
        >{{ item.title || item.question }}</NButton
      >
    </div>
    <details v-if="examples" class="example-materials">
      <summary>合成资料与用途</summary>
      <ul>
        <li v-for="item in examples.datasets" :key="item.id">
          <strong>{{ item.name }}</strong> · {{ item.purpose }}
        </li>
      </ul>
    </details>
  </section>
</template>
<style scoped>
.example-experience {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  width: min(760px, 100%);
}
.example-experience > .n-alert {
  width: 100%;
}
</style>
