<script setup lang="ts">
import type { SourceQueryEvidence } from './api'
defineProps<{ evidence: SourceQueryEvidence }>()
</script>
<template>
  <section class="source-query-evidence">
    <h3>数据库冻结来源</h3>
    <p>快照：{{ evidence.snapshot_id }}</p>
    <p>物理表：{{ evidence.tables.map((t) => `${t.schema_name}.${t.table_name}`).join('、') }}</p>
    <p>冻结时间：{{ new Date(evidence.created_at).toLocaleString('zh-CN') }}</p>
    <p v-if="!evidence.source_id" class="muted">原连接已删除，冻结查询审计保留。</p>
    <details>
      <summary>查看已确认查询</summary>
      <pre>{{ evidence.sql }}</pre>
    </details>
    <p class="muted">报告基于固定快照，不随原数据库变化。</p>
  </section>
</template>
<style scoped>
.source-query-evidence {
  border-top: 1px solid var(--line);
  padding-top: 16px;
  margin-top: 20px;
}
.source-query-evidence p {
  font-size: 12px;
  overflow-wrap: anywhere;
}
.source-query-evidence pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  background: var(--canvas);
  padding: 16px;
  border-radius: var(--radius-md);
  font-size: 12px;
  line-height: 1.8;
}
.source-query-evidence summary {
  cursor: pointer;
  color: var(--primary);
  font-size: 12px;
}
</style>
