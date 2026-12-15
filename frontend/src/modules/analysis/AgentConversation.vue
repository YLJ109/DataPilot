<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { NButton, NInput } from 'naive-ui'
import type { ChatMessage, Task } from './api'
import { submitOnEnter } from './submitOnEnter'

const props = defineProps<{
  task: Task
  busy: boolean
  send: (content: string, clientId: string) => Promise<boolean>
}>()
const draft = ref('')
const end = ref<HTMLElement>()
let clientId = crypto.randomUUID()
const budgetExhausted = computed(
  () =>
    props.task.conversation_budget_exhausted === true &&
    ['awaiting_input', 'awaiting_approval', 'succeeded', 'failed'].includes(props.task.status),
)
const canSend = computed(
  () =>
    props.task.conversation_budget_exhausted !== true &&
    ['awaiting_input', 'awaiting_approval', 'succeeded', 'failed'].includes(props.task.status),
)
const messages = computed<ChatMessage[]>(() =>
  props.task.messages?.length
    ? props.task.messages
    : [
        {
          id: 0,
          role: 'user',
          content: props.task.question,
          revision: 1,
          created_at: props.task.created_at,
        },
      ],
)
const planMessage = computed(() => {
  if (!props.task.plan) return undefined
  const text =
    props.task.plan.analysis_kind === 'source_query'
      ? '请确认查询SQL与读取范围；确认后将冻结结果，再规划具体分析。'
      : '分析计划已生成，请核对并确认执行。'
  return [...messages.value]
    .reverse()
    .find(
      (message) =>
        message.role === 'system' &&
        message.revision === props.task.plan_revision &&
        message.content === text,
    )
})
const timeline = computed(() => {
  const entries: (ChatMessage | null)[] = [...messages.value]
  const planIndex = planMessage.value
    ? entries.findIndex((message) => message?.id === planMessage.value?.id)
    : -1
  const clarificationIndex = entries.findIndex(
    (message) => message?.role === 'assistant' && message.revision === props.task.plan_revision,
  )
  entries.splice(
    planIndex >= 0 ? planIndex + 1 : clarificationIndex >= 0 ? clarificationIndex : entries.length,
    0,
    null,
  )
  return entries
})
watch(draft, () => {
  clientId = crypto.randomUUID()
})
watch(
  () => props.task.id,
  () => {
    draft.value = ''
  },
)
watch(
  [() => props.task.id, () => messages.value.length, () => props.task.status],
  async () => {
    await nextTick()
    end.value?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' })
  },
  { immediate: true },
)
async function submit() {
  if (!canSend.value || props.busy || !draft.value.trim()) return
  const identifier = props.task.id
  const submittedDraft = draft.value
  if (
    (await props.send(submittedDraft.trim(), clientId)) &&
    props.task.id === identifier &&
    draft.value === submittedDraft
  )
    draft.value = ''
}
</script>

<template>
  <section class="agent-conversation" aria-label="智能体对话">
    <div class="conversation-messages" role="log" aria-label="对话记录" aria-live="polite">
      <template v-for="message in timeline" :key="message?.id ?? 'calculation'">
        <article
          v-if="!message && $slots.calculation"
          class="conversation-message assistant calculation-message"
        >
          <div class="conversation-meta"><strong>分析智能体</strong></div>
          <slot name="calculation" />
        </article>
        <article
          v-else-if="message"
          class="conversation-message"
          :class="planMessage?.id === message.id ? 'assistant plan-message' : message.role"
        >
          <div class="conversation-meta">
            <strong>{{
              message.role === 'user'
                ? '你'
                : message.role === 'assistant' || planMessage?.id === message.id
                  ? '分析智能体'
                  : '系统'
            }}</strong>
            <time :datetime="message.created_at">{{
              new Date(message.created_at).toLocaleTimeString([], {
                hour: '2-digit',
                minute: '2-digit',
              })
            }}</time>
          </div>
          <slot v-if="planMessage?.id === message.id" name="plan" />
          <p v-else>{{ message.content }}</p>
          <RouterLink v-if="message.report_id" :to="`/reports/${message.report_id}`"
            >查看此轮已验证报告 →</RouterLink
          >
        </article>
      </template>
      <article
        v-if="task.status === 'awaiting_approval' && task.plan && !planMessage"
        class="conversation-message assistant plan-message"
      >
        <div class="conversation-meta"><strong>分析智能体</strong></div>
        <slot name="plan" />
      </article>
      <p
        v-if="['pending', 'running'].includes(task.status)"
        role="status"
        class="conversation-status"
      >
        {{
          task.status === 'pending'
            ? '请求已排队，等待处理。'
            : '智能体正在处理，回复完成后可继续追问。'
        }}
      </p>
      <article
        v-if="task.status === 'failed' && $slots.failure"
        class="conversation-message assistant failure-message"
        role="alert"
      >
        <div class="conversation-meta"><strong>分析智能体</strong></div>
        <slot name="failure" />
      </article>
      <article v-if="budgetExhausted" class="conversation-message assistant" role="status">
        <p>本次对话额度已用完，请新建对话继续。</p>
        <RouterLink to="/analysis">新对话 →</RouterLink>
      </article>
      <div ref="end" />
    </div>
    <form class="conversation-composer" @submit.prevent="submit">
      <label for="agent-message">{{
        task.status === 'awaiting_input' ? '补充信息' : '继续追问'
      }}</label>
      <NInput
        :input-props="{ id: 'agent-message' }"
        v-model:value="draft"
        type="textarea"
        @keydown="submitOnEnter($event, submit)"
        :autosize="{ minRows: 2, maxRows: 6 }"
        maxlength="2000"
        show-count
        :disabled="!canSend || busy"
        :placeholder="
          canSend
            ? '直接继续提问，无需重新选择数据…'
            : budgetExhausted
              ? '本次对话额度已用完，请新建对话继续'
              : task.status === 'cancelled'
                ? '对话已取消，请新建对话'
                : '等待当前回复完成…'
        "
      />
      <NButton
        type="primary"
        attr-type="submit"
        :loading="busy"
        :disabled="!canSend || !draft.trim() || busy"
        >发送</NButton
      >
    </form>
  </section>
</template>

<style scoped>
.agent-conversation {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--surface);
}
.conversation-messages {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 24px max(24px, calc((100% - 860px) / 2));
  display: flex;
  flex-direction: column;
  gap: 24px;
}
.conversation-message {
  max-width: 92%;
  padding: 12px 16px;
  background: var(--subtle);
  border-radius: var(--radius);
  overflow-wrap: anywhere;
  flex-shrink: 0;
}
.conversation-message.user {
  align-self: flex-end;
  background: var(--selected);
}
.plan-message {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid var(--line-soft);
}
.failure-message,
.calculation-message {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid var(--line);
}
.conversation-message.system {
  align-self: center;
  color: var(--ink-3);
  background: transparent;
  text-align: center;
}
.conversation-meta {
  display: flex;
  gap: 16px;
  align-items: center;
  font-size: 12px;
}
.conversation-meta time {
  color: var(--ink-3);
}
.conversation-message p {
  white-space: pre-wrap;
  margin: 8px 0 0;
  line-height: 1.7;
}
.conversation-message a {
  display: inline-block;
  margin-top: 8px;
}
.conversation-composer {
  flex-shrink: 0;
  padding: 16px max(24px, calc((100% - 860px) / 2));
  border-top: 1px solid var(--line-soft);
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
  align-items: end;
  background: var(--surface);
}
.conversation-composer label {
  grid-column: 1 / -1;
  font-size: 12px;
  color: var(--ink-3);
}
.conversation-status {
  color: var(--ink-3);
  font-size: 13px;
}
@media (max-width: 767px) {
  .conversation-message {
    max-width: 100%;
  }
  .conversation-messages {
    padding: 16px;
    gap: 16px;
  }
  .conversation-composer {
    padding: 12px;
  }
}
</style>
