<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ArrowRight, CalendarDays, LoaderCircle, Sparkles, X } from 'lucide-vue-next'
import { todayISO } from '../lib/format'

const props = defineProps({
  open: { type: Boolean, default: false },
  documents: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  defaultDays: { type: Number, default: 7 },
})

const emit = defineEmits(['close', 'generate'])

const dayOptions = [
  { value: 5, title: '5 天', caption: '快速冲刺' },
  { value: 7, title: '7 天', caption: '一周节奏' },
  { value: 14, title: '14 天', caption: '深入研读' },
  { value: 21, title: '21 天', caption: '系统学习' },
]

const days = ref(7)
const startDate = ref(todayISO())
const dialogRef = ref(null)

const documentSummary = computed(() => {
  if (!props.documents.length) return '还没有资料'
  if (props.documents.length === 1) return `《${props.documents[0].title}》`
  return `${props.documents.length} 份资料`
})

const canSubmit = computed(
  () => props.documents.length > 0 && !props.loading && Boolean(startDate.value),
)

watch(
  () => props.open,
  async (open) => {
    if (!open) return
    days.value = [5, 7, 14, 21].includes(props.defaultDays) ? props.defaultDays : 7
    startDate.value = todayISO()
    await nextTick()
    dialogRef.value?.focus?.()
  },
)

function selectDays(value) {
  if (props.loading) return
  days.value = value
}

function close() {
  if (props.loading) return
  emit('close')
}

function submit() {
  if (!canSubmit.value) return
  emit('generate', { daysCount: days.value, startDate: startDate.value })
}

function onKeydown(event) {
  if (event.key === 'Escape' && props.open) close()
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Teleport to="body">
    <Transition name="fade">
      <div v-if="open" class="modal-backdrop" @click.self="close">
        <section
          ref="dialogRef"
          class="modal-panel plan-dialog"
          role="dialog"
          aria-modal="true"
          aria-labelledby="plan-dialog-title"
          tabindex="-1"
        >
          <button class="dialog-close" type="button" aria-label="关闭" @click="close">
            <X :size="18" />
          </button>

          <header class="dialog-header">
            <span class="dialog-mark"><Sparkles :size="18" /></span>
            <span class="eyebrow">DESIGN YOUR PATH</span>
            <h2 id="plan-dialog-title">编排一条<br /><em>刚刚好</em>的学习路径</h2>
            <p>
              我会依据 {{ documentSummary }} 的内容结构，把阅读、整理和回顾分配到每一天。
            </p>
          </header>

          <div class="dialog-body">
            <div class="field-group">
              <label>学习周期</label>
              <div class="day-options">
                <button
                  v-for="option in dayOptions"
                  :key="option.value"
                  type="button"
                  class="day-option"
                  :class="{ selected: days === option.value }"
                  @click="selectDays(option.value)"
                >
                  <strong>{{ option.title }}</strong>
                  <span>{{ option.caption }}</span>
                </button>
              </div>
            </div>

            <div class="field-group date-field">
              <label for="plan-start-date">
                <CalendarDays :size="14" />
                开始日期
              </label>
              <input id="plan-start-date" v-model="startDate" type="date" :disabled="loading" />
            </div>

            <div class="material-strip">
              <span class="material-count">{{ documents.length }}</span>
              <div>
                <strong>份资料将参与编排</strong>
                <p v-if="documents.length">
                  {{ documents.map((doc) => doc.title).join(' · ') }}
                </p>
                <p v-else>请先在左侧添加资料</p>
              </div>
            </div>
          </div>

          <footer class="dialog-footer">
            <span class="dialog-hint">每天约 45–75 分钟 · 可随时重新规划</span>
            <button class="primary-button generate-button" type="button" :disabled="!canSubmit" @click="submit">
              <LoaderCircle v-if="loading" :size="15" class="spin" />
              <Sparkles v-else :size="15" />
              {{ loading ? '正在编排学习路径…' : '生成学习计划' }}
              <ArrowRight v-if="!loading" :size="14" />
            </button>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.plan-dialog {
  position: relative;
  display: flex;
  width: min(610px, 100%);
  max-height: min(760px, calc(100dvh - 48px));
  flex-direction: column;
  overflow: hidden;
  background:
    radial-gradient(circle at 100% 0%, rgba(206, 182, 138, 0.2), transparent 32%),
    var(--surface);
}

.dialog-close {
  position: absolute;
  top: 20px;
  right: 20px;
  z-index: 2;
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 50%;
  background: rgba(255, 253, 248, 0.55);
  color: var(--muted);
  transition: background 160ms ease, color 160ms ease;
}

.dialog-close:hover {
  background: var(--surface-bright);
  color: var(--ink);
}

.dialog-header {
  flex: 0 0 auto;
  padding: 34px 38px 24px;
  border-bottom: 1px solid var(--line);
}

.dialog-mark {
  display: grid;
  width: 38px;
  height: 38px;
  margin-bottom: 18px;
  place-items: center;
  border: 1px solid rgba(184, 71, 45, 0.18);
  border-radius: 50%;
  background: var(--accent-wash);
  color: var(--accent-deep);
}

.dialog-header h2 {
  margin-top: 8px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: clamp(26px, 4vw, 34px);
  font-weight: 500;
  letter-spacing: 0.035em;
  line-height: 1.42;
}

.dialog-header h2 em {
  color: var(--accent);
  font-style: normal;
}

.dialog-header p {
  max-width: 460px;
  margin-top: 11px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.8;
}

.dialog-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 24px 38px 26px;
}

.field-group {
  margin-bottom: 22px;
}

.field-group label {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 9px;
  color: var(--ink-soft);
  font-size: 10px;
  font-weight: 500;
  letter-spacing: 0.08em;
}

.day-options {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 7px;
}

.day-option {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 12px 13px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: rgba(255, 253, 248, 0.4);
  text-align: left;
  transition: border-color 160ms ease, background 160ms ease, transform 160ms ease;
}

.day-option:hover {
  border-color: var(--line-strong);
  background: var(--surface-bright);
  transform: translateY(-1px);
}

.day-option.selected {
  border-color: var(--ink);
  background: var(--ink);
  color: var(--surface-bright);
}

.day-option strong {
  font-family: var(--font-display);
  font-size: 21px;
  font-weight: 600;
  letter-spacing: 0.02em;
  line-height: 1.2;
}

.day-option span {
  color: var(--muted);
  font-size: 9px;
  letter-spacing: 0.03em;
}

.day-option.selected span {
  color: rgba(255, 253, 248, 0.6);
}

.date-field {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 20px;
  padding: 10px 12px 10px 14px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: rgba(255, 253, 248, 0.4);
}

.date-field label {
  margin: 0;
}

.date-field input {
  padding: 6px 8px;
  border: 0;
  border-radius: 5px;
  outline: 0;
  background: transparent;
  color: var(--ink);
  font-family: var(--font-display);
  font-size: 15px;
  font-weight: 600;
}

.date-field input:focus {
  background: rgba(32, 38, 31, 0.05);
}

.material-strip {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 14px;
  border: 1px dashed var(--line-strong);
  border-radius: 9px;
}

.material-count {
  display: grid;
  width: 30px;
  height: 30px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 50%;
  background: var(--forest-soft);
  color: var(--forest);
  font-family: var(--font-display);
  font-size: 16px;
  font-weight: 600;
}

.material-strip strong {
  display: block;
  color: var(--ink-soft);
  font-size: 10.5px;
  font-weight: 500;
}

.material-strip p {
  overflow: hidden;
  margin-top: 3px;
  color: var(--muted);
  font-size: 9.5px;
  line-height: 1.65;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dialog-footer {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  padding: 17px 38px 23px;
  border-top: 1px solid var(--line);
  background: rgba(238, 230, 215, 0.32);
}

.dialog-hint {
  color: var(--faint);
  font-size: 9px;
  letter-spacing: 0.02em;
}

.generate-button {
  flex: 0 0 auto;
}

.spin {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 620px) {
  .dialog-header,
  .dialog-body,
  .dialog-footer {
    padding-inline: 22px;
  }

  .day-options {
    grid-template-columns: repeat(2, 1fr);
  }

  .dialog-footer {
    align-items: stretch;
    flex-direction: column;
    gap: 11px;
  }

  .dialog-hint {
    text-align: center;
  }

  .generate-button {
    width: 100%;
  }

  .date-field {
    align-items: flex-start;
    flex-direction: column;
    gap: 2px;
  }
}

/* Short windows: compact the header so the options keep a usable scroll area. */
@media (max-height: 720px) {
  .dialog-header {
    padding-top: 20px;
    padding-bottom: 15px;
  }

  .dialog-mark {
    width: 30px;
    height: 30px;
    margin-bottom: 9px;
  }

  .dialog-header h2 {
    margin-top: 4px;
    font-size: clamp(22px, 3vw, 27px);
    line-height: 1.26;
  }

  .dialog-header p {
    margin-top: 7px;
    font-size: 10.5px;
    line-height: 1.65;
  }
}
</style>
