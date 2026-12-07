<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { Check, Plus, Trash2, X } from 'lucide-vue-next'

const props = defineProps({
  projects: { type: Array, default: () => [] },
  currentProjectId: { type: String, default: '' },
})

const emit = defineEmits(['select', 'create', 'delete'])

const creating = ref(false)
const draftName = ref('')
const nameInput = ref(null)
const pendingDeleteId = ref(null)

const canCreate = computed(() => Boolean(draftName.value.trim()))

watch(
  () => props.projects.map((project) => project.id).join(','),
  () => {
    if (
      pendingDeleteId.value &&
      !props.projects.some((project) => project.id === pendingDeleteId.value)
    ) {
      pendingDeleteId.value = null
    }
  },
)

function glyph(name) {
  return (name || '学').trim().charAt(0) || '学'
}

function meta(project) {
  const documents = project.document_count || 0
  const pieces = [`${documents} 份资料`]
  if (project.plan_count) pieces.push('已规划')
  return pieces.join(' · ')
}

function selectProject(project) {
  pendingDeleteId.value = null
  if (project.id === props.currentProjectId) return
  emit('select', project)
}

function startCreate() {
  pendingDeleteId.value = null
  creating.value = true
  draftName.value = ''
  nextTick(() => nameInput.value?.focus())
}

function cancelCreate() {
  creating.value = false
  draftName.value = ''
}

function submitCreate() {
  if (!canCreate.value) return
  emit('create', draftName.value.trim())
  cancelCreate()
}

function askDelete(project) {
  creating.value = false
  pendingDeleteId.value = project.id
}

function confirmDelete(project) {
  pendingDeleteId.value = null
  emit('delete', project)
}
</script>

<template>
  <section class="projects-section">
    <div class="projects-heading">
      <div>
        <span class="eyebrow">PROJECTS</span>
        <h2>
          学习项目
          <span class="project-count">{{ projects.length }}</span>
        </h2>
      </div>
      <button
        class="add-project"
        type="button"
        aria-label="新建学习项目"
        :disabled="creating"
        @click="startCreate"
      >
        <Plus :size="17" />
      </button>
    </div>

    <div class="projects-scroll">
      <TransitionGroup v-if="projects.length" name="project-list" tag="div" class="project-list">
        <article
          v-for="project in projects"
          :key="project.id"
          class="project-item"
          :class="{ active: project.id === currentProjectId }"
        >
          <button
            class="project-main"
            type="button"
            :aria-current="project.id === currentProjectId ? 'true' : undefined"
            @click="selectProject(project)"
          >
            <span class="project-glyph">{{ glyph(project.name) }}</span>
            <span class="project-copy">
              <strong :title="project.name">{{ project.name }}</strong>
              <small>{{ meta(project) }}</small>
            </span>
            <span class="project-check">
              <Check v-if="project.id === currentProjectId" :size="12" :stroke-width="2.4" />
            </span>
          </button>

          <button
            class="project-delete"
            type="button"
            aria-label="删除学习项目"
            @click.stop="askDelete(project)"
          >
            <Trash2 :size="13" />
          </button>

          <Transition name="fade">
            <div v-if="pendingDeleteId === project.id" class="project-confirm">
              <p title="项目内的资料、学习计划与对话记录都会被删除">
                删除「{{ project.name }}」？
              </p>
              <div>
                <button type="button" @click.stop="pendingDeleteId = null">
                  <X :size="12" /> 取消
                </button>
                <button type="button" class="danger" @click.stop="confirmDelete(project)">
                  <Check :size="12" /> 删除
                </button>
              </div>
            </div>
          </Transition>
        </article>
      </TransitionGroup>

      <form v-if="creating" class="project-create" @submit.prevent="submitCreate">
        <input
          ref="nameInput"
          v-model="draftName"
          maxlength="40"
          placeholder="例如：数据结构、英语听力"
          aria-label="新项目名称"
          @keydown.esc="cancelCreate"
        />
        <div class="create-foot">
          <span>{{ draftName.trim().length }}/40</span>
          <div>
            <button type="button" @click="cancelCreate"><X :size="12" /> 取消</button>
            <button type="submit" class="create-submit" :disabled="!canCreate">
              <Check :size="12" /> 创建
            </button>
          </div>
        </div>
      </form>

      <button v-else class="project-new" type="button" @click="startCreate">
        <Plus :size="14" />
        新建学习项目
      </button>
    </div>
  </section>
</template>

<style scoped>
.projects-section {
  border-top: 1px solid var(--line);
}

.projects-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18px 20px 10px 24px;
}

.projects-heading h2 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 5px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 16px;
  font-weight: 600;
  letter-spacing: 0.08em;
}

.project-count {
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

.add-project {
  display: inline-grid;
  width: 30px;
  height: 30px;
  place-items: center;
  border: 1px solid var(--line-strong);
  border-radius: 50%;
  background: transparent;
  color: var(--ink-soft);
  transition: background 160ms ease, color 160ms ease, border-color 160ms ease;
}

.add-project:hover:not(:disabled) {
  border-color: var(--ink);
  background: var(--ink);
  color: var(--paper);
}

.add-project:disabled {
  opacity: 0.45;
}

.projects-scroll {
  max-height: 214px;
  overflow: auto;
  padding: 0 12px 13px;
}

.project-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.project-item {
  position: relative;
  border: 1px solid transparent;
  border-radius: 9px;
  transition: background 160ms ease, border-color 160ms ease;
}

.project-item:hover {
  border-color: rgba(58, 55, 43, 0.09);
  background: rgba(255, 253, 247, 0.5);
}

.project-item.active {
  border-color: rgba(184, 71, 45, 0.2);
  background: rgba(255, 253, 247, 0.72);
  box-shadow: inset 2px 0 0 var(--accent);
}

.project-main {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 10px;
  padding: 8px 34px 8px 11px;
  border-radius: 9px;
  background: transparent;
  text-align: left;
}

.project-glyph {
  display: grid;
  width: 28px;
  height: 28px;
  flex: 0 0 auto;
  place-items: center;
  border: 1px solid rgba(56, 61, 49, 0.14);
  border-radius: 5px;
  background: rgba(255, 253, 248, 0.56);
  color: var(--muted);
  font-family: var(--font-serif);
  font-size: 13px;
  font-weight: 600;
}

.project-item.active .project-glyph {
  border-color: rgba(105, 39, 26, 0.26);
  background: var(--accent-wash);
  color: var(--accent-deep);
}

.project-copy {
  min-width: 0;
  flex: 1;
}

.project-copy strong {
  display: block;
  overflow: hidden;
  color: var(--ink-soft);
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.5;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.project-item.active .project-copy strong {
  color: var(--ink);
  font-weight: 600;
}

.project-copy small {
  display: block;
  margin-top: 1px;
  color: var(--faint);
  font-size: 8.5px;
  line-height: 1.4;
}

.project-check {
  position: absolute;
  top: 50%;
  right: 12px;
  z-index: 1;
  display: grid;
  width: 18px;
  height: 18px;
  place-items: center;
  border-radius: 50%;
  color: transparent;
  transform: translateY(-50%);
  transition: opacity 160ms ease;
}

.project-item.active .project-check {
  background: var(--accent-deep);
  color: #fff7ea;
}

.project-delete {
  position: absolute;
  top: 50%;
  right: 8px;
  z-index: 2;
  display: grid;
  width: 24px;
  height: 24px;
  place-items: center;
  border-radius: 50%;
  background: transparent;
  color: var(--faint);
  opacity: 0;
  transform: translateY(-50%);
  transition: opacity 160ms ease, background 160ms ease, color 160ms ease;
}

.project-item:hover .project-delete,
.project-delete:focus-visible {
  opacity: 1;
}

.project-item.active:hover .project-check {
  opacity: 0;
}

.project-delete:hover {
  background: var(--accent-soft);
  color: var(--accent-deep);
}

.project-confirm {
  position: absolute;
  inset: 1px;
  z-index: 3;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 7px;
  padding: 0 7px 0 11px;
  border: 1px solid rgba(184, 71, 45, 0.26);
  border-radius: 8px;
  background: #f8ece5;
  box-shadow: 0 4px 15px rgba(77, 45, 32, 0.08);
}

.project-confirm p {
  overflow: hidden;
  color: var(--accent-deep);
  font-size: 9.5px;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.project-confirm > div {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 3px;
}

.project-confirm button {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 4px 5px;
  border-radius: 5px;
  background: transparent;
  color: var(--ink-soft);
  font-size: 9px;
}

.project-confirm button:hover {
  background: rgba(255, 255, 255, 0.6);
}

.project-confirm button.danger {
  background: var(--accent-deep);
  color: #fff7ed;
}

.project-create {
  margin-top: 5px;
  padding: 8px 9px 7px;
  border: 1px dashed rgba(184, 71, 45, 0.34);
  border-radius: 9px;
  background: rgba(255, 253, 247, 0.6);
}

.project-create input {
  width: 100%;
  padding: 4px 2px 6px;
  border: 0;
  border-bottom: 1px solid var(--line-strong);
  outline: 0;
  background: transparent;
  color: var(--ink);
  font-size: 11px;
}

.project-create input::placeholder {
  color: var(--faint);
}

.create-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 6px;
}

.create-foot > span {
  color: var(--faint);
  font-family: var(--font-display);
  font-size: 9px;
}

.create-foot > div {
  display: flex;
  gap: 4px;
}

.create-foot button {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 4px 6px;
  border-radius: 5px;
  background: transparent;
  color: var(--muted);
  font-size: 9px;
}

.create-foot button:hover {
  background: rgba(40, 47, 37, 0.06);
  color: var(--ink);
}

.create-foot .create-submit {
  background: var(--ink);
  color: var(--surface-bright);
}

.create-foot .create-submit:disabled {
  background: rgba(56, 61, 50, 0.14);
  color: var(--faint);
}

.project-new {
  display: flex;
  width: 100%;
  align-items: center;
  justify-content: center;
  gap: 5px;
  margin-top: 6px;
  padding: 7px;
  border: 1px dashed var(--line-strong);
  border-radius: 8px;
  background: transparent;
  color: var(--muted);
  font-size: 9.5px;
  transition: border-color 160ms ease, background 160ms ease, color 160ms ease;
}

.project-new:hover {
  border-color: rgba(184, 71, 45, 0.34);
  background: rgba(255, 253, 247, 0.5);
  color: var(--accent-deep);
}

.project-list-enter-active,
.project-list-leave-active {
  transition: opacity 180ms ease, transform 180ms ease;
}

.project-list-enter-from,
.project-list-leave-to {
  opacity: 0;
  transform: translateY(-5px);
}
</style>
