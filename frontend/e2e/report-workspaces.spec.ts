import { test, expect } from '@playwright/test'
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { fileURLToPath } from 'node:url'
import path from 'node:path'
const execute = promisify(execFile)
const backend = fileURLToPath(new URL('../../backend', import.meta.url))
const python = path.join(
  backend,
  '.venv',
  process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python',
)

test('受控报告夹具经真实HTTP完成看板CRUD与暂停工作流，未调用模型', async ({
  page,
  request,
}, testInfo) => {
  test.setTimeout(60000)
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
  await page.getByRole('link', { name: '分析成果', exact: true }).click()
  await page.getByRole('link', { name: '业务看板', exact: true }).click()
  await page.getByRole('button', { name: '新建看板', exact: true }).click()
  let dialog = page.getByRole('dialog', { name: '新建看板', exact: true })
  await dialog.getByLabel('看板名称', { exact: true }).fill('受控合成看板')
  await dialog.getByRole('button', { name: '添加组件', exact: true }).click()
  await dialog.locator('fieldset .n-base-selection').nth(0).click()
  await page.locator('.n-base-select-option').filter({ hasText: '受控UI夹具-analytics' }).click()
  await dialog.getByRole('button', { name: '保存看板', exact: true }).click()
  await expect(page).toHaveURL(/\/dashboards\/[a-f0-9-]+$/)
  await expect(
    page.getByRole('listitem').filter({ hasText: '受控页面报告，未调用真实模型' }),
  ).toBeVisible()
  await page.reload()
  await expect(page.getByText('受控合成看板', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '编辑看板', exact: true }).click()
  dialog = page.getByRole('dialog', { name: '编辑看板', exact: true })
  await dialog.getByLabel('看板名称', { exact: true }).fill('受控合成看板已更新')
  await dialog
    .locator('fieldset label')
    .filter({ hasText: '组件类型' })
    .locator('.n-base-selection')
    .click()
  await page.locator('.n-base-select-option').filter({ hasText: '统计结果' }).click()
  await dialog.getByRole('button', { name: '保存看板', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText('描述统计 · 3 行', { exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByText('受控合成看板已更新', { exact: true })).toBeVisible()
  for (const width of [1280, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({
      path: testInfo.outputPath(`dashboard-controlled-fixture-${width}.png`),
    })
  }
  await page.getByRole('button', { name: '删除', exact: true }).click()
  await page
    .getByRole('dialog', { name: '删除看板', exact: true })
    .getByRole('button', { name: '删除看板', exact: true })
    .click()
  await expect(page).toHaveURL(/\/dashboards$/)
  await expect(page.getByText(/尚无看板/)).toBeVisible()
  await page.getByRole('link', { name: '自动化', exact: true }).click()
  await page.getByRole('button', { name: '新建工作流', exact: true }).click()
  dialog = page.getByRole('dialog', { name: '从报告创建工作流', exact: true })
  await dialog.locator('.n-base-selection').nth(0).click()
  await page.locator('.n-base-select-option').filter({ hasText: '受控UI夹具-sales' }).click()
  await expect(dialog.getByText(/来源已核验/)).toBeVisible()
  const policy = () =>
    dialog.locator('label').filter({ hasText: '数据更新方式' }).locator('.n-base-selection')
  await policy().click()
  await expect(
    page.locator('.n-base-select-option').filter({ hasText: '使用最新上传的数据' }),
  ).toHaveClass(/disabled/)
  await dialog.getByText('数据更新方式', { exact: false }).first().click()
  if ((await dialog.locator('.workflow-advanced').getAttribute('open')) === null)
    await dialog.locator('.workflow-advanced summary').click()
  await dialog.getByRole('checkbox', { name: '按完整期间滚动比较', exact: true }).check()
  await policy().click()
  await page.locator('.n-base-select-option').filter({ hasText: '使用最新上传的数据' }).click()
  await dialog.getByRole('textbox', { name: /工作流名称/ }).fill('受控销售滚动比较工作流')
  await expect(dialog.getByRole('checkbox', { name: /^我同意/ })).not.toBeChecked()
  const created = page.waitForResponse(
    (r) => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/v1/workflows',
  )
  await dialog.getByRole('button', { name: '保存为暂停', exact: true }).click()
  const response = await created
  expect(response.status()).toBe(201)
  const workflow = await response.json()
  expect(workflow.status).toBe('paused')
  expect(workflow.version_policy).toBe('latest_ready')
  expect(workflow.run_count).toBe(0)
  expect(workflow.template.rolling_period).toEqual({
    unit: 'month',
    count: 1,
    timezone: 'Asia/Shanghai',
  })
  await expect(dialog).toBeHidden()
  await page.reload()
  await expect(page.getByText('已暂停', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '受控销售滚动比较工作流的更多操作', exact: true }).click()
  await page.getByText('编辑设置', { exact: true }).click()
  dialog = page.getByRole('dialog', { name: '编辑工作流', exact: true })
  if ((await dialog.locator('.workflow-advanced').getAttribute('open')) === null)
    await dialog.locator('.workflow-advanced summary').click()
  await expect(
    dialog.getByRole('checkbox', { name: '按完整期间滚动比较', exact: true }),
  ).toBeChecked()
  await dialog.locator('label').filter({ hasText: '完整期间数量' }).locator('input').fill('2')
  await dialog.locator('label').filter({ hasText: '完整期间数量' }).locator('input').press('Tab')
  await dialog.locator('label').filter({ hasText: '期间时区' }).locator('.n-base-selection').click()
  await page.locator('.n-base-select-option').filter({ hasText: 'UTC' }).click()
  for (const width of [1280, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await page.waitForTimeout(400)
    await expect(dialog.getByRole('button', { name: '保存并暂停', exact: true })).toBeInViewport()
    await page.screenshot({ path: testInfo.outputPath(`workflow-rolling-editor-${width}.png`) })
  }
  const updated = page.waitForResponse(
    (r) =>
      r.request().method() === 'PATCH' &&
      new URL(r.url()).pathname === `/api/v1/workflows/${workflow.id}`,
  )
  await dialog.getByRole('button', { name: '保存并暂停', exact: true }).click()
  const update = await updated
  expect(update.status()).toBe(200)
  const changed = await update.json()
  expect(changed.status).toBe('paused')
  expect(changed.template.rolling_period).toEqual({ unit: 'month', count: 2, timezone: 'UTC' })
  expect(changed.execution_authorized).toBe(false)
  await expect(dialog).toBeHidden()
  await page.reload()
  await expect(page.getByText(/滚动比较：2 个完整月/)).toBeVisible()
  await page.getByRole('button', { name: '历史', exact: true }).click()
  await expect(page.getByText('尚无已接受运行。', { exact: true })).toBeVisible()
  await page.keyboard.press('Escape')
  expect((await page.request.get(`/api/v1/workflows/${workflow.id}/runs`)).status()).toBe(200)
  for (const width of [1280, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: testInfo.outputPath(`workflow-controlled-fixture-${width}.png`) })
  }
  await page.getByRole('link', { name: '分析成果', exact: true }).click()
  await page.getByRole('link', { name: '业务看板', exact: true }).click()
  await page.getByRole('button', { name: '新建看板', exact: true }).click()
  dialog = page.getByRole('dialog', { name: '新建看板', exact: true })
  await dialog.getByLabel('看板名称', { exact: true }).fill('受控工作流跟随看板')
  await dialog.getByRole('button', { name: '添加组件', exact: true }).click()
  await dialog
    .locator('fieldset label')
    .filter({ hasText: '来源报告' })
    .locator('.n-base-selection')
    .click()
  await page.locator('.n-base-select-option').filter({ hasText: '受控UI夹具-sales' }).click()
  await dialog
    .locator('fieldset label')
    .filter({ hasText: '报告更新方式' })
    .locator('.n-base-selection')
    .click()
  await page.locator('.n-base-select-option').filter({ hasText: '跟随工作流最新成功报告' }).click()
  await expect(dialog.getByRole('button', { name: '保存看板', exact: true })).toBeDisabled()
  await dialog
    .locator('fieldset label')
    .filter({ hasText: '关联工作流' })
    .locator('.n-base-selection')
    .click()
  await page.locator('.n-base-select-option').filter({ hasText: '受控销售滚动比较工作流' }).click()
  await dialog.getByRole('button', { name: '保存看板', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText('此工作流尚无成功报告。', { exact: true })).toBeVisible()
  await expect(
    page.getByRole('listitem').filter({ hasText: '受控页面报告，未调用真实模型' }),
  ).toBeHidden()
  await page.reload()
  await expect(page.getByText('此工作流尚无成功报告。', { exact: true })).toBeVisible()
  for (const width of [1280, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await page.screenshot({ path: testInfo.outputPath(`dashboard-follow-no-success-${width}.png`) })
  }
  await page.getByRole('button', { name: '编辑看板', exact: true }).click()
  dialog = page.getByRole('dialog', { name: '编辑看板', exact: true })
  await dialog
    .locator('fieldset label')
    .filter({ hasText: '报告更新方式' })
    .locator('.n-base-selection')
    .click()
  await page
    .locator('.n-base-select-option')
    .filter({ hasText: /^固定报告$/ })
    .click()
  await dialog.getByRole('button', { name: '保存看板', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect(
    page.getByRole('listitem').filter({ hasText: '受控页面报告，未调用真实模型' }),
  ).toBeVisible()
  await page.reload()
  await expect(page.getByText(/^固定报告 · 报告生成于/)).toBeVisible()
  // No resume/run-now, scheduler or model requests are made by this test.
})
