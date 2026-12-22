<script setup lang="ts">
import TrendChart from './TrendChart.vue'
import type { AnalyticsCalculation, NumericExclusions } from './api'
withDefaults(
  defineProps<{ result: AnalyticsCalculation; mode?: 'summary' | 'result' | 'trend' }>(),
  { mode: 'result' },
)
const number = (value: number | null | undefined) =>
  value == null
    ? '不适用'
    : Number.isFinite(value)
      ? value.toLocaleString(undefined, { maximumFractionDigits: 6 })
      : '不可计算'
const exclusions = (value: NumericExclusions) =>
  `缺失 ${value.missing} · 非数字 ${value.non_numeric} · 非有限值 ${value.non_finite}`
</script>
<template>
  <section class="analytics-result">
    <template v-if="result.operation === 'group_sum'">
      <h3>{{ result.value_column }}合计 · {{ result.total }}</h3>
      <div class="result-scroll">
        <table>
          <thead>
            <tr>
              <th>{{ result.group_column }}</th>
              <th>有效行数</th>
              <th>{{ result.value_column }}合计</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="group in result.groups" :key="group.name">
              <th>{{ group.name }}</th>
              <td>{{ group.count }}</td>
              <td>{{ group.sum }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p>有效 {{ result.sample_count }} 行 · 排除 {{ result.excluded_count }} 行</p>
    </template>
    <template v-else-if="result.operation === 'describe'"
      ><h3>描述统计 · {{ result.sample_count }} 行</h3>
      <div class="result-scroll">
        <table>
          <thead>
            <tr>
              <th>字段</th>
              <th>非空值</th>
              <th>不同值（去空）</th>
              <th>有效数字</th>
              <th>合计</th>
              <th>最小值</th>
              <th>最大值</th>
              <th>均值</th>
              <th>中位数</th>
              <th>样本标准差</th>
              <th>Q1 / Q3</th>
              <th>排除情况</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(column, name) in result.columns" :key="name">
              <th>{{ name }}</th>
              <td>{{ column.non_empty_count ?? '—' }}</td>
              <td>{{ column.distinct_count ?? '—' }}</td>
              <td>{{ column.numeric_count }} / {{ column.row_count }}</td>
              <td>{{ column.sum === undefined ? '历史结果未提供' : (column.sum ?? '不适用') }}</td>
              <td>{{ number(column.min) }}</td>
              <td>{{ number(column.max) }}</td>
              <td>{{ number(column.mean) }}</td>
              <td>{{ number(column.median) }}</td>
              <td>{{ number(column.std) }}</td>
              <td>{{ number(column.q1) }} / {{ number(column.q3) }}</td>
              <td>{{ exclusions(column.excluded) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="muted">
        均值以有效数字数量为分母；不同值按去除首尾空白后的非空文本去重，不自动等同业务订单数。金额缺失时，字段均值不代表完整客单价。
      </p></template
    >
    <template v-else-if="result.operation === 'correlation'"
      ><h3>Pearson 相关分析</h3>
      <p v-if="result.status === 'computed'">
        相关系数 r：<strong>{{ number(result.pearson_r) }}</strong>
      </p>
      <p v-else>
        无法计算：{{ result.reason === 'constant_column' ? '字段为常量' : '有效配对样本不足' }}
      </p>
      <p>有效配对 {{ result.sample_count }} 行 · {{ exclusions(result.excluded) }}</p>
      <p class="muted">相关关系不代表因果关系。</p></template
    >
    <template v-else-if="result.operation === 'anomalies'"
      ><h3>IQR 异常候选</h3>
      <p>
        有效样本 {{ result.sample_count }} 行 · 候选 {{ result.total }} 行 ·
        {{ exclusions(result.excluded) }}
      </p>
      <p v-if="result.thresholds">
        下界 {{ number(result.thresholds.lower) }} · 上界 {{ number(result.thresholds.upper) }} ·
        IQR {{ number(result.thresholds.iqr) }}（{{ result.thresholds.multiplier }} 倍）
      </p>
      <p v-else>有效数字不足，无法计算阈值。</p>
      <p class="muted">
        候选值需要业务核查，不代表已确认错误。最多展示前 100 条，行号包含源文件表头。
      </p>
      <div v-if="result.items.length" class="result-scroll">
        <table>
          <thead>
            <tr>
              <th>源文件行号</th>
              <th>实际值</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in result.items" :key="item.row_number">
              <td>{{ item.row_number }}</td>
              <td>{{ item.value }}</td>
            </tr>
          </tbody>
        </table>
      </div></template
    >
    <template v-else
      ><h3>线性趋势预测</h3>
      <TrendChart :observed="result.observed" :forecast="result.forecast" title="实际汇总与预测" />
      <p>
        实际 {{ result.period_count }} 期 · {{ result.sample_count }} 行。{{
          result.observed_truncated ? '实际趋势仅展示最后 100 期。' : ''
        }}
      </p>
      <template v-if="mode !== 'trend'"
        ><h4>时间留出验证</h4>
        <p>
          训练 {{ result.validation.train_count }} 期 · 最后
          {{ result.validation.holdout_count }} 期作为验证集。
        </p>
        <table>
          <thead>
            <tr>
              <th>方法</th>
              <th>MAE</th>
              <th>RMSE</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th>线性回归</th>
              <td>{{ number(result.validation.ols.mae) }}</td>
              <td>{{ number(result.validation.ols.rmse) }}</td>
            </tr>
            <tr>
              <th>训练末值基线</th>
              <td>{{ number(result.validation.naive_last_value.mae) }}</td>
              <td>{{ number(result.validation.naive_last_value.rmse) }}</td>
            </tr>
          </tbody>
        </table>
        <details>
          <summary>查看实际值与预测值</summary>
          <div class="result-scroll">
            <table>
              <thead>
                <tr>
                  <th>期间</th>
                  <th>类型</th>
                  <th>值</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="item in result.observed" :key="`o${item.period}`">
                  <td>{{ item.period }}</td>
                  <td>实际</td>
                  <td>{{ item.value }}</td>
                </tr>
                <tr v-for="item in result.forecast" :key="`f${item.period}`">
                  <td>{{ item.period }}</td>
                  <td>预测</td>
                  <td>{{ number(item.value) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </details></template
      >
      <p class="muted">
        基于连续期间汇总的线性外推，不含季节性、外部因素或置信区间，不保证预测准确。
      </p></template
    >
    <ul v-if="result.limitations?.length" class="muted">
      <li v-for="item in result.limitations" :key="item">{{ item }}</li>
    </ul>
  </section>
</template>
<style scoped>
.analytics-result {
  min-width: 0;
}
.analytics-result h3 {
  font-size: 16px;
  margin: 0 0 16px;
}
.analytics-result p {
  line-height: 1.8;
}
.result-scroll {
  overflow: auto;
  max-height: 420px;
}
.analytics-result table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
  text-align: left;
}
.analytics-result th,
.analytics-result td {
  padding: 11px 12px;
  border-bottom: 1px solid var(--line);
  white-space: nowrap;
}
.analytics-result th {
  font-weight: 500;
  color: var(--ink-3);
}
.analytics-result details {
  margin: 16px 0;
}
.analytics-result summary {
  cursor: pointer;
  color: var(--primary);
}
.analytics-result ul {
  padding-left: 20px;
  line-height: 1.8;
}
</style>
