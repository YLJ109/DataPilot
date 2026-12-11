import { saveBlob } from '@/shared/download'
import type { Page } from '@/shared/types'
import { http, responseData as data, toApiError } from '@/shared/http'

export type VersionStatus = 'uploaded' | 'processing' | 'ready' | 'failed'
export interface Dataset {
  id: string
  name: string
  created_at: string
}
export interface DatasetItem extends Dataset {
  version_count: number
  latest_status: VersionStatus | null
}
export interface Version {
  id: string
  dataset_id: string
  version_no: number
  status: VersionStatus
  created_at: string
}
export interface ColumnProfile {
  name: string
  inferred_type: 'number' | 'text' | 'date'
  unique_count?: number | null
  unique_count_lower_bound?: number
  duplicate_count?: number | null
  date_min?: string | null
  date_max?: string | null
  missing_count: number
  missing_rate: number
  min: string | null
  max: string | null
}
export interface Profile {
  duplicate_rows?: number
  candidate_keys?: string[]
  row_count: number
  columns: string[]
  missing_count: Record<string, number>
  preview: Record<string, string>[]
  column_profiles?: ColumnProfile[]
  format?: string
  sheet?: string
}
export interface VersionDetail extends Version {
  profile: Profile | null
  error_message: string | null
}
export type CleaningDateFormat = '%Y-%m-%d' | '%Y/%m/%d' | '%Y%m%d' | '%d/%m/%Y' | '%m/%d/%Y'
export type CleaningOperation =
  | { kind: 'trim'; columns: string[] }
  | { kind: 'fill_empty'; columns: string[]; value: string | number | boolean }
  | { kind: 'normalize_date'; columns: string[]; input_format: CleaningDateFormat }
  | { kind: 'deduplicate'; subset?: string[] | null }
export interface CleaningPreview {
  preview_token: string
  input_rows: number
  output_rows: number
  changed_cells: number
  removed_rows: number
  columns: string[]
  preview: Record<string, string>[]
  operation_counts: { kind: CleaningOperation['kind']; affected: number }[]
}
export const previewCleaning = (
  id: string,
  versionId: string,
  operations: CleaningOperation[],
  signal?: AbortSignal,
) =>
  data(
    http.post<CleaningPreview>(
      `/datasets/${id}/versions/${versionId}/cleaning/preview`,
      { operations },
      { signal },
    ),
  )
export const applyCleaning = (
  id: string,
  versionId: string,
  operations: CleaningOperation[],
  previewToken: string,
  key: string,
  signal?: AbortSignal,
) =>
  data(
    http.post<VersionDetail>(
      `/datasets/${id}/versions/${versionId}/cleaning/apply`,
      { operations, preview_token: previewToken },
      { headers: { 'Idempotency-Key': key }, signal },
    ),
  )
export interface DatasetQuery {
  q: string
  status: string
  sort: 'recent' | 'name'
  page: number
  page_size: number
}
export const listDatasets = (query: DatasetQuery, signal?: AbortSignal) =>
  data(
    http.get<Page<DatasetItem>>('/datasets', {
      params: { ...query, status: query.status || undefined },
      signal,
    }),
  )
export const createDataset = (name: string) => data(http.post<Dataset>('/datasets', { name }))
export const renameDataset = (id: string, name: string) =>
  data(http.patch<Dataset>(`/datasets/${id}`, { name }))
export const deleteDataset = (id: string) => data(http.delete<void>(`/datasets/${id}`))
export const listVersions = (id: string, page = 1, signal?: AbortSignal) =>
  data(
    http.get<Page<Version>>(`/datasets/${id}/versions`, {
      params: { page, page_size: 20 },
      signal,
    }),
  )
export const getVersion = (id: string, versionId: string, signal?: AbortSignal) =>
  data(http.get<VersionDetail>(`/datasets/${id}/versions/${versionId}`, { signal }))
export const retryVersion = (id: string, versionId: string) =>
  data(http.post<Version>(`/datasets/${id}/versions/${versionId}/retry`))
export function uploadVersion(
  id: string,
  file: File,
  signal: AbortSignal,
  progress: (value: number | null) => void,
) {
  const form = new FormData()
  form.append('file', file)
  return data(
    http.post<Version>(`/datasets/${id}/versions`, form, {
      timeout: 60_000,
      signal,
      onUploadProgress(event) {
        progress(event.total ? Math.min(99, Math.round((event.loaded / event.total) * 100)) : null)
      },
    }),
  )
}
export async function downloadVersion(id: string, version: Version) {
  try {
    const response = await http.get<Blob>(`/datasets/${id}/versions/${version.id}/download`, {
      responseType: 'blob',
    })
    const disposition = String(response.headers['content-disposition'] || '')
    const encoded = disposition.match(/filename\*=utf-8''([^;]+)/i)?.[1]
    const plain = disposition.match(/filename="([^"]+)"/i)?.[1]
    const filename = (
      encoded ? decodeURIComponent(encoded) : plain || `dataset-v${version.version_no}.bin`
    )
      // 文件名必须主动移除路径分隔符与控制字符。
      // oxlint-disable-next-line no-control-regex
      .replace(/[\\/\x00-\x1f]/g, '_')
    saveBlob(response.data, filename)
  } catch (error) {
    throw toApiError(error)
  }
}
export const statusLabel: Record<VersionStatus, string> = {
  uploaded: '待解析',
  processing: '解析中',
  ready: '可预览',
  failed: '解析失败',
}
