<script setup>
import { computed, ref, watch } from 'vue'
import {
  Check,
  FileText,
  FileType2,
  LoaderCircle,
  PanelLeftClose,
  Plus,
  Presentation,
  Settings2,
  Sparkles,
  Trash2,
  UploadCloud,
  X,
} from 'lucide-vue-next'
import { fileMeta, typeLabel } from '../lib/format'
import ProjectSwitcher from './ProjectSwitcher.vue'

const props = defineProps({
  projects: { type: Array, default: () => [] },
  currentProjectId: { type: String, default: '' },
  documents: { type: Array, default: () => [] },
  stats: { type: Object, default: () => ({}) },
  uploading: { type: Boolean, default: false },
  uploadLabel: { type: String, default: '正在解析资料' },
  settings: { type: Object, default: () => ({}) },
  mobileOpen: { type: Boolean, default: false },
})

const emit = defineEmits([
  'pick-files',
  'drop-files',
  'delete-document',
  'select-project',
  'create-project',
  'delete-project',
  'open-settings',
  'close-mobile',
])

const pendingDeleteId = ref(null)
const dragActive = ref(false)

const sourceCount = computed(() => props.documents.length)
const modelTitle = computed(() =>
  props.settings?.configured ? 'AI 模型已连接' : '本地检索模式',
)
const modelSubtitle = computed(() => {
  if (props.settings?.configured) {
    return props.settings.model || 'OpenAI 兼容模型'
  }
  return '连接模型，解锁完整回答'
})

watch(
  () => props.documents.map((doc) => doc.id).join(','),
  () => {
    if (
      pendingDeleteId.value &&
      !props.documents.some((doc) => doc.id === pendingDeleteId.value)
    ) {
      pendingDeleteId.value = null
    }
  },
)

function fileIcon(type) {
  if (type === 'pptx') return Presentation
  if (type === 'docx') return FileType2
  return FileText
}

function askDelete(doc) {
  pendingDeleteId.value = doc.id
}

function confirmDelete(doc) {
  pendingDeleteId.value = null
  emit('delete-document', doc)
}

function onDragEnter(event) {
  if (props.uploading) return
  event.preventDefault()
  dragActive.value = true
}

function onDragOver(event) {
  event.preventDefault()
}

function onDragLeave(event) {
  const related = event.relatedTarget
  if (related && event.currentTarget.contains(related)) return
  dragActive.value = false
}

function onDrop(event) {
  event.preventDefault()
  dragActive.value = false
  if (props.uploading) return
  const files = Array.from(event.dataTransfer?.files || [])
  if (files.length) emit('drop-files', files)
}
</script>

<template>
  <aside
    class="sidebar"
    :class="{ 'is-open': mobileOpen, 'is-dragging': dragActive }"
    @dragenter="onDragEnter"
    @dragover="onDragOver"
    @dragleave="onDragLeave"
    @drop="onDrop"
  >
    <div v-if="uploading" class="reading-progress" aria-hidden="true"><span></span></div>

    <header class="brand-header">
      <div class="brand-lockup">
        <div class="brand-seal" aria-hidden="true">知</div>
        <div class="brand-type">
          <h1>知页</h1>
          <p>AI STUDY NOTEBOOK</p>
        </div>
      </div>
      <button
        class="mobile-close"
        type="button"
        aria-label="关闭资料库"
        @click="emit('close-mobile')"
      >
        <PanelLeftClose :size="18" />
      </button>
    </header>

    <div class="desk-note">
      <span>MY SOURCE DESK</span>
      <i></i>
      <span>{{ new Date().getFullYear() }}</span>
    </div>

    <ProjectSwitcher
      :projects="projects"
      :current-project-id="currentProjectId"
      @select="emit('select-project', $event)"
      @create="emit('create-project', $event)"
      @delete="emit('delete-project', $event)"
    />

    <section class="sources-section">
      <div class="sources-heading">
        <div>
          <span class="eyebrow">SOURCES</span>
          <h2>
            资料库
            <span class="source-count">{{ sourceCount }}</span>
          </h2>
        </div>
        <button
          class="add-source"
          type="button"
          aria-label="添加资料"
          :disabled="uploading"
          @click="emit('pick-files')"
        >
          <Plus :size="17" />
        </button>
      </div>

      <div class="sources-scroll">
        <TransitionGroup v-if="documents.length" name="source-list" tag="div" class="sources-list">
          <article v-for="doc in documents" :key="doc.id" class="source-item">
            <div class="file-mark" :data-type="doc.file_type">
              <component :is="fileIcon(doc.file_type)" :size="17" :stroke-width="1.6" />
              <span>{{ typeLabel(doc.file_type) }}</span>
            </div>
            <div class="source-copy">
              <h3 :title="doc.title">{{ doc.title }}</h3>
              <p>{{ fileMeta(doc) }}</p>
            </div>
            <button
              class="delete-source"
              type="button"
              aria-label="删除资料"
              @click.stop="askDelete(doc)"
            >
              <Trash2 :size="14" />
            </button>

            <Transition name="fade">
              <div v-if="pendingDeleteId === doc.id" class="delete-confirm">
                <p>删除「{{ doc.title }}」？</p>
                <div>
                  <button type="button" @click.stop="pendingDeleteId = null">
                    <X :size="13" /> 取消
                  </button>
                  <button type="button" class="danger" @click.stop="confirmDelete(doc)">
                    <Check :size="13" /> 删除
                  </button>
                </div>
              </div>
            </Transition>
          </article>
        </TransitionGroup>

        <button
          v-else
          class="source-empty"
          type="button"
          :disabled="uploading"
          @click="emit('pick-files')"
        >
          <span class="empty-orbit"><UploadCloud :size="22" :stroke-width="1.5" /></span>
          <strong>这里还没有资料</strong>
          <small>点击或拖入 PDF / Word / PPT</small>
        </button>
      </div>
    </section>

    <footer class="sidebar-footer">
      <button
        class="upload-slip"
        type="button"
        :disabled="uploading"
        @click="emit('pick-files')"
      >
        <span class="upload-slip-icon">
          <LoaderCircle v-if="uploading" :size="17" class="spin" />
          <UploadCloud v-else :size="17" />
        </span>
        <span class="upload-slip-copy">
          <strong>{{ uploading ? uploadLabel : '添加学习资料' }}</strong>
          <small>{{ uploading ? '正在提取文字与页码' : '支持拖拽，单个文件不超过 50MB' }}</small>
        </span>
        <Plus v-if="!uploading" :size="15" class="upload-plus" />
      </button>

      <button class="model-status" type="button" @click="emit('open-settings')">
        <span class="status-glyph" :class="{ online: settings.configured }">
          <Sparkles :size="14" />
        </span>
        <span class="model-copy">
          <strong>{{ modelTitle }}</strong>
          <small>{{ modelSubtitle }}</small>
        </span>
        <Settings2 :size="15" class="model-settings" />
      </button>

      <p class="privacy-note">资料与学习记录仅保存在本机</p>
    </footer>

    <Transition name="fade">
      <div v-if="dragActive" class="drop-curtain">
        <UploadCloud :size="32" :stroke-width="1.3" />
        <strong>松手，放在书桌上</strong>
        <span>PDF、Word、PowerPoint、TXT、Markdown</span>
      </div>
    </Transition>
  </aside>
</template>

<style scoped>
.sidebar {
  position: relative;
  display: flex;
  width: var(--sidebar-width);
  min-width: var(--sidebar-width);
  height: 100dvh;
  flex-direction: column;
  overflow: hidden;
  border-right: 1px solid var(--line);
  background:
    linear-gradient(180deg, rgba(255, 252, 245, 0.58), transparent 24%),
    linear-gradient(160deg, #eee6d7, #e8dfce);
}

.sidebar::after {
  position: absolute;
  top: 0;
  right: 0;
  width: 1px;
  height: 100%;
  background: linear-gradient(
    180deg,
    transparent,
    rgba(184, 71, 45, 0.24) 14%,
    rgba(184, 71, 45, 0.09) 65%,
    transparent
  );
  content: '';
  pointer-events: none;
}

.brand-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 28px 24px 18px;
}

.brand-lockup {
  display: flex;
  align-items: center;
  gap: 13px;
}

.brand-seal {
  display: grid;
  width: 43px;
  height: 43px;
  place-items: center;
  border: 1px solid rgba(103, 35, 25, 0.34);
  border-radius: 4px;
  background:
    linear-gradient(145deg, rgba(255, 255, 255, 0.15), transparent 55%),
    var(--accent-deep);
  box-shadow: inset 0 0 0 3px rgba(255, 244, 232, 0.12), 0 6px 15px rgba(112, 43, 29, 0.16);
  color: #fff7ea;
  font-family: var(--font-serif);
  font-size: 25px;
  font-weight: 600;
  line-height: 1;
  transform: rotate(-1.5deg);
}

.brand-type h1 {
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 25px;
  font-weight: 600;
  letter-spacing: 0.16em;
  line-height: 1.2;
}

.brand-type p {
  margin-top: 4px;
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.19em;
}

.mobile-close {
  display: none;
  width: 34px;
  height: 34px;
  place-items: center;
  border-radius: 50%;
  background: transparent;
  color: var(--ink-soft);
}

.desk-note {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 24px 20px;
  color: var(--faint);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.16em;
}

.desk-note i {
  height: 1px;
  flex: 1;
  background: var(--line);
}

.sources-section {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  border-top: 1px solid var(--line);
}

.sources-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 20px 20px 12px 24px;
}

.sources-heading h2 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 5px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 17px;
  font-weight: 600;
  letter-spacing: 0.08em;
}

.source-count {
  display: inline-grid;
  min-width: 19px;
  height: 19px;
  place-items: center;
  border: 1px solid var(--line-strong);
  border-radius: 50%;
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0;
}

.add-source {
  display: inline-grid;
  width: 32px;
  height: 32px;
  place-items: center;
  border: 1px solid var(--line-strong);
  border-radius: 50%;
  background: transparent;
  color: var(--ink-soft);
  transition: background 160ms ease, color 160ms ease, border-color 160ms ease;
}

.add-source:hover {
  border-color: var(--ink);
  background: var(--ink);
  color: var(--paper);
}

.sources-scroll {
  min-height: 0;
  flex: 1;
  overflow: auto;
  padding: 0 12px 18px;
}

.sources-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.source-item {
  position: relative;
  display: grid;
  grid-template-columns: 35px minmax(0, 1fr) 25px;
  align-items: center;
  gap: 10px;
  padding: 10px 8px 10px 11px;
  border: 1px solid transparent;
  border-radius: 9px;
  transition: background 160ms ease, border-color 160ms ease, transform 160ms ease;
}

.source-item:hover {
  border-color: rgba(58, 55, 43, 0.09);
  background: rgba(255, 253, 247, 0.56);
  transform: translateX(2px);
}

.file-mark {
  display: flex;
  height: 42px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 1px;
  border: 1px solid rgba(56, 61, 49, 0.14);
  border-radius: 5px;
  background: rgba(255, 253, 248, 0.56);
  color: var(--ink-soft);
}

.file-mark span {
  font-family: var(--font-display);
  font-size: 7px;
  font-weight: 700;
  letter-spacing: 0.08em;
}

.file-mark[data-type='pdf'] {
  border-color: rgba(177, 69, 46, 0.2);
  background: rgba(248, 235, 229, 0.72);
  color: #9c3d28;
}

.file-mark[data-type='pptx'] {
  border-color: rgba(170, 111, 52, 0.22);
  background: rgba(245, 233, 211, 0.66);
  color: #975f2a;
}

.file-mark[data-type='docx'] {
  border-color: rgba(61, 91, 112, 0.17);
  background: rgba(234, 239, 239, 0.7);
  color: #456477;
}

.file-mark[data-type='md'] {
  border-color: rgba(71, 93, 67, 0.2);
  background: rgba(233, 239, 228, 0.7);
  color: #4d6745;
}

.source-copy {
  min-width: 0;
}

.source-copy h3 {
  overflow: hidden;
  color: var(--ink);
  font-size: 12px;
  font-weight: 500;
  letter-spacing: 0.012em;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-copy p {
  overflow: hidden;
  margin-top: 2px;
  color: var(--muted);
  font-size: 9.5px;
  letter-spacing: 0.015em;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.delete-source {
  display: grid;
  width: 25px;
  height: 25px;
  place-items: center;
  border-radius: 50%;
  background: transparent;
  color: var(--faint);
  opacity: 0;
  transition: opacity 160ms ease, background 160ms ease, color 160ms ease;
}

.source-item:hover .delete-source,
.delete-source:focus-visible {
  opacity: 1;
}

.delete-source:hover {
  background: var(--accent-soft);
  color: var(--accent-deep);
}

.delete-confirm {
  position: absolute;
  inset: 2px;
  z-index: 3;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 9px 0 12px;
  border: 1px solid rgba(184, 71, 45, 0.26);
  border-radius: 8px;
  background: #f8ece5;
  box-shadow: 0 4px 15px rgba(77, 45, 32, 0.08);
}

.delete-confirm p {
  overflow: hidden;
  color: var(--accent-deep);
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.delete-confirm > div {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 4px;
}

.delete-confirm button {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 4px 6px;
  border-radius: 5px;
  background: transparent;
  color: var(--ink-soft);
  font-size: 9.5px;
}

.delete-confirm button:hover {
  background: rgba(255, 255, 255, 0.6);
}

.delete-confirm button.danger {
  background: var(--accent-deep);
  color: #fff7ed;
}

.source-empty {
  display: flex;
  width: 100%;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 38px 18px;
  border: 1px dashed var(--line-strong);
  border-radius: 12px;
  background: rgba(255, 253, 247, 0.3);
  color: var(--muted);
  text-align: center;
  transition: border-color 160ms ease, background 160ms ease;
}

.source-empty:hover {
  border-color: rgba(184, 71, 45, 0.36);
  background: rgba(255, 253, 247, 0.55);
}

.empty-orbit {
  display: grid;
  width: 52px;
  height: 52px;
  margin-bottom: 4px;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 50%;
  background: rgba(255, 253, 248, 0.6);
  color: var(--accent);
}

.source-empty strong {
  color: var(--ink-soft);
  font-family: var(--font-serif);
  font-size: 13px;
  font-weight: 500;
}

.source-empty small {
  font-size: 9.5px;
}

.sidebar-footer {
  padding: 12px 16px 17px;
  border-top: 1px solid var(--line);
  background: rgba(242, 235, 223, 0.7);
}

.upload-slip {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 10px;
  padding: 11px 12px;
  border: 1px solid rgba(58, 58, 45, 0.16);
  border-radius: 9px;
  background: rgba(255, 253, 247, 0.62);
  text-align: left;
  transition: border-color 160ms ease, background 160ms ease, transform 160ms ease;
}

.upload-slip:hover {
  border-color: rgba(184, 71, 45, 0.3);
  background: var(--surface-bright);
  transform: translateY(-1px);
}

.upload-slip:disabled {
  opacity: 0.7;
}

.upload-slip-icon {
  display: grid;
  width: 30px;
  height: 30px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 50%;
  background: var(--accent-wash);
  color: var(--accent-deep);
}

.upload-slip-copy {
  min-width: 0;
  flex: 1;
}

.upload-slip-copy strong {
  display: block;
  overflow: hidden;
  color: var(--ink);
  font-size: 11px;
  font-weight: 500;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.upload-slip-copy small {
  display: block;
  overflow: hidden;
  margin-top: 1px;
  color: var(--muted);
  font-size: 8.5px;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.upload-plus {
  color: var(--faint);
}

.spin {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.model-status {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 9px;
  margin-top: 9px;
  padding: 8px 7px;
  border-radius: 8px;
  background: transparent;
  text-align: left;
  transition: background 160ms ease;
}

.model-status:hover {
  background: rgba(255, 253, 247, 0.5);
}

.status-glyph {
  display: grid;
  width: 27px;
  height: 27px;
  flex: 0 0 auto;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 50%;
  color: var(--muted);
  background: rgba(255, 253, 248, 0.5);
}

.status-glyph.online {
  border-color: rgba(75, 104, 78, 0.22);
  background: var(--forest-soft);
  color: var(--forest);
}

.model-copy {
  min-width: 0;
  flex: 1;
}

.model-copy strong {
  display: block;
  overflow: hidden;
  color: var(--ink-soft);
  font-size: 10px;
  font-weight: 500;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.model-copy small {
  display: block;
  overflow: hidden;
  margin-top: 1px;
  color: var(--muted);
  font-size: 8.5px;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.model-settings {
  color: var(--faint);
}

.privacy-note {
  margin-top: 8px;
  color: var(--faint);
  font-size: 8px;
  letter-spacing: 0.06em;
  text-align: center;
}

.reading-progress {
  position: absolute;
  top: 0;
  right: 0;
  left: 0;
  z-index: 5;
  height: 2px;
  overflow: hidden;
  background: rgba(184, 71, 45, 0.12);
}

.reading-progress span {
  display: block;
  width: 35%;
  height: 100%;
  background: var(--accent);
  animation: reading 1.25s ease-in-out infinite;
}

@keyframes reading {
  0% {
    transform: translateX(-110%);
  }
  100% {
    transform: translateX(390%);
  }
}

.drop-curtain {
  position: absolute;
  inset: 10px;
  z-index: 20;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 9px;
  border: 1.5px dashed rgba(184, 71, 45, 0.5);
  border-radius: 16px;
  background: rgba(249, 242, 231, 0.94);
  color: var(--accent-deep);
  text-align: center;
  backdrop-filter: blur(4px);
}

.drop-curtain strong {
  font-family: var(--font-serif);
  font-size: 18px;
  font-weight: 600;
}

.drop-curtain span {
  color: var(--muted);
  font-size: 9.5px;
  letter-spacing: 0.04em;
}

.source-list-enter-active,
.source-list-leave-active {
  transition: opacity 180ms ease, transform 180ms ease;
}

.source-list-enter-from,
.source-list-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}

@media (max-width: 860px) {
  .sidebar {
    position: fixed;
    top: 0;
    bottom: 0;
    left: 0;
    z-index: 900;
    width: min(86vw, 310px);
    transform: translateX(-102%);
    transition: transform 280ms cubic-bezier(0.22, 1, 0.36, 1);
    box-shadow: 18px 0 50px rgba(37, 34, 26, 0.18);
  }

  .sidebar.is-open {
    transform: translateX(0);
  }

  .mobile-close {
    display: grid;
  }
}
</style>
