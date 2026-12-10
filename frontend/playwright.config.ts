import { defineConfig } from '@playwright/test'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

if (!process.env.E2E_DATABASE_URL) throw new Error('E2E_DATABASE_URL 必须指向隔离验收数据库')
const backend = fileURLToPath(new URL('../backend', import.meta.url))
const python = path.join(backend, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
export default defineConfig({
  testDir: './e2e',
  workers: 1,
  retries: 0,
  timeout: 30_000,
  use: { baseURL: 'http://127.0.0.1:5174', viewport: { width: 1440, height: 900 },
    reducedMotion: 'reduce', trace: 'retain-on-failure' },
  webServer: [
    { command: `"${python}" -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8010`,
      cwd: backend, url: 'http://127.0.0.1:8010/ready', reuseExistingServer: false,
      env: { DATABASE_URL: process.env.E2E_DATABASE_URL, ENVIRONMENT: 'test', WORKER_ENABLED: 'false',
        STORAGE_DIR: process.env.E2E_STORAGE_DIR || path.join(backend, '.e2e-storage'),
        TRUSTED_ORIGINS: '["http://127.0.0.1:5174"]', DASHSCOPE_API_KEY: '' } },
    { command: 'npm run dev -- --port 5174 --bypass-lock', url: 'http://127.0.0.1:5174', reuseExistingServer: false,
      env: { API_PROXY_URL: 'http://127.0.0.1:8010', VITEST: '1' } },
  ],
})
