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
test('通用预测题集真实导入导出保留布尔和Pointer标准，不执行模型', async ({
  page,
  request,
}, testInfo) => {
  test.setTimeout(60000)
  const identity = {
    email: `evaluation-browser-${crypto.randomUUID()}@example.com`,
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
  await page.getByRole('button', { name: '新建数据集', exact: true }).click()
  await page.getByLabel('数据集名称', { exact: true }).fill('合成连续12月预测资料')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await page.getByRole('button', { name: '上传版本', exact: true }).click()
  const upload = page.getByRole('dialog', { name: '上传新版本', exact: true })
  const csv =
    '日期,金额\n' +
    Array.from({ length: 12 }, (_, i) => `2026-${String(i + 1).padStart(2, '0')}-01,${i + 1}`).join(
      '\n',
    ) +
    '\n'
  await upload.getByLabel('选择文件').setInputFiles({
    name: 'synthetic-forecast.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(csv),
  })
  const uploaded = page.waitForResponse(
    (r) =>
      r.request().method() === 'POST' &&
      /\/datasets\/[^/]+\/versions$/.test(new URL(r.url()).pathname),
  )
  await upload.getByRole('button', { name: '上传新版本', exact: true }).click()
  const response = await uploaded
  expect(response.status()).toBe(201)
  const version = await response.json()
  const datasetId = new URL(response.url()).pathname.split('/').at(-2)!
  await execute(
    python,
    ['-m', 'app.modules.datasets.worker', '--once', '--version-id', version.id],
    {
      cwd: backend,
      timeout: 20000,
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
  await page.getByRole('button', { name: '刷新版本', exact: true }).click()
  await expect(page.getByRole('cell', { name: '2026-01-01', exact: true })).toBeVisible()
  const forecast = await page.request.post(
    `/api/v1/analytics/${datasetId}/versions/${version.id}/forecast`,
    {
      headers: { Origin: 'http://127.0.0.1:5174' },
      data: { date_column: '日期', value_column: '金额', frequency: 'month', horizon: 1 },
    },
  )
  expect(forecast.status()).toBe(200)
  const calculation = await forecast.json()
  expect(calculation.observed_truncated).toBe(false)
  expect(calculation.forecast[0].value).toBeCloseTo(13, 8)
  const suite = {
    name: '合成12月预测标准（未运行模型）',
    cases: [
      {
        question: '预测下一月金额',
        dataset_id: datasetId,
        dataset_version_id: version.id,
        knowledge_version_ids: [],
        related_inputs: [],
        plan: {
          analysis_kind: 'analytics',
          operation: 'forecast',
          parameters: { date_column: '日期', value_column: '金额', frequency: 'month', horizon: 1 },
          evidence_ids: [],
          limitations: ['仅验证题集保存，未运行模型'],
        },
        expected_results: { observed_truncated: false, '/forecast/0/value': '13' },
      },
    ],
  }
  await page.getByRole('link', { name: '设置', exact: true }).click()
  await page.locator('summary').filter({ hasText: '高级工具' }).click()
  await page.getByRole('link', { name: '进入评测中心', exact: true }).click()
  await page.getByRole('button', { name: '新建题集', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '新建冻结题集', exact: true })
  const fileChooser = page.waitForEvent('filechooser')
  await dialog.getByRole('button', { name: '选择 JSON 题集', exact: true }).focus()
  await page.keyboard.press('Enter')
  await (
    await fileChooser
  ).setFiles({
    name: 'synthetic-analytics-suite.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(suite)),
  })
  await expect(dialog.getByRole('textbox', { name: '题集名称', exact: true })).toHaveValue(
    suite.name,
  )
  for (const width of [1280, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await page.waitForTimeout(350)
    await expect(dialog.getByRole('button', { name: '保存题集', exact: true })).toBeInViewport()
    await page.screenshot({ path: testInfo.outputPath(`analytics-evaluation-create-${width}.png`) })
  }
  const created = page.waitForResponse(
    (r) => r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/v1/evaluations',
  )
  await dialog.getByRole('button', { name: '保存题集', exact: true }).click()
  expect((await created).status()).toBe(201)
  await expect(dialog).toBeHidden()
  await page.reload()
  const row = page.getByRole('row').filter({ hasText: suite.name })
  await expect(row).toBeVisible()
  const downloadPromise = page.waitForEvent('download')
  await row.getByRole('button', { name: '导出', exact: true }).click()
  const download = await downloadPromise
  const stream = await download.createReadStream()
  const chunks = []
  for await (const chunk of stream!) chunks.push(chunk)
  const exported = JSON.parse(Buffer.concat(chunks).toString('utf8'))
  expect(exported.cases[0].expected_results).toEqual(suite.cases[0]!.expected_results)
  expect(exported.cases[0].plan).toEqual(suite.cases[0]!.plan)
  expect(exported.cases[0].dataset_version_id).toBe(version.id)
  // The expected value 13 is the deterministic continuation of the synthetic 1..12 sequence.
  // Creating and exporting the suite does not start an evaluation or call a model.
})
