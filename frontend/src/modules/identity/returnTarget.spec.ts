import { beforeEach, expect, it } from 'vitest'
import { captureInvitation, takeInvitation } from '@/modules/organizations/invitation'
import { safeReturnPath, postLoginDestination } from './returnTarget'
beforeEach(() => takeInvitation())
it('允许已注册工作区深链并保留业务query/hash', () => {
  expect(safeReturnPath('/reports/123-ab?q=销售#evidence')).toBe(
    '/reports/123-ab?q=%E9%94%80%E5%94%AE#evidence',
  )
  expect(safeReturnPath('/runs/task-1')).toBe('/runs/task-1')
  expect(safeReturnPath('/settings')).toBe('/settings')
})
it.each([
  'https://evil.example',
  '//evil.example',
  '/\\evil.example',
  'javascript:alert(1)',
  '/login',
  '/register',
  '/login?returnTo=/reports',
  '/unknown',
  '/reports/%2f%2fevil',
  '/reports/a%0d%0a',
  '/reports/a b',
  null,
  ['/reports'],
])('拒绝非白名单或危险返回地址 %s', (value) => {
  expect(safeReturnPath(value)).toBeNull()
  expect(postLoginDestination(value)).toBe('/analysis')
})
it('邀请优先且不消费令牌，普通登录默认分析页', () => {
  expect(postLoginDestination(null)).toBe('/analysis')
  captureInvitation('#invite=abcdefghijklmnopqrstuvwxyz123456')
  expect(postLoginDestination('/reports/report-1')).toBe('/teams')
  expect(takeInvitation()).toBe('abcdefghijklmnopqrstuvwxyz123456')
})
