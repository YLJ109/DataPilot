import axios, { type AxiosResponse } from 'axios'

import { ApiError } from './errors'

// 公共实例保留 AxiosResponse，不在拦截器中偷换返回类型。
export const http = axios.create({
  baseURL: '/api/v1',
  timeout: 10_000,
  headers: { Accept: 'application/json' },
})

export function toApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error
  if (!axios.isAxiosError(error)) {
    return new ApiError(null, 'unknown_error', '未能确认请求结果，请稍后核对')
  }
  if (error.code === 'ERR_CANCELED') {
    return new ApiError(null, 'request_cancelled', '请求已取消，服务端操作可能仍在进行')
  }
  if (!error.response) {
    const timeout = error.code === 'ECONNABORTED' || error.code === 'ETIMEDOUT'
    return new ApiError(
      null,
      timeout ? 'request_timeout' : 'network_error',
      timeout ? '等待响应超时，请先核对操作结果' : '连接异常，请检查网络后重试',
    )
  }

  const status = error.response.status
  const data: unknown = error.response.data
  if (
    status < 500 &&
    isRecord(data) &&
    isRecord(data.error) &&
    typeof data.error.code === 'string' &&
    typeof data.error.message === 'string'
  ) {
    return new ApiError(status, data.error.code, data.error.message)
  }
  return new ApiError(status, 'http_error', '服务暂时不可用，请稍后再试')
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export async function responseData<T>(request: Promise<AxiosResponse<T>>): Promise<T> {
  try {
    return (await request).data
  } catch (error) {
    throw toApiError(error)
  }
}
