import { getIdToken } from './auth.js'

// --- network activity hook (สำหรับ top loading bar) ---
const netListeners = new Set()
export function onNetActivity(fn) { netListeners.add(fn); return () => netListeners.delete(fn) }
const emitNet = (d) => netListeners.forEach((fn) => fn(d))

async function req(method, path, body) {
  emitNet(1)
  try {
    const res = await fetch(`/api${path}`, {
      method,
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${getIdToken() || ''}`,
      },
      body: body ? JSON.stringify(body) : undefined,
    })
    const text = await res.text()
    let data
    try { data = text ? JSON.parse(text) : {} } catch { data = { detail: text } }
    if (!res.ok) throw new Error(data.detail || data.message || `HTTP ${res.status}`)
    return data
  } finally {
    emitNet(-1)
  }
}

// ดาวน์โหลดไฟล์ (ต้องแนบ token จึงใช้ <a href> ตรง ๆ ไม่ได้)
async function download(path, fallbackName, body) {
  emitNet(1)
  try {
    const res = await fetch(`/api${path}`, {
      method: body ? 'POST' : 'GET',
      headers: { Authorization: `Bearer ${getIdToken() || ''}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    })
    if (!res.ok) {
      let msg = `HTTP ${res.status}`
      try { msg = (await res.json()).detail || msg } catch { /* ไม่ใช่ JSON */ }
      throw new Error(msg)
    }
    const m = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') || '')
    const a = document.createElement('a')
    a.href = URL.createObjectURL(await res.blob())
    a.download = m ? m[1] : fallbackName
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 10000)
  } finally {
    emitNet(-1)
  }
}

export const api = {
  get: (p) => req('GET', p),
  post: (p, b) => req('POST', p, b),
  patch: (p, b) => req('PATCH', p, b),
  del: (p) => req('DELETE', p),

  me: () => req('GET', '/me'),
  search: (q) => req('GET', '/search?q=' + encodeURIComponent(q)),
  dashboard: (range = 30) => req('GET', `/dashboard?range=${range}`),
  dashboardAnalytics: (range = 30) => req('GET', `/dashboard/analytics?range=${range}`),
  behaviorAnalytics: (days = 30) => req('GET', `/analytics/behavior?days=${days}`),

  richmenus: () => req('GET', '/richmenus'),
  richmenuUsage: () => req('GET', '/richmenu/usage'),
  slipMenuDiagnose: () => req('GET', '/richmenu/slip-diagnose'),
  slipMenuRepair: (apply, limit = 60) => req('POST', '/richmenu/slip-repair', { apply, limit }),
  createMenu: (payload) => req('POST', '/richmenu/create', payload),
  uploadMenuImage: (rid, imageBase64) => req('POST', `/richmenu/${rid}/image`, { imageBase64 }),
  setDefaultMenu: (richMenuId) => req('POST', '/richmenu/default', { richMenuId }),
  clearDefaultMenu: () => req('DELETE', '/richmenu/default'),
  deleteMenu: (rid) => req('DELETE', `/richmenu/${rid}`),
  assignMenu: (payload) => req('POST', '/richmenu/assign', payload),
  syncMenu: (payload) => req('POST', '/richmenu/sync', payload),
  richmenuHistory: (qs = {}) => req('GET', '/richmenu/history?' + new URLSearchParams(qs)),
  setMenuGemini: (rid, payload) => req('POST', `/richmenu/${rid}/gemini`, payload),

  users: (qs = {}) => req('GET', '/users?' + new URLSearchParams(qs)),
  userDetail: (uid) => req('GET', `/users/${uid}`),
  userTimeline: (uid) => req('GET', `/users/${uid}/timeline`),
  userNotes: (uid) => req('GET', `/users/${uid}/notes`),
  addUserNote: (uid, payload) => req('POST', `/users/${uid}/notes`, payload),
  delUserNote: (uid, nid) => req('DELETE', `/users/${uid}/notes/${nid}`),
  mergeUsers: (payload) => req('POST', '/users/merge', payload),
  pipeline: () => req('GET', '/pipeline'),
  importUsers: (payload) => req('POST', '/users/import', payload),
  importMapped: (payload) => req('POST', '/users/import-mapped', payload),
  refreshProfiles: (payload) => req('POST', '/users/refresh-profile', payload),
  usersBackfill: () => req('POST', '/users/backfill'),
  syncFollowers: () => req('POST', '/users/sync-followers'),
  updateUser: (uid, patch) => req('PATCH', `/users/${uid}`, patch),
  bulkTag: (payload) => req('POST', '/users/bulk-tag', payload),
  exportUsersUrl: (qs = {}) => `/api/export/users?` + new URLSearchParams(qs),

  fields: () => req('GET', '/fields'),
  saveField: (payload) => req('POST', '/fields', payload),
  delField: (key) => req('DELETE', `/fields/${key}`),

  links: () => req('GET', '/links'),
  createLink: (payload) => req('POST', '/links', payload),
  linkStats: (code) => req('GET', `/links/${code}/stats`),
  delLink: (code) => req('DELETE', `/links/${code}`),

  automations: () => req('GET', '/automations'),
  saveAutomation: (payload) => req('POST', '/automations', payload),
  delAutomation: (id) => req('DELETE', `/automations/${id}`),

  validateMsg: (messages) => req('POST', '/message/validate', { messages }),
  push: (payload) => req('POST', '/message/push', payload),
  bulkSend: (payload) => req('POST', '/message/bulk', payload),
  broadcast: (payload) => req('POST', '/message/broadcast', payload),
  multicastDb: (payload) => req('POST', '/message/multicast-from-db', payload),
  broadcastHistory: () => req('GET', '/broadcasts'),
  broadcastClicks: (bid) => req('GET', `/broadcasts/${bid}/clicks`),

  quota: () => req('GET', '/stats/quota'),
  insight: (date) => req('GET', '/stats/insight' + (date ? `?date=${date}` : '')),
  statsHistory: (days = 30) => req('GET', `/stats/history?days=${days}`),
  followStats: (days = 14) => req('GET', `/stats/follows?days=${days}`),
  funnel: (tag = '') => req('GET', `/stats/funnel${tag ? `?tag=${tag}` : ''}`),

  events: (qs = {}) => req('GET', '/events?' + new URLSearchParams(qs)),
  operations: () => req('GET', '/operations'),

  admins: () => req('GET', '/admins'),
  addAdmin: (payload) => req('POST', '/admins', payload),
  delAdmin: (uid) => req('DELETE', `/admins/${uid}`),

  registrations: (qs = {}) => req('GET', '/registrations?' + new URLSearchParams(qs)),
  registrationsSummary: () => req('GET', '/registrations/summary'),
  registrationUserIds: (qs = {}) => req('GET', '/registrations/userids?' + new URLSearchParams(qs)),
  exportRegistrations: (qs = {}) => download('/registrations/export?' + new URLSearchParams(qs), 'registrations'),
  registration: (id) => req('GET', `/registrations/${id}`),
  registrationHistory: (id) => req('GET', `/registrations/${id}/history`),
  registrationDuplicates: () => req('GET', '/registrations/duplicates'),
  updateRegistration: (id, patch) => req('PATCH', `/registrations/${id}`, patch),
  setRegistrationRereg: (id, on) => req('POST', `/registrations/${id}/rereg`, { on }),
  deleteRegistration: (id) => req('DELETE', `/registrations/${id}`),
  importRegistrations: (payload) => req('POST', '/registrations/import', payload),
  retagRegistrations: () => req('POST', '/registrations/retag'),
  reconcile: () => req('GET', '/reconcile'),
  reconcileMarkPaid: (ids) => req('POST', '/reconcile/mark-paid', { ids }),

  classes: (qs = {}) => req('GET', '/classes?' + new URLSearchParams(qs)),
  saveClass: (payload) => req('POST', '/classes', payload),
  delClass: (id) => req('DELETE', `/classes/${id}`),
  classDetail: (id) => req('GET', `/classes/${id}`),
  classAssign: (id, payload) => req('POST', `/classes/${id}/assign`, payload),
  classAttendance: (id, payload) => req('POST', `/classes/${id}/attendance`, payload),
  classMessage: (id, text) => req('POST', `/classes/${id}/message`, { text }),
  revenueReport: (qs = {}) => req('GET', '/reports/revenue?' + new URLSearchParams(qs)),
  revenueReportUrl: (qs = {}) => '/api/reports/revenue?' + new URLSearchParams({ ...qs, format: 'csv' }),
  userExport: (uid) => req('GET', `/users/${uid}/export`),
  userForget: (uid, confirm) => req('POST', `/users/${uid}/forget`, { confirm }),

  tasks: (qs = {}) => req('GET', '/tasks?' + new URLSearchParams(qs)),
  tasksSummary: () => req('GET', '/tasks/summary'),
  createTask: (payload) => req('POST', '/tasks', payload),
  createTasksBulk: (payload) => req('POST', '/tasks/bulk', payload),
  updateTask: (id, patch) => req('PATCH', `/tasks/${id}`, patch),
  delTask: (id) => req('DELETE', `/tasks/${id}`),
  registrationPushPreview: (qs = {}) => req('GET', '/registrations/push/preview?' + new URLSearchParams(qs)),
  messageRegistrations: (payload) => req('POST', '/registrations/message', payload),

  slipSummary: () => req('GET', '/slips/summary'),
  exportSlipSummary: (format, ids) => download('/slips/summary/export', `slips.${format}`, { format, ids }),
  slips: (status = '') => req('GET', '/slips' + (status ? `?status=${status}` : '')),
  updateSlip: (id, payload) => req('POST', `/slips/${id}`, payload),
  slipsMaintenance: () => req('GET', '/slips/maintenance'),
  slipsReprocess: (limit = 25, offline = true) => req('POST', '/slips/reprocess', { limit, offline }),
  slipsTriage: (limit = 8, offset = 0) => req('POST', '/slips/triage', { limit, offset }),
  payAccounts: () => req('GET', '/payment-accounts'),
  savePayAccount: (payload) => req('POST', '/payment-accounts', payload),
  delPayAccount: (id) => req('DELETE', `/payment-accounts/${id}`),
  settings: () => req('GET', '/settings'),
  devCommands: () => req('GET', '/dev-commands'),
  setSetting: (key, value) => req('POST', '/settings', { key, value }),

  health: () => req('GET', '/health?deep=1'),
  backupNow: () => req('POST', '/backup/now'),
  telegramTest: () => req('POST', '/telegram/test'),
  backupList: () => req('GET', '/backup/list'),
  backupGet: (id) => req('GET', `/backup/${id}`),

  autoReplies: () => req('GET', '/auto-replies'),
  saveAutoReply: (payload) => req('POST', '/auto-replies', payload),
  delAutoReply: (id) => req('DELETE', `/auto-replies/${id}`),
  insightGaps: (days = 14) => req('GET', `/insights/gaps?days=${days}`),
  kb: () => req('GET', '/kb'),
  saveKb: (payload) => req('POST', '/kb', payload),
  delKb: (id) => req('DELETE', `/kb/${id}`),
  kbGaps: (days = 14) => req('GET', `/kb/gaps?days=${days}`),
  kbAutogenStatus: () => req('GET', '/kb/autogen/status'),
  smartAnswersConfig: () => req('GET', '/smart-answers/config'),
  smartAnswersTest: (text, userId, config) => req('POST', '/smart-answers/test', { text, userId, config }),
  questionAnalysis: (days = 30, refresh = 0) => req('GET', `/kb/question-analysis?days=${days}&refresh=${refresh}`),
  kbTeach: (refresh = 0) => req('GET', `/kb/teach?refresh=${refresh}`),
  kbTeachSave: (key, answer, title) => req('POST', '/kb/teach', { key, answer, title }),
  kbTeachDismiss: (key) => req('POST', '/kb/teach/dismiss', { key }),
  kbAutogenRun: (count = 3) => req('POST', '/kb/autogen/run', { count }),
  richmenuAutoUnregisteredRun: () => req('POST', '/richmenu/auto-unregistered/run'),
  nonFriends: () => req('GET', '/registrations/nonfriends'),
  flagNonFriends: () => req('POST', '/registrations/nonfriends/flag'),

  postbackClicks: (days = 30, data = '') => req('GET', `/postbacks/clicks?days=${days}&data=${encodeURIComponent(data)}`),
  postbacks: () => req('GET', '/postbacks'),
  savePostback: (payload) => req('POST', '/postbacks', payload),
  importPostbacks: (codes) => req('POST', '/postbacks/import', { codes }),
  delPostback: (id) => req('DELETE', `/postbacks/${id}`),

  scheduled: () => req('GET', '/scheduled'),
  schedule: (payload) => req('POST', '/scheduled', payload),
  cancelScheduled: (id) => req('DELETE', `/scheduled/${id}`),

  segments: () => req('GET', '/segments'),
  saveSegment: (payload) => req('POST', '/segments', payload),
  segmentCount: (id) => req('GET', `/segments/${id}/count`),
  delSegment: (id) => req('DELETE', `/segments/${id}`),

  narrowcast: (payload) => req('POST', '/message/narrowcast', payload),
  resolveTarget: (payload) => req('POST', '/target/resolve', payload),

  inbox: (qs = {}) => req('GET', '/inbox?' + new URLSearchParams(qs)),
  inboxTags: () => req('GET', '/inbox/meta/tags'),
  thread: (uid, qs = {}) => req('GET', `/inbox/${uid}?` + new URLSearchParams(qs)),
  threadRead: (uid) => req('POST', `/inbox/${uid}/read`),
  threadPause: (uid, paused) => req('POST', `/inbox/${uid}/pause`, { paused }),
  threadAssign: (uid, to) => req('POST', `/inbox/${uid}/assign`, { to }),
  threadSend: (uid, messages) => req('POST', `/inbox/${uid}/send`, { messages }),
}
