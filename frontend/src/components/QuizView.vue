<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import {
  ArrowLeft,
  ArrowRight,
  CalendarDays,
  Check,
  ClipboardCheck,
  FileText,
  Info,
  LoaderCircle,
  MessageSquareText,
  RefreshCw,
  Sparkles,
  UploadCloud,
} from 'lucide-vue-next'
import { api } from '../lib/api'
import { longDate } from '../lib/format'

const props = defineProps({
  projectId: { type: String, default: '' },
  documents: { type: Array, default: () => [] },
  plan: { type: Object, default: null },
  settings: { type: Object, default: () => ({}) },
  active: { type: Boolean, default: false },
})

const emit = defineEmits([
  'toast',
  'pick-files',
  'open-settings',
  'open-plan',
  'ask-question',
])

const DIFFICULTIES = {
  basic: { label: '基础', hint: '定义与识记' },
  medium: { label: '进阶', hint: '机制与理解' },
  hard: { label: '挑战', hint: '综合与辨析' },
}

const QUESTION_TYPES = {
  short: '简答题',
  single: '单选题',
  mixed: '混合题型',
}

const loading = ref(true)
const busyDay = ref(null)
const regenerating = ref(false)
const grading = ref(false)

const overview = ref(null)
const quiz = ref(null)
const attempt = ref(null)
const activeDayIndex = ref(null)
const mode = ref('overview')

const answers = ref({})
const filter = ref('all')
const openSources = ref([])
const questionRefs = {}
const mainRef = ref(null)

const days = computed(() => overview.value?.days || [])
const planInfo = computed(() => overview.value?.plan || null)
const testedDays = computed(
  () => days.value.filter((day) => day.attempt_count > 0).length,
)
const averageBest = computed(() => {
  const scored = days.value.filter((day) => typeof day.best_score === 'number')
  if (!scored.length) return null
  return Math.round(
    scored.reduce((sum, day) => sum + day.best_score, 0) / scored.length,
  )
})

const currentDay = computed(
  () =>
    days.value.find((day) => day.day_index === activeDayIndex.value) || null,
)

const currentTitle = computed(
  () =>
    quiz.value?.day_title ||
    currentDay.value?.title ||
    quiz.value?.title ||
    '每日自测',
)

const questionById = computed(() =>
  Object.fromEntries((quiz.value?.questions || []).map((item) => [item.id, item])),
)

const answeredCount = computed(
  () => (quiz.value?.questions || []).filter((item) => isAnswered(item.id)).length,
)

const unansweredCount = computed(
  () => (quiz.value?.questions || []).length - answeredCount.value,
)

const answeredPercent = computed(() => {
  const total = quiz.value?.questions?.length || 0
  return total ? Math.round((answeredCount.value / total) * 100) : 0
})

const sourceStale = computed(() => {
  if (!quiz.value) return false
  const current = new Set(props.documents.map((item) => item.id))
  return (quiz.value.source_doc_ids || []).some((id) => !current.has(id))
})

const scoreTone = computed(() => {
  const score = Number(attempt.value?.score) || 0
  if (score >= 85) {
    return { label: '掌握扎实', tone: 'good', note: '核心知识点基本都能准确复述。' }
  }
  if (score >= 70) {
    return { label: '基本掌握', tone: 'ok', note: '大方向正确，个别细节还需要核对原文。' }
  }
  if (score >= 55) {
    return { label: '仍需补强', tone: 'warn', note: '关键机制和采分点还有明显缺口。' }
  }
  return { label: '建议重学', tone: 'bad', note: '这次作答暴露出较多空白，先回到资料重新梳理。' }
})

const resultsWithQuestion = computed(() =>
  (attempt.value?.results || [])
    .map((entry) => ({ ...entry, question: questionById.value[entry.question_id] }))
    .filter((entry) => entry.question),
)

const weakCount = computed(
  () => resultsWithQuestion.value.filter((entry) => entry.score < 8).length,
)

const visibleResults = computed(() =>
  filter.value === 'wrong'
    ? resultsWithQuestion.value.filter((entry) => entry.score < 8)
    : resultsWithQuestion.value,
)

const gradedLabel = computed(() =>
  attempt.value?.graded_by === 'llm' ? 'AI 批改' : '本地规则评分',
)

watch(
  () => props.projectId,
  (projectId) => {
    mode.value = 'overview'
    quiz.value = null
    attempt.value = null
    activeDayIndex.value = null
    if (projectId) {
      loadOverview()
    } else {
      loading.value = false
      overview.value = null
    }
  },
  { immediate: true },
)

watch(
  () => props.plan?.id,
  (planId) => {
    if (!props.projectId || mode.value !== 'overview') return
    if ((overview.value?.plan?.id || null) === (planId || null)) return
    loadOverview(true)
  },
)

watch(
  () => props.active,
  (active) => {
    if (!active || !props.projectId || mode.value !== 'overview') return
    loadOverview(true)
  },
)

watch(
  answers,
  (value) => {
    if (mode.value !== 'taking' || !quiz.value) return
    try {
      window.localStorage.setItem(`zhiye.quiz.${quiz.value.id}`, JSON.stringify(value))
    } catch {
      // localStorage is optional; drafts simply will not persist.
    }
  },
  { deep: true },
)

async function loadOverview(silent = false) {
  if (!silent) loading.value = true
  try {
    overview.value = await api.getQuiz(props.projectId)
  } catch (error) {
    if (!silent) {
      emit('toast', { message: error.message, type: 'error' })
    }
  } finally {
    if (!silent) loading.value = false
  }
}

async function refreshOverview() {
  await loadOverview(true)
}

function readDraft(target) {
  try {
    const raw = JSON.parse(
      window.localStorage.getItem(`zhiye.quiz.${target.id}`) || '{}',
    )
    const ids = new Set((target.questions || []).map((item) => item.id))
    const draft = {}
    for (const [key, value] of Object.entries(raw)) {
      if (ids.has(key)) draft[key] = String(value ?? '')
    }
    return draft
  } catch {
    return {}
  }
}

function prepareTaking(target) {
  const draft = readDraft(target)
  const next = {}
  for (const item of target.questions || []) {
    next[item.id] = draft[item.id] || ''
  }
  quiz.value = target
  attempt.value = null
  answers.value = next
  filter.value = 'all'
  openSources.value = []
  mode.value = 'taking'
  if (target.day_index) activeDayIndex.value = target.day_index
  nextTick(() => mainRef.value?.scrollTo({ top: 0 }))
}

function clearDraft(target) {
  if (!target) return
  try {
    window.localStorage.removeItem(`zhiye.quiz.${target.id}`)
  } catch {
    // Ignore unavailable storage.
  }
}

async function openDay(day) {
  if (busyDay.value !== null || mode.value !== 'overview') return
  busyDay.value = day.day_index
  activeDayIndex.value = day.day_index
  try {
    const data = await api.getDayQuiz(day.day_index, props.projectId)
    if (!data.quiz) {
      await generateForDay(day.day_index, false)
      if (mode.value === 'overview') activeDayIndex.value = null
      return
    }
    quiz.value = data.quiz
    if (data.attempt) {
      attempt.value = data.attempt
      filter.value = 'all'
      openSources.value = []
      mode.value = 'result'
    } else {
      prepareTaking(data.quiz)
    }
  } catch (error) {
    emit('toast', { message: error.message, type: 'error' })
    activeDayIndex.value = null
  } finally {
    busyDay.value = null
  }
}

async function generateForDay(dayIndex, regenerate = false) {
  if (regenerating.value || !dayIndex) return
  regenerating.value = true
  try {
    const data = await api.generateQuiz({
      projectId: props.projectId,
      dayIndex,
      difficulty: 'medium',
      questionType: 'mixed',
      regenerate,
    })
    prepareTaking(data.quiz)
    await refreshOverview()
    emit('toast', {
      message: regenerate
        ? '已重新出题，开始作答吧。'
        : '这一天的自测题已生成，开始作答吧。',
      type: 'success',
    })
  } catch (error) {
    emit('toast', { message: error.message, type: 'error' })
  } finally {
    regenerating.value = false
  }
}

async function regenerateCurrent() {
  const dayIndex = quiz.value?.day_index || activeDayIndex.value
  if (!dayIndex || regenerating.value) return
  busyDay.value = dayIndex
  await generateForDay(dayIndex, true)
  busyDay.value = null
}

function isAnswered(questionId) {
  return String(answers.value[questionId] ?? '').trim().length > 0
}

function chooseOption(question, index) {
  if (grading.value) return
  answers.value[question.id] = String(index)
}

function setQuestionRef(id, element) {
  if (element) questionRefs[id] = element
  else delete questionRefs[id]
}

function scrollToQuestion(questionId) {
  questionRefs[questionId]?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

async function submitQuiz() {
  if (!quiz.value || grading.value) return
  grading.value = true
  try {
    const payload = (quiz.value.questions || []).map((item) => ({
      question_id: item.id,
      answer: String(answers.value[item.id] ?? ''),
    }))
    const data = await api.gradeQuiz(quiz.value.id, payload, props.projectId)
    attempt.value = data.attempt
    mode.value = 'result'
    filter.value = 'all'
    openSources.value = []
    clearDraft(quiz.value)
    await refreshOverview()
    emit('toast', { message: '批改完成，可以逐题查看反馈了。', type: 'success' })
  } catch (error) {
    emit('toast', { message: error.message, type: 'error' })
  } finally {
    grading.value = false
  }
}

function retake() {
  if (!quiz.value) return
  prepareTaking(quiz.value)
}

function backToOverview() {
  mode.value = 'overview'
  quiz.value = null
  attempt.value = null
  activeDayIndex.value = null
  refreshOverview()
}

function questionNumber(questionId) {
  return (quiz.value?.questions || []).findIndex((item) => item.id === questionId) + 1
}

function pad(value) {
  return String(value || 0).padStart(2, '0')
}

function difficultyLabel(value) {
  return DIFFICULTIES[value]?.label || '进阶'
}

function typeLabel(value) {
  return QUESTION_TYPES[value] || '简答题'
}

function questionTypeLabel(question) {
  return question.type === 'single' ? '单选题' : '简答题'
}

function toneClass(entry) {
  if (entry.score >= 8) return 'good'
  if (entry.score >= 5) return 'warn'
  return 'bad'
}

function userAnswerLabel(entry) {
  const raw = String(entry.user_answer ?? '').trim()
  if (!raw) return '未作答'
  if (entry.question?.type === 'single') {
    const index = Number(raw)
    const option = entry.question.options?.[index]
    if (Number.isInteger(index) && option) {
      return `${String.fromCharCode(65 + index)}. ${option}`
    }
  }
  return raw
}

function clipText(value, limit) {
  const text = String(value || '').replace(/\s+/g, ' ').trim()
  return text.length > limit ? `${text.slice(0, limit - 1)}…` : text
}

function askAboutEntry(entry) {
  const question = entry.question
  const parts = [
    '请结合我的学习资料，详细解析下面这道自测题。',
    `【题目】${clipText(question.question, 300)}`,
  ]
  if (question.type === 'single' && question.options?.length) {
    parts.push(
      `【选项】${question.options
        .map(
          (option, index) =>
            `${String.fromCharCode(65 + index)}. ${clipText(option, 80)}`,
        )
        .join('；')}`,
    )
  }
  parts.push(`【我的作答】${clipText(userAnswerLabel(entry), 400)}`)
  parts.push(`【参考答案】${clipText(question.answer, 400)}`)
  parts.push(
    `【批改结果】${entry.verdict}，得分 ${entry.score}/10。${clipText(entry.feedback, 200)}`,
  )
  if (entry.missing_points?.length) {
    parts.push(
      `【遗漏要点】${entry.missing_points
        .slice(0, 3)
        .map((point) => clipText(point, 60))
        .join('；')}`,
    )
  }
  if (question.knowledge_point) {
    parts.push(`【考查知识点】${clipText(question.knowledge_point, 40)}`)
  }
  if (question.document_title) {
    const location = question.location ? ` · ${clipText(question.location, 40)}` : ''
    parts.push(`【资料出处】《${clipText(question.document_title, 60)}》${location}`)
  }
  if (question.source_snippet) {
    parts.push(`【原文片段】${clipText(question.source_snippet, 300)}`)
  }
  parts.push(
    '请说明这道题考查的核心知识点、我这次作答的问题所在，并给出条理清晰、便于记忆的完整解析。',
  )
  emit('ask-question', { prompt: parts.join('\n') })
}

function toggleSource(questionId) {
  openSources.value = openSources.value.includes(questionId)
    ? openSources.value.filter((id) => id !== questionId)
    : [...openSources.value, questionId]
}

function dayDate(day) {
  if (!day?.date) return ''
  return longDate(day.date)
}

function attemptDate(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date)
}
</script>

<template>
  <section class="quiz-view">
    <div v-if="loading" class="quiz-loading">
      <div class="skeleton skeleton-title"></div>
      <div class="skeleton skeleton-card"></div>
      <div class="skeleton skeleton-card short"></div>
    </div>

    <div v-else-if="!documents.length" class="quiz-empty">
      <div class="empty-checklist" aria-hidden="true">
        <svg viewBox="0 0 200 170">
          <rect x="46" y="18" width="108" height="134" rx="10" />
          <path d="M68 52 H150 M68 78 H138 M68 104 H146" />
          <path d="M62 148 L76 160 L104 126" />
          <circle cx="152" cy="34" r="17" />
          <path d="M145 34 L150 39 L160 27" />
        </svg>
      </div>
      <span class="eyebrow">SELF CHECK · NOTHING TO TEST YET</span>
      <h2>先放进资料，<br /><em>才有题可练。</em></h2>
      <p>
        上传讲义、幻灯片或笔记后，知页会围绕每天的学习目标出题。作答完成后，AI 会逐题判断答案是否准确并给出分数。
      </p>
      <button class="primary-button" type="button" @click="emit('pick-files')">
        <UploadCloud :size="16" />
        添加资料
      </button>
    </div>

    <div v-else-if="!planInfo" class="quiz-empty plan-empty">
      <div class="empty-path" aria-hidden="true">
        <span></span><span></span><span></span><span></span>
      </div>
      <span class="eyebrow">SELF CHECK · NEED A STUDY PATH</span>
      <h2>先有一条每日路径，<br /><em>再逐天检验。</em></h2>
      <p>
        自测题现在跟随学习计划，每一天对应一套题。先生成学习计划，这里就会列出每天的学习目标与测试状态。
      </p>
      <button class="primary-button" type="button" @click="emit('open-plan')">
        <Sparkles :size="16" />
        生成学习计划
      </button>
    </div>

    <template v-else>
      <div v-if="mode === 'overview'" class="quiz-scroll">
        <div class="overview-flow">
          <header class="overview-hero">
            <div class="overview-copy">
              <span class="eyebrow">DAILY SELF CHECK · 每日自测</span>
              <h2>{{ planInfo.title }}</h2>
              <p>
                每一天都有一套围绕当天学习目标的自测题，题量按当天知识点的多少与复杂程度自动调整，共 15–30 道，选择题统一排在前面。完成测试后，卡片上会记录历史最高分；还没参加的日子显示为待测试。
              </p>
              <div class="overview-stats">
                <span><CalendarDays :size="13" /> {{ days.length }} 天计划</span>
                <span><ClipboardCheck :size="13" /> {{ testedDays }} 天已测</span>
                <span v-if="averageBest !== null">
                  <Sparkles :size="13" /> 平均最高分 {{ averageBest }}
                </span>
              </div>
            </div>
            <div class="overview-ring" :style="{ '--tested': `${days.length ? (testedDays / days.length) * 360 : 0}deg` }">
              <div class="overview-ring-inner">
                <strong>{{ testedDays }}<small>/{{ days.length }}</small></strong>
                <span>已测试</span>
              </div>
            </div>
          </header>

          <div v-if="!days.length" class="day-empty">
            这份学习计划还没有可用的每日安排，重新生成计划后即可逐天自测。
          </div>

          <div v-else class="day-list">
            <button
              v-for="day in days"
              :key="day.day_index"
              class="quiz-day-card"
              type="button"
              :disabled="busyDay !== null"
              @click="openDay(day)"
            >
              <span class="quiz-day-number">{{ pad(day.day_index) }}</span>

              <span class="quiz-day-main">
                <span class="quiz-day-meta">
                  <span v-if="dayDate(day)">{{ dayDate(day) }}</span>
                  <span v-if="day.weekday">{{ day.weekday }}</span>
                  <span v-if="day.quiz">共 {{ day.quiz.question_count }} 题</span>
                  <span v-else>15–30 题 · 首次进入自动出题</span>
                </span>
                <strong class="quiz-day-title">{{ day.title || `第 ${day.day_index} 天` }}</strong>
                <span v-if="day.summary" class="quiz-day-summary">{{ day.summary }}</span>
                <span v-if="day.concepts?.length" class="concept-chips">
                  <span v-for="concept in day.concepts" :key="concept">{{ concept }}</span>
                </span>
              </span>

              <span class="quiz-day-status" :class="{ done: day.attempt_count > 0 }">
                <template v-if="busyDay === day.day_index">
                  <LoaderCircle class="spin" :size="20" />
                  <small>正在准备…</small>
                </template>
                <template v-else-if="day.attempt_count > 0">
                  <strong>{{ day.best_score }}</strong>
                  <small>最高分 · {{ day.attempt_count }} 次</small>
                </template>
                <template v-else>
                  <strong class="pending-label">待测试</strong>
                  <small>{{ day.quiz ? '点击开始作答' : '点击生成题目' }}</small>
                </template>
              </span>

              <span class="quiz-day-arrow"><ArrowRight :size="16" /></span>
            </button>
          </div>

          <p v-if="!settings.configured" class="overview-note">
            当前未连接模型，题目由本地规则生成、评分也相对粗略。
            <button type="button" class="text-link" @click="emit('open-settings')">
              连接模型，获得更准确的题目与批改 →
            </button>
          </p>
        </div>
      </div>

      <template v-else-if="mode === 'taking' && quiz">
        <header class="taking-head">
          <div class="taking-title">
            <span class="eyebrow">
              DAY {{ pad(quiz.day_index || activeDayIndex) }} · {{ quiz.question_count }} QUESTIONS
            </span>
            <h2>{{ currentTitle }}</h2>
            <p>{{ quiz.overview }}</p>
            <div class="meta-chips">
              <span>{{ difficultyLabel(quiz.difficulty) }}</span>
              <span>{{ typeLabel(quiz.question_type) }}</span>
              <span v-if="quiz.generated_by === 'llm'">AI 出题</span>
              <span v-else>本地出题</span>
            </div>
          </div>
          <button class="quiet-button back-button" type="button" @click="backToOverview">
            <ArrowLeft :size="14" />
            返回每日自测
          </button>
        </header>

        <div v-if="sourceStale" class="stale-banner">
          <Info :size="14" />
          <span>这套题引用的资料已被移除，题目仍可作答，但出处可能不再完整。</span>
        </div>

        <div class="quiz-body">
          <div ref="mainRef" class="quiz-main">
            <article
              v-for="(question, index) in quiz.questions"
              :key="question.id"
              :ref="(element) => setQuestionRef(question.id, element)"
              class="question-card"
            >
              <header class="question-head">
                <span class="question-number">{{ String(index + 1).padStart(2, '0') }}</span>
                <div class="question-meta">
                  <span class="chip">{{ questionTypeLabel(question) }}</span>
                  <span v-if="question.knowledge_point" class="chip ghost">
                    {{ question.knowledge_point }}
                  </span>
                </div>
                <span v-if="isAnswered(question.id)" class="answered-mark">
                  <Check :size="12" />
                  已作答
                </span>
              </header>

              <h3>{{ question.question }}</h3>

              <div v-if="question.type === 'single'" class="option-list">
                <button
                  v-for="(option, optionIndex) in question.options"
                  :key="optionIndex"
                  class="option-item"
                  :class="{ selected: answers[question.id] === String(optionIndex) }"
                  type="button"
                  :disabled="grading"
                  @click="chooseOption(question, optionIndex)"
                >
                  <span class="option-key">{{ String.fromCharCode(65 + optionIndex) }}</span>
                  <span>{{ option }}</span>
                </button>
              </div>

              <div v-else class="short-answer">
                <textarea
                  v-model="answers[question.id]"
                  rows="5"
                  maxlength="1200"
                  :disabled="grading"
                  placeholder="用自己的话作答，尽量写出关键概念、机制或步骤…"
                ></textarea>
                <span class="char-count">{{ (answers[question.id] || '').length }} / 1200</span>
              </div>
            </article>

            <div class="mobile-submit">
              <button
                class="primary-button"
                type="button"
                :disabled="grading"
                @click="submitQuiz"
              >
                <LoaderCircle v-if="grading" class="spin" :size="15" />
                <Check v-else :size="15" />
                {{ grading ? '正在批改…' : '提交并评分' }}
              </button>
            </div>
          </div>

          <aside class="quiz-aside">
            <div class="aside-inner">
              <span class="eyebrow">YOUR PROGRESS</span>
              <h3>答题进度</h3>
              <div class="progress-track">
                <i :style="{ width: `${answeredPercent}%` }"></i>
              </div>
              <p class="progress-copy">
                {{ answeredCount }} / {{ quiz.question_count }} 已作答
              </p>

              <div class="question-nav" aria-label="题目导航">
                <button
                  v-for="(question, index) in quiz.questions"
                  :key="question.id"
                  type="button"
                  :class="{ answered: isAnswered(question.id) }"
                  @click="scrollToQuestion(question.id)"
                >
                  {{ index + 1 }}
                </button>
              </div>

              <button
                class="primary-button submit-button"
                type="button"
                :disabled="grading"
                @click="submitQuiz"
              >
                <LoaderCircle v-if="grading" class="spin" :size="15" />
                <Check v-else :size="15" />
                {{
                  grading
                    ? '正在批改…'
                    : unansweredCount
                      ? `提交（${unansweredCount} 题未答）`
                      : '提交并评分'
                }}
              </button>
              <p class="aside-hint">作答内容会自动保存在本机，刷新页面不会丢失。</p>
            </div>
          </aside>
        </div>
      </template>

      <div v-else-if="mode === 'result' && quiz && attempt" class="quiz-scroll">
        <div class="result-flow">
          <button class="back-link" type="button" @click="backToOverview">
            <ArrowLeft :size="14" />
            返回每日自测
          </button>

          <section class="result-hero">
            <div class="score-ring" :style="{ '--score': Number(attempt.score) || 0 }">
              <div class="score-core">
                <strong>{{ attempt.score }}</strong>
                <span>/ 100</span>
              </div>
            </div>
            <div class="result-copy">
              <span class="eyebrow">DAY {{ pad(quiz.day_index || activeDayIndex) }} · 历史最高分</span>
              <h2>{{ scoreTone.label }}</h2>
              <p>{{ attempt.summary || scoreTone.note }}</p>
              <div class="meta-chips">
                <span>{{ attempt.correct_count }} / {{ attempt.total_count }} 题准确</span>
                <span>{{ gradedLabel }}</span>
                <span>{{ difficultyLabel(quiz.difficulty) }} · {{ typeLabel(quiz.question_type) }}</span>
              </div>
            </div>
          </section>

          <div v-if="sourceStale" class="stale-banner">
            <Info :size="14" />
            <span>这套题引用的资料已被移除，出处信息可能不完整。</span>
          </div>

          <div class="result-toolbar">
            <div class="result-filters">
              <button
                type="button"
                :class="{ active: filter === 'all' }"
                @click="filter = 'all'"
              >
                全部 {{ resultsWithQuestion.length }}
              </button>
              <button
                type="button"
                :class="{ active: filter === 'wrong' }"
                @click="filter = 'wrong'"
              >
                待复习 {{ weakCount }}
              </button>
            </div>
            <div class="result-actions">
              <button class="secondary-button" type="button" @click="retake">
                <RefreshCw :size="14" />
                再练一次
              </button>
              <button
                class="primary-button"
                type="button"
                :disabled="regenerating"
                @click="regenerateCurrent"
              >
                <LoaderCircle v-if="regenerating" class="spin" :size="14" />
                <Sparkles v-else :size="14" />
                {{ regenerating ? '正在出题…' : '重新出题' }}
              </button>
            </div>
          </div>

          <p v-if="!visibleResults.length" class="result-empty">
            这套题全部答得不错，没有需要复习的题目。
          </p>

          <article
            v-for="entry in visibleResults"
            :key="entry.question_id"
            class="result-card"
            :class="toneClass(entry)"
          >
            <header class="result-card-head">
              <span class="question-number">{{ String(questionNumber(entry.question_id)).padStart(2, '0') }}</span>
              <div class="question-meta">
                <span class="chip">{{ questionTypeLabel(entry.question) }}</span>
                <span v-if="entry.question.knowledge_point" class="chip ghost">
                  {{ entry.question.knowledge_point }}
                </span>
              </div>
              <button
                class="explain-button"
                type="button"
                title="带着这道题去问答页获取详细解析"
                @click="askAboutEntry(entry)"
              >
                <MessageSquareText :size="13" />
                <span>问 AI 解析</span>
              </button>
              <span class="entry-score">
                <strong>{{ entry.score }}</strong><small>/10</small>
              </span>
            </header>

            <h3>{{ entry.question.question }}</h3>

            <div class="answer-compare">
              <div class="answer-block user">
                <span>你的作答</span>
                <p>{{ userAnswerLabel(entry) }}</p>
              </div>
              <div class="answer-block model">
                <span>参考答案</span>
                <p>{{ entry.question.answer }}</p>
              </div>
            </div>

            <p class="entry-feedback">
              <strong>{{ entry.verdict }}</strong>
              {{ entry.feedback }}
            </p>

            <div v-if="entry.missing_points?.length" class="point-row">
              <span>还需补充</span>
              <ul>
                <li v-for="(point, index) in entry.missing_points" :key="index">{{ point }}</li>
              </ul>
            </div>

            <div v-if="entry.matched_points?.length" class="point-row matched">
              <span>已覆盖</span>
              <ul>
                <li v-for="(point, index) in entry.matched_points" :key="index">{{ point }}</li>
              </ul>
            </div>

            <div class="source-line">
              <FileText :size="13" />
              <span v-if="entry.question.document_title">
                《{{ entry.question.document_title }}》
                <template v-if="entry.question.location">· {{ entry.question.location }}</template>
              </span>
              <span v-else>资料出处未记录</span>
              <button
                v-if="entry.question.source_snippet"
                class="source-toggle"
                type="button"
                @click="toggleSource(entry.question_id)"
              >
                {{ openSources.includes(entry.question_id) ? '收起原文' : '查看原文' }}
              </button>
            </div>
            <p
              v-if="openSources.includes(entry.question_id) && entry.question.source_snippet"
              class="source-snippet"
            >
              {{ entry.question.source_snippet }}
            </p>
          </article>

          <div class="result-footer">
            <button class="secondary-button" type="button" @click="retake">
              <RefreshCw :size="14" />
              用这套题再练一次
            </button>
            <button class="primary-button" type="button" @click="backToOverview">
              <ArrowLeft :size="14" />
              返回每日自测
            </button>
          </div>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.quiz-view {
  position: relative;
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  overflow: hidden;
  background:
    radial-gradient(circle at 82% 4%, rgba(255, 252, 243, 0.9), transparent 30%),
    linear-gradient(180deg, rgba(250, 247, 239, 0.3), transparent 36%);
}

.quiz-scroll {
  flex: 1;
  min-height: 0;
  padding: 26px clamp(20px, 3.6vw, 46px) 46px;
  overflow-y: auto;
  scrollbar-width: thin;
  scrollbar-color: rgba(63, 60, 46, 0.2) transparent;
}

/* loading */
.quiz-loading {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 14px;
  padding: 26px clamp(20px, 3.6vw, 46px) 30px;
}

.skeleton {
  border-radius: 14px;
}

.skeleton-title {
  width: 260px;
  height: 30px;
}

.skeleton-card {
  width: 100%;
  height: 210px;
}

.skeleton-card.short {
  height: 120px;
}

/* empty state */
.quiz-empty {
  position: relative;
  display: flex;
  flex: 1;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 15px;
  padding: 50px 28px 64px;
  text-align: center;
  overflow: hidden;
}

.quiz-empty::before {
  position: absolute;
  top: 9%;
  right: 11%;
  width: min(320px, 30vw);
  height: min(320px, 30vw);
  border: 1px solid rgba(65, 71, 58, 0.07);
  border-radius: 50%;
  content: '';
  pointer-events: none;
}

.empty-checklist {
  width: min(180px, 46vw);
  margin-bottom: 4px;
  animation: float-card 7s ease-in-out infinite;
}

.empty-checklist svg {
  width: 100%;
  overflow: visible;
}

.empty-checklist rect {
  fill: rgba(255, 253, 247, 0.72);
  stroke: rgba(70, 82, 65, 0.28);
  stroke-width: 1.4;
}

.empty-checklist path {
  fill: none;
  stroke: rgba(70, 82, 65, 0.34);
  stroke-linecap: round;
  stroke-width: 2.2;
}

.empty-checklist path:nth-of-type(2) {
  stroke: var(--accent);
  stroke-width: 3;
}

.empty-checklist circle {
  fill: rgba(184, 71, 45, 0.14);
  stroke: var(--accent);
  stroke-width: 1.2;
}

.empty-path {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
}

.empty-path span {
  width: 22px;
  height: 22px;
  border: 1px solid rgba(184, 71, 45, 0.3);
  border-radius: 50%;
}

.empty-path span:nth-child(2),
.empty-path span:nth-child(4) {
  width: 7px;
  height: 7px;
  border: 0;
  background: rgba(184, 71, 45, 0.28);
}

@keyframes float-card {
  0%,
  100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-6px);
  }
}

.quiz-empty h2 {
  margin: 0;
  font-family: var(--font-serif);
  font-size: clamp(28px, 3.6vw, 42px);
  font-weight: 600;
  line-height: 1.3;
  letter-spacing: -0.02em;
}

.quiz-empty h2 em {
  color: var(--accent-deep);
  font-style: normal;
}

.quiz-empty > p {
  max-width: 560px;
  margin: 0;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.9;
}

.quiz-empty .primary-button {
  margin-top: 8px;
}

/* overview */
.overview-flow {
  width: min(980px, 100%);
  margin: 0 auto;
}

.overview-hero {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 34px;
  margin-bottom: 26px;
  padding: 27px 30px;
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  background:
    radial-gradient(circle at 94% 0%, rgba(206, 182, 138, 0.2), transparent 38%),
    linear-gradient(135deg, rgba(255, 253, 247, 0.9), rgba(245, 238, 225, 0.66));
  box-shadow: var(--shadow-sm);
}

.overview-copy {
  min-width: 0;
}

.overview-copy h2 {
  margin-top: 7px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: clamp(25px, 3vw, 34px);
  font-weight: 600;
  line-height: 1.35;
  letter-spacing: -0.01em;
}

.overview-copy > p {
  max-width: 660px;
  margin-top: 9px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.9;
}

.overview-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin-top: 17px;
}

.overview-stats span {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--muted);
  font-size: 10px;
}

.overview-ring {
  position: relative;
  display: grid;
  width: 118px;
  height: 118px;
  flex: none;
  place-items: center;
  border-radius: 50%;
  background: conic-gradient(var(--accent) var(--tested), rgba(63, 60, 46, 0.1) 0);
  transform: rotate(-90deg);
}

.overview-ring-inner {
  display: flex;
  width: 98px;
  height: 98px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: #f8f3e8;
  transform: rotate(90deg);
}

.overview-ring-inner strong {
  color: var(--ink);
  font-family: var(--font-display);
  font-size: 30px;
  font-weight: 600;
  line-height: 1;
}

.overview-ring-inner strong small {
  color: var(--muted);
  font-size: 14px;
  font-weight: 500;
}

.overview-ring-inner span {
  margin-top: 4px;
  color: var(--muted);
  font-size: 8.5px;
  letter-spacing: 0.08em;
}

.day-empty {
  padding: 34px 0;
  color: var(--muted);
  font-size: 12.5px;
  text-align: center;
}

.day-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.quiz-day-card {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 18px;
  padding: 19px 22px;
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  background: rgba(255, 253, 248, 0.72);
  box-shadow: var(--shadow-sm);
  text-align: left;
  transition: border-color 160ms ease, background 160ms ease, transform 160ms ease,
    box-shadow 160ms ease;
}

.quiz-day-card:hover:not(:disabled) {
  border-color: rgba(184, 71, 45, 0.36);
  background: rgba(255, 253, 248, 0.94);
  box-shadow: 0 8px 24px rgba(60, 50, 33, 0.08);
  transform: translateY(-1px);
}

.quiz-day-card:disabled {
  cursor: default;
}

.quiz-day-number {
  flex: none;
  color: var(--accent-deep);
  font-family: var(--font-display);
  font-size: 26px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.quiz-day-main {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 4px;
}

.quiz-day-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  color: var(--faint);
  font-size: 9.5px;
  letter-spacing: 0.02em;
}

.quiz-day-title {
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 16.5px;
  font-weight: 600;
  line-height: 1.45;
}

.quiz-day-summary {
  display: -webkit-box;
  overflow: hidden;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.7;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.concept-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 4px;
}

.concept-chips span {
  padding: 2px 8px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: rgba(246, 241, 230, 0.7);
  color: var(--ink-soft);
  font-size: 9px;
  letter-spacing: 0.02em;
}

.quiz-day-status {
  display: flex;
  min-width: 92px;
  flex: none;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  padding-left: 10px;
  border-left: 1px dashed var(--line);
}

.quiz-day-status strong {
  color: var(--accent-deep);
  font-family: var(--font-display);
  font-size: 27px;
  font-weight: 600;
  line-height: 1.1;
}

.quiz-day-status small {
  color: var(--faint);
  font-size: 9px;
  letter-spacing: 0.02em;
  white-space: nowrap;
}

.quiz-day-status .pending-label {
  font-family: var(--font-serif);
  font-size: 16px;
  letter-spacing: 0.06em;
}

.quiz-day-status.done strong {
  color: #4f6b4a;
}

.quiz-day-status.done small {
  color: var(--forest);
}

.quiz-day-arrow {
  display: grid;
  flex: none;
  place-items: center;
  color: var(--faint);
  transition: color 160ms ease, transform 160ms ease;
}

.quiz-day-card:hover:not(:disabled) .quiz-day-arrow {
  color: var(--accent-deep);
  transform: translateX(2px);
}

.overview-note {
  margin-top: 22px;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.8;
  text-align: center;
}

.text-link {
  margin-left: 4px;
  padding: 0;
  background: transparent;
  color: var(--accent-deep);
  font-size: 10.5px;
  text-decoration: underline;
  text-decoration-color: rgba(142, 51, 32, 0.32);
  text-underline-offset: 3px;
}

/* taking */
.taking-head {
  display: flex;
  flex: none;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
  padding: 20px clamp(20px, 3.6vw, 46px) 17px;
  border-bottom: 1px solid var(--line);
  background: rgba(251, 248, 240, 0.62);
}

.taking-title {
  min-width: 0;
}

.taking-title h2 {
  margin-top: 5px;
  font-family: var(--font-serif);
  font-size: clamp(20px, 2.2vw, 26px);
  font-weight: 600;
  line-height: 1.35;
}

.taking-title > p {
  max-width: 680px;
  margin-top: 5px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.75;
}

.meta-chips {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 10px;
  flex-wrap: wrap;
}

.meta-chips span {
  padding: 3px 9px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: rgba(255, 253, 247, 0.66);
  color: var(--ink-soft);
  font-size: 10px;
  letter-spacing: 0.03em;
}

.back-button {
  flex: none;
  min-height: 32px;
  font-size: 11px;
}

.stale-banner {
  display: flex;
  flex: none;
  align-items: center;
  gap: 9px;
  padding: 9px clamp(20px, 3.6vw, 46px);
  border-bottom: 1px solid rgba(172, 133, 72, 0.22);
  background: rgba(242, 231, 207, 0.6);
  color: #725623;
  font-size: 11px;
}

.quiz-body {
  display: grid;
  flex: 1;
  min-height: 0;
  grid-template-columns: minmax(0, 1fr) 292px;
}

.quiz-main {
  min-width: 0;
  min-height: 0;
  padding: 22px clamp(20px, 3.4vw, 44px) 46px;
  overflow-y: auto;
  scrollbar-width: thin;
  scrollbar-color: rgba(63, 60, 46, 0.2) transparent;
}

.question-card {
  max-width: 820px;
  margin: 0 auto 16px;
  padding: 20px 22px 21px;
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  background: rgba(255, 253, 248, 0.78);
  box-shadow: var(--shadow-sm);
  scroll-margin-top: 16px;
}

.question-head,
.result-card-head {
  display: flex;
  align-items: center;
  gap: 10px;
}

.question-number {
  flex: none;
  color: var(--accent-deep);
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 600;
  letter-spacing: 0.08em;
}

.question-meta {
  display: flex;
  min-width: 0;
  flex: 1;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.chip {
  padding: 2px 8px;
  border: 1px solid rgba(184, 71, 45, 0.2);
  border-radius: 999px;
  background: var(--accent-wash);
  color: var(--accent-deep);
  font-size: 9.5px;
  letter-spacing: 0.04em;
  white-space: nowrap;
}

.chip.ghost {
  border-color: var(--line);
  background: transparent;
  color: var(--muted);
}

.answered-mark {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 4px;
  color: #5d7a58;
  font-size: 10px;
}

.question-card h3,
.result-card h3 {
  margin-top: 13px;
  font-size: 15.5px;
  font-weight: 500;
  line-height: 1.72;
}

.option-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 15px;
}

.option-item {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  padding: 11px 13px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: rgba(251, 248, 240, 0.55);
  color: var(--ink-soft);
  font-size: 12.5px;
  line-height: 1.7;
  text-align: left;
  transition: border-color 150ms ease, background 150ms ease, color 150ms ease;
}

.option-item:hover:not(:disabled) {
  border-color: rgba(184, 71, 45, 0.4);
  background: var(--surface-bright);
  color: var(--ink);
}

.option-item.selected {
  border-color: var(--accent);
  background: var(--accent-wash);
  color: var(--ink);
  box-shadow: 0 0 0 1px rgba(184, 71, 45, 0.18) inset;
}

.option-key {
  display: grid;
  width: 22px;
  height: 22px;
  flex: none;
  place-items: center;
  border: 1px solid var(--line-strong);
  border-radius: 50%;
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 12px;
  font-weight: 600;
}

.option-item.selected .option-key {
  border-color: var(--accent);
  background: var(--accent);
  color: #fff;
}

.short-answer {
  position: relative;
  margin-top: 15px;
}

.short-answer textarea {
  width: 100%;
  min-height: 118px;
  padding: 12px 14px 30px;
  border: 1px solid var(--line-strong);
  border-radius: 10px;
  outline: none;
  background: rgba(251, 248, 240, 0.55);
  color: var(--ink);
  font-family: var(--font-sans);
  font-size: 12.5px;
  line-height: 1.8;
  resize: vertical;
  transition: border-color 160ms ease, background 160ms ease;
}

.short-answer textarea:focus {
  border-color: var(--accent);
  background: var(--surface-bright);
}

.short-answer textarea::placeholder {
  color: var(--faint);
}

.char-count {
  position: absolute;
  right: 12px;
  bottom: 9px;
  color: var(--faint);
  font-size: 9.5px;
  font-variant-numeric: tabular-nums;
}

.mobile-submit {
  display: none;
  max-width: 820px;
  margin: 4px auto 0;
}

.mobile-submit .primary-button {
  width: 100%;
}

.quiz-aside {
  min-width: 0;
  min-height: 0;
  overflow-y: auto;
  border-left: 1px solid var(--line);
  background:
    linear-gradient(180deg, rgba(255, 253, 247, 0.62), rgba(245, 240, 228, 0.24)),
    var(--surface);
  scrollbar-width: thin;
}

.aside-inner {
  padding: 24px 21px 28px;
}

.aside-inner h3 {
  margin-top: 6px;
  font-family: var(--font-serif);
  font-size: 17px;
  font-weight: 600;
}

.progress-track {
  height: 5px;
  margin-top: 14px;
  overflow: hidden;
  border-radius: 999px;
  background: rgba(63, 60, 46, 0.1);
}

.progress-track i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--forest), #6f8a66);
  transition: width 200ms ease;
}

.progress-copy {
  margin-top: 7px;
  color: var(--muted);
  font-size: 10.5px;
  font-variant-numeric: tabular-nums;
}

.question-nav {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 6px;
  margin: 18px 0;
}

.question-nav button {
  display: grid;
  height: 30px;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 7px;
  background: rgba(255, 253, 247, 0.62);
  color: var(--muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  transition: border-color 140ms ease, background 140ms ease, color 140ms ease;
}

.question-nav button:hover {
  border-color: var(--line-strong);
  color: var(--ink);
}

.question-nav button.answered {
  border-color: rgba(51, 76, 60, 0.35);
  background: var(--forest-soft);
  color: var(--forest);
  font-weight: 600;
}

.submit-button {
  width: 100%;
}

.aside-hint {
  margin-top: 11px;
  color: var(--faint);
  font-size: 10px;
  line-height: 1.7;
  text-align: center;
}

/* result */
.result-flow {
  width: min(900px, 100%);
  margin: 0 auto;
}

.back-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 0;
  background: transparent;
  color: var(--muted);
  font-size: 11.5px;
  transition: color 150ms ease;
}

.back-link:hover {
  color: var(--ink);
}

.result-hero {
  display: flex;
  align-items: center;
  gap: 28px;
  margin-top: 18px;
  padding: 24px 26px;
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  background:
    radial-gradient(circle at 96% 0%, rgba(206, 182, 138, 0.18), transparent 36%),
    rgba(255, 253, 248, 0.78);
  box-shadow: var(--shadow-sm);
}

.score-ring {
  position: relative;
  display: grid;
  width: 132px;
  height: 132px;
  flex: none;
  place-items: center;
  border-radius: 50%;
  background: conic-gradient(
    var(--accent) calc(var(--score) * 1%),
    rgba(63, 60, 46, 0.1) 0
  );
}

.score-ring::before {
  position: absolute;
  inset: 9px;
  border-radius: 50%;
  background: var(--surface-bright);
  box-shadow: inset 0 2px 8px rgba(54, 45, 30, 0.05);
  content: '';
}

.score-core {
  position: relative;
  display: flex;
  align-items: baseline;
  gap: 3px;
}

.score-core strong {
  font-family: var(--font-display);
  font-size: 42px;
  font-weight: 600;
  line-height: 1;
}

.score-core span {
  color: var(--muted);
  font-size: 11px;
}

.result-copy {
  min-width: 0;
}

.result-copy h2 {
  margin-top: 4px;
  font-family: var(--font-serif);
  font-size: clamp(24px, 2.6vw, 32px);
  font-weight: 600;
  letter-spacing: -0.01em;
}

.result-copy > p {
  max-width: 620px;
  margin-top: 8px;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.85;
}

.result-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin: 22px 0 14px;
  flex-wrap: wrap;
}

.result-filters {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: rgba(255, 253, 248, 0.55);
}

.result-filters button {
  min-height: 30px;
  padding: 0 14px;
  border-radius: 999px;
  background: transparent;
  color: var(--muted);
  font-size: 11px;
  transition: color 150ms ease, background 150ms ease;
}

.result-filters button:hover {
  color: var(--ink);
}

.result-filters button.active {
  background: var(--ink);
  color: var(--surface-bright);
}

.result-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.result-actions .secondary-button,
.result-actions .primary-button {
  min-height: 34px;
  padding: 0 14px;
  font-size: 11px;
}

.result-card {
  margin-bottom: 14px;
  padding: 19px 21px 20px;
  border: 1px solid var(--line);
  border-left: 3px solid rgba(63, 60, 46, 0.18);
  border-radius: var(--radius-md);
  background: rgba(255, 253, 248, 0.76);
  box-shadow: var(--shadow-sm);
}

.result-card.good {
  border-left-color: #6f8a66;
}

.result-card.warn {
  border-left-color: var(--gold);
}

.result-card.bad {
  border-left-color: var(--accent);
}

.explain-button {
  display: inline-flex;
  min-height: 28px;
  flex: none;
  align-items: center;
  gap: 4px;
  padding: 0 10px;
  border: 1px solid rgba(184, 71, 45, 0.24);
  border-radius: 999px;
  background: rgba(248, 234, 227, 0.55);
  color: var(--accent-deep);
  font-size: 10px;
  letter-spacing: 0.02em;
  transition: border-color 150ms ease, background 150ms ease, transform 150ms ease;
}

.explain-button:hover {
  border-color: rgba(184, 71, 45, 0.45);
  background: var(--accent-wash);
}

.explain-button:active {
  transform: scale(0.97);
}

.entry-score {
  display: flex;
  flex: none;
  align-items: baseline;
  gap: 2px;
  color: var(--muted);
}

.entry-score strong {
  font-family: var(--font-display);
  font-size: 26px;
  font-weight: 600;
  line-height: 1;
}

.result-card.good .entry-score strong {
  color: #4f6b4a;
}

.result-card.warn .entry-score strong {
  color: #8a6a2f;
}

.result-card.bad .entry-score strong {
  color: var(--accent-deep);
}

.entry-score small {
  font-size: 10px;
}

.answer-compare {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  margin-top: 14px;
}

.answer-block {
  padding: 11px 13px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: rgba(251, 248, 240, 0.55);
}

.answer-block > span {
  display: block;
  margin-bottom: 5px;
  color: var(--faint);
  font-size: 9.5px;
  letter-spacing: 0.08em;
}

.answer-block p {
  color: var(--ink-soft);
  font-size: 12px;
  line-height: 1.8;
  white-space: pre-wrap;
}

.answer-block.user p {
  color: var(--accent-deep);
}

.entry-feedback {
  margin-top: 12px;
  color: var(--ink-soft);
  font-size: 12px;
  line-height: 1.8;
}

.entry-feedback strong {
  margin-right: 8px;
  color: var(--forest);
  font-size: 11px;
}

.result-card.warn .entry-feedback strong {
  color: #8a6a2f;
}

.result-card.bad .entry-feedback strong {
  color: var(--accent-deep);
}

.point-row {
  display: flex;
  gap: 10px;
  margin-top: 10px;
  padding: 9px 12px;
  border-radius: 8px;
  background: rgba(184, 71, 45, 0.05);
}

.point-row > span {
  flex: none;
  padding-top: 1px;
  color: var(--accent-deep);
  font-size: 9.5px;
  letter-spacing: 0.06em;
}

.point-row ul {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 3px;
}

.point-row li {
  color: var(--ink-soft);
  font-size: 11.5px;
  line-height: 1.7;
}

.point-row.matched {
  background: rgba(51, 76, 60, 0.06);
}

.point-row.matched > span {
  color: var(--forest);
}

.source-line {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 12px;
  padding-top: 11px;
  border-top: 1px dashed var(--line);
  color: var(--faint);
  font-size: 10.5px;
}

.source-line > span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-toggle {
  flex: none;
  margin-left: auto;
  padding: 0;
  background: transparent;
  color: var(--accent-deep);
  font-size: 10.5px;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.source-snippet {
  margin-top: 9px;
  padding: 10px 12px;
  border-radius: 8px;
  background: rgba(246, 241, 230, 0.72);
  color: var(--muted);
  font-size: 11px;
  line-height: 1.8;
  white-space: pre-wrap;
}

.result-empty {
  padding: 30px 0;
  color: var(--muted);
  font-size: 12.5px;
  text-align: center;
}

.result-footer {
  display: flex;
  justify-content: center;
  gap: 10px;
  margin-top: 24px;
}

.result-footer .secondary-button,
.result-footer .primary-button {
  min-height: 38px;
  padding: 0 18px;
  font-size: 11.5px;
}

.spin {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 1080px) {
  .overview-hero {
    gap: 22px;
  }
}

@media (max-width: 960px) {
  .quiz-body {
    display: flex;
    flex-direction: column;
    overflow-y: auto;
  }

  .quiz-aside {
    flex: none;
    overflow: visible;
    border-left: 0;
    border-bottom: 1px solid var(--line);
    order: -1;
  }

  .aside-inner {
    padding: 16px clamp(20px, 3.6vw, 46px);
  }

  .aside-inner h3 {
    display: none;
  }

  .aside-inner > .eyebrow {
    display: none;
  }

  .progress-track {
    margin-top: 0;
  }

  .question-nav {
    grid-template-columns: repeat(10, 1fr);
    margin: 10px 0;
  }

  .quiz-main {
    overflow: visible;
  }

  .aside-hint {
    display: none;
  }

  .submit-button {
    display: none;
  }

  .mobile-submit {
    display: block;
    padding-bottom: 20px;
  }

  .taking-head {
    padding-block: 16px 14px;
  }
}

@media (max-width: 720px) {
  .overview-hero {
    align-items: flex-start;
    flex-direction: column;
    gap: 18px;
    padding: 22px 20px;
  }

  .overview-ring {
    width: 92px;
    height: 92px;
  }

  .overview-ring-inner {
    width: 76px;
    height: 76px;
  }

  .overview-ring-inner strong {
    font-size: 24px;
  }

  .quiz-day-card {
    align-items: flex-start;
    gap: 12px;
    padding: 16px 15px;
  }

  .quiz-day-number {
    font-size: 21px;
  }

  .quiz-day-status {
    min-width: 76px;
  }

  .quiz-day-status strong {
    font-size: 23px;
  }

  .quiz-day-arrow {
    display: none;
  }

  .result-hero {
    flex-direction: column;
    align-items: flex-start;
    gap: 18px;
    padding: 20px;
  }

  .score-ring {
    width: 108px;
    height: 108px;
  }

  .score-core strong {
    font-size: 34px;
  }

  .answer-compare {
    grid-template-columns: 1fr;
  }

  .result-toolbar {
    align-items: flex-start;
    flex-direction: column;
  }

  .result-actions {
    width: 100%;
  }

  .question-nav {
    grid-template-columns: repeat(8, 1fr);
  }

  .taking-head {
    align-items: flex-start;
    flex-direction: column;
    gap: 10px;
  }

  .back-button {
    align-self: flex-start;
  }
}

@media (max-width: 480px) {
  .question-nav {
    grid-template-columns: repeat(6, 1fr);
  }

  .explain-button {
    width: 28px;
    justify-content: center;
    padding: 0;
  }

  .explain-button span {
    display: none;
  }

  .quiz-day-card {
    flex-wrap: wrap;
  }

  .quiz-day-main {
    flex-basis: calc(100% - 40px);
  }

  .quiz-day-status {
    width: 100%;
    flex-direction: row;
    align-items: baseline;
    justify-content: space-between;
    padding: 9px 0 0;
    border-top: 1px dashed var(--line);
    border-left: 0;
  }

  .result-footer {
    flex-direction: column;
  }

  .result-footer .secondary-button,
  .result-footer .primary-button {
    width: 100%;
  }
}
</style>
