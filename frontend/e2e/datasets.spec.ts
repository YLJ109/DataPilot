import { test, expect, type Page } from '@playwright/test'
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

async function uploadAndParse(page: Page, name: string, content: string) {
  await page.getByRole('button', { name: '上传版本', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '上传新版本', exact: true })
  await dialog
    .getByLabel('选择文件')
    .setInputFiles({ name, mimeType: 'text/csv', buffer: Buffer.from(content) })
  const responsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === 'POST' &&
      /\/datasets\/[^/]+\/versions$/.test(new URL(response.url()).pathname),
  )
  await dialog.getByRole('button', { name: '上传新版本', exact: true }).click()
  const response = await responsePromise
  expect(response.status()).toBe(201)
  const version = await response.json()
  await expect(dialog).toBeHidden()
  // 使用生产解析入口处理这一个合成版本，不领取开发库队列。
  await execute(
    python,
    ['-m', 'app.modules.datasets.worker', '--once', '--version-id', version.id],
    {
      cwd: backend,
      timeout: 20_000,
      env: {
        ...process.env,
        DATABASE_URL: process.env.E2E_DATABASE_URL,
        STORAGE_DIR: process.env.E2E_STORAGE_DIR || path.join(backend, '.e2e-storage'),
        ENVIRONMENT: 'test',
        WORKER_ENABLED: 'false',
        DASHSCOPE_API_KEY: '',
      },
    },
  )
  const detailResponse = page.waitForResponse(
    (response) =>
      response.request().method() === 'GET' &&
      new URL(response.url()).pathname.endsWith(`/versions/${version.id}`) &&
      response.status() === 200,
  )
  await page.getByRole('button', { name: '刷新版本', exact: true }).click()
  await detailResponse
  return version.id as string
}

test('真实文件解析、版本隔离及智能体对话入口', async ({ page, request }, testInfo) => {
  test.setTimeout(60_000)
  const identity = { email: `files-${crypto.randomUUID()}@example.com`, password: 'Browser-2026!' }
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
  await page.getByRole('link', { name: '数据管理', exact: true }).click()
  await page.getByRole('link', { name: '数据集', exact: true }).click()
  await page.getByRole('button', { name: '新建数据集', exact: true }).click()
  await page.getByLabel('数据集名称', { exact: true }).fill('文件链路合成资料')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByRole('button', { name: /文件链路合成资料/ })).toBeVisible()

  const original = '订单,地区,金额\nA001,华东,100.50\nA002,华北,0\nA003,华东,\n'
  const first = await uploadAndParse(page, 'sales.csv', original)
  await expect(page.getByLabel('当前版本')).toContainText('V1 · 可预览')
  const preview = page.getByLabel('数据预览表', { exact: true })
  await expect(preview.getByRole('cell', { name: 'A001', exact: true })).toBeVisible()
  await expect(preview.getByRole('cell', { name: '0', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '字段质量', exact: true }).click()
  const quality = page.getByLabel('字段质量表', { exact: true })
  await expect(
    quality.getByRole('row').filter({ has: page.getByRole('cell', { name: '金额', exact: true }) }),
  ).toContainText('33.3%')
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.screenshot({ path: testInfo.outputPath('dataset-quality-1280.png') })
  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: '下载原文件', exact: true }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe('sales.csv')
  const stream = await download.createReadStream()
  const chunks = []
  for await (const chunk of stream!) chunks.push(chunk)
  expect(Buffer.concat(chunks).toString('utf8')).toBe(original)

  await uploadAndParse(page, 'updated.csv', '订单,地区,金额\nB001,华南,250\n')
  await expect(page.getByLabel('当前版本')).toHaveValue(/.+/)
  await page.getByRole('button', { name: '数据预览', exact: true }).click()
  await expect(preview.getByRole('cell', { name: 'B001', exact: true })).toBeVisible()
  await page.getByLabel('当前版本').selectOption(first)
  await expect(preview.getByRole('cell', { name: 'A001', exact: true })).toBeVisible()
  await page.reload()
  await expect(preview.getByRole('cell', { name: 'B001', exact: true })).toBeVisible()

  await page.getByRole('link', { name: '智能体对话', exact: true }).click()
  await page.getByLabel('分析问题', { exact: true }).fill('比较合成资料的地区销售金额')
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeDisabled()
  await page.getByRole('button', { name: /^(选择数据|当前数据：)/ }).click()
  const context = page.getByRole('dialog', { name: '选择数据', exact: true })
  await context.getByRole('textbox', { name: /^数据集 / }).click()
  await page.getByText('文件链路合成资料', { exact: true }).last().click()
  await context.getByRole('textbox', { name: /^数据版本 / }).click()
  await page.locator('.n-base-select-option').filter({ hasText: /^v2$/ }).click()
  await context.getByRole('button', { name: '使用所选资料', exact: true }).click()
  await expect(context).toBeHidden()
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(page).toHaveURL(/\/analysis\/[a-f0-9-]+$/)
  await expect(page.getByRole('log', { name: '对话记录' })).toContainText(
    '比较合成资料的地区销售金额',
  )
  await expect(page.getByText('请求已排队，等待处理。', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '取消', exact: true }).click()
  await page.getByRole('button', { name: '取消任务', exact: true }).click()
  await expect(page.locator('.chat-toolbar')).toContainText('已取消')
  await page.reload()
  await expect(page.locator('.chat-toolbar')).toContainText('已取消')
  await page.getByRole('link', { name: '数据管理', exact: true }).click()
  await page.getByRole('link', { name: '数据集', exact: true }).click()
  await expect(preview.getByRole('cell', { name: 'B001', exact: true })).toBeVisible()

  await uploadAndParse(page, 'invalid.csv', '重复,重复\n1,2\n')
  await expect(page.getByRole('alert').filter({ hasText: /列名|重复/ })).toBeVisible()
  await expect(page.getByRole('button', { name: '重新解析', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '数据预览', exact: true })).toBeDisabled()
  await page.getByLabel('当前版本').selectOption(first)
  await expect(preview.getByRole('cell', { name: 'A001', exact: true })).toBeVisible()
  await page.getByRole('searchbox', { name: '搜索数据集名称' }).fill('不存在的合成名称')
  await page.getByRole('searchbox', { name: '搜索数据集名称' }).press('Enter')
  await expect(page.getByText('没有匹配的数据集', { exact: true })).toBeVisible()
  await expect(page.getByText('还没有数据集', { exact: true })).toBeHidden()
  await page.getByRole('button', { name: '清空筛选', exact: true }).click()
  await expect(page.getByRole('button', { name: /文件链路合成资料/ })).toBeVisible()
})

test('真实清洗先预览再创建版本，保留原文件和零值', async ({ page, request }, testInfo) => {
  const identity = {
    email: `cleaning-${crypto.randomUUID()}@example.com`,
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
  await page.getByRole('link', { name: '数据管理', exact: true }).click()
  await page.getByRole('link', { name: '数据集', exact: true }).click()
  await page.getByRole('button', { name: '新建数据集', exact: true }).click()
  await page.getByLabel('数据集名称', { exact: true }).fill('不可变清洗合成资料')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  const source = await uploadAndParse(page, 'cleaning.csv', '名称,金额\n 甲 ,0\n甲,0\n')
  await page.getByRole('button', { name: '字段质量', exact: true }).click()
  await page.getByRole('button', { name: '清洗数据', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '清洗数据 · V1', exact: true })
  await expect(dialog.getByRole('button', { name: '创建新版本', exact: true })).toBeDisabled()
  await dialog.locator('.cleaning-rule').first().locator('.n-base-selection').nth(1).click()
  await page.getByText('名称', { exact: true }).last().click()
  await dialog.getByText('规则 1', { exact: true }).click()
  await dialog.getByRole('button', { name: /添加规则/ }).click()
  await dialog.locator('.cleaning-rule').nth(1).locator('.n-base-selection').first().click()
  await page.getByText('删除重复记录', { exact: true }).last().click()
  const responsePromise = page.waitForResponse((response) =>
    response.url().includes('/cleaning/preview'),
  )
  await dialog.getByRole('button', { name: '预览清洗结果', exact: true }).click()
  const response = await responsePromise
  expect(response.status()).toBe(200)
  const preview = await response.json()
  expect(preview).toMatchObject({
    input_rows: 2,
    output_rows: 1,
    changed_cells: 1,
    removed_rows: 1,
  })
  await expect(dialog.getByRole('region', { name: '清洗预览' })).toContainText('2 → 1 行')
  await dialog.getByRole('region', { name: '清洗预览' }).scrollIntoViewIfNeeded()
  for (const width of [1440, 1280]) {
    await page.setViewportSize({ width, height: 900 })
    await expect(dialog.getByRole('button', { name: '创建新版本', exact: true })).toBeInViewport()
    await page.screenshot({ path: testInfo.outputPath(`cleaning-preview-${width}.png`) })
  }
  const datasetId = new URL(response.url()).pathname.split('/')[4]!
  const before = await page.request.get(`/api/v1/datasets/${datasetId}/versions`)
  expect((await before.json()).total).toBe(1)
  await dialog.getByRole('button', { name: '创建新版本', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByLabel('当前版本')).toContainText('V2 · 可预览')
  await page.getByRole('button', { name: '数据预览', exact: true }).click()
  await expect(
    page.getByLabel('数据预览表', { exact: true }).getByRole('cell', { name: '0', exact: true }),
  ).toBeVisible()
  const original = await page.request.get(`/api/v1/datasets/${datasetId}/versions/${source}`)
  const originalData = await original.json()
  expect(originalData.profile.row_count).toBe(2)
  expect(originalData.profile.preview[0]['名称']).toBe(' 甲 ')
})
