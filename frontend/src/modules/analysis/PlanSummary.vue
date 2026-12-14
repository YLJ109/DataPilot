<script setup lang="ts">
import { NCollapse, NCollapseItem } from 'naive-ui'
import { analyticsMethodLabel, type Plan } from './api'
import { planText } from './planText'
defineProps<{ plan: Plan }>()
const parameterLabels: Record<string, string> = {
  columns: '统计字段',
  x_column: 'X 字段',
  y_column: 'Y 字段',
  column: '检测字段',
  date_column: '日期字段',
  value_column: '数值字段',
  frequency: '汇总粒度',
  horizon: '预测期数',
}
const trendLabel: Record<string, string> = { none: '无', day: '日', week: '周', month: '月' }
</script>
<template>
  <div class="plan-summary">
    <template v-if="plan.analysis_kind === 'source_query'"
      ><h3>只读查询</h3>
      <p>{{ plan.definition }}</p>
      <p class="muted">
        查询表：{{ plan.tables.map((t) => `${t.schema_name}.${t.table_name}`).join('、') }}
      </p>
      <pre class="query-sql">{{ plan.sql }}</pre></template
    ><template v-else-if="plan.analysis_kind === 'analytics'"
      ><h3>{{ analyticsMethodLabel[plan.operation] }}</h3>
      <p>{{ planText(plan) }}</p>
      <dl class="info-grid">
        <div v-for="(value, key) in plan.parameters" :key="key">
          <dt>{{ parameterLabels[key] || key }}</dt>
          <dd>
            {{
              Array.isArray(value)
                ? value.join('、') || '全部适用字段'
                : key === 'frequency'
                  ? trendLabel[String(value)] || value
                  : value
            }}
          </dd>
        </div>
      </dl></template
    ><template v-else
      ><p class="plan-definition">{{ plan.definition }}</p>
      <dl class="info-grid">
        <div>
          <dt>指标</dt>
          <dd>{{ plan.metric }}</dd>
        </div>
        <div>
          <dt>币种</dt>
          <dd>{{ plan.currency }}</dd>
        </div>
        <div>
          <dt>基期</dt>
          <dd>{{ plan.baseline.start }} 至 {{ plan.baseline.end }}</dd>
        </div>
        <div>
          <dt>对比期</dt>
          <dd>{{ plan.comparison.start }} 至 {{ plan.comparison.end }}</dd>
        </div>
        <div>
          <dt>分组</dt>
          <dd>{{ plan.dimension_columns?.join('、') || plan.dimension_column || '不分组' }}</dd>
        </div>
        <div>
          <dt>趋势粒度</dt>
          <dd>{{ trendLabel[plan.trend || 'none'] }}</dd>
        </div>
      </dl>
      <NCollapse>
        <NCollapseItem title="字段与过滤规则" name="columns">
          <dl class="info-grid">
            <div>
              <dt>日期字段</dt>
              <dd>{{ plan.date_column }}</dd>
            </div>
            <div>
              <dt>金额字段</dt>
              <dd>{{ plan.amount_column }}</dd>
            </div>
            <div v-if="plan.order_column">
              <dt>订单标识</dt>
              <dd>{{ plan.order_column }}</dd>
            </div>
            <div v-if="plan.refund_column">
              <dt>退款字段</dt>
              <dd>{{ plan.refund_column }}</dd>
            </div>
            <div v-if="plan.subtract_columns?.length">
              <dt>其他扣减</dt>
              <dd>{{ plan.subtract_columns.join('、') }}</dd>
            </div>
            <div v-for="(values, column) in plan.filters" :key="column">
              <dt>{{ column }}</dt>
              <dd>{{ values.join('、') }}</dd>
            </div>
          </dl>
          <p v-if="!Object.keys(plan.filters).length" class="muted">未设置过滤条件</p>
        </NCollapseItem>
        <NCollapseItem v-if="plan.joins?.length" title="关联数据" name="joins">
          <dl v-for="join in plan.joins" :key="join.version_id" class="info-grid">
            <div>
              <dt>{{ join.alias }} · {{ join.kind === 'refund' ? '退款汇总' : '字段查找' }}</dt>
              <dd>{{ join.left_key }} → {{ join.right_key }}</dd>
            </div>
            <div v-if="join.amount_column">
              <dt>金额字段</dt>
              <dd>{{ join.amount_column }}</dd>
            </div>
            <div>
              <dt>冻结版本</dt>
              <dd>{{ join.version_id }}</dd>
            </div>
          </dl>
        </NCollapseItem>
        <NCollapseItem v-if="plan.evidence_ids.length" title="知识引用标识" name="sources"
          ><p v-for="id in plan.evidence_ids" :key="id" class="muted">{{ id }}</p></NCollapseItem
        >
      </NCollapse>
    </template>
    <ul v-if="plan.limitations.length" class="plan-limitations">
      <li v-for="item in plan.limitations" :key="item">{{ item }}</li>
    </ul>
  </div>
</template>
<style scoped>
.plan-definition {
  margin: 0;
  line-height: 1.8;
}
.plan-limitations {
  color: var(--ink-3);
  padding-left: 20px;
  margin-top: 20px;
}
</style>

<style scoped>
.query-sql {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  background: var(--surface-subtle);
  padding: 16px;
  border-radius: var(--radius-md);
  line-height: 1.8;
}
</style>
