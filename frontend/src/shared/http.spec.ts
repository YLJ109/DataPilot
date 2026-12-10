import { describe, expect, it } from 'vitest'

import { ApiError } from './errors'
import { toApiError } from './http'

describe('Axios 错误适配', () => {
  it('保留后端安全的业务错误码', () => {
    const error = toApiError({
      isAxiosError: true,
      response: {
        status: 409,
        data: {
          error: {
            code: 'email_already_exists',
            message: '邮箱已注册',
            details: [],
          },
        },
      },
    })
    expect(error.status).toBe(409)
    expect(error.code).toBe('email_already_exists')
  })

  it('不直接展示 500 原始错误', () => {
    const error = toApiError({
      isAxiosError: true,
      response: { status: 500, data: { error: { code: 'db_error', message: 'private SQL' } } },
    })
    expect(error.message).not.toContain('private SQL')
  })

  it('超时保留结果不确定语义', () => {
    const error = toApiError({ isAxiosError: true, code: 'ECONNABORTED' })
    expect(error.status).toBeNull()
    expect(error.code).toBe('request_timeout')
    expect(error.message).toContain('核对')
  })

  it('不重复包装运行时响应校验错误', () => {
    const error = new ApiError(201, 'invalid_response', '响应格式异常')
    expect(toApiError(error)).toBe(error)
  })
})
