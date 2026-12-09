<script setup>
import { computed, ref, watch } from 'vue'
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  CalendarDays,
  Check,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  Clock3,
  FileText,
  Layers3,
  Lightbulb,
  LoaderCircle,
  Quote,
  RefreshCw,
  Sparkles,
  Target,
  UploadCloud,
} from 'lucide-vue-next'
import {
  compactNumber,
  fileTypeName,
  formatNumber,
  generatedLabel,
  longDate,
  monthDay,
  todayISO,
} from '../lib/format'

const props = defineProps({
  plan: { type: Object, default: null },
  documents: { type: Array, default: () => [] },
  stats: { type: Object, default: () => ({}) },
  loading: { type: Boolean, default: false },
  updatingTaskId: { type: String, default: null },
})

const emit = defineEmits([
  'open-generator',
  'toggle-task',
  'pick-files',
  'drop-files',
  'open-chat',
  'open-quiz',
])

const selectedDayIndex = ref(0)
const dragActive = ref(false)

const documentCount = computed(() => props.documents.length)

const allTasks = computed(() =>
  (props.plan?.days || []).flatMap((day) => day.tasks || []),
)
const completedTasks = computed(
  () => allTasks.value.filter((task) => task.completed).length,
)
const totalTasks = computed(() => allTasks.value.length)
const progressPercent = computed(() =>
  totalTasks.value
    ? Math.round((completedTasks.value / totalTasks.value) * 100)
    : 0,
)
const planDays = computed(() => props.plan?.days || [])
const selectedDay = computed(() => planDays.value[selectedDayIndex.value] || null)
const selectedPoints = computed(() => selectedDay.value?.knowledge_points || [])
const selectedDone = computed(
  () => (selectedDay.value?.tasks || []).filter((task) => task.completed).length,
)
const selectedTotal = computed(() => (selectedDay.value?.tasks || []).length)
const selectedPercent = computed(() =>
  selectedTotal.value
    ? Math.round((selectedDone.value / selectedTotal.value) * 100)
    : 0,
)
const totalMinutes = computed(() =>
  planDays.value.reduce((sum, day) => sum + (day.duration_minutes || 0), 0),
)
const avgMinutes = computed(() =>
  planDays.value.length ? Math.round(totalMinutes.value / planDays.value.length) : 0,
)
const planStale = computed(() => {
  if (!props.plan) return false
  const source = [...(props.plan.source_doc_ids || [])].sort()
  const current = props.documents.map((doc) => doc.id).sort()
  return source.length > 0 && source.join('|') !== current.join('|')
})
const planDateRange = computed(() => {
  if (!planDays.value.length) return ''
  return `${longDate(planDays.value[0].date)} — ${longDate(planDays.value.at(-1).date)}`
})

watch(
  () => props.plan?.id,
  () => {
    if (!props.plan) {
      selectedDayIndex.value = 0
      return
    }
    const today = todayISO()
    const todayIndex = planDays.value.findIndex((day) => day.date === today)
    if (todayIndex >= 0) {
      selectedDayIndex.value = todayIndex
      return
    }
    const nextIncomplete = planDays.value.findIndex((day) =>
      (day.tasks || []).some((task) => !task.completed),
    )
    selectedDayIndex.value = nextIncomplete >= 0 ? nextIncomplete : 0
  },
  { immediate: true },
)

function pad(value) {
  return String(value).padStart(2, '0')
}

function dayTaskStats(day) {
  const tasks = day.tasks || []
  return {
    done: tasks.filter((task) => task.completed).length,
    total: tasks.length,
    complete: tasks.length > 0 && tasks.every((task) => task.completed),
  }
}

function chooseDay(index) {
  selectedDayIndex.value = index
}

function moveDay(delta) {
  const next = Math.min(
    planDays.value.length - 1,
    Math.max(0, selectedDayIndex.value + delta),
  )
  selectedDayIndex.value = next
}

function onDragEnter(event) {
  event.preventDefault()
  dragActive.value = true
}

function onDragLeave(event) {
  const related = event.relatedTarget
  if (related && event.currentTarget.contains(related)) return
  dragActive.value = false
}

function onDrop(event) {
  event.preventDefault()
  dragActive.value = false
  const files = Array.from(event.dataTransfer?.files || [])
  if (files.length) emit('drop-files', files)
}

function toggleTask(task) {
  if (props.updatingTaskId) return
  emit('toggle-task', task)
}

function typeLabel(type) {
  return fileTypeName(type)
}
</script>

<template>
  <div class="plan-view" :class="{ 'is-dragging': dragActive }">
    <div v-if="loading" class="plan-loading">
      <div class="loading-sheet">
        <div class="skeleton loading-line wide"></div>
        <div class="skeleton loading-line medium"></div>
        <div class="skeleton loading-line short"></div>
        <div class="loading-grid">
          <div class="skeleton loading-card"></div>
          <div class="skeleton loading-card"></div>
          <div class="skeleton loading-card"></div>
        </div>
      </div>
      <span class="loading-caption">正在翻开书页…</span>
    </div>

    <div
      v-else-if="!documents.length"
      class="empty-canvas"
      @dragenter="onDragEnter"
      @dragover.prevent
      @dragleave="onDragLeave"
      @drop="onDrop"
    >
      <div class="canvas-seal" aria-hidden="true">学</div>
      <div class="canvas-copy">
        <span class="empty-kicker">YOUR STUDY DESK · 001</span>
        <h2>把资料放进来，<br /><em>让学习有迹可循。</em></h2>
        <p class="canvas-lead">
          上传课程讲义、论文或幻灯片。知页会读懂内容，替你拆出一条清晰、可执行的每日学习路径。
        </p>

        <button class="drop-panel" type="button" @click="emit('pick-files')">
          <span class="drop-panel-icon"><UploadCloud :size="23" :stroke-width="1.45" /></span>
          <span class="drop-panel-copy">
            <strong>拖入文件，或点击选择</strong>
            <small>PDF · Word · PowerPoint · TXT · Markdown，单文件不超过 50MB</small>
          </span>
          <span class="drop-panel-arrow"><ArrowUpRight :size="17" /></span>
        </button>

        <div class="feature-row">
          <div class="feature-item">
            <span>01</span>
            <div>
              <strong>自动解析</strong>
              <p>逐页提取文字，保留页码与章节</p>
            </div>
          </div>
          <div class="feature-item">
            <span>02</span>
            <div>
              <strong>每日路径</strong>
              <p>按内容体量拆成阅读与回顾任务</p>
            </div>
          </div>
          <div class="feature-item">
            <span>03</span>
            <div>
              <strong>有据问答</strong>
              <p>只基于你的资料回答，并标注出处</p>
            </div>
          </div>
        </div>
      </div>

      <div class="canvas-margin">
        <span>读书有法</span>
        <i></i>
        <span>循序而进</span>
      </div>

      <Transition name="fade">
        <div v-if="dragActive" class="canvas-drop-mask">
          <UploadCloud :size="35" :stroke-width="1.25" />
          <strong>松手，放下资料</strong>
        </div>
      </Transition>
    </div>

    <div
      v-else-if="!plan"
      class="ready-canvas"
      @dragenter="onDragEnter"
      @dragover.prevent
      @dragleave="onDragLeave"
      @drop="onDrop"
    >
      <div class="ready-copy">
        <span class="empty-kicker">SOURCES READY · {{ documents.length }}</span>
        <h2>资料已经就位，<br />接下来把它变成一条<em>可走的路</em>。</h2>
        <p>
          你已上传 {{ documents.length }} 份资料，共 {{ formatNumber(stats.chars || 0) }} 字。
          我会依据内容体量安排每日任务，并让最后一天回到整体回顾。
        </p>
        <div class="ready-actions">
          <button class="primary-button" type="button" @click="emit('open-generator')">
            <Sparkles :size="15" />
            生成我的学习计划
            <ArrowRight :size="14" />
          </button>
          <button class="secondary-button" type="button" @click="emit('pick-files')">
            <UploadCloud :size="15" />
            继续添加资料
          </button>
        </div>
        <div class="ready-stats">
          <span><BookOpen :size="13" /> {{ documents.length }} 份资料</span>
          <span><Layers3 :size="13" /> {{ compactNumber(stats.chars || 0) }} 字</span>
          <span><CalendarDays :size="13" /> 建议 7 天完成</span>
        </div>
      </div>

      <div class="paper-stack">
        <article
          v-for="(doc, index) in documents.slice(0, 3)"
          :key="doc.id"
          class="preview-sheet"
          :class="`sheet-${index}`"
        >
          <div class="sheet-topline">
            <span>{{ String(index + 1).padStart(2, '0') }}</span>
            <span>{{ typeLabel(doc.file_type) }}</span>
          </div>
          <h3>{{ doc.title }}</h3>
          <p>{{ doc.excerpt }}</p>
          <div class="sheet-rule"></div>
          <small>{{ fileTypeName(doc.file_type) }} · {{ formatNumber(doc.char_count) }} 字</small>
        </article>
        <div v-if="documents.length > 3" class="more-sheets">
          +{{ documents.length - 3 }} 份资料正在待读
        </div>
        <span class="stack-label">YOUR SOURCES</span>
      </div>

      <Transition name="fade">
        <div v-if="dragActive" class="canvas-drop-mask">
          <UploadCloud :size="35" :stroke-width="1.25" />
          <strong>松手，添加资料</strong>
        </div>
      </Transition>
    </div>

    <div v-else class="plan-scroll">
      <section class="plan-hero">
        <div class="hero-grid" aria-hidden="true"></div>
        <div class="hero-copy">
          <div class="hero-kicker">
            <span class="hero-badge">{{ generatedLabel(plan.generated_by) }}</span>
            <span>{{ planDays.length }} DAY STUDY PATH</span>
          </div>
          <h2>{{ plan.title }}</h2>
          <p>{{ plan.overview }}</p>
          <div class="hero-meta">
            <span><CalendarDays :size="13" /> {{ planDateRange }}</span>
            <span><Clock3 :size="13" /> 日均 {{ avgMinutes }} 分钟</span>
            <span><Layers3 :size="13" /> {{ documents.length }} 份资料</span>
          </div>
          <div class="hero-actions">
            <button class="hero-refresh" type="button" @click="emit('open-generator')">
              <RefreshCw :size="13" />
              重新规划
            </button>
          </div>
        </div>

        <div class="hero-progress">
          <div
            class="progress-ring"
            :style="{ '--progress': `${progressPercent * 3.6}deg` }"
          >
            <div class="progress-ring-inner">
              <strong>{{ progressPercent }}<small>%</small></strong>
              <span>已完成</span>
            </div>
          </div>
          <p>{{ completedTasks }} / {{ totalTasks }} 项任务</p>
          <span v-if="progressPercent === 100" class="finished-stamp">全部完成</span>
        </div>

        <div class="hero-verse" aria-hidden="true">
          <span>温故</span>
          <i></i>
          <span>知新</span>
        </div>
      </section>

      <Transition name="fade">
        <div v-if="planStale" class="stale-banner">
          <span><RefreshCw :size="14" /> 资料库有变化，当前计划可能没有覆盖最新资料。</span>
          <button type="button" @click="emit('open-generator')">重新规划</button>
        </div>
      </Transition>

      <section class="rail-section">
        <div class="rail-heading">
          <div>
            <span class="eyebrow">DAILY RHYTHM</span>
            <h3>每日进度</h3>
          </div>
          <span class="rail-total">{{ planDays.length }} 天 · 共 {{ totalTasks }} 项</span>
        </div>
        <div class="day-rail">
          <button
            v-for="(day, index) in planDays"
            :key="day.day_index"
            type="button"
            class="day-chip"
            :class="{
              active: index === selectedDayIndex,
              complete: dayTaskStats(day).complete,
              today: day.date === todayISO(),
            }"
            @click="chooseDay(index)"
          >
            <span class="day-index">{{ pad(day.day_index) }}</span>
            <span class="day-date">
              <strong>{{ monthDay(day.date) }}</strong>
              <small>{{ day.weekday }}{{ day.date === todayISO() ? ' · 今天' : '' }}</small>
            </span>
            <span class="day-state">
              <Check v-if="dayTaskStats(day).complete" :size="11" :stroke-width="2.4" />
              <template v-else>{{ dayTaskStats(day).done }}/{{ dayTaskStats(day).total }}</template>
            </span>
            <span class="day-active-line"></span>
          </button>
        </div>
      </section>

      <section v-if="selectedDay" class="day-layout">
        <div class="day-main">
          <header class="day-header">
            <div class="day-header-title">
              <span class="day-label">DAY {{ pad(selectedDay.day_index) }}</span>
              <h3>{{ selectedDay.title }}</h3>
              <p>{{ selectedDay.summary }}</p>
            </div>
            <div class="day-mini-progress">
              <strong>{{ selectedPercent }}%</strong>
              <span>今日完成</span>
            </div>
          </header>

          <div class="day-meta-line">
            <span><Clock3 :size="13" /> 预计 {{ selectedDay.duration_minutes }} 分钟</span>
            <span><Check :size="13" /> {{ selectedDone }}/{{ selectedTotal }} 项任务</span>
            <span>{{ longDate(selectedDay.date) }}</span>
          </div>

          <section v-if="selectedPoints.length" class="concept-block">
            <div class="block-heading concept-heading">
              <span><Lightbulb :size="15" /></span>
              <div>
                <span class="eyebrow">CORE CONCEPTS</span>
                <h4>今天真正要掌握的知识点</h4>
              </div>
              <em>{{ selectedPoints.length }} 个</em>
            </div>
            <ol class="concept-list">
              <li v-for="(point, index) in selectedPoints" :key="`${point.concept}-${index}`">
                <span class="concept-number">{{ pad(index + 1) }}</span>
                <div class="concept-copy">
                  <div class="concept-title-row">
                    <strong>{{ point.concept }}</strong>
                    <span v-if="point.location" class="concept-location">{{ point.location }}</span>
                  </div>
                  <p v-if="point.explanation">{{ point.explanation }}</p>
                </div>
              </li>
            </ol>
          </section>

          <section v-else class="concept-block concept-empty">
            <div class="block-heading concept-heading">
              <span><Lightbulb :size="15" /></span>
              <div>
                <span class="eyebrow">CORE CONCEPTS</span>
                <h4>今天真正要掌握的知识点</h4>
              </div>
            </div>
            <p class="concept-empty-copy">
              这份计划生成于旧版本，还没有拆出当天的核心知识点。重新规划一次，每天会列出具体概念、解释与原文位置。
            </p>
            <button class="concept-empty-action" type="button" @click="emit('open-generator')">
              <RefreshCw :size="12" />
              按知识点重新规划
            </button>
          </section>

          <section class="content-block">
            <div class="block-heading">
              <span><Target :size="15" /></span>
              <div>
                <span class="eyebrow">OBJECTIVES</span>
                <h4>今天要抵达哪里</h4>
              </div>
            </div>
            <ol class="objective-list">
              <li v-for="(objective, index) in selectedDay.objectives" :key="objective">
                <span>{{ pad(index + 1) }}</span>
                <p>{{ objective }}</p>
              </li>
            </ol>
          </section>

          <section class="content-block task-block">
            <div class="block-heading">
              <span><Check :size="15" /></span>
              <div>
                <span class="eyebrow">TASKS</span>
                <h4>按顺序完成</h4>
              </div>
              <em>{{ selectedDone }}/{{ selectedTotal }}</em>
            </div>

            <div class="task-list">
              <button
                v-for="(task, index) in selectedDay.tasks"
                :key="task.id"
                type="button"
                class="task-row"
                :class="{ done: task.completed, updating: updatingTaskId === task.id }"
                :aria-pressed="task.completed"
                @click="toggleTask(task)"
              >
                <span class="task-checkbox">
                  <LoaderCircle
                    v-if="updatingTaskId === task.id"
                    :size="13"
                    class="spin"
                  />
                  <Check v-else :size="13" :stroke-width="2.5" />
                </span>
                <span class="task-number">{{ pad(index + 1) }}</span>
                <span class="task-copy">
                  <span class="task-title-row">
                    <strong>{{ task.title }}</strong>
                    <em>{{ task.minutes }} 分钟</em>
                  </span>
                  <span v-if="task.detail" class="task-detail">{{ task.detail }}</span>
                </span>
              </button>
            </div>
          </section>

          <section v-if="selectedDay.key_points?.length" class="key-points">
            <div class="quote-mark"><Quote :size="24" :stroke-width="1.2" /></div>
            <div>
              <span class="eyebrow">SOURCE LINES</span>
              <h4>回到原文核对</h4>
              <ul>
                <li v-for="point in selectedDay.key_points" :key="point">{{ point }}</li>
              </ul>
            </div>
          </section>

          <div class="day-pager">
            <button
              type="button"
              :disabled="selectedDayIndex === 0"
              @click="moveDay(-1)"
            >
              <ChevronLeft :size="15" />
              上一天
            </button>
            <span>{{ pad(selectedDayIndex + 1) }} / {{ pad(planDays.length) }}</span>
            <button
              type="button"
              :disabled="selectedDayIndex === planDays.length - 1"
              @click="moveDay(1)"
            >
              下一天
              <ChevronRight :size="15" />
            </button>
          </div>
        </div>

        <aside class="day-aside">
          <div class="aside-card source-card">
            <div class="aside-card-heading">
              <span class="eyebrow">READING DESK</span>
              <h4>本日资料</h4>
            </div>
            <div class="ref-list">
              <div
                v-for="ref in selectedDay.source_refs"
                :key="`${ref.document_id}-${ref.location}`"
                class="ref-item"
              >
                <span class="ref-icon"><FileText :size="14" /></span>
                <div>
                  <strong>{{ ref.title }}</strong>
                  <small>{{ ref.location }}</small>
                </div>
              </div>
            </div>
            <button class="ask-link" type="button" @click="emit('open-chat')">
              带着疑问去问答
              <ArrowUpRight :size="14" />
            </button>
          </div>

          <div class="aside-card note-card">
            <span class="note-pin" aria-hidden="true"></span>
            <span class="eyebrow">A SMALL REMINDER</span>
            <p>
              先合上资料，用自己的话讲一遍。讲不清的地方，才是明天真正要学的地方。
            </p>
            <div class="note-sign">知页 · 学习手记</div>
          </div>

          <div class="aside-card rhythm-card">
            <div class="rhythm-head">
              <span>PATIENCE</span>
              <strong>{{ pad(selectedDay.day_index) }}</strong>
            </div>
            <p>不追求一次读懂。今天读完、写完、问一个问题，就已经在向前。</p>
          </div>
        </aside>
      </section>

      <section class="quiz-entry">
        <div class="quiz-entry-copy">
          <span class="eyebrow">DAILY SELF CHECK</span>
          <h3>今天学的内容，用一套自测题检验一下。</h3>
          <p>
            每一天都有对应的自测题，围绕当天的学习目标出题。完成的测试会记录最高分，还没测过的日子会标记为待测试。
          </p>
        </div>
        <button class="primary-button quiz-entry-button" type="button" @click="emit('open-quiz')">
          <ClipboardCheck :size="15" />
          去自测
          <ArrowRight :size="14" />
        </button>
      </section>
    </div>
  </div>
</template>

<style scoped>
.plan-view {
  position: relative;
  min-height: 0;
  flex: 1;
  overflow: auto;
  background:
    radial-gradient(circle at 86% 8%, rgba(255, 252, 243, 0.8), transparent 27%),
    linear-gradient(180deg, rgba(250, 247, 239, 0.22), transparent 30%);
}

.plan-loading {
  display: flex;
  height: 100%;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 20px;
  padding: 40px;
}

.loading-sheet {
  width: min(680px, 100%);
  padding: 40px;
  border: 1px solid var(--line);
  border-radius: 18px;
  background: var(--surface);
}

.loading-line {
  height: 12px;
  margin-bottom: 12px;
  border-radius: 4px;
}

.loading-line.wide {
  width: 55%;
  height: 26px;
}

.loading-line.medium {
  width: 78%;
}

.loading-line.short {
  width: 36%;
  margin-bottom: 30px;
}

.loading-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
}

.loading-card {
  height: 115px;
  border-radius: 10px;
}

.loading-caption {
  color: var(--muted);
  font-family: var(--font-serif);
  font-size: 12px;
  letter-spacing: 0.08em;
}

.empty-canvas,
.ready-canvas {
  position: relative;
  display: flex;
  min-height: 100%;
  align-items: center;
  justify-content: center;
  gap: clamp(30px, 7vw, 100px);
  padding: 60px clamp(24px, 5vw, 78px) 74px;
  overflow: hidden;
}

.empty-canvas::before {
  position: absolute;
  top: 9%;
  right: 9%;
  width: min(360px, 30vw);
  height: min(360px, 30vw);
  border: 1px solid rgba(65, 71, 58, 0.07);
  border-radius: 50%;
  content: '';
}

.empty-canvas::after {
  position: absolute;
  top: 15%;
  right: 15%;
  width: min(240px, 20vw);
  height: min(240px, 20vw);
  border: 1px solid rgba(184, 71, 45, 0.08);
  border-radius: 50%;
  content: '';
}

.canvas-copy {
  position: relative;
  z-index: 2;
  width: min(620px, 100%);
  animation: rise-in 600ms cubic-bezier(0.22, 1, 0.36, 1) both;
}

.empty-kicker {
  display: block;
  margin-bottom: 20px;
  color: var(--accent);
  font-family: var(--font-display);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.21em;
}

.canvas-copy h2,
.ready-copy h2 {
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: clamp(34px, 4.8vw, 58px);
  font-weight: 500;
  letter-spacing: 0.025em;
  line-height: 1.42;
}

.canvas-copy h2 em,
.ready-copy h2 em {
  position: relative;
  color: var(--accent);
  font-style: normal;
}

.canvas-copy h2 em::after,
.ready-copy h2 em::after {
  position: absolute;
  right: 0;
  bottom: 2px;
  left: 0;
  height: 6px;
  background: rgba(184, 71, 45, 0.12);
  content: '';
}

.canvas-lead {
  max-width: 520px;
  margin-top: 20px;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.95;
}

.drop-panel {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 15px;
  margin-top: 33px;
  padding: 18px 19px;
  border: 1px dashed rgba(63, 67, 54, 0.26);
  border-radius: 12px;
  background: rgba(255, 253, 247, 0.44);
  text-align: left;
  transition: border-color 180ms ease, background 180ms ease, transform 180ms ease,
    box-shadow 180ms ease;
}

.drop-panel:hover {
  border-color: rgba(184, 71, 45, 0.46);
  background: rgba(255, 253, 248, 0.82);
  box-shadow: var(--shadow-sm);
  transform: translateY(-2px);
}

.drop-panel-icon {
  display: grid;
  width: 48px;
  height: 48px;
  flex: 0 0 auto;
  place-items: center;
  border: 1px solid rgba(184, 71, 45, 0.15);
  border-radius: 50%;
  background: var(--accent-wash);
  color: var(--accent-deep);
}

.drop-panel-copy {
  min-width: 0;
  flex: 1;
}

.drop-panel-copy strong {
  display: block;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 14px;
  font-weight: 500;
}

.drop-panel-copy small {
  display: block;
  margin-top: 4px;
  color: var(--muted);
  font-size: 9.5px;
  letter-spacing: 0.02em;
}

.drop-panel-arrow {
  color: var(--muted);
}

.feature-row {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 18px;
  margin-top: 37px;
  padding-top: 24px;
  border-top: 1px solid var(--line);
}

.feature-item {
  display: flex;
  gap: 10px;
}

.feature-item > span {
  padding-top: 2px;
  color: var(--accent);
  font-family: var(--font-display);
  font-size: 11px;
  font-weight: 600;
}

.feature-item strong {
  display: block;
  color: var(--ink-soft);
  font-size: 10.5px;
  font-weight: 500;
}

.feature-item p {
  margin-top: 4px;
  color: var(--muted);
  font-size: 9px;
  line-height: 1.7;
}

.canvas-seal {
  position: absolute;
  top: 6%;
  right: 3%;
  color: rgba(76, 74, 58, 0.035);
  font-family: var(--font-serif);
  font-size: clamp(220px, 30vw, 450px);
  font-weight: 700;
  line-height: 1;
  pointer-events: none;
  user-select: none;
}

.canvas-margin {
  position: absolute;
  right: 24px;
  bottom: 30px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  color: var(--faint);
  font-family: var(--font-serif);
  font-size: 9px;
  letter-spacing: 0.26em;
  writing-mode: vertical-rl;
}

.canvas-margin i {
  width: 1px;
  height: 45px;
  background: var(--line-strong);
}

.ready-canvas {
  align-items: center;
  gap: clamp(30px, 8vw, 110px);
}

.ready-copy {
  position: relative;
  z-index: 2;
  width: min(560px, 100%);
  animation: rise-in 600ms cubic-bezier(0.22, 1, 0.36, 1) both;
}

.ready-copy h2 {
  font-size: clamp(30px, 4vw, 48px);
}

.ready-copy > p {
  max-width: 500px;
  margin-top: 20px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.9;
}

.ready-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 28px;
}

.ready-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  margin-top: 28px;
  padding-top: 19px;
  border-top: 1px solid var(--line);
}

.ready-stats span {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--muted);
  font-size: 9.5px;
}

.paper-stack {
  position: relative;
  width: min(350px, 40vw);
  height: 430px;
  flex: 0 0 auto;
}

.preview-sheet {
  position: absolute;
  top: 0;
  right: 0;
  left: 0;
  min-height: 280px;
  padding: 23px 24px;
  border: 1px solid rgba(70, 65, 49, 0.14);
  border-radius: 4px;
  background:
    repeating-linear-gradient(
      180deg,
      transparent,
      transparent 27px,
      rgba(62, 66, 52, 0.055) 27px,
      rgba(62, 66, 52, 0.055) 28px
    ),
    #fbf7ed;
  box-shadow: 0 18px 45px rgba(60, 50, 33, 0.1);
  transform-origin: 50% 100%;
  transition: transform 260ms ease;
}

.preview-sheet.sheet-0 {
  z-index: 3;
  transform: rotate(-2.8deg) translate(-7px, 10px);
}

.preview-sheet.sheet-1 {
  z-index: 2;
  transform: rotate(3.5deg) translate(22px, 82px) scale(0.96);
  opacity: 0.88;
}

.preview-sheet.sheet-2 {
  z-index: 1;
  transform: rotate(-0.4deg) translate(1px, 152px) scale(0.92);
  opacity: 0.7;
}

.paper-stack:hover .preview-sheet.sheet-0 {
  transform: rotate(-4deg) translate(-12px, 2px);
}

.sheet-topline {
  display: flex;
  justify-content: space-between;
  padding-bottom: 12px;
  border-bottom: 1px solid rgba(68, 64, 49, 0.12);
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.12em;
}

.preview-sheet h3 {
  display: -webkit-box;
  overflow: hidden;
  margin-top: 22px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 20px;
  font-weight: 600;
  letter-spacing: 0.04em;
  line-height: 1.55;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.preview-sheet p {
  display: -webkit-box;
  overflow: hidden;
  margin-top: 15px;
  color: var(--ink-soft);
  font-size: 9.5px;
  line-height: 1.9;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 5;
}

.sheet-rule {
  width: 36px;
  height: 2px;
  margin-top: 18px;
  background: var(--accent);
}

.preview-sheet small {
  display: block;
  margin-top: 12px;
  color: var(--faint);
  font-size: 8.5px;
  letter-spacing: 0.04em;
}

.more-sheets {
  position: absolute;
  right: 0;
  bottom: 8px;
  left: 0;
  color: var(--muted);
  font-size: 9px;
  letter-spacing: 0.04em;
  text-align: center;
}

.stack-label {
  position: absolute;
  top: -22px;
  right: 0;
  color: var(--faint);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.18em;
}

.canvas-drop-mask {
  position: absolute;
  inset: 18px;
  z-index: 10;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  border: 1.5px dashed rgba(184, 71, 45, 0.45);
  border-radius: 18px;
  background: rgba(245, 239, 228, 0.93);
  color: var(--accent-deep);
  backdrop-filter: blur(5px);
}

.canvas-drop-mask strong {
  font-family: var(--font-serif);
  font-size: 19px;
  font-weight: 600;
}

.plan-scroll {
  width: 100%;
  padding: 30px clamp(20px, 3.6vw, 48px) 58px;
}

.plan-hero {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 36px;
  overflow: hidden;
  padding: 38px 42px 34px;
  border: 1px solid rgba(63, 60, 46, 0.16);
  border-radius: 18px;
  background:
    linear-gradient(135deg, rgba(255, 253, 247, 0.88), rgba(243, 235, 220, 0.88)),
    var(--surface);
  box-shadow: var(--shadow-sm);
  animation: rise-in 560ms cubic-bezier(0.22, 1, 0.36, 1) both;
}

.hero-grid {
  position: absolute;
  inset: 0;
  opacity: 0.34;
  background-image:
    linear-gradient(rgba(71, 69, 53, 0.055) 1px, transparent 1px),
    linear-gradient(90deg, rgba(71, 69, 53, 0.055) 1px, transparent 1px);
  background-size: 28px 28px;
  mask-image: linear-gradient(90deg, transparent, black 40%, black);
  pointer-events: none;
}

.hero-copy {
  position: relative;
  z-index: 2;
}

.hero-kicker {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 15px;
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.17em;
}

.hero-badge {
  padding: 3px 8px;
  border: 1px solid rgba(184, 71, 45, 0.2);
  border-radius: 999px;
  background: rgba(248, 232, 224, 0.65);
  color: var(--accent-deep);
  font-family: var(--font-sans);
  font-size: 8px;
  font-weight: 500;
  letter-spacing: 0.06em;
}

.hero-copy h2 {
  max-width: 750px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: clamp(25px, 3vw, 37px);
  font-weight: 600;
  letter-spacing: 0.035em;
  line-height: 1.42;
}

.hero-copy > p {
  max-width: 700px;
  margin-top: 13px;
  color: var(--ink-soft);
  font-size: 11.5px;
  line-height: 1.9;
}

.hero-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin-top: 22px;
}

.hero-meta span {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 9px;
  letter-spacing: 0.02em;
}

.hero-actions {
  margin-top: 24px;
}

.hero-refresh {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 0;
  border-bottom: 1px solid var(--line-strong);
  background: transparent;
  color: var(--ink-soft);
  font-size: 9.5px;
  transition: color 160ms ease, border-color 160ms ease;
}

.hero-refresh:hover {
  border-color: var(--accent);
  color: var(--accent-deep);
}

.hero-progress {
  position: relative;
  z-index: 2;
  display: flex;
  min-width: 150px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 11px;
  padding: 8px 2px;
}

.progress-ring {
  display: grid;
  width: 122px;
  height: 122px;
  place-items: center;
  border-radius: 50%;
  background: conic-gradient(
    var(--accent) var(--progress),
    rgba(74, 77, 61, 0.1) 0
  );
  transform: rotate(-90deg);
}

.progress-ring-inner {
  display: flex;
  width: 103px;
  height: 103px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  border: 1px solid rgba(62, 61, 47, 0.1);
  border-radius: 50%;
  background: #f7f2e7;
  transform: rotate(90deg);
}

.progress-ring-inner strong {
  color: var(--ink);
  font-family: var(--font-display);
  font-size: 37px;
  font-weight: 600;
  letter-spacing: -0.02em;
  line-height: 1;
}

.progress-ring-inner strong small {
  font-size: 16px;
}

.progress-ring-inner span {
  margin-top: 3px;
  color: var(--muted);
  font-size: 8px;
  letter-spacing: 0.1em;
}

.hero-progress > p {
  color: var(--muted);
  font-size: 8.5px;
  letter-spacing: 0.03em;
}

.finished-stamp {
  padding: 3px 8px;
  border: 1px solid rgba(184, 71, 45, 0.38);
  border-radius: 3px;
  color: var(--accent);
  font-family: var(--font-serif);
  font-size: 9px;
  letter-spacing: 0.12em;
  transform: rotate(-5deg);
}

.hero-verse {
  position: absolute;
  top: 28px;
  right: 21px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 7px;
  color: rgba(75, 75, 59, 0.13);
  font-family: var(--font-serif);
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.22em;
  writing-mode: vertical-rl;
  pointer-events: none;
}

.hero-verse i {
  width: 1px;
  height: 22px;
  background: currentColor;
}

.stale-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 13px;
  padding: 10px 15px;
  border: 1px solid rgba(177, 133, 63, 0.23);
  border-radius: 8px;
  background: rgba(243, 233, 210, 0.7);
  color: #745b31;
  font-size: 9.5px;
}

.stale-banner span {
  display: flex;
  align-items: center;
  gap: 7px;
}

.stale-banner button {
  flex: 0 0 auto;
  padding: 4px 2px;
  border-bottom: 1px solid currentColor;
  background: transparent;
  color: inherit;
  font-size: 9px;
}

.rail-section {
  margin-top: 31px;
  animation: rise-in 560ms 90ms cubic-bezier(0.22, 1, 0.36, 1) both;
}

.rail-heading {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 14px;
}

.rail-heading h3 {
  margin-top: 3px;
  font-family: var(--font-serif);
  font-size: 17px;
  font-weight: 600;
  letter-spacing: 0.07em;
}

.rail-total {
  color: var(--faint);
  font-family: var(--font-display);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.08em;
}

.day-rail {
  display: flex;
  gap: 7px;
  padding-bottom: 5px;
  overflow-x: auto;
  scrollbar-width: thin;
}

.day-chip {
  position: relative;
  display: flex;
  min-width: 119px;
  flex: 1;
  align-items: center;
  gap: 9px;
  padding: 13px 12px 14px;
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: rgba(255, 253, 248, 0.48);
  text-align: left;
  transition: border-color 160ms ease, background 160ms ease, transform 160ms ease;
}

.day-chip:hover {
  border-color: var(--line-strong);
  background: rgba(255, 253, 248, 0.8);
  transform: translateY(-1px);
}

.day-chip.active {
  border-color: var(--ink);
  background: var(--surface-bright);
  box-shadow: 0 5px 18px rgba(50, 46, 33, 0.07);
}

.day-chip.complete {
  background: rgba(234, 240, 230, 0.52);
}

.day-index {
  color: var(--accent);
  font-family: var(--font-display);
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.03em;
}

.day-date {
  min-width: 0;
  flex: 1;
}

.day-date strong {
  display: block;
  color: var(--ink);
  font-family: var(--font-display);
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.045em;
  line-height: 1.25;
}

.day-date small {
  display: block;
  overflow: hidden;
  margin-top: 2px;
  color: var(--muted);
  font-size: 8px;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.day-state {
  display: grid;
  min-width: 24px;
  height: 20px;
  place-items: center;
  padding: 0 4px;
  border-radius: 999px;
  background: rgba(49, 57, 46, 0.06);
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
}

.day-chip.complete .day-state {
  background: var(--forest);
  color: var(--surface-bright);
}

.day-chip.today .day-date small {
  color: var(--accent);
}

.day-active-line {
  position: absolute;
  right: 12px;
  bottom: 0;
  left: 12px;
  height: 2px;
  background: transparent;
}

.day-chip.active .day-active-line {
  background: var(--accent);
}

.day-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 270px;
  gap: clamp(24px, 3.5vw, 49px);
  margin-top: 25px;
  animation: rise-in 560ms 160ms cubic-bezier(0.22, 1, 0.36, 1) both;
}

.day-main {
  min-width: 0;
  padding: 30px 34px 22px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: rgba(255, 253, 248, 0.66);
  box-shadow: 0 2px 12px rgba(55, 48, 34, 0.025);
}

.day-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
  padding-bottom: 22px;
  border-bottom: 1px solid var(--line);
}

.day-header-title {
  min-width: 0;
}

.day-label {
  color: var(--accent);
  font-family: var(--font-display);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.18em;
}

.day-header-title h3 {
  margin-top: 7px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: clamp(21px, 2.2vw, 28px);
  font-weight: 600;
  letter-spacing: 0.035em;
  line-height: 1.45;
}

.day-header-title p {
  max-width: 680px;
  margin-top: 9px;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.85;
}

.day-mini-progress {
  display: flex;
  min-width: 68px;
  flex-direction: column;
  align-items: flex-end;
  gap: 1px;
  padding-top: 4px;
}

.day-mini-progress strong {
  color: var(--accent);
  font-family: var(--font-display);
  font-size: 25px;
  font-weight: 600;
  line-height: 1;
}

.day-mini-progress span {
  color: var(--faint);
  font-size: 8px;
  letter-spacing: 0.06em;
}

.day-meta-line {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  padding: 13px 0;
  border-bottom: 1px solid var(--line);
}

.day-meta-line span {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 8.5px;
}

.concept-block {
  margin-top: 24px;
  padding: 21px 23px 18px;
  border: 1px solid rgba(184, 71, 45, 0.18);
  border-radius: 11px;
  background:
    radial-gradient(circle at 100% 0, rgba(184, 71, 45, 0.07), transparent 40%),
    linear-gradient(135deg, rgba(255, 252, 244, 0.9), rgba(247, 239, 224, 0.62));
  box-shadow: inset 3px 0 0 rgba(184, 71, 45, 0.34);
}

.concept-heading > span {
  border-color: rgba(184, 71, 45, 0.24);
  background: rgba(184, 71, 45, 0.08);
}

.concept-heading > em {
  padding: 2px 7px;
  border: 1px solid rgba(184, 71, 45, 0.16);
  border-radius: 999px;
  color: var(--accent-deep);
  font-family: var(--font-sans);
  font-size: 8.5px;
  font-weight: 500;
  letter-spacing: 0.03em;
}

.concept-list {
  margin-top: 12px;
}

.concept-list li {
  display: flex;
  gap: 13px;
  padding: 13px 0;
  border-top: 1px dashed rgba(184, 71, 45, 0.15);
}

.concept-list li:first-child {
  padding-top: 5px;
  border-top: 0;
}

.concept-number {
  flex: 0 0 auto;
  padding-top: 1px;
  color: var(--accent);
  font-family: var(--font-display);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.05em;
}

.concept-copy {
  min-width: 0;
  flex: 1;
}

.concept-title-row {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 7px 10px;
}

.concept-title-row strong {
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 13.5px;
  font-weight: 600;
  letter-spacing: 0.035em;
  line-height: 1.55;
}

.concept-location {
  flex: 0 0 auto;
  padding: 1px 6px;
  border: 1px solid rgba(74, 77, 61, 0.14);
  border-radius: 3px;
  background: rgba(255, 253, 248, 0.6);
  color: var(--muted);
  font-size: 8px;
  letter-spacing: 0.02em;
  white-space: nowrap;
}

.concept-copy p {
  margin-top: 4px;
  color: var(--ink-soft);
  font-size: 10px;
  line-height: 1.85;
}

.concept-empty-copy {
  margin-top: 13px;
  color: var(--muted);
  font-size: 10px;
  line-height: 1.85;
}

.concept-empty-action {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-top: 12px;
  padding: 5px 0;
  border-bottom: 1px solid var(--line-strong);
  background: transparent;
  color: var(--accent-deep);
  font-size: 9.5px;
  transition: color 160ms ease, border-color 160ms ease;
}

.concept-empty-action:hover {
  border-color: var(--accent);
  color: var(--accent);
}

.content-block {
  padding-top: 25px;
}

.block-heading {
  display: flex;
  align-items: center;
  gap: 11px;
}

.block-heading > span {
  display: grid;
  width: 30px;
  height: 30px;
  flex: 0 0 auto;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 50%;
  color: var(--accent);
}

.block-heading h4 {
  margin-top: 2px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.045em;
}

.block-heading > em {
  margin-left: auto;
  color: var(--faint);
  font-family: var(--font-display);
  font-size: 12px;
  font-style: normal;
  font-weight: 600;
}

.objective-list {
  display: grid;
  gap: 9px;
  margin-top: 16px;
}

.objective-list li {
  display: flex;
  gap: 12px;
  padding: 9px 0;
  border-bottom: 1px dashed var(--line);
}

.objective-list li > span {
  flex: 0 0 auto;
  padding-top: 1px;
  color: var(--gold);
  font-family: var(--font-display);
  font-size: 11px;
  font-weight: 600;
}

.objective-list p {
  color: var(--ink-soft);
  font-size: 10.5px;
  line-height: 1.8;
}

.task-block {
  padding-top: 29px;
}

.task-list {
  display: grid;
  gap: 7px;
  margin-top: 15px;
}

.task-row {
  display: flex;
  width: 100%;
  align-items: flex-start;
  gap: 11px;
  padding: 13px 14px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: rgba(251, 248, 240, 0.54);
  text-align: left;
  transition: border-color 160ms ease, background 160ms ease, transform 160ms ease;
}

.task-row:hover {
  border-color: var(--line-strong);
  background: var(--surface-bright);
  transform: translateX(2px);
}

.task-row.done {
  background: rgba(234, 239, 229, 0.44);
}

.task-checkbox {
  display: grid;
  width: 19px;
  height: 19px;
  flex: 0 0 auto;
  margin-top: 1px;
  place-items: center;
  border: 1px solid var(--line-strong);
  border-radius: 50%;
  background: transparent;
  color: transparent;
  transition: background 160ms ease, border-color 160ms ease, color 160ms ease;
}

.task-row.done .task-checkbox {
  border-color: var(--forest);
  background: var(--forest);
  color: var(--surface-bright);
}

.task-row.updating .task-checkbox {
  color: var(--accent);
}

.task-number {
  padding-top: 2px;
  color: var(--faint);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 600;
}

.task-copy {
  min-width: 0;
  flex: 1;
}

.task-title-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}

.task-title-row strong {
  color: var(--ink);
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.6;
  transition: color 160ms ease;
}

.task-row.done .task-title-row strong {
  color: var(--muted);
  text-decoration: line-through;
  text-decoration-color: rgba(77, 85, 74, 0.3);
}

.task-title-row em {
  flex: 0 0 auto;
  color: var(--faint);
  font-family: var(--font-display);
  font-size: 10px;
  font-style: normal;
  font-weight: 600;
}

.task-detail {
  display: block;
  margin-top: 3px;
  color: var(--muted);
  font-size: 9.5px;
  line-height: 1.7;
}

.key-points {
  display: flex;
  gap: 15px;
  margin-top: 26px;
  padding: 20px 22px;
  border: 1px solid rgba(169, 132, 76, 0.2);
  border-radius: 9px;
  background:
    linear-gradient(135deg, rgba(245, 236, 217, 0.62), rgba(250, 245, 233, 0.5));
}

.quote-mark {
  color: var(--gold);
  opacity: 0.75;
}

.key-points h4 {
  margin-top: 3px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 13px;
  font-weight: 600;
}

.key-points ul {
  display: grid;
  gap: 8px;
  margin-top: 11px;
}

.key-points li {
  position: relative;
  padding-left: 13px;
  color: var(--ink-soft);
  font-size: 10px;
  line-height: 1.8;
}

.key-points li::before {
  position: absolute;
  top: 9px;
  left: 0;
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: var(--gold);
  content: '';
}

.day-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 26px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
}

.day-pager button {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 5px 2px;
  background: transparent;
  color: var(--ink-soft);
  font-size: 9.5px;
}

.day-pager button:hover:not(:disabled) {
  color: var(--accent);
}

.day-pager button:disabled {
  color: var(--faint);
  opacity: 0.45;
}

.day-pager > span {
  color: var(--faint);
  font-family: var(--font-display);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.07em;
}

.day-aside {
  display: flex;
  flex-direction: column;
  gap: 13px;
}

.aside-card {
  border: 1px solid var(--line);
  border-radius: 11px;
  background: rgba(255, 253, 248, 0.48);
}

.source-card {
  padding: 19px;
}

.aside-card-heading h4 {
  margin-top: 3px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 14px;
  font-weight: 600;
}

.ref-list {
  display: grid;
  gap: 10px;
  margin-top: 15px;
}

.ref-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding-bottom: 10px;
  border-bottom: 1px dashed var(--line);
}

.ref-item:last-child {
  padding-bottom: 0;
  border-bottom: 0;
}

.ref-icon {
  display: grid;
  width: 25px;
  height: 25px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 4px;
  background: var(--paper-deep);
  color: var(--ink-soft);
}

.ref-item div {
  min-width: 0;
}

.ref-item strong {
  display: block;
  overflow: hidden;
  color: var(--ink-soft);
  font-size: 9.5px;
  font-weight: 500;
  line-height: 1.55;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ref-item small {
  display: block;
  margin-top: 1px;
  color: var(--faint);
  font-size: 8px;
  line-height: 1.5;
}

.ask-link {
  display: flex;
  width: 100%;
  align-items: center;
  justify-content: space-between;
  margin-top: 15px;
  padding-top: 13px;
  border-top: 1px solid var(--line);
  background: transparent;
  color: var(--accent-deep);
  font-size: 9.5px;
}

.ask-link:hover {
  color: var(--accent);
}

.note-card {
  position: relative;
  padding: 23px 21px 18px;
  border: 0;
  border-radius: 3px;
  background: #f5ebd7;
  box-shadow: 0 8px 18px rgba(53, 46, 31, 0.07);
  transform: rotate(0.6deg);
}

.note-card::before {
  position: absolute;
  inset: 5px;
  border: 1px solid rgba(125, 102, 65, 0.12);
  content: '';
  pointer-events: none;
}

.note-pin {
  position: absolute;
  top: -5px;
  left: 50%;
  width: 50px;
  height: 17px;
  background: rgba(194, 167, 113, 0.32);
  transform: translateX(-50%) rotate(-2deg);
  backdrop-filter: blur(1px);
}

.note-card p {
  margin-top: 12px;
  color: #5c4e36;
  font-family: var(--font-serif);
  font-size: 11px;
  letter-spacing: 0.015em;
  line-height: 2;
}

.note-sign {
  margin-top: 13px;
  color: rgba(92, 78, 54, 0.55);
  font-family: var(--font-serif);
  font-size: 8px;
  letter-spacing: 0.12em;
  text-align: right;
}

.rhythm-card {
  padding: 16px 18px;
  background: rgba(233, 239, 230, 0.54);
}

.rhythm-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
}

.rhythm-head span {
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 8px;
  font-weight: 600;
  letter-spacing: 0.18em;
}

.rhythm-head strong {
  color: var(--forest);
  font-family: var(--font-serif);
  font-size: 18px;
  font-weight: 500;
}

.rhythm-card p {
  margin-top: 6px;
  color: #586553;
  font-size: 9px;
  line-height: 1.8;
}

.quiz-entry {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 28px;
  margin-top: 34px;
  padding: 26px 32px;
  border: 1px solid rgba(184, 71, 45, 0.2);
  border-radius: 14px;
  background:
    radial-gradient(circle at 92% 0%, rgba(184, 71, 45, 0.09), transparent 42%),
    linear-gradient(135deg, rgba(255, 252, 244, 0.9), rgba(246, 238, 223, 0.7));
  box-shadow: var(--shadow-sm);
}

.quiz-entry-copy h3 {
  margin-top: 5px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: clamp(18px, 2vw, 23px);
  font-weight: 600;
  line-height: 1.45;
}

.quiz-entry-copy p {
  max-width: 640px;
  margin-top: 8px;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.85;
}

.quiz-entry-button {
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

@media (max-width: 1100px) {
  .day-layout {
    grid-template-columns: minmax(0, 1fr) 245px;
    gap: 22px;
  }

  .day-main {
    padding: 25px 25px 20px;
  }
}

@media (max-width: 930px) {
  .empty-canvas,
  .ready-canvas {
    align-items: flex-start;
    flex-direction: column;
    justify-content: flex-start;
    gap: 55px;
    padding-top: 55px;
  }

  .paper-stack {
    width: min(350px, 80vw);
    height: 390px;
    align-self: center;
  }

  .canvas-margin {
    display: none;
  }

  .day-layout {
    grid-template-columns: 1fr;
  }

  .day-aside {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .rhythm-card {
    display: none;
  }
}

@media (max-width: 680px) {
  .plan-scroll {
    padding: 16px 14px 44px;
  }

  .plan-hero {
    grid-template-columns: 1fr;
    gap: 22px;
    padding: 27px 23px 24px;
  }

  .hero-progress {
    align-items: flex-start;
    flex-direction: row;
    justify-content: flex-start;
    gap: 14px;
    padding: 0;
  }

  .progress-ring {
    width: 82px;
    height: 82px;
  }

  .progress-ring-inner {
    width: 68px;
    height: 68px;
  }

  .progress-ring-inner strong {
    font-size: 27px;
  }

  .hero-progress > p {
    max-width: 90px;
    line-height: 1.6;
  }

  .hero-verse {
    display: none;
  }

  .hero-meta {
    gap: 10px;
  }

  .hero-copy > p {
    font-size: 10.5px;
  }

  .stale-banner {
    align-items: flex-start;
    flex-direction: column;
    gap: 6px;
  }

  .rail-heading {
    align-items: flex-start;
    flex-direction: column;
    gap: 3px;
  }

  .day-chip {
    min-width: 108px;
    padding: 11px 10px 12px;
  }

  .day-main {
    padding: 22px 18px 18px;
  }

  .day-header {
    gap: 12px;
  }

  .day-header-title h3 {
    font-size: 20px;
  }

  .day-mini-progress {
    min-width: 50px;
  }

  .day-aside {
    grid-template-columns: 1fr;
  }

  .day-meta-line {
    gap: 9px;
  }

  .feature-row {
    grid-template-columns: 1fr;
    gap: 12px;
  }

  .feature-item {
    align-items: center;
  }

  .feature-item p {
    margin-top: 1px;
  }

  .empty-canvas,
  .ready-canvas {
    padding: 40px 18px 50px;
  }

  .canvas-copy h2,
  .ready-copy h2 {
    font-size: 32px;
  }

  .drop-panel {
    gap: 11px;
    padding: 13px;
  }

  .drop-panel-icon {
    width: 40px;
    height: 40px;
  }

  .drop-panel-copy small {
    line-height: 1.6;
  }

  .ready-actions {
    align-items: stretch;
    flex-direction: column;
  }

  .ready-actions .primary-button,
  .ready-actions .secondary-button {
    width: 100%;
  }

  .ready-stats {
    gap: 10px;
  }

  .task-row {
    gap: 8px;
    padding: 11px 10px;
  }

  .task-number {
    display: none;
  }

  .key-points {
    padding: 17px;
  }

  .concept-block {
    padding: 17px 16px 14px;
  }

  .concept-list li {
    gap: 9px;
  }

  .concept-title-row strong {
    font-size: 12.5px;
  }

  .day-pager {
    margin-top: 20px;
  }

  .quiz-entry {
    align-items: flex-start;
    flex-direction: column;
    gap: 16px;
    margin-top: 24px;
    padding: 21px 19px;
  }

  .quiz-entry-button {
    width: 100%;
  }

  .paper-stack {
    height: 330px;
  }

  .preview-sheet {
    min-height: 240px;
    padding: 18px;
  }
}
</style>
