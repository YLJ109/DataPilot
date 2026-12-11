import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import EvaluationsView from './EvaluationsView.vue'
import {
  getEvaluation,
  type CollaborationGroups,
  type CollaborationPairs,
  type CollaborationSummary,
  type EvaluationResult,
} from './api'

vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  getEvaluation: vi.fn<typeof getEvaluation>(),
}))
let wrapper: VueWrapper
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})
const groups = (): CollaborationGroups => ({
  execution_groups: 2,
  reviewed_groups: 1,
  first_verification_rejected_groups: 1,
  first_verification_unknown_groups: 0,
  reported_issue_count: 3,
  reported_issue_categories: { unsupported_claim: 3 },
  repair_step_attempts: 2,
  repair_step_failures: 1,
  verification_step_failures: 0,
  infrastructure_failed_step_attempts: 1,
  repair_outcomes: { published: 1, failed: 1, interrupted: 1, in_progress: 0, superseded: 1 },
})
const pairs = (): CollaborationPairs => ({
  timing_basis: 'summed_step_durations',
  successful_pairs: 0,
  timed_pairs: 0,
  single_mean_seconds: null,
  dual_mean_seconds: null,
  mean_extra_seconds: null,
  relative_extra_seconds: null,
  mean_extra_model_calls: null,
  mean_extra_tool_calls: null,
})
const collaboration = (): CollaborationSummary => ({
  source: 'persisted_task_steps',
  issue_interpretation: 'verifier_reported_not_expert_confirmed',
  timing_basis: 'task_started_to_finished_including_retry_gaps',
  dual_tasks_first_review_rejected: 1,
  dual_tasks_repair_attempted: 2,
  initial_execution: groups(),
  all_execution_history: groups(),
  paired_wall_clock: { ...pairs(), timing_basis: 'task_wall_clock' },
  paired_without_retries: pairs(),
  infrastructure_failures: { single: 1, dual: 2 },
})
async function page(summary?: CollaborationSummary) {
  const result: EvaluationResult = {
    id: 'run-1',
    suite_id: 'suite-1',
    request_key: 'key-1',
    suite_name: '合成协作验收',
    scores: [],
    expected_jobs: 0,
    summary: {},
    configurations: {},
    collaboration: summary,
  }
  vi.mocked(getEvaluation).mockResolvedValue(result)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/evaluations/:id?', component: EvaluationsView }],
  })
  await router.push('/evaluations/run-1')
  wrapper = mount(EvaluationsView, { global: { plugins: [router, createPinia()] } })
  await flushPromises()
}
it('无可比样本时不把缺失统计显示为零提升，历史按需展开', async () => {
  await page(collaboration())
  const panel = wrapper.get('[aria-label="多智能体协作统计"]')
  expect(panel.text()).toContain('尚无可比样本')
  expect(panel.text()).toContain('未经人工确认')
  expect(panel.find('[aria-label="无重试配对耗时"]').exists()).toBe(false)
  expect(panel.find('[aria-label="协作执行历史汇总"]').exists()).toBe(false)
  expect(panel.text()).not.toContain('确认错误')
  await panel.get('.n-collapse-item__header-main').trigger('click')
  await flushPromises()
  expect(panel.get('[aria-label="协作执行历史汇总"]').text()).toContain('全部历史')
})
it('成功配对显示步骤均值与双减单差异，不将负耗时差称为提升', async () => {
  const summary = collaboration()
  summary.paired_without_retries = {
    ...pairs(),
    successful_pairs: 6,
    timed_pairs: 5,
    single_mean_seconds: 40,
    dual_mean_seconds: 32.9,
    mean_extra_seconds: -7.1,
    mean_extra_model_calls: 1.2,
    mean_extra_tool_calls: 0,
  }
  await page(summary)
  const panel = wrapper.get('[aria-label="多智能体协作统计"]')
  expect(panel.text()).toContain('6 对样本 · 5 对有步骤耗时记录')
  expect(panel.get('[aria-label="无重试配对耗时"]').text()).toContain('-7.1 秒')
  expect(panel.text()).toContain('模型 +1.2 次 · 工具 0.0 次')
  expect(panel.text()).not.toContain('提速')
  expect(panel.text()).not.toContain('尚无可比样本')
})
it('历史结果缺少协作统计时保留原有评测页面', async () => {
  await page()
  expect(wrapper.text()).toContain('合成协作验收')
  expect(wrapper.find('[aria-label="多智能体协作统计"]').exists()).toBe(false)
})

it('评分胜负只展示非基础设施已评分配对，并区分耗时覆盖', async () => {
  const summary = collaboration()
  summary.paired_quality = {
    total_pairs: 10,
    completed_pairs: 7,
    pending_pairs: 2,
    unpaired_cases: 1,
    both_passed: 2,
    single_only_passed: 1,
    dual_only_passed: 2,
    both_failed: 1,
    infrastructure_pairs: 1,
    successful_timing_pairs: 3,
    pair_coverage: 0.3,
  }
  await page(summary)
  const panel = wrapper.get('[aria-label="同题配对规则评分"]')
  expect(panel.text()).toContain('6 / 10 个预期配对组')
  expect(panel.text()).toContain('双 Agent 胜（仅双通过）2 组')
  expect(panel.text()).toContain('单 Agent 胜（仅单通过）1 组')
  expect(panel.text()).toContain('待评分 2 组')
  expect(panel.text()).toContain('基础设施失败 1 组')
  expect(panel.text()).toContain('无重试耗时覆盖：3 / 10')
  expect(panel.text()).toContain('不是评分覆盖或收益')
})
it('只有基础设施或等待中的配对不显示胜负统计或零收益', async () => {
  const summary = collaboration()
  summary.paired_quality = {
    total_pairs: 2,
    completed_pairs: 1,
    pending_pairs: 1,
    unpaired_cases: 0,
    both_passed: 0,
    single_only_passed: 0,
    dual_only_passed: 0,
    both_failed: 0,
    infrastructure_pairs: 1,
    successful_timing_pairs: 0,
    pair_coverage: 0,
  }
  await page(summary)
  const panel = wrapper.get('[aria-label="同题配对规则评分"]')
  expect(panel.text()).toContain('尚无可比评分样本')
  expect(panel.text()).not.toContain('双 Agent 胜')
  expect(panel.text()).not.toContain('0收益')
})

it('取消配对单独展示，不计入胜负平或基础设施失败', async () => {
  const summary = collaboration()
  summary.paired_quality = {
    total_pairs: 3,
    completed_pairs: 2,
    pending_pairs: 0,
    unpaired_cases: 1,
    cancelled_pairs: 1,
    both_passed: 1,
    single_only_passed: 0,
    dual_only_passed: 0,
    both_failed: 0,
    infrastructure_pairs: 0,
    successful_timing_pairs: 0,
    pair_coverage: 0,
  }
  await page(summary)
  const panel = wrapper.get('[aria-label="同题配对规则评分"]')
  expect(panel.text()).toContain('1 / 3 个预期配对组')
  expect(panel.text()).toContain('取消 1 组')
  expect(panel.text()).toContain('尚未配齐 1 组')
  expect(panel.text()).toContain('基础设施失败 0 组')
})
