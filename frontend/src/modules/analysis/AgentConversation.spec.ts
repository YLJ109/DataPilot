import { expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { NInput } from 'naive-ui'
import AgentConversation from './AgentConversation.vue'
import type { Task } from './api'

const task = {
  id: 'task-1',
  status: 'awaiting_input',
  question: '分析销售额',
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
} as Task

it('展示历史消息并在发送成功后清空草稿', async () => {
  const send = vi.fn<(content:string,id:string)=>Promise<boolean>>().mockResolvedValue(true)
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
  const send = vi.fn<(content:string,id:string)=>Promise<boolean>>().mockResolvedValue(false)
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
  for (const options of [{ shiftKey: true }, { isComposing: true }, { keyCode: 229 }, { repeat: true }]) {
    await wrapper.get('textarea').trigger('keydown', { key: 'Enter', ...options })
  }
  expect(send).not.toHaveBeenCalled()
  await wrapper.get('textarea').trigger('keydown', { key: 'Enter' })
  await flushPromises()
  expect(send).toHaveBeenCalledExactlyOnceWith('继续分析', expect.any(String))
  expect(wrapper.getComponent(NInput).props('value')).toBe('')
  wrapper.unmount()
})
