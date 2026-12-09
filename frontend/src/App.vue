<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import {
  AlertCircle,
  CalendarDays,
  CheckCircle2,
  ClipboardCheck,
  Info,
  Menu,
  MessageSquareText,
  Network,
  SlidersHorizontal,
} from 'lucide-vue-next'
import AppSidebar from './components/AppSidebar.vue'
import PlanView from './components/PlanView.vue'
import ChatView from './components/ChatView.vue'
import GraphView from './components/GraphView.vue'
import QuizView from './components/QuizView.vue'
import PlanDialog from './components/PlanDialog.vue'
import SettingsModal from './components/SettingsModal.vue'
import { api } from './lib/api'
import { headerDate } from './lib/format'

const ACCEPTED_EXTENSIONS = new Set(['pdf', 'docx', 'pptx', 'txt', 'md', 'markdown'])
const MAX_FILE_SIZE = 50 * 1024 * 1024

const projects = ref([])
const currentProjectId = ref('')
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
const contentLoading = ref(false)
const uploading = ref(false)
const uploadLabel = ref('正在解析资料')
const updatingTaskId = ref(null)
const planDialogOpen = ref(false)
const generatingPlan = ref(false)
const settingsOpen = ref(false)
const mobileSidebarOpen = ref(false)
const fileInput = ref(null)
const chatViewRef = ref(null)
const toasts = ref([])
let toastCounter = 0

const pageTitle = computed(() => {
  if (activeTab.value === 'graph') return '知识图谱'
  if (activeTab.value === 'quiz') return '自测练习'
  return activeTab.value === 'plan' ? '学习计划' : '资料问答'
})
const documentCount = computed(() => documents.value.length)
const sidebarOpenState = computed(() => mobileSidebarOpen.value)
const currentProject = computed(
  () => projects.value.find((project) => project.id === currentProjectId.value) || null,
)
const currentProjectName = computed(() => currentProject.value?.name || '学习空间')
const projectContentLoading = computed(
  () => initialLoading.value || contentLoading.value,
)

onMounted(loadWorkspace)

function rememberedProjectId() {
  try {
    return window.localStorage.getItem('zhiye.project')
  } catch {
    return null
  }
}

function rememberProject(projectId) {
  try {
    window.localStorage.setItem('zhiye.project', projectId)
  } catch {
    // localStorage can be unavailable in private mode; selection still works.
  }
}

async function refreshProjects() {
  const data = await api.listProjects()
  projects.value = data.projects || []
}

async function loadProjectContent(projectId) {
  const [documentsData, planData] = await Promise.all([
    api.listDocuments(projectId),
    api.getPlan(projectId),
  ])
  documents.value = documentsData.documents || []
  stats.value = documentsData.stats || { documents: 0, chars: 0, chunks: 0 }
  plan.value = planData.plan || null
}

async function loadWorkspace() {
  initialLoading.value = true
  try {
    const [projectData, settingsData] = await Promise.all([
      api.listProjects(),
      api.getSettings(),
    ])
    projects.value = projectData.projects || []
    settings.value = settingsData

    if (!projects.value.length) {
      // All projects were deleted; wait for the user to create one.
      currentProjectId.value = ''
      documents.value = []
      stats.value = { documents: 0, chars: 0, chunks: 0 }
      plan.value = null
      return
    }

    const stored = rememberedProjectId()
    const initial =
      projects.value.find((project) => project.id === stored) || projects.value[0]
    currentProjectId.value = initial.id
    rememberProject(initial.id)
    await loadProjectContent(initial.id)
  } catch (error) {
    notify({ message: error.message, type: 'error' })
  } finally {
    initialLoading.value = false
  }
}

async function switchProject(project) {
  if (!project || project.id === currentProjectId.value) return
  currentProjectId.value = project.id
  rememberProject(project.id)
  contentLoading.value = true
  try {
    await loadProjectContent(project.id)
  } catch (error) {
    notify({ message: error.message, type: 'error' })
  } finally {
    contentLoading.value = false
  }
}

async function createProject(name) {
  try {
    const data = await api.createProject(name)
    projects.value = [...projects.value, data.project]
    await switchProject(data.project)
    refreshProjects().catch(() => {})
    notify({
      message: `已创建「${data.project.name}」，这个项目拥有独立的资料库与学习计划。`,
      type: 'success',
    })
  } catch (error) {
    notify({ message: error.message, type: 'error' })
  }
}

async function deleteProject(project) {
  try {
    await api.deleteProject(project.id)
  } catch (error) {
    notify({ message: error.message, type: 'error' })
    return
  }

  const wasCurrent = project.id === currentProjectId.value
  notify({ message: `已删除「${project.name}」。`, type: 'success' })
  try {
    await refreshProjects()
  } catch {
    projects.value = projects.value.filter((item) => item.id !== project.id)
  }

  if (wasCurrent) {
    const next = projects.value[0]
    if (next) {
      currentProjectId.value = ''
      await switchProject(next)
    } else {
      currentProjectId.value = ''
      documents.value = []
      stats.value = { documents: 0, chars: 0, chunks: 0 }
      plan.value = null
    }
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

function askAboutConcept(payload) {
  if (!payload?.name) return
  switchTab('chat')
  const question = `请结合资料解释「${payload.name}」这个概念，并说明它与其他知识点之间的联系。`
  nextTick(() => chatViewRef.value?.prefillDraft(question))
}

function askQuizQuestion(payload) {
  if (!payload?.prompt) return
  switchTab('chat')
  nextTick(() => chatViewRef.value?.ask(payload.prompt))
}

function requestFiles() {
  mobileSidebarOpen.value = false
  if (!currentProjectId.value) {
    notify({ message: '请先在左侧新建一个学习项目，再添加资料。', type: 'info' })
    return
  }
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

  const targetProjectId = currentProjectId.value
  if (!targetProjectId) {
    notify({ message: '还没有可用的学习项目，请先新建一个。', type: 'error' })
    return
  }

  uploading.value = true
  let succeeded = 0
  for (let index = 0; index < accepted.length; index += 1) {
    const file = accepted[index]
    uploadLabel.value = `正在解析 ${index + 1}/${accepted.length}`
    try {
      await api.uploadDocument(file, targetProjectId)
      succeeded += 1
    } catch (error) {
      notify({ message: `${file.name}：${error.message}`, type: 'error' })
    }
  }
  uploading.value = false
  uploadLabel.value = '正在解析资料'

  try {
    await refreshProjects()
    if (currentProjectId.value === targetProjectId) {
      const data = await api.listDocuments(targetProjectId)
      documents.value = data.documents || []
      stats.value = data.stats || { documents: 0, chars: 0, chunks: 0 }
    }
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
    refreshProjects().catch(() => {})
  } catch (error) {
    notify({ message: error.message, type: 'error' })
  }
}

function openPlanDialog() {
  if (!currentProjectId.value) {
    notify({ message: '请先在左侧新建一个学习项目。', type: 'error' })
    return
  }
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
      projectId: currentProjectId.value,
      daysCount,
      startDate,
    })
    plan.value = response.plan
    activeTab.value = 'plan'
    planDialogOpen.value = false
    refreshProjects().catch(() => {})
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
      :projects="projects"
      :current-project-id="currentProjectId"
      :documents="documents"
      :stats="stats"
      :uploading="uploading"
      :upload-label="uploadLabel"
      :settings="settings"
      :mobile-open="sidebarOpenState"
      @pick-files="requestFiles"
      @drop-files="handleSidebarDrop"
      @delete-document="deleteDocument"
      @select-project="switchProject"
      @create-project="createProject"
      @delete-project="deleteProject"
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
              <span class="kicker-project">{{ currentProjectName }}</span>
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
              :class="{ active: activeTab === 'graph' }"
              type="button"
              @click="switchTab('graph')"
            >
              <Network :size="14" />
              <span>知识图谱</span>
            </button>
            <button
              class="view-tab"
              :class="{ active: activeTab === 'quiz' }"
              type="button"
              @click="switchTab('quiz')"
            >
              <ClipboardCheck :size="14" />
              <span>自测</span>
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
          :loading="projectContentLoading"
          :updating-task-id="updatingTaskId"
          @open-generator="openPlanDialog"
          @toggle-task="toggleTask"
          @pick-files="requestFiles"
          @drop-files="handleFiles"
          @open-chat="switchTab('chat')"
          @open-quiz="switchTab('quiz')"
        />

        <GraphView
          v-show="activeTab === 'graph'"
          :active="activeTab === 'graph'"
          :project-id="currentProjectId"
          :documents="documents"
          :settings="settings"
          @toast="notify"
          @pick-files="requestFiles"
          @open-settings="settingsOpen = true"
          @ask-concept="askAboutConcept"
        />

        <QuizView
          v-show="activeTab === 'quiz'"
          :active="activeTab === 'quiz'"
          :project-id="currentProjectId"
          :documents="documents"
          :plan="plan"
          :settings="settings"
          @toast="notify"
          @pick-files="requestFiles"
          @open-settings="settingsOpen = true"
          @open-plan="openPlanDialog"
          @ask-question="askQuizQuestion"
        />

        <ChatView
          ref="chatViewRef"
          v-show="activeTab === 'chat'"
          :project-id="currentProjectId"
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

.kicker-project {
  max-width: 160px;
  overflow: hidden;
  color: var(--accent-deep);
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
