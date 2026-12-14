import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError } from '@/shared/errors'
import { useSessionStore } from '@/modules/identity/session'
import {
  uploadDocument,
  answerQuestion,
  buildIndex,
  retrieveEvidence,
  type EvidenceHit,
  listChunks,
  listDocuments,
  getKnowledgeSummary,
  type KnowledgeSummary,
  reviewVersion,
  archiveDocument,
  restoreDocument,
  renameDocument,
  type Chunk,
  type KnowledgeDocument,
  type KnowledgeVersion,
} from './api'

/** 页面状态、请求与生命周期；视图只负责呈现和事件绑定。 */
export function useKnowledge() {
  const router = useRouter()
  const session = useSessionStore()

  const summary = ref<KnowledgeSummary | null>(null)
  const summaryError = ref('')
  const documents = ref<KnowledgeDocument[]>([])
  const total = ref(0)
  const page = ref(1)
  const loading = ref(false)
  const message = ref('')
  const notice = ref('')
  const query = ref('')
  const archived = ref(false)

  const selectedDoc = ref<KnowledgeDocument | null>(null)
  const selectedVersionId = ref('')
  const selectedVersion = computed<KnowledgeVersion | null>(
    () =>
      selectedDoc.value?.versions.find((version) => version.id === selectedVersionId.value) ||
      selectedDoc.value?.versions[0] ||
      null,
  )

  const tab = ref<'chunks' | 'ask'>('chunks')
  const chunks = ref<Chunk[]>([])
  const chunkTotal = ref(0)
  const chunkPage = ref(1)
  const chunksLoading = ref(false)

  const busy = ref(false)
  const uploadOpen = ref(false)
  const uploadDocumentId = ref('')
  const uploadFile = ref<File | null>(null)
  const uploadError = ref('')
  const uploadForm = reactive({
    title: '',
    source_description: '',
    business_scope: '',
    valid_from: '',
    valid_until: '',
  })

  const question = ref('')
  const evidence = ref<EvidenceHit[]>([])
  const evidenceStatus = ref('')
  const searching = ref(false)
  const answerText = ref('')
  const answerInsufficient = ref(false)
  const answering = ref(false)

  let queryRevision = 0
  function clearQuery() {
    ++queryRevision
    evidence.value = []
    evidenceStatus.value = ''
    answerText.value = ''
    answerInsufficient.value = false
    searching.value = false
    answering.value = false
  }
  watch([() => selectedVersion.value?.id, question, archived], clearQuery, { flush: 'sync' })

  let alive = true
  let listController: AbortController | undefined
  let chunkController: AbortController | undefined
  let uploadController: AbortController | undefined
  let noticeTimer: ReturnType<typeof setTimeout> | undefined

  function flash(text: string) {
    notice.value = text
    clearTimeout(noticeTimer)
    noticeTimer = setTimeout(() => (notice.value = ''), 3000)
  }
  function unauthorized() {
    session.expire()
    void router.replace('/login')
  }
  function fail(error: unknown) {
    if (error instanceof ApiError && error.status === 401) return unauthorized()
    message.value = error instanceof Error ? error.message : '请求失败，请稍后重试'
  }
  function fmtDate(value: string | null) {
    if (!value) return '—'
    return new Date(value).toLocaleDateString('zh-CN')
  }

  async function load(quiet = false) {
    listController?.abort()
    listController = new AbortController()
    const request = listController
    if (!quiet) {
      loading.value = true
      message.value = ''
    }
    try {
      const result = await listDocuments(page.value, request.signal, query.value, archived.value)
      if (!alive || request.signal.aborted) return
      void getKnowledgeSummary(request.signal)
        .then((value) => {
          if (alive && !request.signal.aborted) {
            summary.value = value
            summaryError.value = ''
          }
        })
        .catch(() => {
          if (alive && !request.signal.aborted) {
            summary.value = null
            summaryError.value = '汇总暂不可用'
          }
        })
      documents.value = result.items
      total.value = result.total
      if (!documents.value.some((document) => document.id === selectedDoc.value?.id)) {
        selectedDoc.value = documents.value[0] || null
        selectedVersionId.value = selectedDoc.value?.versions[0]?.id || ''
        chunkPage.value = 1
      } else {
        selectedDoc.value =
          documents.value.find((document) => document.id === selectedDoc.value?.id) || null
      }
      await loadChunks()
    } catch (error) {
      if (!request.signal.aborted) fail(error)
    } finally {
      if (alive && !request.signal.aborted) loading.value = false
    }
  }
  function selectDoc(document: KnowledgeDocument) {
    selectedDoc.value = document
    selectedVersionId.value = document.versions[0]?.id || ''
    chunkPage.value = 1
    evidence.value = []
    evidenceStatus.value = ''
    answerText.value = ''
    void loadChunks()
  }
  async function loadChunks(quiet = false) {
    const versionId = selectedVersion.value?.id
    chunks.value = []
    chunkTotal.value = 0
    chunkController?.abort()
    if (!versionId || archived.value) {
      chunksLoading.value = false
      return
    }
    chunkController = new AbortController()
    const request = chunkController
    if (!quiet) chunksLoading.value = true
    try {
      const result = await listChunks(versionId, chunkPage.value, request.signal)
      if (!alive || request.signal.aborted || selectedVersion.value?.id !== versionId) return
      chunks.value = result.items
      chunkTotal.value = result.total
    } catch (error) {
      if (!request.signal.aborted) fail(error)
    } finally {
      if (alive && !request.signal.aborted) chunksLoading.value = false
    }
  }
  async function switchVersion() {
    chunkPage.value = 1
    evidence.value = []
    evidenceStatus.value = ''
    answerText.value = ''
    await loadChunks()
  }
  async function changeChunkPage(value: number) {
    chunkPage.value = value
    await loadChunks()
  }

  let suggestedTitle = '',
    suggestedSource = ''
  function openUpload(newVersion = false) {
    suggestedTitle = ''
    suggestedSource = ''
    message.value = ''
    uploadError.value = ''
    uploadFile.value = null
    uploadDocumentId.value = newVersion ? selectedDoc.value?.id || '' : ''
    uploadForm.title = newVersion ? selectedDoc.value?.title || '' : ''
    uploadForm.source_description = newVersion
      ? selectedVersion.value?.source_description || ''
      : ''
    uploadForm.business_scope = newVersion ? selectedVersion.value?.business_scope || '' : ''
    uploadForm.valid_from = ''
    uploadForm.valid_until = ''
    uploadOpen.value = true
  }
  function closeUpload() {
    if (busy.value) return
    uploadOpen.value = false
  }
  function chooseFile(event: Event) {
    const chosen = (event.target as HTMLInputElement).files?.[0] || null
    uploadError.value = ''
    uploadFile.value = null
    if (!chosen) return
    if (!/\.(md|txt)$/i.test(chosen.name)) {
      uploadError.value = '仅支持 Markdown 或 TXT 文件'
      return
    }
    if (chosen.size === 0 || chosen.size > 1024 * 1024) {
      uploadError.value = '文件不能为空，且不能超过 1 MiB'
      return
    }
    uploadFile.value = chosen
    if (!uploadForm.title || uploadForm.title === suggestedTitle) {
      suggestedTitle = chosen.name.replace(/\.(md|txt)$/i, '').slice(0, 200)
      uploadForm.title = suggestedTitle
    }
    if (!uploadForm.source_description || uploadForm.source_description === suggestedSource) {
      suggestedSource = `所选文件：${chosen.name}`.slice(0, 255)
      uploadForm.source_description = suggestedSource
    }
  }
  async function submitUpload() {
    if (!uploadFile.value || busy.value) return
    const form = uploadForm
    if (
      !form.title.trim() ||
      !form.source_description.trim() ||
      !form.business_scope.trim() ||
      !form.valid_from
    ) {
      uploadError.value = '请填写标题、来源说明、业务范围和生效时间'
      return
    }
    const from = new Date(form.valid_from).getTime(),
      until = form.valid_until ? new Date(form.valid_until).getTime() : null
    if (!Number.isFinite(from) || (until !== null && (!Number.isFinite(until) || until <= from))) {
      uploadError.value = '请填写有效生效时间，失效时间须晚于生效时间'
      return
    }
    busy.value = true
    uploadError.value = ''
    uploadController = new AbortController()
    try {
      await uploadDocument(
        {
          title: form.title.trim(),
          source_description: form.source_description.trim(),
          business_scope: form.business_scope.trim(),
          valid_from: new Date(form.valid_from).toISOString(),
          valid_until: form.valid_until ? new Date(form.valid_until).toISOString() : '',
        },
        uploadFile.value,
        uploadController.signal,
        uploadDocumentId.value || undefined,
      )
      if (!alive) return
      uploadOpen.value = false
      page.value = 1
      flash(uploadDocumentId.value ? '新版本已导入，请审核并构建索引' : '文档已导入')
      await load()
    } catch (error) {
      if (!alive) return
      if (error instanceof ApiError && error.status === 401) {
        unauthorized()
        return
      }
      uploadError.value = error instanceof Error ? error.message : '导入失败，请稍后重试'
    } finally {
      if (alive) busy.value = false
    }
  }
  async function build() {
    const version = selectedVersion.value
    if (!version || busy.value) return
    busy.value = true
    message.value = ''
    try {
      await buildIndex(version.id)
      if (!alive) return
      flash('索引已构建并激活')
      await load(true)
    } catch (error) {
      fail(error)
    } finally {
      if (alive) busy.value = false
    }
  }
  async function review(action: 'confirm_reference' | 'withdraw_reference') {
    const version = selectedVersion.value
    if (!version || busy.value) return
    const note =
      action === 'confirm_reference'
        ? '已核对来源与适用范围，确认为参考级'
        : '规则不再适用，撤回为未审核'
    busy.value = true
    message.value = ''
    try {
      await reviewVersion(version.id, action, note)
      if (!alive) return
      flash(action === 'confirm_reference' ? '已确认为参考' : '已撤回')
      await load(true)
      return true
    } catch (error) {
      fail(error)
      return false
    } finally {
      if (alive) busy.value = false
    }
  }
  function queryBody(version: KnowledgeVersion) {
    return {
      question: question.value.trim(),
      business_scope: version.business_scope || '',
      as_of: new Date().toISOString(),
      dataset_id: version.dataset_id,
      limit: 5,
    }
  }
  async function search() {
    const version = selectedVersion.value
    if (!version || !question.value.trim() || searching.value) return
    clearQuery()
    const current = queryRevision
    searching.value = true
    message.value = ''
    try {
      const hits = await retrieveEvidence(version.id, queryBody(version))
      if (!alive || current !== queryRevision) return
      evidence.value = hits
      evidenceStatus.value = hits.length ? `命中 ${hits.length} 个片段` : '没有命中相关依据'
    } catch (error) {
      if (alive && current === queryRevision) fail(error)
    } finally {
      if (alive && current === queryRevision) searching.value = false
    }
  }
  async function generate() {
    const version = selectedVersion.value
    if (!version || !question.value.trim() || answering.value) return
    clearQuery()
    const current = queryRevision
    answering.value = true
    message.value = ''
    try {
      const result = await answerQuestion(version.id, queryBody(version))
      if (!alive || current !== queryRevision) return
      answerText.value = result.answer
      answerInsufficient.value = result.insufficient
      evidence.value = result.citations
      evidenceStatus.value = result.insufficient
        ? '证据不足，未生成结论'
        : `引用 ${result.citations.length} 个片段`
    } catch (error) {
      if (alive && current === queryRevision) fail(error)
    } finally {
      if (alive && current === queryRevision) answering.value = false
    }
  }

  onMounted(() => {
    void load()
  })
  async function changeCollection() {
    page.value = 1
    selectedDoc.value = null
    evidence.value = []
    answerText.value = ''
    await load()
  }
  async function manageDocument(action: 'archive' | 'restore' | 'rename', title = '') {
    const document = selectedDoc.value
    if (!document || busy.value) return
    busy.value = true
    message.value = ''
    try {
      if (action === 'rename') await renameDocument(document.id, title.trim())
      else if (action === 'archive') await archiveDocument(document.id)
      else await restoreDocument(document.id)
      flash(
        action === 'archive'
          ? '资料已归档，停止召回'
          : action === 'restore'
            ? '资料已恢复，需要重新激活索引'
            : '名称已更新',
      )
      await load()
      return true
    } catch (error) {
      fail(error)
      return false
    } finally {
      if (alive) busy.value = false
    }
  }
  onBeforeUnmount(() => {
    alive = false
    clearTimeout(noticeTimer)
    listController?.abort()
    chunkController?.abort()
    uploadController?.abort()
  })

  return {
    summary,
    summaryError,
    documents,
    query,
    archived,
    changeCollection,
    manageDocument,
    total,
    page,
    loading,
    message,
    notice,
    selectedDoc,
    selectedVersionId,
    selectedVersion,
    tab,
    chunks,
    chunkTotal,
    chunkPage,
    chunksLoading,
    busy,
    uploadOpen,
    uploadDocumentId,
    uploadFile,
    uploadError,
    uploadForm,
    question,
    evidence,
    evidenceStatus,
    searching,
    answerText,
    answerInsufficient,
    answering,
    fmtDate,
    load,
    selectDoc,
    switchVersion,
    changeChunkPage,
    openUpload,
    closeUpload,
    chooseFile,
    submitUpload,
    build,
    review,
    search,
    generate,
  }
}
