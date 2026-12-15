import { expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { NInput } from 'naive-ui'
import AgentConversation from './AgentConversation.vue'
import type { AnalyticsPlan, Task } from './api'

const analyticsPlan: AnalyticsPlan = {
  analysis_kind: 'analytics',
  operation: 'describe',
  parameters: { columns: ['销售额'] },
  evidence_ids: [],
  limitations: [],
}
const task: Task = {
  id: 'task-1',
  status: 'awaiting_input',
  question: '分析销售额',
  dataset_id: 'dataset-1',
  dataset_version_id: 'version-1',
  knowledge_version_ids: [],
  related_inputs: [],
  phase: 'planning',
  plan_revision: 1,
  approved_revision: null,
  plan: null,
  result: null,
  error_code: null,
  created_at: '2026-12-10T12:00:00Z',
  messages: [
    { id: 1, role: 'user', content: '分析销售额', revision: 1, created_at: '2026-12-10T12:00:00Z' },
    {
      id: 2,
      role: 'assistant',
      content: '请选择年份',
      revision: 1,
      created_at: '2026-12-10T12:01:00Z',
    },
  ],
}

it('展示历史消息并在发送成功后清空草稿', async () => {
  const send = vi.fn<(content: string, id: string) => Promise<boolean>>().mockResolvedValue(true)
  const wrapper = mount(AgentConversation, { props: { task, busy: false, send } })
  expect(wrapper.get('[role="log"]').text()).toContain('请选择年份')
  expect(wrapper.get('textarea').attributes('id')).toBe(wrapper.get('label').attributes('for'))
  wrapper.getComponent(NInput).vm.$emit('update:value', '2026年')
  await flushPromises()
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(send).toHaveBeenCalledWith('2026年', expect.any(String))
  expect(wrapper.getComponent(NInput).props('value')).toBe('')
  wrapper.unmount()
})

it('失败后保留草稿和消息标识，运行中禁止发送', async () => {
  const send = vi.fn<(content: string, id: string) => Promise<boolean>>().mockResolvedValue(false)
  const wrapper = mount(AgentConversation, { props: { task, busy: false, send } })
  wrapper.getComponent(NInput).vm.$emit('update:value', '2026年')
  await flushPromises()
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(send.mock.calls[0]).toEqual(send.mock.calls[1])
  expect(wrapper.getComponent(NInput).props('value')).toBe('2026年')
  await wrapper.setProps({ task: { ...task, status: 'running' } })
  await wrapper.get('form').trigger('submit')
  expect(send).toHaveBeenCalledTimes(2)
  expect(wrapper.getComponent(NInput).props('disabled')).toBe(true)
  wrapper.unmount()
})

it('Enter发送追问，Shift+Enter和中文选词回车不发送', async () => {
  const send = vi.fn<(content: string, id: string) => Promise<boolean>>().mockResolvedValue(true)
  const wrapper = mount(AgentConversation, { props: { task, busy: false, send } })
  await wrapper.get('textarea').setValue('继续分析')
  for (const options of [
    { shiftKey: true },
    { isComposing: true },
    { keyCode: 229 },
    { repeat: true },
  ]) {
    await wrapper.get('textarea').trigger('keydown', { key: 'Enter', ...options })
  }
  expect(send).not.toHaveBeenCalled()
  await wrapper.get('textarea').trigger('keydown', { key: 'Enter' })
  await flushPromises()
  expect(send).toHaveBeenCalledExactlyOnceWith('继续分析', expect.any(String))
  expect(wrapper.getComponent(NInput).props('value')).toBe('')
  wrapper.unmount()
})

it('计划详情在当前版本的系统消息气泡中显示，不覆盖历史消息', async () => {
  const send = vi.fn<(content: string, id: string) => Promise<boolean>>()
  const wrapper = mount(AgentConversation, {
    props: {
      task: {
        ...task,
        status: 'awaiting_approval',
        plan_revision: 2,
        plan: analyticsPlan,
        messages: [
          ...task.messages!,
          { id: 3, role: 'system', content: '旧计划', revision: 1, created_at: task.created_at },
          {
            id: 4,
            role: 'system',
            content: '分析计划已生成，请核对并确认执行。',
            revision: 2,
            created_at: task.created_at,
          },
        ],
      },
      busy: false,
      send,
    },
    slots: { plan: '<div>统计字段：销售额 <button>开始分析</button></div>' },
  })
  expect(wrapper.findAll('.plan-message')).toHaveLength(1)
  expect(wrapper.get('.plan-message').text()).toContain('统计字段：销售额')
  expect(wrapper.get('.plan-message').text()).toContain('分析智能体')
  expect(wrapper.text()).toContain('旧计划')
  expect(wrapper.text()).not.toContain('分析计划已生成，请核对并确认执行。')
  for (const status of ['running', 'failed', 'succeeded'] as const) {
    await wrapper.setProps({ task: { ...wrapper.props('task'), status } })
    expect(wrapper.findAll('.plan-message')).toHaveLength(1)
    expect(wrapper.get('.plan-message').text()).toContain('统计字段：销售额')
  }
  wrapper.unmount()
})

it('同修订的系统错误保持原文，不会被当前计划覆盖', () => {
  const send = vi.fn<(content: string, id: string) => Promise<boolean>>()
  const wrapper = mount(AgentConversation, {
    props: {
      task: {
        ...task,
        status: 'failed',
        plan_revision: 2,
        plan: analyticsPlan,
        messages: [
          ...task.messages!,
          {
            id: 3,
            role: 'system',
            content: '分析计划已生成，请核对并确认执行。',
            revision: 1,
            created_at: task.created_at,
          },
          {
            id: 4,
            role: 'system',
            content: '数据读取失败，请检查文件。',
            revision: 2,
            created_at: task.created_at,
          },
        ],
      },
      busy: false,
      send,
    },
    slots: { plan: '<div>当前计划内容</div>', failure: '<p>本次分析未完成</p>' },
  })
  expect(wrapper.find('.plan-message').exists()).toBe(false)
  expect(wrapper.text()).toContain('数据读取失败，请检查文件。')
  expect(wrapper.text()).toContain('分析计划已生成，请核对并确认执行。')
  expect(wrapper.text()).not.toContain('当前计划内容')
  const messages = wrapper.findAll('.conversation-message')
  expect(messages.at(-1)!.classes()).toContain('failure-message')
  expect(messages.at(-1)!.text()).toContain('本次分析未完成')
  wrapper.unmount()
})
it('SQL计划精确匹配当前修订的查询确认消息', () => {
  const send = vi.fn<(content: string, id: string) => Promise<boolean>>()
  const wrapper = mount(AgentConversation, {
    props: {
      task: {
        ...task,
        status: 'succeeded',
        plan_revision: 2,
        plan: {
          analysis_kind: 'source_query',
          sql: 'SELECT region FROM orders',
          definition: '地区查询',
          tables: [{ schema_name: 'public', table_name: 'orders' }],
          limitations: [],
        },
        messages: [
          {
            id: 1,
            role: 'system',
            content: '请确认查询SQL与读取范围；确认后将冻结结果，再规划具体分析。',
            revision: 2,
            created_at: task.created_at,
          },
        ],
      },
      busy: false,
      send,
    },
    slots: { plan: '<p>SELECT region FROM orders</p>' },
  })
  expect(wrapper.get('.plan-message').text()).toContain('SELECT region FROM orders')
  wrapper.unmount()
})
it('没有对应消息时只在待确认阶段兜底展示计划', async () => {
  const send = vi.fn<(content: string, id: string) => Promise<boolean>>()
  const current = {
    ...task,
    status: 'awaiting_approval',
    plan_revision: 1,
    plan: analyticsPlan,
    messages: [],
  }
  const wrapper = mount(AgentConversation, {
    props: { task: current, busy: false, send },
    slots: { plan: '<p>等待确认的计划</p>' },
  })
  expect(wrapper.find('.plan-message').exists()).toBe(true)
  await wrapper.setProps({ task: { ...current, status: 'failed' } })
  expect(wrapper.find('.plan-message').exists()).toBe(false)
  wrapper.unmount()
})

it('发送期间编辑的新草稿不会被旧请求成功响应清空', async () => {
  let resolve!: (value: boolean) => void
  const send = vi.fn<(content: string, id: string) => Promise<boolean>>(
    () =>
      new Promise<boolean>((done) => {
        resolve = done
      }),
  )
  const wrapper = mount(AgentConversation, { props: { task, busy: false, send } })
  await wrapper.get('textarea').setValue('第一条问题')
  await wrapper.get('form').trigger('submit')
  await wrapper.get('textarea').setValue('补充的新问题')
  resolve(true)
  await flushPromises()
  expect(wrapper.get('textarea').element.value).toBe('补充的新问题')
  wrapper.unmount()
})

it('服务端明确额度耗尽时提示新建对话且不提交追问', async () => {
  const send = vi.fn<(content: string, id: string) => Promise<boolean>>().mockResolvedValue(true)
  const wrapper = mount(AgentConversation, {
    props: { task: { ...task, conversation_budget_exhausted: true }, busy: false, send },
    global: { stubs: { RouterLink: { template: '<a><slot /></a>' } } },
  })
  expect(wrapper.text()).toContain('本次对话额度已用完，请新建对话继续')
  expect(wrapper.get('textarea').attributes('disabled')).toBeDefined()
  await wrapper.get('form').trigger('submit')
  expect(send).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('最后一次调用正在处理中时不提前显示额度耗尽', () => {
  const wrapper = mount(AgentConversation, {
    props: {
      task: { ...task, status: 'running', conversation_budget_exhausted: true },
      busy: false,
      send: vi.fn<(content: string, id: string) => Promise<boolean>>(),
    },
  })
  expect(wrapper.text()).toContain('智能体正在处理')
  expect(wrapper.text()).not.toContain('本次对话额度已用完')
  expect(wrapper.get('textarea').attributes('placeholder')).toBe('等待当前回复完成…')
  expect(wrapper.get('textarea').attributes('disabled')).toBeDefined()
  wrapper.unmount()
})
