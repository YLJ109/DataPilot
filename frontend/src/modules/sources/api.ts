import { http, responseData as data } from '@/shared/http'
import type { Version } from '@/modules/datasets/api'

export interface AllowedTable {
  schema_name: string
  table_name: string
}
export interface SourceInput {
  name: string
  host: string
  port: number
  database: string
  username: string
  password?: string
  ssl_mode: 'require' | 'verify-full' | 'disable'
  allowed_tables: AllowedTable[]
}
export interface Source extends Omit<SourceInput, 'password'> {
  id: string
  created_at: string
}
export interface SourceColumn {
  column_name: string
  data_type: string
  is_nullable: boolean
}
export interface SourceTable extends AllowedTable {
  columns: SourceColumn[]
}
export interface SourcePreview {
  columns: SourceColumn[]
  rows: Record<string, string | null>[]
  limit: number
  truncated: boolean
}
export const listSources = (signal?: AbortSignal) =>
  data(http.get<Source[]>('/sources', { signal }))
export const saveSource = (body: SourceInput, id?: string) =>
  data(id ? http.patch<Source>(`/sources/${id}`, body) : http.post<Source>('/sources', body))
export const deleteSource = (id: string) => data(http.delete(`/sources/${id}`))
export const testSource = (id: string) =>
  data(http.post<{ connected: boolean; read_only: boolean }>(`/sources/${id}/test`))
export const listSourceTables = (id: string, signal?: AbortSignal) =>
  data(http.get<SourceTable[]>(`/sources/${id}/tables`, { signal }))
export const previewSource = (
  id: string,
  table: AllowedTable,
  limit: number,
  signal?: AbortSignal,
) =>
  data(
    http.get<SourcePreview>(`/sources/${id}/preview`, {
      params: { schema_name: table.schema_name, table_name: table.table_name, limit },
      signal,
    }),
  )
export const importSource = (id: string, table: AllowedTable, datasetId: string) =>
  data(
    http.post<Version>(`/sources/${id}/import`, {
      schema_name: table.schema_name,
      table_name: table.table_name,
      dataset_id: datasetId,
    }),
  )
