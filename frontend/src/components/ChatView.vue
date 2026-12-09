<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import {
  ArrowUp,
  ArrowUpRight,
  BookOpen,
  FileText,
  Info,
  LoaderCircle,
  Quote,
  Settings2,
  Sparkles,
  Trash2,
  X,
} from 'lucide-vue-next'
import { api } from '../lib/api'
import { clockTime, compactNumber, fileTypeName, formatNumber } from '../lib/format'

const props = defineProps({
  projectId: { type: String, default: '' },
  documents: { type: Array, default: () => [] },
  settings: { type: Object, default: () => ({}) },
})

const emit = defineEmits(['open-settings', 'toast', 'pick-files'])

marked.setOptions({ breaks: true, gfm: true })

const messages = ref([])
const loadingHistory = ref(true)
const sending = ref(false)
const draft = ref('')
const threadRef = ref(null)
const composerRef = ref(null)
const sourceModal = ref(null)
const clearArmed = ref(false)
let clearTimer = null

const documentCount = computed(() => props.documents.length)
const hasMessages = computed(() => messages.value.length > 0)
const canSend = computed(
  () => !sending.value && draft.value.trim().length > 0 && documentCount.value > 0,
)
const isAiMode = computed(() => Boolean(props.settings?.configured))

const starterPrompts = computed(() => {
  const prompts = []
  if (props.documents[0]) {
    prompts.push(`《${props.documents[0].title}》最核心的观点是什么？`)
  }
  prompts.push('今天的任务是什么？')
  prompts.push('用 5 个要点总结这些资料')
  prompts.push('根据资料出 3 道自测题')
  return prompts.slice(0, 4)
})

const contextDocuments = computed(() => props.documents.slice(0, 5))

function renderMarkdown(text) {
  const html = marked.parse(text || '')
  return DOMPurify.sanitize(html, { USE_PROFILES: { html: true } })
}

function modeLabel(mode) {
  if (mode === 'llm') return 'AI 回答'
  if (mode === 'fallback') return '本地回退'
  if (mode === 'plan') return '计划回答'
  return '检索摘录'
}

function modeClass(mode) {
  if (mode === 'llm') return 'ai'
  if (mode === 'fallback') return 'fallback'
  if (mode === 'plan') return 'plan'
  return 'local'
}

async function scrollToBottom(smooth = true) {
  await nextTick()
  const element = threadRef.value
  if (!element) return
  element.scrollTo({
    top: element.scrollHeight,
    behavior: smooth ? 'smooth' : 'auto',
  })
}

async function loadHistory() {
  if (!props.projectId) {
    messages.value = []
    loadingHistory.value = false
    return
  }
  loadingHistory.value = true
  try {
    const data = await api.getChatHistory(props.projectId)
    messages.value = data.messages || []
    await scrollToBottom(false)
  } catch (error) {
    emit('toast', { message: error.message, type: 'error' })
  } finally {
    loadingHistory.value = false
  }
}

watch(
  () => props.projectId,
  async (projectId, previous) => {
    if (previous !== undefined && previous !== projectId) {
      messages.value = []
      sourceModal.value = null
      clearArmed.value = false
    }
    await loadHistory()
  },
  { immediate: true },
)

async function send(question = null) {
  const text = (question ?? draft.value).trim()
  if (sending.value || !text) return
  if (!documentCount.value) {
    emit('toast', { message: '请先上传资料，再开始提问。', type: 'error' })
    return
  }

  const optimistic = {
    id: `local-${Date.now()}`,
    role: 'user',
    content: text,
    citations: [],
    mode: null,
    created_at: new Date().toISOString(),
  }
  messages.value.push(optimistic)
  draft.value = ''
  sending.value = true
  const projectAtSend = props.projectId
  await scrollToBottom()

  try {
    const response = await api.chat(text, null, projectAtSend)
    if (props.projectId !== projectAtSend) return
    messages.value.push(response)
    await scrollToBottom()
    if (response.mode === 'fallback') {
      emit('toast', {
        message: '模型调用失败，本次已切换为本地检索回答。',
        type: 'error',
      })
    }
  } catch (error) {
    if (props.projectId !== projectAtSend) return
    messages.value = messages.value.filter((message) => message.id !== optimistic.id)
    draft.value = text
    await nextTick()
    resizeComposer()
    emit('toast', { message: error.message, type: 'error' })
  } finally {
    sending.value = false
    await nextTick()
    composerRef.value?.focus()
  }
}

function onComposerKeydown(event) {
  if (event.key !== 'Enter' || event.shiftKey) return
  if (event.isComposing) return
  event.preventDefault()
  send()
}

function resizeComposer() {
  const element = composerRef.value
  if (!element) return
  element.style.height = 'auto'
  element.style.height = `${Math.min(element.scrollHeight, 160)}px`
}

watch(draft, () => nextTick(resizeComposer))

function prefillDraft(text) {
  draft.value = text
  nextTick(() => {
    resizeComposer()
    composerRef.value?.focus()
  })
}

async function ask(text) {
  const question = String(text || '').trim()
  if (!question) return
  if (sending.value) {
    prefillDraft(question)
    return
  }
  draft.value = question
  await nextTick()
  await send(question)
}

defineExpose({ prefillDraft, ask })

async function handleClear() {
  if (!hasMessages.value || sending.value) return
  if (!clearArmed.value) {
    clearArmed.value = true
    window.clearTimeout(clearTimer)
    clearTimer = window.setTimeout(() => {
      clearArmed.value = false
    }, 3500)
    return
  }
  window.clearTimeout(clearTimer)
  clearArmed.value = false
  try {
    await api.clearChatHistory(props.projectId)
    messages.value = []
    sourceModal.value = null
    emit('toast', { message: '对话已清空。', type: 'success' })
  } catch (error) {
    emit('toast', { message: error.message, type: 'error' })
  }
}

function openSource(citation) {
  sourceModal.value = citation
}

function onGlobalKeydown(event) {
  if (event.key === 'Escape') {
    sourceModal.value = null
  }
}

onMounted(() => {
  window.addEventListener('keydown', onGlobalKeydown)
})

onUnmounted(() => {
  window.clearTimeout(clearTimer)
  window.removeEventListener('keydown', onGlobalKeydown)
})
</script>

<template>
  <div class="chat-view">
    <section class="chat-stage">
      <header class="chat-toolbar">
        <div class="thread-identity">
          <span class="thread-seal">知</span>
          <div>
            <strong>资料对话</strong>
            <p>
              基于 {{ documentCount }} 份资料<span v-if="documentCount"> ·
                {{ formatNumber(documents.reduce((sum, doc) => sum + doc.char_count, 0)) }} 字</span>
            </p>
          </div>
        </div>
        <div class="toolbar-actions">
          <span class="mode-chip" :class="{ online: isAiMode }">
            <span></span>
            {{ isAiMode ? settings.model : '本地检索' }}
          </span>
          <button
            class="clear-chat"
            :class="{ armed: clearArmed }"
            type="button"
            :disabled="!hasMessages || sending"
            @click="handleClear"
          >
            <Trash2 :size="13" />
            {{ clearArmed ? '再点一次确认' : '清空' }}
          </button>
        </div>
      </header>

      <div ref="threadRef" class="thread-scroll">
        <div class="thread-inner">
          <div v-if="loadingHistory" class="history-loading">
            <div class="skeleton history-line wide"></div>
            <div class="skeleton history-line"></div>
            <div class="skeleton history-line short"></div>
          </div>

          <div v-else-if="!documents.length" class="chat-welcome no-docs">
            <span class="welcome-seal">知</span>
            <span class="welcome-kicker">YOUR SOURCES, YOUR ANSWERS</span>
            <h2>先放下一份资料，<br />再开始这场对话。</h2>
            <p>我会逐页读懂你上传的内容，回答时标出准确出处，而不是凭空生成。</p>
            <button class="primary-button" type="button" @click="emit('pick-files')">
              <BookOpen :size="15" />
              添加学习资料
            </button>
          </div>

          <div v-else-if="!hasMessages" class="chat-welcome">
            <span class="welcome-seal">知</span>
            <span class="welcome-kicker">ASK YOUR SOURCES · {{ documentCount }}</span>
            <h2>资料已经读过。<br /><em>现在，问我任何问题。</em></h2>
            <p>
              回答只来自你上传的资料。每一条关键结论，都可以顺着脚注回到原文。
            </p>

            <div class="starter-grid">
              <button
                v-for="(prompt, index) in starterPrompts"
                :key="prompt"
                type="button"
                class="starter-prompt"
                @click="send(prompt)"
              >
                <span class="prompt-index">{{ String(index + 1).padStart(2, '0') }}</span>
                <span>{{ prompt }}</span>
                <ArrowUpRight :size="14" />
              </button>
            </div>
          </div>

          <div v-else class="message-list">
            <div
              v-for="message in messages"
              :key="message.id"
              class="message-row"
              :class="message.role"
            >
              <span class="message-avatar" :class="message.role">
                {{ message.role === 'user' ? '你' : '知' }}
              </span>

              <div class="message-body">
                <div class="message-meta">
                  <span>{{ message.role === 'user' ? '你' : '知页' }}</span>
                  <time>{{ clockTime(message.created_at) }}</time>
                  <span
                    v-if="message.role === 'assistant' && message.mode"
                    class="answer-mode"
                    :class="modeClass(message.mode)"
                  >
                    {{ modeLabel(message.mode) }}
                  </span>
                </div>

                <div v-if="message.role === 'user'" class="user-bubble">
                  {{ message.content }}
                </div>

                <template v-else>
                  <div
                    class="assistant-answer markdown-body"
                    v-html="renderMarkdown(message.content)"
                  ></div>

                  <div v-if="message.citations?.length" class="citation-list">
                    <span class="citation-label">出处</span>
                    <button
                      v-for="citation in message.citations"
                      :key="`${message.id}-${citation.index}`"
                      type="button"
                      class="citation-chip"
                      @click="openSource(citation)"
                    >
                      <span class="citation-index">{{ citation.index }}</span>
                      <span class="citation-title">{{ citation.document_title }}</span>
                      <em>{{ citation.location }}</em>
                    </button>
                  </div>

                  <div
                    v-if="message.mode !== 'llm' && message.mode !== 'plan'"
                    class="mode-footnote"
                  >
                    <Info :size="12" />
                    <span v-if="message.mode === 'fallback'">
                      模型调用失败，以上为本地检索结果。
                    </span>
                    <span v-else>
                      当前为本地检索模式。连接模型后，可获得完整的归纳与推理回答。
                    </span>
                    <button type="button" @click="emit('open-settings')">连接模型</button>
                  </div>
                </template>
              </div>
            </div>

            <div v-if="sending" class="message-row assistant typing-row">
              <span class="message-avatar assistant">知</span>
              <div class="message-body">
                <div class="message-meta"><span>知页</span><time>正在翻阅资料</time></div>
                <div class="typing-indicator">
                  <span></span><span></span><span></span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div class="composer-zone">
        <div class="composer-wrap">
          <div class="composer-shell" :class="{ focused: draft.trim() }">
            <textarea
              ref="composerRef"
              v-model="draft"
              rows="1"
              maxlength="3000"
              :disabled="!documents.length || sending"
              :placeholder="
                documents.length
                  ? '追问资料中的概念、观点或细节…'
                  : '先上传资料，再开始提问'
              "
              @keydown="onComposerKeydown"
            ></textarea>
            <div class="composer-foot">
              <span class="composer-hint">
                <Sparkles v-if="isAiMode" :size="12" />
                <BookOpen v-else :size="12" />
                {{ isAiMode ? '回答将基于资料并标注引用' : '本地检索模式 · 结果为原文摘录' }}
              </span>
              <div class="composer-actions">
                <span class="key-hint">Enter 发送 · Shift + Enter 换行</span>
                <button
                  class="send-button"
                  type="button"
                  :disabled="!canSend"
                  aria-label="发送问题"
                  @click="send()"
                >
                  <LoaderCircle v-if="sending" :size="16" class="spin" />
                  <ArrowUp v-else :size="17" :stroke-width="2.2" />
                </button>
              </div>
            </div>
          </div>
          <p class="composer-disclaimer">AI 可能会出错，重要内容请点开引用核对原文。</p>
        </div>
      </div>
    </section>

    <aside class="chat-aside">
      <section class="context-card">
        <span class="eyebrow">CONTEXT</span>
        <div class="aside-title-row">
          <h3>对话范围</h3>
          <span>{{ documentCount }}</span>
        </div>
        <div v-if="contextDocuments.length" class="context-list">
          <button
            v-for="doc in contextDocuments"
            :key="doc.id"
            type="button"
            class="context-doc"
          >
            <span class="context-file"><FileText :size="13" /></span>
            <span class="context-copy">
              <strong>{{ doc.title }}</strong>
              <small>{{ fileTypeName(doc.file_type) }} · {{ compactNumber(doc.char_count) }} 字</small>
            </span>
          </button>
          <p v-if="documents.length > contextDocuments.length" class="more-context">
            另有 {{ documents.length - contextDocuments.length }} 份资料
          </p>
        </div>
        <button v-else class="empty-context" type="button" @click="emit('pick-files')">
          <BookOpen :size="18" />
          还没有资料
        </button>
        <p class="context-note">
          所有回答都被限制在这 {{ documentCount }} 份资料之内，不调用外部知识。
        </p>
      </section>

      <section class="model-card" :class="{ active: isAiMode }">
        <div class="model-head">
          <span class="model-icon"><Sparkles :size="15" /></span>
          <div>
            <strong>{{ isAiMode ? 'AI 模型已连接' : '本地检索模式' }}</strong>
            <small>{{ isAiMode ? settings.model : '仅展示资料原文摘录' }}</small>
          </div>
        </div>
        <p v-if="isAiMode">
          当前由 {{ settings.model }} 基于检索到的资料生成回答，每条回答都附带出处。
        </p>
        <p v-else>
          填入任意 OpenAI 兼容接口的地址与密钥，即可让知页组织完整回答、比较观点与出题。
        </p>
        <button type="button" @click="emit('open-settings')">
          <Settings2 :size="13" />
          {{ isAiMode ? '调整模型设置' : '连接 AI 模型' }}
          <ArrowUpRight :size="13" />
        </button>
      </section>

      <section class="tip-card">
        <span class="eyebrow">HOW TO ASK</span>
        <h3>问得更具体，答得更深入</h3>
        <ol>
          <li><span>01</span>指明资料名称或章节，缩小检索范围。</li>
          <li><span>02</span>试着追问“为什么”和“如何比较”。</li>
          <li><span>03</span>点击回答下方的引用，回到原文核对。</li>
        </ol>
      </section>

      <div class="aside-quote">
        <Quote :size="17" :stroke-width="1.2" />
        <p>好的问题，是学习真正开始的地方。</p>
      </div>
    </aside>

    <Teleport to="body">
      <Transition name="drawer">
        <div v-if="sourceModal" class="source-backdrop" @click.self="sourceModal = null">
          <aside class="source-drawer" role="dialog" aria-modal="true" aria-label="引用原文">
            <header class="source-drawer-head">
              <span class="eyebrow">SOURCE NOTE · {{ sourceModal.index }}</span>
              <button type="button" aria-label="关闭引用" @click="sourceModal = null">
                <X :size="18" />
              </button>
            </header>
            <div class="source-drawer-body">
              <span class="source-type">{{ fileTypeName(sourceModal.file_type) }}</span>
              <h2>{{ sourceModal.document_title }}</h2>
              <p class="source-location">{{ sourceModal.location }}</p>
              <div class="source-rule"></div>
              <blockquote>{{ sourceModal.content }}</blockquote>
            </div>
            <footer class="source-drawer-foot">
              <FileText :size="13" />
              此段落来自你的资料库，未经过外部检索。
            </footer>
          </aside>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped>
.chat-view {
  display: grid;
  min-height: 0;
  flex: 1;
  grid-template-columns: minmax(0, 1fr) 286px;
  overflow: hidden;
}

.chat-stage {
  position: relative;
  display: flex;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
  background:
    radial-gradient(circle at 50% 0%, rgba(255, 252, 244, 0.72), transparent 37%),
    transparent;
}

.chat-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  min-height: 65px;
  padding: 12px 30px;
  border-bottom: 1px solid var(--line);
  background: rgba(247, 242, 233, 0.46);
  backdrop-filter: blur(10px);
}

.thread-identity {
  display: flex;
  align-items: center;
  gap: 10px;
}

.thread-seal {
  display: grid;
  width: 31px;
  height: 31px;
  place-items: center;
  border-radius: 3px;
  background: var(--accent-deep);
  color: #fff7ea;
  font-family: var(--font-serif);
  font-size: 16px;
  font-weight: 600;
  transform: rotate(-1deg);
}

.thread-identity strong {
  display: block;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.08em;
}

.thread-identity p {
  margin-top: 1px;
  color: var(--muted);
  font-size: 8.5px;
  letter-spacing: 0.02em;
}

.toolbar-actions {
  display: flex;
  align-items: center;
  gap: 9px;
}

.mode-chip {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 4px 8px;
  border: 1px solid var(--line);
  border-radius: 999px;
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.mode-chip > span {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--gold);
}

.mode-chip.online {
  color: var(--forest);
}

.mode-chip.online > span {
  background: #728a62;
}

.clear-chat {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 5px 7px;
  border-radius: 5px;
  background: transparent;
  color: var(--muted);
  font-size: 9px;
  transition: color 160ms ease, background 160ms ease;
}

.clear-chat:hover:not(:disabled) {
  background: rgba(40, 47, 37, 0.05);
  color: var(--ink);
}

.clear-chat.armed {
  background: var(--accent-wash);
  color: var(--accent-deep);
}

.clear-chat:disabled {
  opacity: 0.35;
}

.thread-scroll {
  min-height: 0;
  flex: 1;
  overflow: auto;
  scroll-behavior: smooth;
}

.thread-inner {
  width: min(860px, calc(100% - 64px));
  margin: 0 auto;
  padding: 36px 0 28px;
}

.history-loading {
  padding: 30px 0;
}

.history-line {
  width: 64%;
  height: 12px;
  margin-bottom: 12px;
  border-radius: 4px;
}

.history-line.wide {
  width: 42%;
  height: 18px;
}

.history-line.short {
  width: 48%;
}

.chat-welcome {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: clamp(50px, 9vh, 100px) 0 40px;
  text-align: center;
  animation: rise-in 550ms cubic-bezier(0.22, 1, 0.36, 1) both;
}

.welcome-seal {
  display: grid;
  width: 55px;
  height: 55px;
  margin-bottom: 21px;
  place-items: center;
  border: 1px solid rgba(105, 39, 26, 0.32);
  border-radius: 5px;
  background:
    linear-gradient(145deg, rgba(255, 255, 255, 0.15), transparent 55%),
    var(--accent-deep);
  box-shadow: inset 0 0 0 4px rgba(255, 247, 234, 0.12), 0 12px 28px rgba(111, 43, 29, 0.18);
  color: #fff8eb;
  font-family: var(--font-serif);
  font-size: 31px;
  font-weight: 600;
  transform: rotate(-2deg);
}

.welcome-kicker {
  color: var(--accent);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.2em;
}

.chat-welcome h2 {
  margin-top: 12px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: clamp(27px, 3.4vw, 42px);
  font-weight: 500;
  letter-spacing: 0.03em;
  line-height: 1.52;
}

.chat-welcome h2 em {
  color: var(--accent);
  font-style: normal;
}

.chat-welcome > p {
  max-width: 510px;
  margin-top: 14px;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.9;
}

.no-docs .primary-button {
  margin-top: 24px;
}

.starter-grid {
  display: grid;
  width: min(640px, 100%);
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin-top: 31px;
}

.starter-prompt {
  display: flex;
  min-height: 62px;
  align-items: center;
  gap: 10px;
  padding: 12px 13px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: rgba(255, 253, 248, 0.48);
  color: var(--ink-soft);
  font-size: 10px;
  line-height: 1.5;
  text-align: left;
  transition: border-color 160ms ease, background 160ms ease, transform 160ms ease;
}

.starter-prompt:hover {
  border-color: var(--line-strong);
  background: var(--surface-bright);
  transform: translateY(-2px);
}

.prompt-index {
  flex: 0 0 auto;
  color: var(--accent);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
}

.starter-prompt > span:nth-child(2) {
  min-width: 0;
  flex: 1;
}

.starter-prompt svg {
  flex: 0 0 auto;
  color: var(--faint);
  transition: color 160ms ease, transform 160ms ease;
}

.starter-prompt:hover svg {
  color: var(--accent);
  transform: translate(1px, -1px);
}

.message-list {
  display: flex;
  flex-direction: column;
  gap: 28px;
}

.message-row {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  animation: rise-in 420ms cubic-bezier(0.22, 1, 0.36, 1) both;
}

.message-row.user {
  flex-direction: row-reverse;
}

.message-avatar {
  display: grid;
  width: 30px;
  height: 30px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 50%;
  font-family: var(--font-serif);
  font-size: 11px;
  font-weight: 600;
}

.message-avatar.assistant {
  border: 1px solid rgba(104, 38, 25, 0.28);
  border-radius: 3px;
  background: var(--accent-deep);
  color: #fff6e8;
  font-size: 15px;
  transform: rotate(-1deg);
}

.message-avatar.user {
  border: 1px solid var(--line-strong);
  background: var(--paper-deep);
  color: var(--ink-soft);
}

.message-body {
  min-width: 0;
  max-width: min(780px, calc(100% - 46px));
}

.message-row.user .message-body {
  display: flex;
  max-width: min(680px, calc(100% - 46px));
  flex-direction: column;
  align-items: flex-end;
}

.message-meta {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-bottom: 6px;
  color: var(--muted);
  font-size: 8px;
  letter-spacing: 0.04em;
}

.message-meta > span:first-child {
  color: var(--ink-soft);
  font-family: var(--font-serif);
  font-size: 9px;
  font-weight: 600;
}

.message-meta time {
  font-family: var(--font-display);
  font-size: 9px;
  letter-spacing: 0.03em;
}

.answer-mode {
  padding: 2px 6px;
  border: 1px solid var(--line);
  border-radius: 999px;
  font-family: var(--font-sans);
  font-size: 7px;
}

.answer-mode.ai {
  border-color: rgba(72, 101, 73, 0.22);
  background: var(--forest-soft);
  color: var(--forest);
}

.answer-mode.local {
  background: var(--gold-soft);
  color: #7e6339;
}

.answer-mode.fallback {
  background: var(--accent-wash);
  color: var(--accent-deep);
}

.answer-mode.plan {
  border-color: rgba(72, 101, 73, 0.16);
  background: var(--paper-warm, #f5efe1);
  color: var(--ink-soft);
}

.user-bubble {
  max-width: 100%;
  padding: 11px 15px;
  border-radius: 13px 3px 13px 13px;
  background: var(--ink);
  color: #fbf7ed;
  font-size: 11px;
  letter-spacing: 0.012em;
  line-height: 1.8;
  white-space: pre-wrap;
  box-shadow: 0 5px 16px rgba(32, 38, 31, 0.1);
}

.assistant-answer {
  padding-left: 17px;
  border-left: 1px solid rgba(184, 71, 45, 0.3);
  color: var(--ink);
  font-size: 11.5px;
  line-height: 1.95;
}

.assistant-answer :deep(p) {
  margin: 0 0 10px;
}

.assistant-answer :deep(p:last-child) {
  margin-bottom: 0;
}

.assistant-answer :deep(strong) {
  color: var(--ink);
  font-weight: 600;
}

.assistant-answer :deep(em) {
  color: var(--accent-deep);
  font-style: normal;
}

.assistant-answer :deep(h1),
.assistant-answer :deep(h2),
.assistant-answer :deep(h3),
.assistant-answer :deep(h4) {
  margin: 18px 0 8px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-weight: 600;
  line-height: 1.5;
}

.assistant-answer :deep(h1:first-child),
.assistant-answer :deep(h2:first-child),
.assistant-answer :deep(h3:first-child) {
  margin-top: 0;
}

.assistant-answer :deep(h2) {
  font-size: 16px;
}

.assistant-answer :deep(h3) {
  font-size: 14px;
}

.assistant-answer :deep(ul),
.assistant-answer :deep(ol) {
  display: grid;
  gap: 6px;
  margin: 8px 0 12px;
  padding-left: 19px;
  list-style: revert;
}

.assistant-answer :deep(li) {
  padding-left: 2px;
}

.assistant-answer :deep(li::marker) {
  color: var(--accent);
  font-size: 9px;
}

.assistant-answer :deep(blockquote) {
  margin: 12px 0;
  padding: 10px 13px;
  border-left: 2px solid var(--gold);
  background: rgba(238, 227, 202, 0.36);
  color: var(--ink-soft);
  font-family: var(--font-serif);
  font-size: 10.5px;
}

.assistant-answer :deep(code) {
  padding: 1px 4px;
  border-radius: 3px;
  background: rgba(40, 47, 37, 0.07);
  font-family: Consolas, 'SFMono-Regular', monospace;
  font-size: 0.9em;
}

.assistant-answer :deep(pre) {
  margin: 12px 0;
  padding: 12px;
  overflow: auto;
  border-radius: 6px;
  background: #252b24;
  color: #f3eee2;
  font-size: 10px;
  line-height: 1.7;
}

.assistant-answer :deep(pre code) {
  padding: 0;
  background: transparent;
}

.assistant-answer :deep(a) {
  color: var(--accent-deep);
  text-underline-offset: 2px;
}

.citation-list {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  margin-top: 13px;
  padding-left: 17px;
}

.citation-label {
  margin-right: 2px;
  color: var(--faint);
  font-size: 8px;
  letter-spacing: 0.08em;
}

.citation-chip {
  display: flex;
  max-width: 280px;
  align-items: center;
  gap: 5px;
  padding: 4px 7px 4px 4px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: rgba(255, 253, 248, 0.52);
  color: var(--ink-soft);
  font-size: 8.5px;
  transition: border-color 160ms ease, background 160ms ease;
}

.citation-chip:hover {
  border-color: rgba(184, 71, 45, 0.3);
  background: var(--surface-bright);
}

.citation-index {
  display: grid;
  width: 16px;
  height: 16px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 50%;
  background: var(--accent-wash);
  color: var(--accent-deep);
  font-family: var(--font-display);
  font-size: 8px;
  font-weight: 700;
}

.citation-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.citation-chip em {
  flex: 0 0 auto;
  color: var(--faint);
  font-style: normal;
}

.mode-footnote {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  margin-top: 10px;
  padding-left: 17px;
  color: var(--faint);
  font-size: 8.5px;
}

.mode-footnote button {
  padding: 0;
  border-bottom: 1px solid currentColor;
  background: transparent;
  color: var(--accent-deep);
  font-size: inherit;
}

.typing-indicator {
  display: flex;
  height: 38px;
  align-items: center;
  gap: 4px;
  padding: 0 14px;
  border-left: 1px solid rgba(184, 71, 45, 0.3);
}

.typing-indicator span {
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: var(--accent);
  animation: soft-pulse 1.1s infinite;
}

.typing-indicator span:nth-child(2) {
  animation-delay: 0.16s;
}

.typing-indicator span:nth-child(3) {
  animation-delay: 0.32s;
}

.composer-zone {
  position: relative;
  z-index: 3;
  padding: 13px 30px 17px;
  background: linear-gradient(180deg, rgba(242, 236, 224, 0), rgba(242, 236, 224, 0.88) 23%);
}

.composer-wrap {
  width: min(860px, 100%);
  margin: 0 auto;
}

.composer-shell {
  padding: 13px 14px 10px 17px;
  border: 1px solid var(--line-strong);
  border-radius: 13px;
  background: var(--surface-bright);
  box-shadow: 0 10px 35px rgba(49, 43, 31, 0.09);
  transition: border-color 180ms ease, box-shadow 180ms ease;
}

.composer-shell:focus-within,
.composer-shell.focused {
  border-color: rgba(184, 71, 45, 0.4);
  box-shadow: 0 12px 40px rgba(49, 43, 31, 0.11), 0 0 0 3px rgba(184, 71, 45, 0.045);
}

.composer-shell textarea {
  display: block;
  width: 100%;
  max-height: 160px;
  min-height: 24px;
  padding: 0;
  overflow: auto;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--ink);
  font-size: 11.5px;
  line-height: 1.75;
  resize: none;
}

.composer-shell textarea::placeholder {
  color: var(--faint);
}

.composer-shell textarea:disabled {
  cursor: not-allowed;
}

.composer-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 9px;
  padding-top: 9px;
  border-top: 1px solid var(--line);
}

.composer-hint {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 8px;
  letter-spacing: 0.02em;
}

.composer-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.key-hint {
  color: var(--faint);
  font-family: var(--font-display);
  font-size: 8.5px;
  letter-spacing: 0.03em;
}

.send-button {
  display: grid;
  width: 33px;
  height: 33px;
  place-items: center;
  border-radius: 50%;
  background: var(--ink);
  color: var(--surface-bright);
  transition: background 160ms ease, transform 160ms ease;
}

.send-button:hover:not(:disabled) {
  background: var(--accent-deep);
  transform: translateY(-1px);
}

.send-button:disabled {
  background: rgba(56, 61, 50, 0.12);
  color: var(--faint);
}

.composer-disclaimer {
  margin-top: 7px;
  color: var(--faint);
  font-size: 7.5px;
  letter-spacing: 0.025em;
  text-align: center;
}

.spin {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.chat-aside {
  display: flex;
  min-height: 0;
  flex-direction: column;
  gap: 13px;
  padding: 24px 18px;
  overflow: auto;
  border-left: 1px solid var(--line);
  background: rgba(238, 230, 216, 0.42);
}

.context-card,
.model-card,
.tip-card {
  padding: 18px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: rgba(255, 253, 248, 0.5);
}

.aside-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 3px;
}

.aside-title-row h3 {
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.05em;
}

.aside-title-row > span {
  display: grid;
  width: 21px;
  height: 21px;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 50%;
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 10px;
  font-weight: 600;
}

.context-list {
  display: grid;
  gap: 7px;
  margin-top: 13px;
}

.context-doc {
  display: flex;
  width: 100%;
  align-items: flex-start;
  gap: 8px;
  padding: 6px;
  border-radius: 5px;
  background: transparent;
  text-align: left;
  transition: background 160ms ease;
}

.context-doc:hover {
  background: rgba(255, 253, 248, 0.65);
}

.context-file {
  display: grid;
  width: 24px;
  height: 24px;
  flex: 0 0 auto;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 3px;
  color: var(--muted);
}

.context-copy {
  min-width: 0;
}

.context-copy strong {
  display: block;
  overflow: hidden;
  color: var(--ink-soft);
  font-size: 9px;
  font-weight: 500;
  line-height: 1.55;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.context-copy small {
  display: block;
  margin-top: 1px;
  color: var(--faint);
  font-size: 7.5px;
}

.more-context {
  padding-left: 6px;
  color: var(--faint);
  font-size: 7.5px;
}

.context-note {
  margin-top: 13px;
  padding-top: 11px;
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: 8px;
  line-height: 1.75;
}

.empty-context {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 7px;
  margin-top: 13px;
  padding: 11px;
  border: 1px dashed var(--line-strong);
  border-radius: 5px;
  background: transparent;
  color: var(--muted);
  font-size: 9px;
}

.model-card {
  transition: border-color 160ms ease, background 160ms ease;
}

.model-card.active {
  border-color: rgba(72, 101, 73, 0.2);
  background: rgba(233, 239, 230, 0.46);
}

.model-head {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.model-icon {
  display: grid;
  width: 28px;
  height: 28px;
  flex: 0 0 auto;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 50%;
  color: var(--gold);
}

.model-card.active .model-icon {
  border-color: rgba(72, 101, 73, 0.2);
  background: rgba(255, 253, 248, 0.5);
  color: var(--forest);
}

.model-head strong {
  display: block;
  color: var(--ink-soft);
  font-size: 9.5px;
  font-weight: 500;
}

.model-head small {
  display: block;
  margin-top: 2px;
  color: var(--faint);
  font-size: 8px;
}

.model-card > p {
  margin-top: 11px;
  color: var(--muted);
  font-size: 8.5px;
  line-height: 1.8;
}

.model-card > button {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 5px;
  margin-top: 12px;
  padding-top: 11px;
  border-top: 1px solid var(--line);
  background: transparent;
  color: var(--accent-deep);
  font-size: 8.5px;
}

.model-card > button svg:last-child {
  margin-left: auto;
}

.tip-card h3 {
  margin-top: 4px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.03em;
}

.tip-card ol {
  display: grid;
  gap: 9px;
  margin-top: 13px;
}

.tip-card li {
  display: flex;
  gap: 7px;
  color: var(--muted);
  font-size: 8px;
  line-height: 1.7;
}

.tip-card li span {
  flex: 0 0 auto;
  color: var(--gold);
  font-family: var(--font-display);
  font-size: 8px;
  font-weight: 600;
}

.aside-quote {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: auto;
  padding: 12px 7px 3px;
  color: var(--faint);
}

.aside-quote p {
  font-family: var(--font-serif);
  font-size: 9px;
  letter-spacing: 0.04em;
  line-height: 1.7;
}

.source-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1100;
  display: flex;
  justify-content: flex-end;
  background: rgba(29, 34, 27, 0.28);
  backdrop-filter: blur(5px);
}

.source-drawer {
  display: flex;
  width: min(450px, 92vw);
  height: 100%;
  flex-direction: column;
  border-left: 1px solid rgba(54, 49, 37, 0.14);
  background:
    repeating-linear-gradient(
      180deg,
      transparent,
      transparent 31px,
      rgba(64, 67, 53, 0.035) 31px,
      rgba(64, 67, 53, 0.035) 32px
    ),
    #faf6ec;
  box-shadow: -24px 0 70px rgba(42, 37, 27, 0.18);
}

.source-drawer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 22px 28px;
  border-bottom: 1px solid var(--line);
}

.source-drawer-head button {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 50%;
  background: transparent;
  color: var(--muted);
  transition: background 160ms ease, color 160ms ease;
}

.source-drawer-head button:hover {
  background: var(--surface-bright);
  color: var(--ink);
}

.source-drawer-body {
  flex: 1;
  overflow: auto;
  padding: 34px 34px 40px;
}

.source-type {
  display: inline-block;
  padding: 3px 8px;
  border: 1px solid rgba(184, 71, 45, 0.18);
  border-radius: 999px;
  background: var(--accent-wash);
  color: var(--accent-deep);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.05em;
}

.source-drawer-body h2 {
  margin-top: 17px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 24px;
  font-weight: 600;
  letter-spacing: 0.035em;
  line-height: 1.5;
}

.source-location {
  margin-top: 6px;
  color: var(--muted);
  font-size: 10px;
}

.source-rule {
  width: 42px;
  height: 2px;
  margin: 23px 0;
  background: var(--accent);
}

.source-drawer-body blockquote {
  color: var(--ink-soft);
  font-family: var(--font-serif);
  font-size: 12px;
  letter-spacing: 0.015em;
  line-height: 2.05;
  white-space: pre-wrap;
}

.source-drawer-foot {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 16px 28px;
  border-top: 1px solid var(--line);
  color: var(--faint);
  font-size: 8px;
}

.drawer-enter-active,
.drawer-leave-active {
  transition: opacity 240ms ease;
}

.drawer-enter-active .source-drawer,
.drawer-leave-active .source-drawer {
  transition: transform 300ms cubic-bezier(0.22, 1, 0.36, 1);
}

.drawer-enter-from,
.drawer-leave-to {
  opacity: 0;
}

.drawer-enter-from .source-drawer,
.drawer-leave-to .source-drawer {
  transform: translateX(100%);
}

@media (max-width: 1240px) {
  .chat-view {
    grid-template-columns: minmax(0, 1fr) 255px;
  }

  .chat-aside {
    padding-inline: 13px;
  }

  .context-card,
  .model-card,
  .tip-card {
    padding: 15px;
  }
}

@media (max-width: 1050px) {
  .chat-view {
    grid-template-columns: minmax(0, 1fr);
  }

  .chat-aside {
    display: none;
  }
}

@media (max-width: 680px) {
  .chat-toolbar {
    min-height: 57px;
    padding: 10px 15px;
  }

  .thread-identity p {
    max-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .mode-chip {
    display: none;
  }

  .thread-inner {
    width: calc(100% - 30px);
    padding-top: 23px;
  }

  .chat-welcome {
    padding-top: 42px;
  }

  .chat-welcome h2 {
    font-size: 27px;
  }

  .starter-grid {
    grid-template-columns: 1fr;
  }

  .message-list {
    gap: 23px;
  }

  .message-avatar {
    width: 26px;
    height: 26px;
  }

  .message-body,
  .message-row.user .message-body {
    max-width: calc(100% - 38px);
  }

  .assistant-answer {
    padding-left: 12px;
    font-size: 11px;
  }

  .citation-list,
  .mode-footnote {
    padding-left: 12px;
  }

  .citation-chip {
    max-width: 100%;
  }

  .composer-zone {
    padding: 10px 12px 12px;
  }

  .composer-shell {
    padding: 11px 11px 9px 13px;
  }

  .key-hint,
  .composer-disclaimer {
    display: none;
  }

  .composer-hint {
    max-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .source-drawer-body {
    padding: 25px 23px 32px;
  }
}
</style>
