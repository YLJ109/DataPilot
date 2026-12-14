import { test, expect } from '@playwright/test'
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { fileURLToPath } from 'node:url'
import path from 'node:path'
const execute = promisify(execFile),
  backend = fileURLToPath(new URL('../../backend', import.meta.url)),
  python = path.join(
    backend,
    '.venv',
    process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python',
  )
test('团队显式接受邀请与只读报告共享经真实HTTP完成，不调用模型', async ({
  page,
  request,
  browser,
}, testInfo) => {
  test.setTimeout(90000)
  const identity = {
    email: `workspace-fixture-${crypto.randomUUID()}@example.com`,
    password: 'Browser-2026!',
  }
  const registered = await request.post('/api/v1/auth/register', {
    data: identity,
    headers: { Origin: 'http://127.0.0.1:5174' },
  })
  expect(registered.status()).toBe(201)
  const owner = await registered.json()
  await execute(python, [fileURLToPath(new URL('./seed-reports.py', import.meta.url)), owner.id], {
    cwd: backend,
    env: { ...process.env, PYTHONPATH: backend },
    timeout: 20000,
  })
  await page.goto('/login')
  await page.getByLabel('邮箱', { exact: true }).fill(identity.email)
  await page.getByLabel('密码', { exact: true }).fill(identity.password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/analysis$/)
  await page.getByRole('link', { name: '设置', exact: true }).click()
  await page.getByRole('link', { name: '成员与共享', exact: true }).click()
  await page.getByRole('button', { name: '创建团队', exact: true }).click()
  let dialog = page.getByRole('dialog', { name: '创建团队', exact: true })
  await dialog.getByLabel('团队名称', { exact: true }).fill('合成团队验收')
  await dialog.getByRole('button', { name: '创建', exact: true }).click()
  await expect(dialog).toBeHidden()
  await page.locator('.team-picker .n-base-selection').click()
  await page.locator('.n-base-select-option').filter({ hasText: '合成团队验收' }).click()
  await expect(page.getByRole('heading', { name: '合成团队验收', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '成员与邀请', exact: true }).click()
  dialog = page.getByRole('dialog', { name: '团队成员与邀请', exact: true })
  await dialog.getByRole('button', { name: '生成邀请', exact: true }).click()
  const invite = page.getByRole('dialog', { name: '生成团队邀请', exact: true })
  await invite.getByRole('button', { name: '生成一次性链接', exact: true }).click()
  const link = await invite.getByLabel('邀请链接', { exact: true }).inputValue()
  expect(link).toContain('/teams#invite=')
  await invite.getByRole('button', { name: '关闭', exact: true }).click()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: '分享我的报告', exact: true }).click()
  dialog = page.getByRole('dialog', { name: '分享我的报告', exact: true })
  await dialog
    .locator('label')
    .filter({ hasText: '我的已发布报告' })
    .locator('.n-base-selection')
    .click()
  await page.locator('.n-base-select-option').filter({ hasText: '受控UI夹具-analytics' }).click()
  await dialog.getByRole('button', { name: '确认分享', exact: true }).click()
  await expect(dialog).toBeHidden()
  const context = await browser.newContext({ baseURL: 'http://127.0.0.1:5174' }),
    member = context.request,
    memberIdentity = {
      email: `team-member-${crypto.randomUUID()}@example.com`,
      password: 'Browser-2026!',
    }
  expect(
    (
      await member.post('/api/v1/auth/register', {
        data: memberIdentity,
        headers: { Origin: 'http://127.0.0.1:5174' },
      })
    ).status(),
  ).toBe(201)
  const invited = await context.newPage()
  await invited.goto(link)
  await expect(invited).toHaveURL(/\/login(?:\?.*)?$/)
  expect(new URL(invited.url()).hash).toBe('')
  await invited.getByLabel('邮箱', { exact: true }).fill(memberIdentity.email)
  await invited.getByLabel('密码', { exact: true }).fill(memberIdentity.password)
  await invited.getByRole('button', { name: '登录', exact: true }).click()
  await expect(invited).toHaveURL(/\/teams$/)
  const accept = invited.getByRole('dialog', { name: '接受团队邀请', exact: true })
  await expect(accept.getByText('合成团队验收', { exact: true })).toBeVisible()
  expect((await member.get('/api/v1/organizations')).status()).toBe(200)
  expect(await (await member.get('/api/v1/organizations')).json()).toEqual([])
  await accept.getByRole('button', { name: '确认加入团队', exact: true }).click()
  await expect(accept).toBeHidden()
  await expect(invited.getByRole('heading', { name: '合成团队验收', exact: true })).toBeVisible()
  await invited.getByRole('button', { name: '查看', exact: true }).click()
  await expect(
    invited.getByRole('heading', { name: '受控UI夹具-analytics（非模型）', exact: true }),
  ).toBeVisible()
  await expect(invited.getByText('描述统计 · 3 行', { exact: true })).toBeVisible()
  const download = invited.waitForEvent('download')
  await invited.getByRole('button', { name: '导出 JSON', exact: true }).click()
  const file = await download
  expect(file.suggestedFilename()).toBe('团队报告.json')
  const stream = await file.createReadStream()
  let json = ''
  for await (const chunk of stream!) json += chunk.toString()
  const result = JSON.parse(json)
  expect(result).not.toHaveProperty('task_id')
  expect(result).not.toHaveProperty('source_query')
  expect(result).not.toHaveProperty('report_id')
  expect(result.calculation.columns['金额'].mean).toBe(10)
  for (const width of [1280, 1440]) {
    await invited.setViewportSize({ width, height: 900 })
    await invited.waitForTimeout(400)
    await expect(invited.locator('.n-drawer .n-base-close')).toBeInViewport()
    expect(await invited.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    )
    await invited.screenshot({ path: testInfo.outputPath(`team-shared-report-${width}.png`) })
  }
  await context.close()
})
