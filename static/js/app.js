import { api } from "./api.js";
import { hydrateIcons, icon } from "./icons.js";
import { daysUntil, esc, getSubject, openModal, state, toast } from "./state.js";
import { renderDashboard } from "./views/dashboard.js";
import { renderGoals } from "./views/goals.js";
import { renderMocks } from "./views/mocks.js";
import { renderNotes } from "./views/notes.js";
import { renderSyllabus } from "./views/syllabus.js";
import { renderTimetable } from "./views/timetable.js";
import { renderTodos } from "./views/todos.js";

const VIEW_META = {
  dashboard: { title: "Dashboard", subtitle: "Your daily study mission brief" },
  timetable: { title: "Study Timetable", subtitle: "Design your grid and view it in vibrant colour" },
  goals: { title: "Goals Tracker", subtitle: "Daily, Weekly, and Monthly milestones with checkboxes" },
  todos: { title: "To-Do List", subtitle: "Capture study tasks by priority" },
  notes: { title: "Notes Vault", subtitle: "Organize nested folders, Markdown notes & uploads" },
  syllabus: { title: "Syllabus & Revision", subtitle: "Chapter mastery and spaced repetition queue" },
  mocks: { title: "Test & Mock Tracker", subtitle: "Track scores, accuracy, and weak topics" },
};

// Persistent Focus Timer state (supports hours, minutes, seconds!)
const timer = {
  totalSeconds: 25 * 60,
  secondsLeft: 25 * 60,
  presetKey: "25m",
  running: false,
  intervalId: null,
  subjectId: null,
};

function formatHMS(totalSec) {
  const s = Math.max(0, Math.floor(totalSec));
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = s % 60;
  return `${String(hrs).padStart(2, "0")}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function formatReadableDuration(totalSec) {
  const hrs = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  const parts = [];
  if (hrs) parts.push(`${hrs}h`);
  if (mins) parts.push(`${mins}m`);
  if (secs || !parts.length) parts.push(`${secs}s`);
  return parts.join(" ");
}

function renderSidebarWidgets() {
  const title = (state.settings.workspace_title || "STUDYFLOW").toUpperCase();
  const brandEl = document.getElementById("brand-title");
  if (brandEl) brandEl.textContent = title;
  document.title = `${title} — Interactive Study Planner`;

  const days = daysUntil(state.settings.exam_date);
  const cd = document.getElementById("sidebar-countdown");
  cd.innerHTML = `
    <div class="countdown-top">
      <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(state.settings.exam_name || "My Target Goal")}</span>
      <span>🔥 ${esc(state.settings.streak_days || "1")}d</span>
    </div>
    <div class="countdown-days">${days !== null ? `${Math.max(0, days)} Days Left` : "Set Date"}</div>
    <div class="countdown-meta">
      <span>Target: ${esc(state.settings.exam_date || "Not set")}</span>
    </div>
  `;

  const pendingGoals = state.goals.filter((g) => !g.completed).length;
  const pendingTodos = state.todos.filter((t) => !t.completed).length;
  document.getElementById("nav-goals-badge").textContent = pendingGoals ? String(pendingGoals) : "";
  document.getElementById("nav-todos-badge").textContent = pendingTodos ? String(pendingTodos) : "";

  renderMiniTimer();
}

function renderMiniTimer() {
  const el = document.getElementById("mini-timer");
  el.classList.toggle("is-running", timer.running);
  const subj = timer.subjectId ? getSubject(timer.subjectId) : null;
  const presets = [
    { key: "25m", label: "25m", secs: 25 * 60 },
    { key: "50m", label: "50m", secs: 50 * 60 },
    { key: "80m", label: "1h20m", secs: 80 * 60 },
    { key: "custom", label: "Custom", secs: null },
  ];

  el.innerHTML = `
    <div class="mini-timer-head">
      <span style="display:flex;align-items:center;gap:6px;">
        ${timer.running ? '<span class="timer-live-dot"></span>' : ""}
        FOCUS TIMER
      </span>
      <span style="font-size:11px;color:var(--primary);">${esc(formatReadableDuration(timer.totalSeconds))}</span>
    </div>

    <div class="mini-timer-clock">${formatHMS(timer.secondsLeft)}</div>

    <div class="timer-preset-pills">
      ${presets
        .map(
          (p) => `
          <button type="button" class="timer-chip ${timer.presetKey === p.key ? "active" : ""}" data-tpreset="${p.key}" data-secs="${p.secs ?? ""}">
            ${p.label}
          </button>`
        )
        .join("")}
    </div>

    <button type="button" id="timer-subj-picker" class="timer-subj-btn">
      <span style="display:flex;align-items:center;gap:7px;overflow:hidden;">
        <span style="width:9px;height:9px;border-radius:50%;background:${subj ? esc(subj.color) : "var(--primary)"};flex-shrink:0;"></span>
        <span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${subj ? esc(subj.name) : "General Study"}</span>
      </span>
      <span style="font-size:11px;color:var(--text-muted);">Change</span>
    </button>

    <div class="mini-timer-controls">
      <button id="timer-toggle" class="btn btn-primary btn-sm" style="flex:1;">
        ${timer.running ? icon("pause", 13) : icon("play", 13)} ${timer.running ? "Pause" : "Start"}
      </button>
      <button id="timer-reset" class="btn btn-secondary btn-sm" title="Reset">${icon("refresh", 13)}</button>
      <button id="timer-log-now" class="btn btn-success btn-sm" title="Log session now">Log</button>
    </div>
  `;

  el.querySelectorAll("[data-tpreset]").forEach((btn) => {
    btn.onclick = () => {
      const key = btn.dataset.tpreset;
      if (key === "custom") {
        openCustomTimerModal();
        return;
      }
      stopTimer();
      timer.presetKey = key;
      timer.totalSeconds = Number(btn.dataset.secs);
      timer.secondsLeft = timer.totalSeconds;
      renderMiniTimer();
    };
  });

  document.getElementById("timer-subj-picker").onclick = () => openTimerSubjectModal();

  document.getElementById("timer-toggle").onclick = () => {
    if (timer.running) stopTimer();
    else startTimer();
    renderMiniTimer();
  };
  document.getElementById("timer-reset").onclick = () => {
    stopTimer();
    timer.secondsLeft = timer.totalSeconds;
    renderMiniTimer();
  };
  document.getElementById("timer-log-now").onclick = async () => {
    const elapsedSecs = timer.totalSeconds - timer.secondsLeft;
    const mins = Math.max(1, Math.round((elapsedSecs > 30 ? elapsedSecs : timer.totalSeconds) / 60));
    await logTimerSession(mins);
    stopTimer();
    timer.secondsLeft = timer.totalSeconds;
    renderMiniTimer();
  };
}

function openCustomTimerModal() {
  const curH = Math.floor(timer.totalSeconds / 3600);
  const curM = Math.floor((timer.totalSeconds % 3600) / 60);
  const curS = timer.totalSeconds % 60;

  openModal(
    "Set Custom Focus Duration",
    `
    <form id="custom-timer-form" style="display:flex;flex-direction:column;gap:14px;">
      <p style="margin:0;font-size:13px;color:var(--text-muted);">
        Set any study block duration — 15 minutes, 1 hour 20 minutes, 2 hours, or down to the exact second.
      </p>
      <div style="display:flex;flex-wrap:wrap;gap:8px;">
        <button type="button" class="btn btn-secondary btn-sm ct-quick" data-h="0" data-m="45" data-s="0">45 mins</button>
        <button type="button" class="btn btn-secondary btn-sm ct-quick" data-h="1" data-m="20" data-s="0">1 hr 20 mins</button>
        <button type="button" class="btn btn-secondary btn-sm ct-quick" data-h="1" data-m="30" data-s="0">1 hr 30 mins</button>
        <button type="button" class="btn btn-secondary btn-sm ct-quick" data-h="2" data-m="0" data-s="0">2 hours</button>
      </div>
      <div class="grid-3">
        <div>
          <label style="font-size:12px;font-weight:700;">Hours</label>
          <input class="input" type="number" min="0" max="12" id="ct-hours" value="${curH}" />
        </div>
        <div>
          <label style="font-size:12px;font-weight:700;">Minutes</label>
          <input class="input" type="number" min="0" max="59" id="ct-mins" value="${curM}" />
        </div>
        <div>
          <label style="font-size:12px;font-weight:700;">Seconds</label>
          <input class="input" type="number" min="0" max="59" id="ct-secs" value="${curS}" />
        </div>
      </div>
      <div style="padding:12px;border-radius:12px;background:var(--surface-2);border:1.5px solid var(--border);display:flex;justify-content:space-between;align-items:center;">
        <span style="font-size:12px;font-weight:700;color:var(--text-muted);">PREVIEW</span>
        <span id="ct-preview" style="font-size:22px;font-weight:900;font-variant-numeric:tabular-nums;">${formatHMS(timer.totalSeconds)}</span>
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;">
        <button type="submit" class="btn btn-primary">Apply Timer</button>
      </div>
    </form>
  `,
    (close) => {
      const hInp = document.getElementById("ct-hours");
      const mInp = document.getElementById("ct-mins");
      const sInp = document.getElementById("ct-secs");
      const preview = document.getElementById("ct-preview");
      const calcTotal = () =>
        Math.max(0, Number(hInp.value || 0)) * 3600 +
        Math.max(0, Number(mInp.value || 0)) * 60 +
        Math.max(0, Number(sInp.value || 0));
      const refresh = () => {
        preview.textContent = formatHMS(calcTotal());
      };
      [hInp, mInp, sInp].forEach((inp) => (inp.oninput = refresh));
      document.querySelectorAll(".ct-quick").forEach((btn) => {
        btn.onclick = () => {
          hInp.value = btn.dataset.h;
          mInp.value = btn.dataset.m;
          sInp.value = btn.dataset.s;
          refresh();
        };
      });
      document.getElementById("custom-timer-form").onsubmit = (e) => {
        e.preventDefault();
        const total = calcTotal();
        if (total <= 0) {
          toast("Please enter at least 1 second", "error");
          return;
        }
        stopTimer();
        timer.presetKey = "custom";
        timer.totalSeconds = total;
        timer.secondsLeft = total;
        toast(`Focus timer set to ${formatReadableDuration(total)}`, "success");
        close();
        renderMiniTimer();
      };
    }
  );
}

function openTimerSubjectModal() {
  openModal(
    "Choose Focus Subject",
    `
    <div style="display:flex;flex-direction:column;gap:8px;">
      <button type="button" class="btn btn-secondary timer-pick-subj" data-id="" style="justify-content:flex-start;">
        <span style="width:10px;height:10px;border-radius:50%;background:var(--primary);"></span>
        General Study (No specific subject)
      </button>
      ${state.subjects
        .map(
          (s) => `
        <button type="button" class="btn btn-secondary timer-pick-subj" data-id="${s.id}" style="justify-content:flex-start;">
          <span style="width:10px;height:10px;border-radius:50%;background:${esc(s.color)};"></span>
          ${esc(s.name)}
        </button>`
        )
        .join("")}
    </div>
  `,
    (close) => {
      document.querySelectorAll(".timer-pick-subj").forEach((btn) => {
        btn.onclick = () => {
          timer.subjectId = btn.dataset.id ? Number(btn.dataset.id) : null;
          close();
          renderMiniTimer();
        };
      });
    }
  );
}

function startTimer() {
  if (timer.running) return;
  timer.running = true;
  timer.intervalId = setInterval(async () => {
    if (timer.secondsLeft > 0) {
      timer.secondsLeft -= 1;
      const clock = document.querySelector(".mini-timer-clock");
      if (clock) clock.textContent = formatHMS(timer.secondsLeft);
    } else {
      stopTimer();
      const mins = Math.max(1, Math.round(timer.totalSeconds / 60));
      await logTimerSession(mins);
      timer.secondsLeft = timer.totalSeconds;
      renderMiniTimer();
    }
  }, 1000);
}

function stopTimer() {
  timer.running = false;
  if (timer.intervalId) {
    clearInterval(timer.intervalId);
    timer.intervalId = null;
  }
}

async function logTimerSession(mins) {
  try {
    const created = await api.createSession({
      subject_id: timer.subjectId,
      duration_minutes: mins,
      mode: "focus",
    });
    state.sessions.push(created);
    toast(`Logged ${mins} mins of focused study!`, "success");
    if (state.view === "dashboard") renderCurrentView();
  } catch (err) {
    toast(err.message, "error");
  }
}

function navigate(view) {
  state.view = view;
  document.querySelectorAll(".nav-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.view === view);
  });
  document.getElementById("sidebar").classList.remove("open");
  document.getElementById("sidebar-backdrop").classList.add("hidden");
  renderCurrentView();
}

function renderCurrentView() {
  const meta = VIEW_META[state.view] || VIEW_META.dashboard;
  document.getElementById("page-title").textContent = meta.title;
  document.getElementById("page-subtitle").textContent = meta.subtitle;

  const root = document.getElementById("view-root");
  const actionsEl = document.getElementById("topbar-actions");
  renderSidebarWidgets();

  const rerender = () => renderCurrentView();
  if (state.view === "dashboard") renderDashboard(root, actionsEl, rerender, navigate);
  else if (state.view === "timetable") renderTimetable(root, actionsEl, rerender);
  else if (state.view === "goals") renderGoals(root, actionsEl, rerender);
  else if (state.view === "todos") renderTodos(root, actionsEl, rerender);
  else if (state.view === "notes") renderNotes(root, actionsEl, rerender);
  else if (state.view === "syllabus") renderSyllabus(root, actionsEl, rerender);
  else if (state.view === "mocks") renderMocks(root, actionsEl, rerender);
}

function applyTheme(theme) {
  const isDark = theme === "dark";
  document.body.classList.toggle("dark", isDark);
  const label = document.getElementById("theme-label");
  if (label) label.textContent = isDark ? "Light" : "Dark";
}

function openGuideModal(markSeen = false) {
  const steps = [
    ["Make It Yours", "Open Customize & Settings anytime to rename your exam/goal, pick a starter template (General, Competitive Exams, Coding Prep, or Blank), or add custom subject colours."],
    ["Colourful Timetable", "Open Timetable → Edit Timetable Grid. Type what to study, pick a colour tag, add custom time slots with the Time Picker, and save for a colourful weekly schedule."],
    ["Daily, Weekly & Monthly Goals + To-Dos", "Track short-term daily wins alongside weekly and monthly milestones using checkboxes and live progress bars."],
    ["Notes Vault (Folders & Uploads)", "Create nested folders (e.g. Science / Reproduction), write Markdown notes, or upload PDFs and handwritten note photos to preview anywhere."],
    ["Custom Focus Timer (HH:MM:SS)", "Use the sidebar Focus Timer with presets or set ANY custom hours, minutes, and seconds (like 1h 20m) to log study sessions directly to your chart."],
  ];

  openModal(
    `Welcome to ${state.settings.workspace_title || "StudyFlow"} — Quick Guide`,
    `
    <div style="display:flex;flex-direction:column;gap:10px;">
      <p style="margin:0 0 4px;font-size:13.5px;color:var(--text-muted);">
        Built for any exam, degree, or personal learning goal. Everything is saved locally in SQLite and fully customizable. (A full copy of these directions also lives in <strong>Notes Vault → Start Here — Guide</strong> and <code>GUIDE.md</code>.)
      </p>
      ${steps
        .map(
          ([title, desc], i) => `
        <div class="guide-step">
          <div class="guide-num">${i + 1}</div>
          <div>
            <div style="font-weight:800;font-size:14px;">${esc(title)}</div>
            <div style="font-size:12.5px;color:var(--text-muted);margin-top:2px;">${esc(desc)}</div>
          </div>
        </div>`
        )
        .join("")}
      <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px;margin-top:8px;">
        <button type="button" class="btn btn-secondary" id="guide-open-settings">${icon("settings", 14)} Choose Template / Exam Name</button>
        <button type="button" class="btn btn-primary" id="guide-done-btn">Let's Get Started!</button>
      </div>
    </div>
  `,
    (close) => {
      const dismiss = async () => {
        if (markSeen || state.settings.has_seen_guide === "0") {
          state.settings.has_seen_guide = "1";
          try {
            await api.updateSettings({ has_seen_guide: "1" });
          } catch {
            // ignore
          }
        }
        close();
      };
      document.getElementById("guide-done-btn").onclick = dismiss;
      document.getElementById("guide-open-settings").onclick = async () => {
        await dismiss();
        openSettingsModal();
      };
    }
  );
}

function openSettingsModal() {
  openModal(
    "Customize Workspace, Templates & Backup",
    `
    <div style="display:flex;flex-direction:column;gap:18px;">
      <form id="settings-form" style="display:flex;flex-direction:column;gap:12px;">
        <div class="grid-2">
          <div>
            <label style="font-size:12px;font-weight:700;">Workspace Brand Name</label>
            <input class="input" name="workspace_title" value="${esc(state.settings.workspace_title || "StudyFlow")}" placeholder="e.g. StudyFlow, My Prep Hub" />
          </div>
          <div>
            <label style="font-size:12px;font-weight:700;">Target Exam / Goal Name</label>
            <input class="input" name="exam_name" value="${esc(state.settings.exam_name || "My Target Goal")}" placeholder="e.g. Semester Finals, GATE, CDS, Coding" />
          </div>
        </div>
        <div class="grid-2">
          <div>
            <label style="font-size:12px;font-weight:700;">Target Date</label>
            <input class="input" type="date" name="exam_date" value="${esc(state.settings.exam_date || "")}" />
          </div>
          <div>
            <label style="font-size:12px;font-weight:700;">Current Study Streak (Days)</label>
            <input class="input" type="number" min="0" name="streak_days" value="${esc(state.settings.streak_days || "1")}" />
          </div>
        </div>
        <div style="display:flex;justify-content:flex-end;">
          <button class="btn btn-primary" type="submit">Save Workspace Details</button>
        </div>
      </form>

      <div style="border-top:1.5px dashed var(--border);padding-top:14px;">
        <div style="font-size:12px;font-weight:800;color:var(--text-muted);margin-bottom:8px;">SWITCH STARTER TEMPLATE (RELOADS SAMPLE STRUCTURE)</div>
        <div class="preset-grid">
          <button type="button" class="preset-btn" data-preset="general">
            <div style="font-weight:800;font-size:13.5px;">General Study / College</div>
            <div style="font-size:11.5px;color:var(--text-muted);">Maths, Science, Languages, Core Theory</div>
          </button>
          <button type="button" class="preset-btn" data-preset="competitive">
            <div style="font-weight:800;font-size:13.5px;">Competitive Exams</div>
            <div style="font-size:11.5px;color:var(--text-muted);">CDS, UPSC, SSC, Banking subjects &amp; mocks</div>
          </button>
          <button type="button" class="preset-btn" data-preset="coding">
            <div style="font-weight:800;font-size:13.5px;">Tech &amp; Placement Prep</div>
            <div style="font-size:11.5px;color:var(--text-muted);">DSA, System Design, Backend, Interviews</div>
          </button>
          <button type="button" class="preset-btn" data-preset="blank">
            <div style="font-weight:800;font-size:13.5px;">Blank Custom Slate</div>
            <div style="font-size:11.5px;color:var(--text-muted);">Start fresh with only the User Guide folder</div>
          </button>
        </div>
      </div>

      <div style="padding:12px;background:var(--surface-2);border:1.5px solid var(--border);border-radius:14px;font-size:12.5px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
        <div>
          <div style="font-weight:800;">Open on Phone (Same Wi-Fi)</div>
          <code style="display:inline-block;margin-top:4px;padding:3px 8px;background:var(--surface-solid);border-radius:6px;border:1px solid var(--border);font-weight:700;">
            ${esc(state.server.lan_url || state.server.local_url)}
          </code>
        </div>
        <a class="btn btn-secondary btn-sm" href="/api/export">${icon("download", 14)} Export JSON Backup</a>
      </div>
    </div>
  `,
    (close) => {
      document.getElementById("settings-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const payload = {
          workspace_title: fd.get("workspace_title").trim() || "StudyFlow",
          exam_name: fd.get("exam_name").trim() || "My Target Goal",
          exam_date: fd.get("exam_date"),
          streak_days: fd.get("streak_days"),
        };
        try {
          await api.updateSettings(payload);
          state.settings = { ...state.settings, ...payload };
          toast("Workspace updated!", "success");
          close();
          renderCurrentView();
        } catch (err) {
          toast(err.message, "error");
        }
      };

      document.querySelectorAll(".preset-btn").forEach((btn) => {
        btn.onclick = async () => {
          try {
            const data = await api.applyPreset(btn.dataset.preset);
            Object.assign(state, data);
            state.ui.selectedFolderId = state.folders[0]?.id || null;
            toast("Template applied!", "success");
            close();
            renderCurrentView();
          } catch (err) {
            toast(err.message, "error");
          }
        };
      });
    }
  );
}

async function init() {
  hydrateIcons();

  document.querySelectorAll(".nav-item[data-view]").forEach((btn) => {
    btn.onclick = () => navigate(btn.dataset.view);
  });

  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");
  document.getElementById("btn-menu").onclick = () => {
    sidebar.classList.add("open");
    backdrop.classList.remove("hidden");
  };
  backdrop.onclick = () => {
    sidebar.classList.remove("open");
    backdrop.classList.add("hidden");
  };

  document.getElementById("btn-guide").onclick = () => openGuideModal(false);

  document.getElementById("btn-theme").onclick = async () => {
    const next = document.body.classList.contains("dark") ? "light" : "dark";
    applyTheme(next);
    state.settings.theme = next;
    try {
      await api.updateSettings({ theme: next });
    } catch {
      // ignore non-critical sync error
    }
  };
  document.getElementById("btn-settings").onclick = openSettingsModal;

  try {
    const data = await api.bootstrap();
    Object.assign(state, data);
    applyTheme(state.settings.theme || "light");
    renderCurrentView();

    if (state.settings.has_seen_guide === "0") {
      openGuideModal(true);
    }
  } catch (err) {
    document.getElementById("view-root").innerHTML = `
      <div class="card" style="color:var(--danger);">
        Failed to load planner data: ${esc(err.message)}
      </div>
    `;
  }
}

init();
