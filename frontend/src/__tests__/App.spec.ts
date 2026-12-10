import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'

import App from '../App.vue'
import RegisterView from '@/modules/identity/RegisterView.vue'
import { registerUser } from '@/modules/identity/api'
import { ApiError } from '@/shared/errors'

vi.mock('@/modules/identity/api', () => ({ registerUser: vi.fn<typeof registerUser>() }))

const user = {
  id: '00000000-0000-0000-0000-000000000001',
  email: 'learner@example.com',
  created_at: '2026-12-07T00:00:00Z',
}

async function mountApp() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/register', component: RegisterView }],
  })
  await router.push('/register')
  await router.isReady()
  return mount(App, { global: { plugins: [router] } })
}

async function fillForm(wrapper: Awaited<ReturnType<typeof mountApp>>) {
  await wrapper.get('#email').setValue('learner@example.com')
  await wrapper.get('#password').setValue('DemoOnly-2026!')
}

describe('注册页面', () => {
  const wrappers: Awaited<ReturnType<typeof mountApp>>[] = []
  beforeEach(() => vi.resetAllMocks())
  afterEach(() => wrappers.splice(0).forEach((wrapper) => wrapper.unmount()))

  it.each(['12345678', 'abc123!', 'a'.repeat(21)])('拦截不合规密码', async (password) => {
    const wrapper = await mountApp()
    wrappers.push(wrapper)
    await fillForm(wrapper)
    await wrapper.get('#password').setValue(password)
    await wrapper.get('form').trigger('submit')
    expect(registerUser).not.toHaveBeenCalled()
    expect(wrapper.get('[role="alert"]').text()).toContain('8–20')
  })

  it.each(['1234567!', '1'.repeat(19) + 'a'])('允许边界长度和符号密码', async (password) => {
    vi.mocked(registerUser).mockResolvedValue(user)
    const wrapper = await mountApp()
    wrappers.push(wrapper)
    await fillForm(wrapper)
    await wrapper.get('#password').setValue(password)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(registerUser).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[role="status"]').exists()).toBe(true)
  })

  it('通过路由出口展示注册表单', async () => {
    const wrapper = await mountApp()
    wrappers.push(wrapper)
    expect(wrapper.get('h1').text()).toBe('创建账户')
    expect(wrapper.get('#password').attributes('type')).toBe('password')
  })

  it('成功显示账户已创建并清空密码', async () => {
    vi.mocked(registerUser).mockResolvedValue(user)
    const wrapper = await mountApp()
    wrappers.push(wrapper)
    await fillForm(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain(user.email)
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect((wrapper.get('#password').element as HTMLInputElement).value).toBe('')
  })

  it('提交未完成时阻止重复请求', async () => {
    let finish!: (value: typeof user) => void
    vi.mocked(registerUser).mockReturnValue(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = await mountApp()
    wrappers.push(wrapper)
    await fillForm(wrapper)
    await wrapper.get('form').trigger('submit')
    await wrapper.get('form').trigger('submit')
    expect(registerUser).toHaveBeenCalledTimes(1)
    expect(wrapper.get('fieldset').attributes('disabled')).toBeDefined()
    finish(user)
    await flushPromises()
    expect(wrapper.get('fieldset').attributes('disabled')).toBeUndefined()
  })

  it.each([
    new ApiError(409, 'email_already_exists', '邮箱已注册'),
    new ApiError(null, 'request_timeout', '等待响应超时，请先核对注册结果'),
  ])('显示错误并允许重新填写密码', async (error) => {
    vi.mocked(registerUser).mockRejectedValue(error)
    const wrapper = await mountApp()
    wrappers.push(wrapper)
    await fillForm(wrapper)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe(error.message)
    expect(wrapper.find('[role="status"]').exists()).toBe(false)
    expect(wrapper.get('fieldset').attributes('disabled')).toBeUndefined()
    expect((wrapper.get('#password').element as HTMLInputElement).value).toBe('')
  })
})
