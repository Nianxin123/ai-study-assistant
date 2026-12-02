const TYPE_LABELS = {
  pdf: 'PDF',
  docx: 'WORD',
  pptx: 'PPT',
  txt: 'TXT',
  md: 'MD',
}

const FILE_NAMES = {
  pdf: 'PDF 文档',
  docx: 'Word 文档',
  pptx: 'PowerPoint',
  txt: '文本文件',
  md: 'Markdown',
}

export function typeLabel(type) {
  return TYPE_LABELS[type] || String(type || 'FILE').toUpperCase()
}

export function fileTypeName(type) {
  return FILE_NAMES[type] || '文档'
}

export function parseDateOnly(value) {
  if (!value) return null
  const [year, month, day] = String(value).slice(0, 10).split('-').map(Number)
  if (!year || !month || !day) return null
  return new Date(year, month - 1, day)
}

export function todayISO() {
  const now = new Date()
  const year = now.getFullYear()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function todayLabel() {
  return new Intl.DateTimeFormat('zh-CN', {
    month: 'long',
    day: 'numeric',
    weekday: 'long',
  }).format(new Date())
}

export function headerDate() {
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
    weekday: 'short',
  }).format(new Date())
}

export function monthDay(value) {
  const date = parseDateOnly(value)
  if (!date) return ''
  return new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit' })
    .format(date)
    .replace(/\//g, '.')
}

export function longDate(value) {
  const date = parseDateOnly(value)
  if (!date) return ''
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
  }).format(date)
}

export function shortWeekday(value) {
  const date = parseDateOnly(value)
  if (!date) return ''
  return new Intl.DateTimeFormat('zh-CN', { weekday: 'short' }).format(date)
}

export function clockTime(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date)
}

export function formatNumber(value) {
  return new Intl.NumberFormat('zh-CN').format(Number(value) || 0)
}

export function compactNumber(value) {
  const number = Number(value) || 0
  if (number >= 10000) return `${(number / 10000).toFixed(1)} 万`
  if (number >= 1000) return `${(number / 1000).toFixed(1)}k`
  return String(number)
}

export function fileMeta(doc) {
  if (!doc) return ''
  const pieces = [fileTypeName(doc.file_type)]
  if (doc.file_type === 'pptx') {
    pieces.push(`${doc.page_count} 张`)
  } else if (doc.file_type === 'pdf') {
    pieces.push(`${doc.page_count} 页`)
  } else {
    pieces.push(`约 ${doc.page_count} 页`)
  }
  pieces.push(`${compactNumber(doc.char_count)} 字`)
  return pieces.join(' · ')
}

export function generatedLabel(value) {
  return value === 'llm' ? 'AI 编排' : '本地编排'
}
