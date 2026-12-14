import { test, expect } from '@playwright/test'

test('知识文档真实导入、审核、改名与归档恢复', async ({ page, request }) => {
  const identity = {
    email: `knowledge-${crypto.randomUUID()}@example.com`,
    password: 'Browser-2026!',
  }
  expect(
    (
      await request.post('/api/v1/auth/register', {
        data: identity,
        headers: { Origin: 'http://127.0.0.1:5174' },
      })
    ).status(),
  ).toBe(201)
  await page.goto('/login')
  await page.getByLabel('邮箱', { exact: true }).fill(identity.email)
  await page.getByLabel('密码', { exact: true }).fill(identity.password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/analysis$/)
  await page.getByRole('link', { name: '知识库', exact: true }).click()
  const trigger = page.getByRole('button', { name: '导入文档', exact: true })
  await trigger.click()
  const dialog = page.getByRole('dialog', { name: '导入知识文档', exact: true })
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(trigger).toBeFocused()
  await trigger.click()
  await dialog.locator('input[type="file"]').setInputFiles({
    name: 'synthetic-policy.md',
    mimeType: 'text/markdown',
    buffer: Buffer.from('# 合成销售口径\n按订单去重，销售额使用人民币，退款另列。\n'),
  })
  await dialog.locator('summary').filter({ hasText: '标题、来源与失效时间' }).click()
  await dialog.getByLabel('标题', { exact: true }).fill('浏览器合成销售口径')
  await dialog.getByLabel('来源说明', { exact: true }).fill('合成验收资料，无真实客户信息')
  await dialog.getByLabel('业务范围', { exact: true }).fill('合成销售')
  await dialog.getByLabel('生效时间', { exact: true }).fill('2026-01-01T00:00')
  await dialog.getByRole('button', { name: '导入', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByRole('button', { name: /浏览器合成销售口径/ })).toBeVisible()
  await page.getByRole('button', { name: /浏览器合成销售口径/ }).click()
  await expect(page.getByText('1 片段 · 未建索引', { exact: true })).toBeVisible()
  await expect(page.locator('.chunk-text')).toContainText('退款另列')
  await page.getByRole('button', { name: '更多操作', exact: true }).click()
  await page.getByText('资料信息', { exact: true }).click()
  const info = page.getByRole('dialog', { name: '资料信息', exact: true })
  const close = info.getByRole('button', { name: 'close', exact: true })
  await close.hover()
  const closeStyle = await close.evaluate((element) => {
    const box = element.getBoundingClientRect()
    return { width: box.width, height: box.height, minHeight: getComputedStyle(element).minHeight }
  })
  expect(closeStyle.width).toBe(closeStyle.height)
  expect(closeStyle.height).toBeLessThan(30)
  expect(['0px', 'auto']).toContain(closeStyle.minHeight)
  await close.click()
  await expect(info).toBeHidden()
  await page.getByRole('button', { name: '确认为参考', exact: true }).click()
  await expect(page.getByRole('button', { name: '确认为参考', exact: true })).toBeHidden()
  await page.getByRole('button', { name: '更多操作', exact: true }).click()
  await page.getByText('重命名', { exact: true }).click()
  const rename = page.getByRole('dialog', { name: '重命名资料', exact: true })
  await rename.getByLabel('资料名称', { exact: true }).fill('已复核的合成口径')
  await rename.getByRole('button', { name: '保存名称', exact: true }).click()
  await expect(rename).toBeHidden()
  await page.reload()
  await expect(page.getByRole('button', { name: /已复核的合成口径/ })).toBeVisible()
  await page.getByRole('button', { name: /已复核的合成口径/ }).click()
  await page.getByRole('button', { name: '更多操作', exact: true }).click()
  await page.getByText('归档资料', { exact: true }).click()
  await page.getByRole('button', { name: '归档', exact: true }).click()
  await expect(page.getByText('知识库还没有资料', { exact: true })).toBeVisible()
  await page.getByRole('checkbox', { name: '已归档', exact: true }).check()
  await expect(page.getByRole('button', { name: /已复核的合成口径/ })).toBeVisible()
  await page.getByRole('button', { name: /已复核的合成口径/ }).click()
  await page.getByRole('button', { name: '恢复资料', exact: true }).click()
  await expect(page.getByText('暂无归档资料', { exact: true })).toBeVisible()
  await page.getByRole('checkbox', { name: '已归档', exact: true }).uncheck()
  await expect(page.getByRole('button', { name: /已复核的合成口径/ })).toBeVisible()
  await page.getByRole('button', { name: /已复核的合成口径/ }).click()
  await expect(page.getByRole('button', { name: '构建索引', exact: true })).toBeVisible()
})
