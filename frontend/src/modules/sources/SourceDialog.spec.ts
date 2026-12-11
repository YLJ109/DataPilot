import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { NButton } from 'naive-ui'
import SourceDialog from './SourceDialog.vue'
import { saveSource, type Source } from './api'
vi.mock('./api', async (load) => ({
  ...(await load<typeof import('./api')>()),
  saveSource: vi.fn<typeof saveSource>(),
}))
const source: Source = {
  id: 'source-1',
  name: '合成连接',
  host: 'db.example.test',
  port: 5432,
  database: 'synthetic',
  username: 'readonly',
  ssl_mode: 'require',
  allowed_tables: [{ schema_name: 'public', table_name: 'orders' }],
  created_at: '2026-12-11T00:00:00Z',
}
let wrapper: VueWrapper
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})
function page(editing?: Source) {
  wrapper = mount(SourceDialog, {
    props: { source: editing },
    global: { stubs: { teleport: true } },
  })
}
async function save() {
  await wrapper
    .findAllComponents(NButton)
    .find((item) => item.text() === '保存连接')!
    .trigger('click')
  await flushPromises()
}
it('编辑时不回显口令，留空保存会省略password而非发送空串', async () => {
  page(source)
  expect(wrapper.get('input[aria-label="连接口令"]').element).toHaveProperty('value', '')
  vi.mocked(saveSource).mockResolvedValue(source)
  await save()
  expect(saveSource).toHaveBeenCalledWith(
    expect.objectContaining({
      name: '合成连接',
      password: undefined,
      allowed_tables: source.allowed_tables,
    }),
    'source-1',
  )
  expect(wrapper.emitted('saved')).toHaveLength(1)
})
it('新连接缺少必要字段时不发出请求', async () => {
  page()
  await save()
  expect(saveSource).not.toHaveBeenCalled()
  expect(wrapper.text()).toContain('请填写连接信息')
})
it('真实保存失败保持错误与表单，不假称连接已成功', async () => {
  page(source)
  vi.mocked(saveSource).mockRejectedValue(new Error('数据源加密配置尚未就绪'))
  await save()
  expect(wrapper.text()).toContain('数据源加密配置尚未就绪')
  expect(wrapper.emitted('saved')).toBeUndefined()
  expect(wrapper.get('input[aria-label="连接名称"]').element).toHaveProperty('value', source.name)
})
