import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'

import LoginView from './LoginView.vue'
import { fetchCurrentUser, loginUser, logoutUser } from './api'
import { useSessionStore } from './session'
import { captureInvitation, takeInvitation } from '@/modules/organizations/invitation'
import { ApiError } from '@/shared/errors'

vi.mock('./api', () => ({
  fetchCurrentUser: vi.fn<typeof fetchCurrentUser>(),
  loginUser: vi.fn<typeof loginUser>(),
  logoutUser: vi.fn<typeof logoutUser>(),
}))
const user = { id: '1', email: 'test@example.com', created_at: '2026-12-07T00:00:00Z' }
const anonymous = new ApiError(401, 'not_authenticated', '请重新登录')
const wrappers: ReturnType<typeof mount>[] = []

async function page(target = '/login') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/login', component: LoginView },
      { path: '/register', component: { template: '<p>注册</p>' } },
      { path: '/reports/:id', component: { template: '<p>报告详情</p>' } },
      { path: '/teams', component: { template: '<p>团队</p>' } },
      { path: '/analysis', component: { template: '<p>数据集</p>' } },
    ],
  })
  router.beforeEach(async (to) => {
    if (to.path === '/analysis') await useSessionStore().restore()
  })
  await router.push(target)
  const wrapper = mount(LoginView, { global: { plugins: [createPinia(), router] } })
  wrappers.push(wrapper)
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  takeInvitation()
  vi.resetAllMocks()
  setActivePinia(createPinia())
  vi.mocked(fetchCurrentUser).mockRejectedValue(anonymous)
})
afterEach(() => wrappers.splice(0).forEach((wrapper) => wrapper.unmount()))

describe('登录与会话', () => {
  it('未登录显示表单，错误密码显示业务错误且清空密码', async () => {
    vi.mocked(loginUser).mockRejectedValue(
      new ApiError(401, 'invalid_credentials', '邮箱或密码错误'),
    )
    const wrapper = await page()
    await wrapper.get('#login-email').setValue(user.email)
    await wrapper.get('#login-password').setValue('WrongPassword!')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('邮箱或密码错误')
    expect((wrapper.get('#login-password').element as HTMLInputElement).value).toBe('')
  })

  it('登录后验证 Cookie 并直接进入工作区，不显示账户中转页', async () => {
    vi.mocked(loginUser).mockResolvedValue(user)
    vi.mocked(logoutUser).mockResolvedValue()
    const wrapper = await page()
    vi.mocked(fetchCurrentUser).mockImplementation(async () => ({ ...user }))
    await wrapper.get('#login-email').setValue(user.email)
    await wrapper.get('#login-password').setValue('CorrectPassword!')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.vm.$router.currentRoute.value.path).toBe('/analysis')
    expect(wrapper.text()).not.toContain('当前账户')
    expect(wrapper.find('form').exists()).toBe(false)
  })

  it('已有会话打开登录页直接进入工作区', async () => {
    vi.mocked(fetchCurrentUser).mockImplementation(async () => ({ ...user }))
    const wrapper = await page()
    expect(wrapper.vm.$router.currentRoute.value.path).toBe('/analysis')
    expect(wrapper.text()).not.toContain('当前账户')
  })

  it('接口返回成功但 Cookie 丢失时不显示已登录', async () => {
    vi.mocked(loginUser).mockResolvedValue(user)
    const wrapper = await page()
    await wrapper.get('#login-email').setValue(user.email)
    await wrapper.get('#login-password').setValue('CorrectPassword!')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Cookie')
  })

  it('查询故障显示重试，而不是假装未登录', async () => {
    vi.mocked(fetchCurrentUser).mockRejectedValue(new ApiError(502, 'http_error', '服务暂时不可用'))
    const wrapper = await page()
    expect(wrapper.find('form').exists()).toBe(false)
    expect(wrapper.get('[role="alert"]').text()).toContain('服务暂时不可用')
    vi.mocked(fetchCurrentUser).mockRejectedValue(anonymous)
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.find('form').exists()).toBe(true)
  })

  it('较早的身份查询不能覆盖退出结果', async () => {
    let resolve!: (value: typeof user) => void
    vi.mocked(fetchCurrentUser).mockReturnValue(
      new Promise((done) => {
        resolve = done
      }),
    )
    vi.mocked(logoutUser).mockResolvedValue()
    const session = useSessionStore()
    const pending = session.restore()
    await session.signOut()
    resolve(user)
    await pending
    expect(session.user).toBeNull()
    expect(session.phase).toBe('ready')
  })
})

it('携带待接受邀请登录后进入团队，未自动接受也未在URL中传token', async () => {
  captureInvitation('#invite=abcdefghijklmnopqrstuvwxyz123456')
  vi.mocked(fetchCurrentUser).mockResolvedValue(user)
  const wrapper = await page()
  expect(wrapper.vm.$router.currentRoute.value.fullPath).toBe('/teams')
  expect(takeInvitation()).toBe('abcdefghijklmnopqrstuvwxyz123456')
})

it('登录后保留允许的内部报告深链，拒绝外部返回地址', async () => {
  vi.mocked(fetchCurrentUser).mockResolvedValue(user)
  const wrapper = await page(
    '/login?returnTo=' + encodeURIComponent('/reports/report-1?tab=evidence'),
  )
  expect(wrapper.vm.$router.currentRoute.value.fullPath).toBe('/reports/report-1?tab=evidence')
})
it('登录不接受外部returnTo，也不进入登录注册循环', async () => {
  vi.mocked(fetchCurrentUser).mockResolvedValue(user)
  const wrapper = await page('/login?returnTo=' + encodeURIComponent('//evil.example'))
  expect(wrapper.vm.$router.currentRoute.value.fullPath).toBe('/analysis')
})
