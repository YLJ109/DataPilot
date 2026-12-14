import { onBeforeUnmount, ref } from 'vue'
import { ApiError } from '@/shared/errors'
import { createDataset, uploadVersion } from './api'
export interface ImportItem {
  id: string
  file: File
  name: string
  datasetId: string | null
  versionId: string | null
  status: 'waiting' | 'creating' | 'uploading' | 'uploaded' | 'failed' | 'uncertain' | 'invalid'
  error: string
  progress: number | null
}
export function useBatchImport(onChanged: () => void) {
  const items = ref<ImportItem[]>([]),
    busy = ref(false),
    error = ref('')
  let alive = true
  let controller: AbortController | undefined
  function choose(files: File[]) {
    if (busy.value) return
    error.value = ''
    if (files.length > 10) {
      error.value = '每次最多选择10个文件'
      return
    }
    items.value = files.map((file) => {
      const invalid = !/\.(csv|xlsx)$/i.test(file.name)
        ? '请选择 CSV 或 XLSX 文件'
        : file.size === 0 || file.size > 10 * 1024 * 1024
          ? '文件不能为空，且不能超过10 MiB'
          : ''
      return {
        id: crypto.randomUUID(),
        file,
        name: file.name.replace(/\.(csv|xlsx)$/i, '').slice(0, 120),
        datasetId: null,
        versionId: null,
        status: invalid ? 'invalid' : 'waiting',
        error: invalid,
        progress: null,
      }
    })
  }
  async function runItem(item: ImportItem) {
    item.error = ''
    try {
      if (!item.datasetId) {
        item.status = 'creating'
        const dataset = await createDataset(item.name.trim())
        item.datasetId = dataset.id
        if (!alive) return
        onChanged()
      }
      item.status = 'uploading'
      controller = new AbortController()
      const version = await uploadVersion(
        item.datasetId!,
        item.file,
        controller.signal,
        (value) => {
          if (alive) item.progress = value
        },
      )
      if (!alive) return
      item.versionId = version.id
      item.status = 'uploaded'
      onChanged()
    } catch (reason) {
      if (!alive) return
      const uncertain =
        !(reason instanceof ApiError) || reason.status === null || reason.status >= 500
      item.status = uncertain ? 'uncertain' : 'failed'
      item.error = uncertain
        ? '结果暂未确认，请刷新数据集核对后再操作，避免重复创建。'
        : reason.message
    }
  }
  async function start() {
    if (busy.value) return
    const pending = items.value.filter((i) => i.status === 'waiting' || i.status === 'failed')
    if (!pending.length) return
    if (pending.some((i) => !i.name.trim() || i.name.trim().length > 120)) {
      error.value = '请为每个文件填写1–120字的数据集名称'
      return
    }
    busy.value = true
    try {
      for (const item of pending) {
        if (!alive) break
        await runItem(item)
      }
    } finally {
      if (alive) busy.value = false
    }
  }
  function reset() {
    if (!busy.value) {
      items.value = []
      error.value = ''
    }
  }
  onBeforeUnmount(() => {
    alive = false
    controller?.abort()
  })
  return { items, busy, error, choose, start, reset }
}
