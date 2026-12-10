async function request(url, options = {}) {
  const isFormData = options.body instanceof FormData;
  const headers = isFormData
    ? { ...(options.headers || {}) }
    : { "Content-Type": "application/json", ...(options.headers || {}) };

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
    throw new Error(data?.error || `Request failed (${res.status})`);
  }
  return data;
}

export const api = {
  bootstrap: () => request("/api/bootstrap"),
  getGuide: () => request("/api/guide"),
  applyPreset: (preset) => request("/api/preset", { method: "POST", body: JSON.stringify({ preset }) }),
  updateSettings: (payload) => request("/api/settings", { method: "PUT", body: JSON.stringify(payload) }),
  createSubject: (payload) => request("/api/subjects", { method: "POST", body: JSON.stringify(payload) }),
  deleteSubject: (id) => request(`/api/subjects/${id}`, { method: "DELETE" }),

  createSlot: (label) => request("/api/timetable/slots", { method: "POST", body: JSON.stringify({ label }) }),
  deleteSlot: (id) => request(`/api/timetable/slots/${id}`, { method: "DELETE" }),
  saveTimetable: (slots, cells) =>
    request("/api/timetable", { method: "PUT", body: JSON.stringify({ slots, cells }) }),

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
