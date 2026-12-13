import { todayDayIndex, todayIso } from "./state.js";

let accessToken = "";

export function setAccessToken(token) {
  accessToken = token;
}

function signalUnauthorized() {
  if (!accessToken) return;
  accessToken = "";
  window.dispatchEvent(new Event("studyflow:auth-expired"));
}

async function request(url, options = {}) {
  const isFormData = options.body instanceof FormData;
  const headers = isFormData
    ? { ...(options.headers || {}) }
    : { "Content-Type": "application/json", ...(options.headers || {}) };
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;

  const res = await fetch(url, { ...options, headers });
  const text = await res.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { raw: text };
    }
  }
  if (!res.ok) {
    if (res.status === 401) signalUnauthorized();
    const error = new Error(data?.error || `Request failed (${res.status})`);
    error.status = res.status;
    error.code = data?.code || "";
    throw error;
  }
  return data;
}

async function requestBlob(url) {
  const headers = {};
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  const res = await fetch(url, { headers });
  if (!res.ok) {
    if (res.status === 401) signalUnauthorized();
    const text = await res.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = null;
    }
    throw new Error(data?.error || `Request failed (${res.status})`);
  }
  return res.blob();
}

export const api = {
  authConfig: () => request("/api/auth/config"),
  getSupportConfig: () => request("/api/support/config"),
  submitSupportMessage: (kind, payload) =>
    request(`/api/support/${kind}`, { method: "POST", body: JSON.stringify(payload) }),
  logout: () => request("/api/auth/logout", { method: "POST", body: "{}" }),
  emailSignup: (payload) => request("/api/auth/signup", { method: "POST", body: JSON.stringify(payload) }),
  emailLogin: (payload) => request("/api/auth/login", { method: "POST", body: JSON.stringify(payload) }),
  googleLogin: (payload) => request("/api/auth/google-login", { method: "POST", body: JSON.stringify(payload) }),
  linkGoogle: (payload) => request("/api/auth/link-google", { method: "POST", body: JSON.stringify(payload) }),
  linkEmailPassword: (payload) =>
    request("/api/auth/link-email-password", { method: "POST", body: JSON.stringify(payload) }),
  verifyEmail: (token) => request("/api/auth/verify", { method: "POST", body: JSON.stringify({ token }) }),
  requestPasswordReset: (email) =>
    request("/api/auth/forgot-password", { method: "POST", body: JSON.stringify({ email }) }),
  resetPassword: (token, password) =>
    request("/api/auth/reset-password", { method: "POST", body: JSON.stringify({ token, password }) }),
  bootstrap: () => request(`/api/bootstrap?today=${todayIso()}`),
  getGuide: () => request("/api/guide"),
  getNoteFile: (id) => requestBlob(`/api/files/${id}`),
  exportBackup: () => requestBlob("/api/export"),
  applyPreset: (preset) =>
    request("/api/preset", { method: "POST", body: JSON.stringify({ preset, today: todayIso() }) }),
  updateSettings: (payload) => request("/api/settings", { method: "PUT", body: JSON.stringify(payload) }),
  createSubject: (payload) => request("/api/subjects", { method: "POST", body: JSON.stringify(payload) }),
  deleteSubject: (id) => request(`/api/subjects/${id}`, { method: "DELETE" }),

  createSlot: (label) => request("/api/timetable/slots", { method: "POST", body: JSON.stringify({ label }) }),
  deleteSlot: (id) => request(`/api/timetable/slots/${id}`, { method: "DELETE" }),
  saveTimetable: (slots, cells) =>
    request("/api/timetable", { method: "PUT", body: JSON.stringify({ slots, cells }) }),
  setTimetableCompletion: (slotId, completed) =>
    request("/api/timetable/completions", {
      method: "POST",
      body: JSON.stringify({
        slot_id: slotId,
        completed,
        activity_date: todayIso(),
        day_index: todayDayIndex(),
      }),
    }),

  createGoal: (payload) => request("/api/goals", { method: "POST", body: JSON.stringify(payload) }),
  updateGoal: (id, payload) => request(`/api/goals/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteGoal: (id) => request(`/api/goals/${id}`, { method: "DELETE" }),

  createTodo: (payload) => request("/api/todos", { method: "POST", body: JSON.stringify(payload) }),
  updateTodo: (id, payload) => request(`/api/todos/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteTodo: (id) => request(`/api/todos/${id}`, { method: "DELETE" }),
  clearCompletedTodos: () => request("/api/todos/clear-completed", { method: "POST", body: "{}" }),

  createFolder: (payload) => request("/api/folders", { method: "POST", body: JSON.stringify(payload) }),
  updateFolder: (id, payload) => request(`/api/folders/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteFolder: (id) => request(`/api/folders/${id}`, { method: "DELETE" }),

  createMarkdownNote: (payload) => request("/api/notes/markdown", { method: "POST", body: JSON.stringify(payload) }),
  uploadNoteFile: (formData) => request("/api/notes/upload", { method: "POST", body: formData }),
  updateNote: (id, payload) => request(`/api/notes/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteNote: (id) => request(`/api/notes/${id}`, { method: "DELETE" }),

  createSyllabusTopic: (payload) => request("/api/syllabus", { method: "POST", body: JSON.stringify(payload) }),
  updateSyllabusTopic: (id, payload) => request(`/api/syllabus/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteSyllabusTopic: (id) => request(`/api/syllabus/${id}`, { method: "DELETE" }),

  createSession: (payload) => request("/api/sessions", { method: "POST", body: JSON.stringify(payload) }),
  createMock: (payload) => request("/api/mocks", { method: "POST", body: JSON.stringify(payload) }),
  deleteMock: (id) => request(`/api/mocks/${id}`, { method: "DELETE" }),
};
