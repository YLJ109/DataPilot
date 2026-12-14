<script setup lang="ts">
import { ref } from 'vue'
import DatasetBatchDialog from './DatasetBatchDialog.vue'
import { NButton, NPagination } from 'naive-ui'
import AppIcon from '@/shared/ui/AppIcon.vue'
import SearchField from '@/shared/ui/SearchField.vue'
import WorkspaceLayout from '@/shared/layouts/WorkspaceLayout.vue'
import DatasetDetail from './DatasetDetail.vue'
import DatasetDialog from './DatasetDialog.vue'
import './datasets.css'
import { statusLabel } from './api'
import { useDatasets } from './useDatasets'

const batchOpen = ref(false)
const {
  query,
  items,
  selected,
  total,
  loading,
  errorMessage,
  notice,
  dialogMode,
  dialogBusy,
  dialogError,
  unauthorized,
  load,
  apply,
  reset,
  changePage,
  open,
  confirm,
} = useDatasets()
</script>

<template>
  <WorkspaceLayout>
    <template #context
      ><strong v-if="selected">{{ selected.name }}</strong
      ><span v-else>全部</span></template
    >
    <template #search
      ><form @submit.prevent="apply()">
        <SearchField
          v-model="query.q"
          label="搜索数据集名称"
          :maxlength="120"
          @search="apply()"
        /></form
    ></template>
    <template #actions
      ><NButton @click="batchOpen = true">批量导入</NButton
      ><NButton type="primary" @click="open('create')"
        ><template #icon><AppIcon name="plus" /></template>新建数据集</NButton
      ></template
    >
    <form class="dataset-toolbar" @submit.prevent="apply()">
      <select
        v-model="query.status"
        class="native-control filter-select"
        aria-label="筛选解析状态"
        @change="apply()"
      >
        <option value="">全部状态</option>
        <option value="empty">暂无版本</option>
        <option value="uploaded">待解析</option>
        <option value="processing">解析中</option>
        <option value="ready">可预览</option>
        <option value="failed">解析失败</option>
      </select>
      <select
        v-model="query.sort"
        class="native-control filter-select"
        aria-label="排序方式"
        @change="apply()"
      >
        <option value="recent">创建时间倒序</option>
        <option value="name">名称升序</option>
      </select>
      <NButton v-if="query.q || query.status || query.sort !== 'recent'" quaternary @click="reset">
        清空筛选
      </NButton>
      <NButton secondary :loading="loading" @click="load()">
        <template #icon><AppIcon name="refresh" /></template>
        刷新
      </NButton>
    </form>
    <p v-if="errorMessage" role="alert" class="notice error">{{ errorMessage }}</p>
    <p v-if="notice" role="status" class="notice success dataset-toast">{{ notice }}</p>
    <section v-if="!items.length" class="dataset-panel collection-empty" :aria-busy="loading">
      <div class="empty-symbol"><AppIcon name="database" /></div>
      <template v-if="loading"><h2 role="status">正在加载数据集…</h2></template>
      <template v-else>
        <h2>
          {{
            errorMessage
              ? '暂时无法读取数据集'
              : query.q || query.status
                ? '没有匹配的数据集'
                : '还没有数据集'
          }}
        </h2>
        <p>
          {{
            errorMessage
              ? '点击工具栏刷新重试。'
              : query.q || query.status
                ? '试试其他名称，或清空筛选条件。'
                : '支持 CSV / XLSX'
          }}
        </p>
      </template>
    </section>
    <div v-else class="dataset-content">
      <section class="dataset-panel dataset-list" aria-label="数据集列表" :aria-busy="loading">
        <div class="list-heading">
          <span>数据集</span><span>{{ total }} 项</span>
        </div>
        <ul class="dataset-items">
          <li v-for="item in items" :key="item.id">
            <button
              class="native-button"
              :aria-pressed="selected?.id === item.id"
              @click="selected = item"
            >
              <span class="dataset-item-name"
                ><AppIcon name="database" /><strong :title="item.name">{{
                  item.name
                }}</strong></span
              ><span class="dataset-row-meta"
                ><span>{{ item.version_count }} 个版本</span
                ><span v-if="item.latest_status" :class="['status-badge', item.latest_status]">{{
                  statusLabel[item.latest_status]
                }}</span
                ><span v-else class="status-badge">暂无版本</span></span
              >
            </button>
          </li>
        </ul>
        <div v-if="total > query.page_size" class="pager">
          <NPagination
            :page="query.page"
            :page-count="Math.ceil(total / query.page_size)"
            :page-slot="5"
            size="small"
            :disabled="loading"
            @update:page="changePage"
          />
        </div>
      </section>
      <DatasetDetail
        v-if="selected"
        :key="selected.id"
        :dataset="selected"
        @changed="load(true)"
        @rename="open('rename')"
        @delete="open('delete')"
        @unauthorized="unauthorized"
      />
      <section v-else class="dataset-panel section-empty unselected">
        选择一个数据集查看版本与预览
      </section>
    </div>
    <DatasetDialog
      v-if="dialogMode"
      :mode="dialogMode"
      :name="selected?.name || ''"
      :busy="dialogBusy"
      :error="dialogError"
      @close="dialogMode = null"
      @confirm="confirm"
    />
    <DatasetBatchDialog v-model:show="batchOpen" @changed="load(true)" />
  </WorkspaceLayout>
</template>

<style scoped>
.dataset-toast {
  position: fixed;
  top: 76px;
  right: 24px;
  z-index: 30;
  margin: 0;
  box-shadow: 0 4px 16px #17203312;
  border: 1px solid #cbe6d4;
}
.dataset-toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
  min-height: var(--toolbar-height);
  margin-bottom: var(--section-gap);
  flex-wrap: wrap;
}
.filter-select {
  width: auto;
  min-width: 140px;
  height: 36px;
  padding: 0 34px 0 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background-color: var(--surface);
  background-image: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%2364748b' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'><path d='M6 9l6 6 6-6'/></svg>");
  background-repeat: no-repeat;
  background-position: right 12px center;
  appearance: none;
  cursor: pointer;
}
.create-button {
  margin-left: auto;
  white-space: nowrap;
}
.dataset-content {
  display: grid;
  grid-template-columns: 220px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
  min-height: 0;
}
.dataset-list {
  display: flex;
  flex-direction: column;
  max-height: calc(100dvh - 180px);
  min-height: 0;
  overflow: hidden;
}
.list-heading {
  padding: 12px 16px;
  border-bottom: 1px solid var(--divider);
  display: flex;
  justify-content: space-between;
  font-size: 14px;
}
.list-heading span {
  color: var(--muted);
  font-size: 12px;
}
.dataset-items {
  list-style: none;
  padding: 6px;
  margin: 0;
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
}
.dataset-items button {
  display: block;
  text-align: left;
  width: 100%;
  background: var(--surface);
  color: inherit;
  border-radius: 6px;
  padding: 10px;
  border: 1px solid transparent;
}
.dataset-items button:hover {
  background: var(--subtle);
}
.dataset-items button[aria-pressed='true'] {
  background: var(--selected);
  border-color: #dce6fa;
}
.dataset-items strong {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
  line-height: 1.5;
  font-weight: 600;
}
.dataset-row-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 6px;
  font-size: 12px;
  color: var(--muted);
}
.dataset-item-name {
  display: flex;
  align-items: center;
  gap: 8px;
}
.dataset-item-name :deep(svg) {
  color: var(--primary);
}
.dataset-items li + li {
  margin-top: 4px;
}
.dataset-row-meta .status-badge {
  background: transparent;
  padding: 0;
}
.dataset-list .pager {
  flex: 0 0 auto;
  justify-content: center;
  gap: 4px;
  padding: 12px 8px;
  flex-wrap: wrap;
  border-top: 1px solid var(--divider);
}
.dataset-list .pager button {
  font-size: 12px;
  padding: 6px 8px;
}
.collection-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 64px 24px;
  min-height: 360px;
  text-align: center;
}
.empty-symbol {
  display: grid;
  place-items: center;
  width: 56px;
  height: 56px;
  border-radius: 12px;
  background: var(--selected);
  color: var(--primary);
  margin-bottom: 16px;
}
.empty-symbol :deep(svg) {
  width: 28px;
  height: 28px;
}
.collection-empty h2 {
  font-size: 16px;
  margin: 0 0 8px;
  font-weight: 600;
}
.collection-empty p {
  color: var(--muted);
  margin: 0 0 24px;
  max-width: 380px;
}
.unselected {
  padding: 48px 16px;
}
@media (max-width: 1023px) {
  .dataset-content {
    grid-template-columns: minmax(0, 1fr);
  }
  .dataset-list {
    height: auto;
  }
  .dataset-items {
    max-height: 260px;
  }
}
@media (max-width: 767px) {
  .dataset-search {
    flex-basis: 100%;
    max-width: none;
    height: 44px;
  }
  .dataset-search input,
  .search-submit {
    height: 42px;
    min-height: 42px;
  }
  .dataset-toolbar select {
    flex: 1 1 calc(50% - 4px);
    min-width: 140px;
  }
  .create-button {
    margin-left: auto;
  }
  .collection-empty {
    padding: 40px 20px;
  }
}
</style>
