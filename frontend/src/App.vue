<script setup>
import { computed, onMounted, ref } from 'vue'
import {
  AlertCircle,
  CalendarDays,
  CheckCircle2,
  Info,
  Menu,
  MessageSquareText,
  SlidersHorizontal,
} from 'lucide-vue-next'
import AppSidebar from './components/AppSidebar.vue'
import PlanView from './components/PlanView.vue'
import ChatView from './components/ChatView.vue'
import PlanDialog from './components/PlanDialog.vue'
import SettingsModal from './components/SettingsModal.vue'
import { api } from './lib/api'
import { headerDate } from './lib/format'

const ACCEPTED_EXTENSIONS = new Set(['pdf', 'docx', 'pptx', 'txt', 'md', 'markdown'])
const MAX_FILE_SIZE = 50 * 1024 * 1024

const documents = ref([])
const stats = ref({ documents: 0, chars: 0, chunks: 0 })
const plan = ref(null)
const settings = ref({
  configured: false,
  model: 'gpt-4o-mini',
  base_url: '',
  mode: 'local',
})
const activeTab = ref('plan')
const initialLoading = ref(true)
const uploading = ref(false)
const uploadLabel = ref('正在解析资料')
const updatingTaskId = ref(null)
const planDialogOpen = ref(false)
const generatingPlan = ref(false)
const settingsOpen = ref(false)
const mobileSidebarOpen = ref(false)
const fileInput = ref(null)
const toasts = ref([])
let toastCounter = 0

const pageTitle = computed(() =>
  activeTab.value === 'plan' ? '学习计划' : '资料问答',
)
const documentCount = computed(() => documents.value.length)
const sidebarOpenState = computed(() => mobileSidebarOpen.value)

onMounted(loadWorkspace)

async function loadWorkspace() {
  initialLoading.value = true
  try {
    const [documentsData, planData, settingsData] = await Promise.all([
      api.listDocuments(),
      api.getPlan(),
      api.getSettings(),
    ])
    documents.value = documentsData.documents || []
    stats.value = documentsData.stats || { documents: 0, chars: 0, chunks: 0 }
    plan.value = planData.plan || null
    settings.value = settingsData
  } catch (error) {
    notify({ message: error.message, type: 'error' })
  } finally {
    initialLoading.value = false
  }
}

function notify(payload) {
  const item = typeof payload === 'string' ? { message: payload, type: 'info' } : payload
  const id = ++toastCounter
  toasts.value.push({ id, type: item.type || 'info', message: item.message || '' })
  window.setTimeout(() => {
    toasts.value = toasts.value.filter((toast) => toast.id !== id)
  }, 4200)
}

function toastIcon(type) {
  if (type === 'success') return CheckCircle2
  if (type === 'error') return AlertCircle
  return Info
}

function switchTab(tab) {
  activeTab.value = tab
  mobileSidebarOpen.value = false
}

function requestFiles() {
  mobileSidebarOpen.value = false
  fileInput.value?.click()
}

function onFilePicked(event) {
  const files = Array.from(event.target.files || [])
  event.target.value = ''
  handleFiles(files)
}

async function handleFiles(files) {
  if (uploading.value) {
    notify({ message: '资料正在解析中，请稍候再添加。', type: 'info' })
    return
  }
  if (!files.length) return

  const accepted = []
  for (const file of files) {
    const extension = file.name.split('.').pop()?.toLowerCase() || ''
    if (!ACCEPTED_EXTENSIONS.has(extension)) {
      notify({
        message: `「${file.name}」格式不支持，请上传 PDF、DOCX、PPTX、TXT 或 Markdown。`,
        type: 'error',
      })
      continue
    }
    if (file.size > MAX_FILE_SIZE) {
      notify({ message: `「${file.name}」超过 50MB，请压缩后再上传。`, type: 'error' })
      continue
    }
    accepted.push(file)
  }

  if (!accepted.length) return

  uploading.value = true
  let succeeded = 0
  for (let index = 0; index < accepted.length; index += 1) {
    const file = accepted[index]
    uploadLabel.value = `正在解析 ${index + 1}/${accepted.length}`
    try {
      await api.uploadDocument(file)
      succeeded += 1
    } catch (error) {
      notify({ message: `${file.name}：${error.message}`, type: 'error' })
    }
  }
  uploading.value = false
  uploadLabel.value = '正在解析资料'

  try {
    const data = await api.listDocuments()
    documents.value = data.documents || []
    stats.value = data.stats || { documents: 0, chars: 0, chunks: 0 }
  } catch (error) {
    notify({ message: error.message, type: 'error' })
  }

  if (succeeded > 0) {
    notify({
      message:
        succeeded === 1
          ? '资料已放入书桌，并完成解析。'
          : `${succeeded} 份资料已完成解析。`,
      type: 'success',
    })
  }
}

async function deleteDocument(doc) {
  try {
    await api.deleteDocument(doc.id)
    documents.value = documents.value.filter((item) => item.id !== doc.id)
    stats.value = {
      documents: documents.value.length,
      chars: documents.value.reduce((sum, item) => sum + item.char_count, 0),
      chunks: documents.value.reduce((sum, item) => sum + item.chunk_count, 0),
    }
    notify({ message: `已移除「${doc.title}」。`, type: 'success' })
  } catch (error) {
    notify({ message: error.message, type: 'error' })
  }
}

function openPlanDialog() {
  if (!documents.value.length) {
    notify({ message: '请先添加至少一份资料，再生成学习计划。', type: 'error' })
    return
  }
  planDialogOpen.value = true
}

async function generatePlan({ daysCount, startDate }) {
  if (generatingPlan.value) return
  generatingPlan.value = true
  try {
    const response = await api.generatePlan({
      daysCount,
      startDate,
    })
    plan.value = response.plan
    activeTab.value = 'plan'
    planDialogOpen.value = false
    notify({
      message:
        response.plan.generated_by === 'llm'
          ? 'AI 学习计划已生成。'
          : '学习计划已生成，可以开始了。',
      type: 'success',
    })
  } catch (error) {
    notify({ message: error.message, type: 'error' })
  } finally {
    generatingPlan.value = false
  }
}

async function toggleTask(task) {
  if (!plan.value || updatingTaskId.value) return
  updatingTaskId.value = task.id
  const wasAllDone =
    (plan.value.days || [])
      .flatMap((day) => day.tasks || [])
      .filter((item) => item.completed).length ===
    (plan.value.days || []).flatMap((day) => day.tasks || []).length
  try {
    const response = await api.toggleTask(plan.value.id, task.id, !task.completed)
    plan.value = response.plan
    const allDone =
      response.progress.total > 0 && response.progress.done === response.progress.total
    if (!wasAllDone && allDone) {
      notify({ message: '所有任务都完成了。今天辛苦了，记得休息。', type: 'success' })
    }
  } catch (error) {
    notify({ message: error.message, type: 'error' })
  } finally {
    updatingTaskId.value = null
  }
}

function onSettingsSaved(updatedSettings) {
  settings.value = updatedSettings
  settingsOpen.value = false
}

function handleSidebarDrop(files) {
  handleFiles(files)
}
</script>

<template>
  <div class="app-shell">
    <AppSidebar
      :documents="documents"
      :stats="stats"
      :uploading="uploading"
      :upload-label="uploadLabel"
      :settings="settings"
      :mobile-open="sidebarOpenState"
      @pick-files="requestFiles"
      @drop-files="handleSidebarDrop"
      @delete-document="deleteDocument"
      @open-settings="settingsOpen = true"
      @close-mobile="mobileSidebarOpen = false"
    />

    <Transition name="fade">
      <button
        v-if="mobileSidebarOpen"
        class="sidebar-scrim"
        type="button"
        aria-label="关闭资料库"
        @click="mobileSidebarOpen = false"
      ></button>
    </Transition>

    <div class="main-panel">
      <header class="topbar">
        <div class="topbar-left">
          <button
            class="icon-button mobile-menu"
            type="button"
            aria-label="打开资料库"
            @click="mobileSidebarOpen = true"
          >
            <Menu :size="18" />
          </button>
          <div class="page-heading">
            <div class="page-kicker">
              <span>MY STUDY SPACE</span>
              <i></i>
              <span>{{ headerDate() }}</span>
            </div>
            <h1>{{ pageTitle }}</h1>
          </div>
        </div>

        <div class="topbar-right">
          <div v-if="documentCount" class="readiness">
            <span class="readiness-dot"></span>
            {{ documentCount }} 份资料已就绪
          </div>

          <nav class="view-tabs" aria-label="切换视图">
            <button
              class="view-tab"
              :class="{ active: activeTab === 'plan' }"
              type="button"
              @click="switchTab('plan')"
            >
              <CalendarDays :size="14" />
              <span>学习计划</span>
            </button>
            <button
              class="view-tab"
              :class="{ active: activeTab === 'chat' }"
              type="button"
              @click="switchTab('chat')"
            >
              <MessageSquareText :size="14" />
              <span>资料问答</span>
            </button>
          </nav>

          <button
            class="icon-button settings-button"
            type="button"
            aria-label="模型设置"
            @click="settingsOpen = true"
          >
            <SlidersHorizontal :size="17" />
          </button>
        </div>
      </header>

      <main class="app-content">
        <PlanView
          v-show="activeTab === 'plan'"
          :plan="plan"
          :documents="documents"
          :stats="stats"
          :loading="initialLoading"
          :updating-task-id="updatingTaskId"
          @open-generator="openPlanDialog"
          @toggle-task="toggleTask"
          @pick-files="requestFiles"
          @drop-files="handleFiles"
          @open-chat="switchTab('chat')"
        />

        <ChatView
          v-show="activeTab === 'chat'"
          :documents="documents"
          :settings="settings"
          @open-settings="settingsOpen = true"
          @toast="notify"
          @pick-files="requestFiles"
        />
      </main>
    </div>

    <input
      ref="fileInput"
      class="sr-only"
      type="file"
      multiple
      accept=".pdf,.docx,.pptx,.txt,.md,.markdown"
      @change="onFilePicked"
    />

    <PlanDialog
      :open="planDialogOpen"
      :documents="documents"
      :loading="generatingPlan"
      :default-days="plan?.days_count || 7"
      @close="planDialogOpen = false"
      @generate="generatePlan"
    />

    <SettingsModal
      :open="settingsOpen"
      :settings="settings"
      @close="settingsOpen = false"
      @saved="onSettingsSaved"
      @toast="notify"
    />

    <TransitionGroup name="toast" tag="div" class="toast-stack">
      <div v-for="toast in toasts" :key="toast.id" class="toast" :class="toast.type">
        <component :is="toastIcon(toast.type)" :size="15" />
        <span>{{ toast.message }}</span>
      </div>
    </TransitionGroup>
  </div>
</template>

<style scoped>
.sidebar-scrim {
  position: fixed;
  inset: 0;
  z-index: 850;
  background: rgba(32, 36, 29, 0.32);
  backdrop-filter: blur(3px);
}

@media (min-width: 861px) {
  .sidebar-scrim {
    display: none;
  }
}
</style>
