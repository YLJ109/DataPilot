import { beforeEach, expect, it, vi } from 'vitest'
import {
  captureInvitation,
  takeInvitation,
  hasPendingInvitation,
  loginDestination,
} from './invitation'
beforeEach(() => {
  takeInvitation()
  window.history.replaceState({}, '', '/teams')
})
it('路由进入前捕获fragment并立即清地址，只保留内存且只取一次', () => {
  window.history.replaceState({}, '', '/teams#invite=abcdefghijklmnopqrstuvwxyz123456')
  const local = vi.spyOn(Storage.prototype, 'setItem')
  expect(captureInvitation('#invite=abcdefghijklmnopqrstuvwxyz123456')).toBe(true)
  expect(window.location.hash).toBe('')
  expect(hasPendingInvitation()).toBe(true)
  expect(loginDestination()).toBe('/teams')
  expect(takeInvitation()).toBe('abcdefghijklmnopqrstuvwxyz123456')
  expect(takeInvitation()).toBe('')
  expect(loginDestination()).toBe('/analysis')
  expect(local).not.toHaveBeenCalled()
  local.mockRestore()
})
it('无效长度或字符清fragment且不作为邀请；普通hash不改变登录', () => {
  expect(captureInvitation('#invite=bad')).toBe(true)
  expect(hasPendingInvitation()).toBe(false)
  expect(captureInvitation('#invite=' + 'x'.repeat(201))).toBe(true)
  expect(hasPendingInvitation()).toBe(false)
  expect(captureInvitation('#section')).toBe(false)
})
