import { ApiError } from '@/shared/errors'
import { http, toApiError } from '@/shared/http'

export interface RegisterInput {
  email: string
  password: string
}

export interface UserOutput {
  id: string
  email: string
  created_at: string
}

export async function registerUser(input: RegisterInput): Promise<UserOutput> {
  try {
    const response = await http.post<unknown>('/auth/register', input)
    if (!isUserOutput(response.data)) {
      throw new ApiError(response.status, 'invalid_response', '响应格式异常，请先核对注册结果')
    }
    return response.data
  } catch (error) {
    throw toApiError(error)
  }
}

function isUserOutput(value: unknown): value is UserOutput {
  if (typeof value !== 'object' || value === null) return false
  return (
    'id' in value &&
    typeof value.id === 'string' &&
    'email' in value &&
    typeof value.email === 'string' &&
    'created_at' in value &&
    typeof value.created_at === 'string'
  )
}

export interface LoginInput {
  email: string
  password: string
}

export async function loginUser(input: LoginInput): Promise<UserOutput> {
  try {
    const response = await http.post<unknown>('/auth/login', input)

    if (!isUserOutput(response.data)) {
      throw new ApiError(
        response.status,
        'invalid_response',
        '登录响应格式异常，请核对登录状态',
      )
    }

    return response.data
  } catch (error) {
    throw toApiError(error)
  }
}

export async function fetchCurrentUser(): Promise<UserOutput> {
  try {
    const response = await http.get<unknown>('/auth/me')

    if (!isUserOutput(response.data)) {
      throw new ApiError(
        response.status,
        'invalid_response',
        '账户响应格式异常',
      )
    }

    return response.data
  } catch (error) {
    throw toApiError(error)
  }
}

export async function logoutUser(): Promise<void> {
  try {
    const response = await http.post('/auth/logout')

    if (response.status !== 204) {
      throw new ApiError(
        response.status,
        'invalid_response',
        '未能确认退出结果',
      )
    }
  } catch (error) {
    throw toApiError(error)
  }
}
