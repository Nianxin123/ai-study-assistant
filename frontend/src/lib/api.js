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

export const api = {
  listDocuments() {
    return request('/documents')
  },

  uploadDocument(file) {
    const form = new FormData()
    form.append('file', file)
    return request('/documents', { method: 'POST', body: form })
  },

  deleteDocument(docId) {
    return request(`/documents/${docId}`, { method: 'DELETE' })
  },

  getPlan() {
    return request('/plan')
  },

  generatePlan({ daysCount = 7, startDate = null, documentIds = null } = {}) {
    return request('/plan/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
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

  chat(question, documentIds = null) {
    return request('/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, document_ids: documentIds }),
    })
  },

  getChatHistory() {
    return request('/chat/history')
  },

  clearChatHistory() {
    return request('/chat/history', { method: 'DELETE' })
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
