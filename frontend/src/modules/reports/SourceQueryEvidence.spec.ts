import { mount } from '@vue/test-utils'
import { it, expect } from 'vitest'
import SourceQueryEvidence from './SourceQueryEvidence.vue'
it('原连接删除后仍显示冻结审计，SQL只作为转义文本', () => {
  const w = mount(SourceQueryEvidence, {
    props: {
      evidence: {
        source_id: null,
        snapshot_id: 'snapshot-1',
        sql: "SELECT '<script>alert(1)</script>' FROM business.sales",
        tables: [{ schema_name: 'business', table_name: 'sales' }],
        created_at: '2026-12-11T00:00:00Z',
      },
    },
  })
  expect(w.text()).toContain('原连接已删除')
  expect(w.text()).toContain('snapshot-1')
  expect(w.find('pre').text()).toContain('<script>')
  expect(w.find('script').exists()).toBe(false)
  w.unmount()
})
