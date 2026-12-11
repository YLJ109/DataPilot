import { it, expect } from 'vitest'
import { parseSuiteInput, parseExpectedResults } from './caseInput'
const input = () => ({
  name: '受控通用题集',
  cases: [
    {
      question: '金额描述统计',
      dataset_id: 'd',
      dataset_version_id: 'v',
      knowledge_version_ids: [],
      plan: {
        analysis_kind: 'analytics',
        operation: 'describe',
        parameters: { columns: ['净额.CNY'] },
        evidence_ids: [],
        limitations: [],
      },
      expected_results: { '/columns/净额.CNY/mean': '10.5', sample_count: 3, passed: true },
    },
  ],
})
it('通用标准答案保留JSON Pointer、十进制字符串与布尔，导入导出不改值', () => {
  const suite = parseSuiteInput(JSON.parse(JSON.stringify(input())))
  expect(suite.cases[0]?.expected_results).toEqual(input().cases[0]?.expected_results)
  expect(suite.cases[0]?.expected_baseline).toBeUndefined()
})
it('拒绝浮点标准值并解释十进制字符串，不把布尔改成数字', () => {
  expect(() => parseExpectedResults('{"mean":10.5}')).toThrow('小数请使用十进制字符串')
  expect(parseExpectedResults('{"passed":true,"mean":"10.5"}')).toEqual({
    passed: true,
    mean: '10.5',
  })
  expect(() => parseExpectedResults('bad json')).toThrow('JSON 格式无效')
})
it('通用成功题须有标准结果，明确拒绝代码可替代，未冻结SQL计划不能导入', () => {
  const suite = input()
  suite.cases[0]!.expected_results = {} as (typeof suite.cases)[0]['expected_results']
  expect(() => parseSuiteInput(suite)).toThrow('至少一项标准结果')
  const rejection = {
    ...suite,
    cases: [
      {
        ...suite.cases[0],
        expected_error_code: 'analytics_insufficient_periods',
        expected_error_message: '不足8期',
      },
    ],
  }
  expect(parseSuiteInput(rejection).cases[0]?.expected_error_message).toBe('不足8期')
  expect(() =>
    parseSuiteInput({
      ...suite,
      cases: [{ ...suite.cases[0], plan: { analysis_kind: 'source_query' } }],
    }),
  ).toThrow('完成数据库查询')
})
it('通用题不能夹带销售基期标准值，旧销售题明确null仍可导入', () => {
  const suite = input()
  expect(() =>
    parseSuiteInput({ ...suite, cases: [{ ...suite.cases[0], expected_baseline: '1' }] }),
  ).toThrow('不使用基期')
  expect(
    parseSuiteInput({
      name: '销售',
      cases: [
        {
          question: '比较',
          dataset_id: 'd',
          dataset_version_id: 'v',
          plan: { metric: '销售额' },
          expected_baseline: null,
          expected_comparison: '10',
        },
      ],
    }).cases[0]?.expected_baseline,
  ).toBeNull()
})

it('导入带关联输入的通用计划明确报错，不静默丢弃数据绑定', () => {
  const suite = input()
  const cases = suite.cases.map((item) => ({
    ...item,
    related_inputs: [{ dataset_id: 'related', version_id: 'other-version' }],
  }))
  expect(() => parseSuiteInput({ ...suite, cases })).toThrow('请移除关联输入')
  expect(cases[0]?.related_inputs).toHaveLength(1)
})
