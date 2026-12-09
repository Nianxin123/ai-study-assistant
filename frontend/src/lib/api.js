const API_BASE = import.meta.env.VITE_API_BASE || '/api'

function errorMessage(data, fallback) {
  if (!data) return fallback
  if (typeof data.detail === 'string') return data.detail
  if (Array.isArray(data.detail)) {
    return data.detail
      .map((item) => item.msg || item.message || JSON.stringify(item))
      .join('；')
  }
  if (typeof data.message === 'string') return data.message
  return fallback
}

async function request(path, options = {}) {
  let response
  try {
    response = await fetch(`${API_BASE}${path}`, options)
  } catch {
    throw new Error('连接不上后端服务，请确认 FastAPI 已在 8000 端口启动。')
  }

  const contentType = response.headers.get('content-type') || ''
  const data = contentType.includes('application/json')
    ? await response.json()
    : await response.text()

  if (!response.ok) {
    throw new Error(errorMessage(data, `请求失败（${response.status}）`))
  }
  return data
}

function projectQuery(projectId) {
  return projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''
}

export const api = {
  listProjects() {
    return request('/projects')
  },

  createProject(name) {
    return request('/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name }),
    })
  },

  deleteProject(projectId) {
    return request(`/projects/${projectId}`, { method: 'DELETE' })
  },

  listDocuments(projectId = null) {
    return request(`/documents${projectQuery(projectId)}`)
  },

  uploadDocument(file, projectId = null) {
    const form = new FormData()
    form.append('file', file)
    return request(`/documents${projectQuery(projectId)}`, {
      method: 'POST',
      body: form,
    })
  },

  deleteDocument(docId) {
    return request(`/documents/${docId}`, { method: 'DELETE' })
  },

  getPlan(projectId = null) {
    return request(`/plan${projectQuery(projectId)}`)
  },

  generatePlan({ projectId = null, daysCount = 7, startDate = null, documentIds = null } = {}) {
    return request('/plan/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        project_id: projectId,
        days_count: daysCount,
        start_date: startDate,
        document_ids: documentIds,
      }),
    })
  },

  toggleTask(planId, taskId, completed) {
    return request(`/plan/${planId}/tasks/${taskId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ completed }),
    })
  },

  chat(question, documentIds = null, projectId = null) {
    return request('/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        project_id: projectId,
        question,
        document_ids: documentIds,
      }),
    })
  },

  getGraph(projectId = null) {
    return request(`/graph${projectQuery(projectId)}`)
  },

  generateGraph({ projectId = null, documentIds = null } = {}) {
    return request('/graph/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ project_id: projectId, document_ids: documentIds }),
    })
  },

  getChatHistory(projectId = null) {
    return request(`/chat/history${projectQuery(projectId)}`)
  },

  getQuiz(projectId = null) {
    return request(`/quiz${projectQuery(projectId)}`)
  },

  generateQuiz({
    projectId = null,
    documentIds = null,
    count = 5,
    difficulty = 'medium',
    questionType = 'short',
    dayIndex = null,
    regenerate = false,
  } = {}) {
    return request('/quiz/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        project_id: projectId,
        document_ids: documentIds,
        count,
        difficulty,
        question_type: questionType,
        day_index: dayIndex,
        regenerate,
      }),
    })
  },

  getDayQuiz(dayIndex, projectId = null) {
    return request(`/quiz/days/${dayIndex}${projectQuery(projectId)}`)
  },

  gradeQuiz(quizId, answers, projectId = null) {
    return request(`/quiz/${quizId}/grade`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ project_id: projectId, answers }),
    })
  },

  getQuizAttempt(attemptId, projectId = null) {
    return request(`/quiz/attempts/${attemptId}${projectQuery(projectId)}`)
  },

  clearChatHistory(projectId = null) {
    return request(`/chat/history${projectQuery(projectId)}`, { method: 'DELETE' })
  },

  getSettings() {
    return request('/settings')
  },

  saveSettings(payload) {
    return request('/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  },
}
