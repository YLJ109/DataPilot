import { test, expect } from '@playwright/test'

test('真实账户登录、数据集操作、桌面布局与退出', async ({ page, request }) => {
  const identity = {
    email: `browser-${crypto.randomUUID()}@example.com`,
    password: 'Browser-2026!',
  }
  const registered = await request.post('/api/v1/auth/register', {
    data: identity,
    headers: { Origin: 'http://127.0.0.1:5174' },
  })
  expect(registered.status()).toBe(201)
  await page.goto('/login')
  await page.getByLabel('邮箱', { exact: true }).fill(identity.email)
  await page.getByLabel('密码', { exact: true }).fill(identity.password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/analysis$/)
  await expect(
    page.getByText('智能体服务暂不可用，已提交的请求会保留，恢复后继续处理。', { exact: true }),
  ).toBeVisible()
  await page.getByRole('link', { name: '数据管理', exact: true }).click()
  await page.getByRole('button', { name: '新建数据集', exact: true }).click()
  await page.getByLabel('数据集名称', { exact: true }).fill('浏览器真实数据集')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByRole('button', { name: /浏览器真实数据集/ })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('button', { name: /浏览器真实数据集/ })).toBeVisible()
  for (const width of [1280, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    for (const [name, route] of [
      ['知识库', 'knowledge'],
      ['分析成果', 'reports'],
      ['自动化', 'runs'],
      ['设置', 'evaluations'],
    ] as const) {
      await page.getByRole('link', { name, exact: true }).click()
      if (route === 'runs') await page.getByRole('link', { name: '执行历史', exact: true }).click()
      if (route === 'evaluations') {
        await page.locator('summary').filter({ hasText: '高级工具' }).click()
        await page.getByRole('link', { name: '进入评测中心', exact: true }).click()
      }
      await expect(page).toHaveURL(new RegExp(`/${route}$`))
      const layout = await page.locator('.workspace-main').evaluate((element) => {
        const box = element.querySelector('.workspace-content')!.getBoundingClientRect()
        return {
          left: box.left,
          right: innerWidth - box.right,
          top: box.top - element.getBoundingClientRect().top,
          overflow: document.documentElement.scrollWidth > innerWidth,
        }
      })
      expect(layout).toEqual({ left: 280, right: 24, top: 24, overflow: false })
    }
  }
  await page.getByRole('link', { name: '自动化', exact: true }).click()
  await page.getByRole('link', { name: '执行历史', exact: true }).click()
  const boxes = await page.getByRole('searchbox', { name: '搜索运行记录' }).evaluate((element) => {
    const form = element.closest('form')!
    return [...form.children].map((item) => item.getBoundingClientRect().top)
  })
  expect(new Set(boxes).size).toBe(1)
  await expect(page.getByText(/尚未发起分析/)).toBeVisible()
  await page.getByRole('button', { name: '退出登录', exact: true }).click()
  await expect(page).toHaveURL(/\/login$/)
})

test('另一账户无法读取不属于自己的数据集', async ({ request }) => {
  const headers = { Origin: 'http://127.0.0.1:5174' }
  const first = { email: `owner-${crypto.randomUUID()}@example.com`, password: 'Browser-2026!' }
  expect((await request.post('/api/v1/auth/register', { data: first, headers })).status()).toBe(201)
  expect((await request.post('/api/v1/auth/login', { data: first, headers })).status()).toBe(200)
  const response = await request.post('/api/v1/datasets', { data: { name: '私有资料' }, headers })
  const resource = await response.json()
  const second = { email: `other-${crypto.randomUUID()}@example.com`, password: 'Browser-2026!' }
  expect((await request.post('/api/v1/auth/register', { data: second, headers })).status()).toBe(
    201,
  )
  expect((await request.post('/api/v1/auth/login', { data: second, headers })).status()).toBe(200)
  expect((await request.get(`/api/v1/datasets/${resource.id}`)).status()).toBe(404)
})
