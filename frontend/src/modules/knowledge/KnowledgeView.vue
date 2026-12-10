<script setup lang="ts">
import { ref } from 'vue'
import { NAlert, NButton, NInput, NModal, NPagination, NCheckbox, NDropdown } from 'naive-ui'
import AppModal from '@/shared/ui/AppModal.vue'
import SearchField from '@/shared/ui/SearchField.vue'
import AppIcon from '@/shared/ui/AppIcon.vue'
import WorkspaceLayout from '@/shared/layouts/WorkspaceLayout.vue'
import './knowledge.css'
import { trustLabel } from './api'
import { useKnowledge } from './useKnowledge'

const {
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
} = useKnowledge()
const showArchive = ref(false)
const showRename = ref(false)
const newTitle = ref('')
const showInfo = ref(false)
const showWithdraw = ref(false)
function moreAction(key: string) {
  if (key === 'info') showInfo.value = true
  if (key === 'rename') beginRename()
  if (key === 'archive') showArchive.value = true
  if (key === 'withdraw') showWithdraw.value = true
  if (key === 'build') void build()
}
function resetSearch() {
  query.value = ''
  archived.value = false
  void changeCollection()
}
function beginRename() {
  newTitle.value = selectedDoc.value?.title || ''
  showRename.value = true
}
async function saveName() {
  if (await manageDocument('rename', newTitle.value)) showRename.value = false
}
</script>

<template>
  <WorkspaceLayout section="知识库" section-icon="book" section-path="/knowledge" fill>
    <template #context>
      <strong v-if="selectedDoc">{{ selectedDoc.title }}</strong
      ><span v-else>全部资料</span>
    </template>

    <div class="knowledge-toolbar">
      <form class="page-toolbar" @submit.prevent="changeCollection">
        <SearchField v-model="query" label="搜索知识资料" @search="changeCollection" />
      </form>
      <NCheckbox v-model:checked="archived" @update:checked="changeCollection">已归档</NCheckbox>
      <NButton v-if="query || archived" text @click="resetSearch">重置</NButton>
      <NButton secondary :loading="loading" @click="load()">
        <template #icon><AppIcon name="refresh" /></template>
        刷新
      </NButton>
      <NButton type="primary" class="create-button" @click="openUpload()">
        <template #icon><AppIcon name="plus" /></template>
        导入文档
      </NButton>
    </div>

    <NAlert v-if="message" type="error" class="knowledge-alert">{{ message }}</NAlert>
    <p v-if="notice" role="status" class="notice success knowledge-toast">{{ notice }}</p>

    <section v-if="!documents.length" class="panel collection-empty" :aria-busy="loading">
      <div class="empty-symbol"><AppIcon name="file" /></div>
      <template v-if="loading"><h2 role="status">正在加载资料…</h2></template>
      <template v-else>
        <h2>
          {{
            message
              ? '暂时无法读取资料'
              : query
                ? '没有匹配的资料'
                : archived
                  ? '暂无归档资料'
                  : '知识库还没有资料'
          }}
        </h2>
        <p>
          {{
            message
              ? '点击刷新重试。'
              : query || archived
                ? '调整筛选条件后重试。'
                : '导入业务资料以建立分析口径。'
          }}
        </p>
      </template>
    </section>

    <div v-else class="knowledge-content">
      <section class="panel knowledge-list" aria-label="知识资料列表">
        <div class="list-heading">
          <span>资料</span><span>{{ total }} 项</span>
        </div>
        <ul class="knowledge-items">
          <li v-for="document in documents" :key="document.id">
            <button
              class="native-button"
              :aria-pressed="selectedDoc?.id === document.id"
              @click="selectDoc(document)"
            >
              <span class="doc-name">
                <AppIcon name="file" />
                <strong :title="document.title">{{ document.title }}</strong>
              </span>
              <span class="doc-meta">
                <span>{{ document.versions.length }} 个版本</span>
                <span class="badge" :class="document.versions[0]?.trust_level || 'unreviewed'">
                  {{ trustLabel[document.versions[0]?.trust_level || 'unreviewed'] }}
                </span>
              </span>
            </button>
          </li>
        </ul>
        <div v-if="total > 20" class="pager">
          <NPagination
            v-model:page="page"
            :item-count="total"
            :page-size="20"
            simple
            @update:page="load()"
          />
        </div>
      </section>

      <section v-if="selectedDoc && !archived" class="panel knowledge-detail" aria-label="资料详情">
        <div class="detail-toolbar">
          <div class="detail-tabs" role="group" aria-label="视图">
            <button class="native-button" :aria-pressed="tab === 'chunks'" @click="tab = 'chunks'">
              片段
            </button>
            <button class="native-button" :aria-pressed="tab === 'ask'" @click="tab = 'ask'">
              检索问答
            </button>
          </div>
          <select
            class="native-control"
            v-if="selectedDoc.versions.length > 1"
            v-model="selectedVersionId"
            aria-label="当前版本"
            @change="switchVersion"
          >
            <option v-for="version in selectedDoc.versions" :key="version.id" :value="version.id">
              V{{ version.version_no }} · {{ trustLabel[version.trust_level] }}
            </option>
          </select>
          <span v-else-if="selectedVersion" class="version-chip">
            V{{ selectedVersion.version_no }}
            <span class="badge" :class="selectedVersion.trust_level">
              {{ trustLabel[selectedVersion.trust_level] }}
            </span>
          </span>
          <span v-if="selectedVersion" class="compact-count">
            {{ selectedVersion.chunk_count }} 片段 ·
            {{ selectedVersion.index_status === 'ready' ? '索引就绪' : '未建索引' }}
          </span>
          <div class="detail-actions">
            <NButton
              v-if="selectedVersion?.trust_level === 'unreviewed'"
              size="small"
              :disabled="busy"
              @click="review('confirm_reference')"
              >确认为参考</NButton
            >
            <NButton
              v-if="selectedVersion?.index_status !== 'ready'"
              size="small"
              :disabled="busy || !selectedVersion"
              @click="build"
              >构建索引</NButton
            >
            <NButton size="small" :disabled="busy" @click="openUpload(true)">上传新版本</NButton>
            <NDropdown
              trigger="click"
              :options="[
                { label: '资料信息', key: 'info' },
                { label: '重命名', key: 'rename' },
                { label: '重建索引', key: 'build' },
                {
                  label: '撤回参考',
                  key: 'withdraw',
                  disabled: selectedVersion?.trust_level === 'unreviewed',
                },
                { label: '归档资料', key: 'archive' },
              ]"
              @select="moreAction"
              ><NButton size="small" :disabled="busy">更多操作</NButton></NDropdown
            >
          </div>
        </div>

        <template v-if="tab === 'chunks'">
          <div v-if="chunksLoading" role="status" class="section-empty">正在读取片段…</div>
          <div v-else-if="!chunks.length" class="section-empty">该版本没有可展示的片段</div>
          <ol v-else class="chunk-list">
            <li v-for="chunk in chunks" :key="chunk.id">
              <span class="chunk-index">#{{ chunk.chunk_index + 1 }}</span>
              <p class="chunk-text">{{ chunk.content }}</p>
            </li>
          </ol>
          <div v-if="chunkTotal > 20" class="pager">
            <NPagination
              :page="chunkPage"
              :page-count="Math.ceil(chunkTotal / 20)"
              :page-slot="5"
              size="small"
              @update:page="changeChunkPage"
            />
          </div>
        </template>

        <template v-else>
          <form class="search-row" @submit.prevent="search">
            <NInput
              v-model:value="question"
              placeholder="输入问题，检索该版本证据"
              :input-props="{
                'aria-label': '检索问题',
                type: 'search',
                maxlength: 1000,
              }"
            >
              <template #prefix><AppIcon name="search" /></template>
            </NInput>
            <NButton attr-type="submit" :loading="searching" :disabled="!question.trim()">
              检索
            </NButton>
            <NButton secondary :loading="answering" :disabled="!question.trim()" @click="generate">
              <template #icon><AppIcon name="sparkle" /></template>
              生成回答
            </NButton>
          </form>

          <div v-if="answerText" class="answer-box" :class="{ insufficient: answerInsufficient }">
            <p class="answer-text">{{ answerText }}</p>
          </div>

          <p v-if="evidenceStatus" class="evidence-status">{{ evidenceStatus }}</p>
          <ol v-if="evidence.length" class="evidence-list">
            <li v-for="hit in evidence" :key="hit.id">
              <p class="evidence-text">{{ hit.content }}</p>
              <p class="evidence-meta">
                距离 {{ hit.distance.toFixed(3) }} · {{ hit.source_description || '来源未填' }} ·
                {{ trustLabel[hit.trust_level] }}
              </p>
            </li>
          </ol>
        </template>
      </section>
      <section v-else-if="archived && selectedDoc" class="panel archive-detail">
        <p>“{{ selectedDoc.title }}”已归档，不再参与检索与新分析。历史版本和引用保留。</p>
        <NButton :loading="busy" @click="manageDocument('restore')">恢复资料</NButton>
      </section>
    </div>

    <NModal
      v-model:show="showArchive"
      preset="dialog"
      title="归档资料"
      positive-text="归档"
      negative-text="取消"
      :loading="busy"
      @positive-click="
        async () => {
          if (await manageDocument('archive')) showArchive = false
          return false
        }
      "
    >
      归档“{{ selectedDoc?.title }}”后停止召回，引用该资料的旧报告将失效；可在已归档列表恢复。
    </NModal>
    <AppModal v-model:show="showInfo" title="资料信息" :width="640">
      <dl v-if="selectedVersion" class="info-grid">
        <div>
          <dt>来源</dt>
          <dd>{{ selectedVersion.source_description || '—' }}</dd>
        </div>
        <div>
          <dt>业务范围</dt>
          <dd>{{ selectedVersion.business_scope || '—' }}</dd>
        </div>
        <div>
          <dt>生效</dt>
          <dd>{{ fmtDate(selectedVersion.valid_from) }}</dd>
        </div>
        <div>
          <dt>失效</dt>
          <dd>{{ fmtDate(selectedVersion.valid_until) }}</dd>
        </div>
      </dl>
    </AppModal>
    <AppModal v-model:show="showRename" title="重命名资料" :width="440" :busy="busy">
      <form class="form-stack" @submit.prevent="saveName">
        <NAlert v-if="message" type="error">{{ message }}</NAlert
        ><label
          >资料名称<NInput
            v-model:value="newTitle"
            maxlength="200"
            :input-props="{ 'aria-label': '资料名称' }"
        /></label>
      </form>
      <template #footer
        ><NButton :disabled="busy" @click="showRename = false">取消</NButton
        ><NButton type="primary" :disabled="!newTitle.trim()" :loading="busy" @click="saveName"
          >保存名称</NButton
        ></template
      >
    </AppModal>
    <NModal
      v-model:show="showWithdraw"
      preset="dialog"
      title="撤回参考？"
      positive-text="撤回"
      negative-text="取消"
      :loading="busy"
      @positive-click="
        async () => {
          if (await review('withdraw_reference')) showWithdraw = false
          return false
        }
      "
      >撤回后停止召回，依赖该资料的历史报告将标记失效。</NModal
    >
    <NModal
      :show="uploadOpen"
      :mask-closable="!busy"
      :close-on-esc="!busy"
      @update:show="closeUpload"
    >
      <div
        class="knowledge-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="knowledge-upload-title"
      >
        <form class="upload-form" @submit.prevent="submitUpload">
          <header class="dialog-head">
            <h2 id="knowledge-upload-title">
              {{ uploadDocumentId ? '上传知识新版本' : '导入知识文档' }}
            </h2>
            <button
              type="button"
              class="native-button text-button"
              aria-label="关闭"
              @click="closeUpload"
            >
              关闭
            </button>
          </header>

          <label class="file-picker" for="knowledge-file">
            <AppIcon name="file" />
            <span>{{ uploadFile?.name || '选择 Markdown / TXT 文件，最大 1 MiB' }}</span>
            <input
              class="native-control"
              id="knowledge-file"
              type="file"
              accept=".md,.txt"
              :disabled="busy"
              @change="chooseFile"
            />
          </label>

          <NAlert v-if="uploadError" type="error" class="upload-error">{{ uploadError }}</NAlert>

          <div class="form-grid">
            <label
              >标题<input
                class="native-control"
                v-model="uploadForm.title"
                maxlength="200"
                :disabled="busy || !!uploadDocumentId"
            /></label>
            <label
              >来源说明<input
                class="native-control"
                v-model="uploadForm.source_description"
                maxlength="255"
                :disabled="busy"
                placeholder="例如：财务部《销售统计口径》"
            /></label>
            <label
              >业务范围<input
                class="native-control"
                v-model="uploadForm.business_scope"
                maxlength="120"
                :disabled="busy"
                placeholder="例如：电商销售"
            /></label>
            <label
              >生效时间<input
                class="native-control"
                v-model="uploadForm.valid_from"
                type="datetime-local"
                :disabled="busy"
            /></label>
            <label
              >失效时间（可选）<input
                class="native-control"
                v-model="uploadForm.valid_until"
                type="datetime-local"
                :disabled="busy"
            /></label>
          </div>

          <footer class="dialog-actions">
            <NButton secondary :disabled="busy" @click="closeUpload">取消</NButton>
            <NButton attr-type="submit" type="primary" :loading="busy" :disabled="!uploadFile">
              {{ busy ? '导入中…' : '导入' }}
            </NButton>
          </footer>
        </form>
      </div>
    </NModal>
  </WorkspaceLayout>
</template>
