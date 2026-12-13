export const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
export const DAYS_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export const state = {
  view: "dashboard",
  settings: {},
  subjects: [],
  timetable: { slots: [], cells: [] },
  goals: [],
  todos: [],
  folders: [],
  notes: [],
  syllabus: [],
  sessions: [],
  studyStats: { focus_streak_days: 0, schedule_streak_days: 0, study_history: [] },
  accountStartedDate: "",
  completedTimetableSlots: [],
  user: null,
  mocks: [],
  server: { lan_url: "", local_url: "" },
  ui: {
    timetableEditMode: false,
    goalsScope: "all",
    goalsFilter: "all",
    todosFilter: "all",
    selectedFolderId: null,
    notesSearch: "",
    syllabusSubjectFilter: "all",
    studyHistoryExpanded: false,
  },
};

export function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function todayIso() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export function todayDayIndex() {
  // Monday = 0 ... Sunday = 6
  return (new Date().getDay() + 6) % 7;
}

export function getSubject(id) {
  return state.subjects.find((s) => Number(s.id) === Number(id)) || null;
}

export function subjectBadge(subjectId) {
  const s = getSubject(subjectId);
  if (!s) return "";
  return `<span class="badge" style="background:${esc(s.bg_tint)};color:${esc(s.color)};border:1px solid ${esc(s.color)}33;">
    <span style="width:7px;height:7px;border-radius:50%;background:${esc(s.color)};"></span>
    ${esc(s.name)}
  </span>`;
}

export function daysUntil(isoDate) {
  if (!isoDate) return null;
  const target = new Date(`${isoDate}T00:00:00`);
  const now = new Date(`${todayIso()}T00:00:00`);
  return Math.round((target - now) / (1000 * 60 * 60 * 24));
}

export function formatBytes(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx++;
  }
  return `${val.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

export function toast(message, kind = "default") {
  const stack = document.getElementById("toast-stack");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 3000);
}

export function openModal(title, bodyHtml, onMount) {
  const root = document.getElementById("modal-root");
  root.innerHTML = `
    <div class="modal-panel">
      <div class="modal-header">
        <h3 style="margin:0;font-size:18px;">${esc(title)}</h3>
        <button class="icon-btn" id="modal-close-btn" aria-label="Close modal">✕</button>
      </div>
      <div id="modal-body">${bodyHtml}</div>
    </div>
  `;
  root.classList.remove("hidden");
  const close = () => {
    root.classList.add("hidden");
    root.innerHTML = "";
  };
  document.getElementById("modal-close-btn").onclick = close;
  root.onclick = (e) => {
    if (e.target === root) close();
  };
  if (onMount) onMount(close);
  return close;
}

export function renderMarkdown(md) {
  const safe = esc(md || "");
  const lines = safe.split(/\r?\n/);
  const out = [];
  let inList = false;
  for (const line of lines) {
    let formatted = line
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/\*(.+?)\*/g, "<em>$1</em>")
      .replace(/`(.+?)`/g, "<code>$1</code>");
    if (formatted.startsWith("### ")) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h3>${formatted.slice(4)}</h3>`);
    } else if (formatted.startsWith("## ")) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h2>${formatted.slice(3)}</h2>`);
    } else if (formatted.startsWith("# ")) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h1>${formatted.slice(2)}</h1>`);
    } else if (formatted.startsWith("- ")) {
      if (!inList) { out.push("<ul>"); inList = true; }
      out.push(`<li>${formatted.slice(2)}</li>`);
    } else if (formatted.trim() === "") {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push("<br/>");
    } else {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<p style="margin:4px 0;">${formatted}</p>`);
    }
  }
  if (inList) out.push("</ul>");
  return out.join("");
}
