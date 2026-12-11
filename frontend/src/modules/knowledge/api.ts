import type { Page } from '@/shared/types'
import { http, responseData as data } from '@/shared/http'

export type TrustLevel = 'unreviewed' | 'reference' | 'authoritative'

export interface KnowledgeVersion {
  id: string
  version_no: number
  trust_level: TrustLevel
  business_scope: string | null
  source_description: string | null
  dataset_id: string | null
  valid_from: string | null
  valid_until: string | null
  chunk_count: number
  index_status: string | null
  is_active: boolean
  created_at: string
}

export interface KnowledgeDocument {
  id: string
  title: string
  created_at: string
  versions: KnowledgeVersion[]
}

export interface Chunk {
  id: string
  chunk_index: number
  content: string
  headings: Record<string, string>
}

export interface ChunkPage {
  version_id: string
  items: Chunk[]
  total: number
  page: number
  page_size: number
}

export const listDocuments = (page = 1, signal?: AbortSignal, q = '', archived = false) =>
  data(
    http.get<Page<KnowledgeDocument>>('/knowledge/documents', {
      params: { page, page_size: 20, q, archived },
      signal,
    }),
  )

export const archiveDocument = (id: string) => data(http.delete(`/knowledge/documents/${id}`))
export const restoreDocument = (id: string) => data(http.post(`/knowledge/documents/${id}/restore`))
export const renameDocument = (id: string, title: string) =>
  data(http.put(`/knowledge/documents/${id}`, { title }))

export const listChunks = (versionId: string, page = 1, signal?: AbortSignal) =>
  data(
    http.get<ChunkPage>(`/knowledge/versions/${versionId}/chunks`, {
      params: { page, page_size: 20 },
      signal,
    }),
  )

export const reviewVersion = (
  versionId: string,
  action: 'confirm_reference' | 'withdraw_reference',
  note: string,
) =>
  data(
    http.post<{ version_id: string; trust_level: string; changed: boolean }>(
      `/knowledge/versions/${versionId}/review`,
      { action, confirmed: true, note },
    ),
  )

export const trustLabel: Record<TrustLevel, string> = {
  unreviewed: '未审核',
  reference: '参考',
  authoritative: '权威',
}

export interface IndexStatus {
  generation_id: string
  status: string
  is_active: boolean
  expected_chunk_count: number
  saved_vector_count: number
  error_code: string | null
}

export interface EvidenceHit extends Chunk {
  generation_id: string
  distance: number
  document_id: string
  version_id: string
  source_description: string
  business_scope: string
  dataset_id: string | null
  trust_level: TrustLevel
  valid_from: string
  valid_until: string | null
}

export interface EvidenceCandidate {
  version_id: string
  document_id: string
  source_description: string
  business_scope: string
  trust_level: TrustLevel
  generation_id: string
  hits: EvidenceHit[]
}

export interface BusinessEvidence {
  status: 'sufficient' | 'insufficient' | 'multiple_sources'
  candidates: EvidenceCandidate[]
  note: string | null
}

export const buildIndex = (versionId: string) =>
  data(
    http.post<{ version_id: string; generation_id: string }>(
      `/knowledge/versions/${versionId}/index`,
    ),
  )

export const getIndexStatus = (versionId: string, generationId: string) =>
  data(http.get<IndexStatus>(`/knowledge/versions/${versionId}/indexes/${generationId}`))

export const retrieveEvidence = (
  versionId: string,
  body: {
    question: string
    business_scope: string
    as_of: string
    dataset_id?: string | null
    limit?: number
  },
) => data(http.post<EvidenceHit[]>(`/knowledge/versions/${versionId}/retrieve`, body))

export interface KnowledgeAnswer {
  answer: string
  insufficient: boolean
  citations: EvidenceHit[]
}

export const answerQuestion = (
  versionId: string,
  body: {
    question: string
    business_scope: string
    as_of: string
    dataset_id?: string | null
    limit?: number
  },
) =>
  data(
    http.post<KnowledgeAnswer>(`/knowledge/versions/${versionId}/answer`, body, {
      timeout: 100_000,
    }),
  )

export function uploadDocument(
  form: {
    title: string
    source_description: string
    business_scope: string
    valid_from: string
    valid_until: string
  },
  file: File,
  signal: AbortSignal,
  documentId?: string,
) {
  const body = new FormData()
  body.append('title', form.title)
  body.append('source_description', form.source_description)
  body.append('business_scope', form.business_scope)
  body.append('valid_from', form.valid_from)
  if (form.valid_until) body.append('valid_until', form.valid_until)
  body.append('file', file)
  return data(
    http.post<{ document_id: string; version_id: string; chunk_count: number }>(
      documentId ? `/knowledge/documents/${documentId}/versions` : '/knowledge/documents',
      body,
      { timeout: 60_000, signal },
    ),
  )
}

export interface KnowledgeSummary {
  documents_total: number
  versions_total: number
  chunks_total: number
  needs_review_versions: number
  indexed_versions: number
}
export const getKnowledgeSummary = (signal?: AbortSignal) =>
  data(http.get<KnowledgeSummary>('/knowledge/summary', { signal }))
