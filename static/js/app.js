import { api, setAccessToken } from "./api.js";
import { hydrateIcons, icon } from "./icons.js";
import { esc, getSubject, openModal, state, toast, todayIso } from "./state.js";
import { renderDashboard } from "./views/dashboard.js";
import { renderGoals } from "./views/goals.js";
import { renderMocks } from "./views/mocks.js";
import { renderNotes } from "./views/notes.js";
import { renderSyllabus } from "./views/syllabus.js";
import { renderSupport } from "./views/support.js";
import { renderTimetable } from "./views/timetable.js";
import { renderTodos } from "./views/todos.js";

const VIEW_META = {
  dashboard: { title: "Dashboard", subtitle: "A clear view of your study day" },
  timetable: { title: "Timetable", subtitle: "Plan study time around your week" },
  goals: { title: "Goals", subtitle: "Make steady progress toward your targets" },
  todos: { title: "To-Do List", subtitle: "Keep your next steps in one place" },
  notes: { title: "Notes Vault", subtitle: "Your notes and study files" },
  syllabus: { title: "Syllabus & Revision", subtitle: "Track topics and review dates" },
  mocks: { title: "Test Tracker", subtitle: "Review scores and areas to improve" },
  contact: { title: "Contact Us", subtitle: "Get in touch with the StudyFlow team" },
  bug: { title: "Report a Bug", subtitle: "Help us make StudyFlow better" },
};

const ACCESS_TOKEN_KEY = "studyflow-access-token";
const LEGACY_GOOGLE_TOKEN_KEY = "studyflow-google-id-token";
const THEME_STORAGE_KEY = "studyflow-theme";
let googleClientId = "";
let authSetupMessage = "";
let googleButtonRendered = false;
let passwordRecoveryEnabled = false;
let passwordResetToken = "";
let activeAuthMode = "login";
let pendingGoogleCredential = "";
let pendingPasswordLink = null;

// Persistent Focus Timer state (supports hours, minutes, seconds!)
const timer = {
  totalSeconds: 25 * 60,
  secondsLeft: 25 * 60,
  presetKey: "25m",
  running: false,
  intervalId: null,
  subjectId: null,
  customTopic: "",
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
  const focusLabel = timer.customTopic || subj?.name || "General Study";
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
          <button type="button" class="timer-chip ${timer.presetKey === p.key ? "active" : ""}" data-tpreset="${p.key}" data-secs="${p.secs ?? ""}" ${timer.running ? "disabled" : ""}>
            ${p.label}
          </button>`
        )
        .join("")}
    </div>

    <button type="button" id="timer-subj-picker" class="timer-subj-btn" ${timer.running ? "disabled" : ""}>
      <span style="display:flex;align-items:center;gap:7px;overflow:hidden;">
        <span style="width:9px;height:9px;border-radius:50%;background:${subj ? esc(subj.color) : "var(--primary)"};flex-shrink:0;"></span>
        <span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(focusLabel)}</span>
      </span>
      <span style="font-size:11px;color:var(--text-muted);">Change</span>
    </button>

    <div class="mini-timer-controls">
      <button id="timer-toggle" class="btn btn-primary btn-sm" style="flex:1;">
        ${timer.running ? icon("checkSquare", 13) : icon("play", 13)} ${timer.running ? "Finish & Save" : "Start"}
      </button>
      <button id="timer-reset" class="btn btn-secondary btn-sm" title="${timer.running ? "Discard session and reset" : "Reset"}">${icon("refresh", 13)}</button>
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

  document.getElementById("timer-toggle").onclick = async () => {
    if (timer.running) {
      await finishTimer();
    } else {
      startTimer();
      renderMiniTimer();
    }
  };
  document.getElementById("timer-reset").onclick = () => {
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
      <button type="button" class="btn btn-secondary timer-pick-subj" data-custom-topic="1" style="justify-content:flex-start;">
        <span style="width:10px;height:10px;border-radius:50%;background:#7c3aed;"></span>
        Enter a custom topic…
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
          if (btn.dataset.customTopic) {
            close();
            openCustomStudyTopicModal();
            return;
          }
          timer.subjectId = btn.dataset.id ? Number(btn.dataset.id) : null;
          timer.customTopic = "";
          close();
          renderMiniTimer();
        };
      });
    }
  );
}

function openCustomStudyTopicModal() {
  openModal(
    "Set Current Study Topic",
    `
      <form id="custom-study-topic-form" style="display:flex;flex-direction:column;gap:12px;">
        <label for="custom-study-topic" style="font-size:12px;font-weight:700;">What are you studying right now?</label>
        <input class="input" id="custom-study-topic" maxlength="80" value="${esc(timer.customTopic)}" placeholder="e.g. Integration by parts" required />
        <div style="display:flex;justify-content:flex-end;">
          <button class="btn btn-primary" type="submit">Use This Topic</button>
        </div>
      </form>
    `,
    (close) => {
      document.getElementById("custom-study-topic-form").onsubmit = (event) => {
        event.preventDefault();
        const topic = document.getElementById("custom-study-topic").value.trim();
        if (!topic) {
          toast("Enter a topic name first.", "error");
          return;
        }
        timer.subjectId = null;
        timer.customTopic = topic;
        close();
        renderMiniTimer();
      };
    }
  );
}

function startTimer() {
  if (timer.running) return;
  timer.running = true;
  timer.intervalId = setInterval(() => {
    if (timer.secondsLeft > 0) {
      timer.secondsLeft -= 1;
      const clock = document.querySelector(".mini-timer-clock");
      if (clock) clock.textContent = formatHMS(timer.secondsLeft);
    } else {
      stopTimer();
      const mins = Math.max(1, Math.round(timer.totalSeconds / 60));
      timer.secondsLeft = timer.totalSeconds;
      renderMiniTimer();
      void logTimerSession(mins);
    }
  }, 1000);
}

async function finishTimer() {
  const elapsedSecs = timer.totalSeconds - timer.secondsLeft;
  stopTimer();
  timer.secondsLeft = timer.totalSeconds;
  renderMiniTimer();
  if (elapsedSecs < 30) {
    toast("Run the focus timer for at least 30 seconds before finishing a session.", "error");
    return;
  }
  void logTimerSession(Math.max(1, Math.round(elapsedSecs / 60)));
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
    const result = await api.createSession({
      subject_id: timer.subjectId,
      topic: timer.customTopic,
      duration_minutes: mins,
      mode: "focus",
      session_date: todayIso(),
    });
    const { study_stats: stats, ...created } = result;
    state.sessions.push(created);
    if (stats) state.studyStats = stats;
    if (state.view === "dashboard" || state.view === "goals") renderCurrentView();
    else renderSidebarWidgets();
    showFocusKudos(mins);
  } catch (err) {
    toast(err.message, "error");
  }
}

function showFocusKudos(minutes) {
  const messages = [
    "Small steps, repeated daily, become remarkable progress.",
    "You showed up for yourself. Keep that momentum going.",
    "Every focused session is a vote for the goals you care about.",
  ];
  const message = messages[(new Date().getDate() + minutes) % messages.length];
  openModal(
    "Focus session complete!",
    `
      <div style="display:flex;flex-direction:column;align-items:center;gap:12px;padding:12px;text-align:center;">
        <div style="font-size:42px;" aria-hidden="true">🎉</div>
        <h2 style="margin:0;font-size:21px;">Congratulations — ${minutes} focused ${minutes === 1 ? "minute" : "minutes"} logged!</h2>
        <p style="margin:0;color:var(--text-muted);">${esc(message)}</p>
        <p style="margin:0;font-size:12px;color:var(--text-muted);">Your daily study time and focus streak have been updated.</p>
        <div style="display:flex;flex-wrap:wrap;justify-content:center;gap:8px;margin-top:4px;">
          <button class="btn btn-secondary" id="kudos-view-progress" type="button">View study progress</button>
          <button class="btn btn-primary" id="kudos-view-goals" type="button">Back to goals</button>
        </div>
      </div>
    `,
    (close) => {
      document.getElementById("kudos-view-progress").onclick = () => {
        close();
        navigate("dashboard");
      };
      document.getElementById("kudos-view-goals").onclick = () => {
        close();
        navigate("goals");
      };
    }
  );
}

function navigate(view) {
  state.view = view;
  document.querySelectorAll(".nav-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.view === view);
  });
  document.getElementById("sidebar").classList.remove("open");
  document.getElementById("sidebar-backdrop").classList.add("hidden");
  document.getElementById("btn-menu").setAttribute("aria-expanded", "false");
  document.getElementById("btn-menu").setAttribute("aria-label", "Open navigation menu");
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
  else if (state.view === "contact") renderSupport(root, actionsEl, "contact");
  else if (state.view === "bug") renderSupport(root, actionsEl, "bug");
}

function getSavedTheme() {
  const theme = localStorage.getItem(THEME_STORAGE_KEY);
  return theme === "dark" || theme === "light" ? theme : null;
}

function applyTheme(theme, persist = true) {
  const currentTheme = theme === "dark" ? "dark" : "light";
  const isDark = currentTheme === "dark";
  document.body.classList.toggle("dark", isDark);
  if (persist) localStorage.setItem(THEME_STORAGE_KEY, currentTheme);
  document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
    const action = isDark ? "Switch to light theme" : "Switch to dark theme";
    button.setAttribute("aria-label", action);
    button.setAttribute("aria-pressed", String(isDark));
    button.title = action;
    const themeIcon = button.querySelector("[data-theme-icon]");
    if (themeIcon) themeIcon.innerHTML = icon(isDark ? "sun" : "moon", 17);
  });
}

async function saveThemeToAccount(theme) {
  try {
    await api.updateSettings({ theme });
  } catch (error) {
    toast(`Theme changed on this device but could not be saved to your account: ${error.message}`, "error");
  }
}

function toggleTheme() {
  const next = document.body.classList.contains("dark") ? "light" : "dark";
  applyTheme(next);
  if (state.user) {
    state.settings.theme = next;
    void saveThemeToAccount(next);
  }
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
        Built for any exam, degree, or personal learning goal. Your planner is saved in a private SQLite database for your Google account. (A full copy of these directions also lives in <strong>Notes Vault → Start Here — Guide</strong> and <code>GUIDE.md</code>.)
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
        </div>
        <div style="display:flex;justify-content:flex-end;">
          <button class="btn btn-primary" type="submit">Save Workspace Details</button>
        </div>
      </form>

      <div style="border-top:1.5px dashed var(--border);padding-top:14px;">
        <div style="font-size:12px;font-weight:800;color:var(--text-muted);margin-bottom:8px;">SWITCH STARTER TEMPLATE (REPLACES SUBJECTS AND TIMETABLE)</div>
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
          <div style="font-weight:800;">Network Address (Google sign-in on phones needs HTTPS)</div>
          <code style="display:inline-block;margin-top:4px;padding:3px 8px;background:var(--surface-solid);border-radius:6px;border:1px solid var(--border);font-weight:700;">
            ${esc(state.server.lan_url || state.server.local_url)}
          </code>
        </div>
        <button class="btn btn-secondary btn-sm" type="button" id="btn-export-backup">${icon("download", 14)} Export JSON Backup</button>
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

      document.getElementById("btn-export-backup").onclick = async () => {
        try {
          const backup = await api.exportBackup();
          const url = URL.createObjectURL(backup);
          const link = document.createElement("a");
          link.href = url;
          link.download = "studyflow-planner-backup.json";
          link.click();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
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

function showAuthMessage(message, type = "") {
  const notice = document.getElementById("auth-dialog-message");
  notice.textContent = message;
  notice.classList.toggle("is-error", type === "error");
  notice.setAttribute("role", type === "error" ? "alert" : "status");
  notice.setAttribute("aria-live", type === "error" ? "assertive" : "polite");
}

function updateEmailAuthNotice() {
  const notice = document.getElementById("email-auth-note");
  const needsEmailSetup = activeAuthMode === "forgot" && !passwordRecoveryEnabled;
  notice.textContent = needsEmailSetup
    ? "Password recovery is temporarily unavailable because email delivery is not configured. You can still sign in and create an account."
    : "";
  notice.classList.toggle("hidden", !needsEmailSetup);
}

function renderGoogleButton() {
  if (
    !googleClientId ||
    googleButtonRendered ||
    !window.google?.accounts?.id ||
    document.getElementById("auth-dialog").classList.contains("hidden")
  ) {
    return;
  }
  window.google.accounts.id.renderButton(document.getElementById("google-signin-button"), {
    theme: "outline",
    size: "large",
    text: "continue_with",
    shape: "pill",
    width: 280,
  });
  googleButtonRendered = true;
}

function setAuthMode(mode) {
  activeAuthMode = mode;
  const modes = {
    login: ["email-login-form", "Welcome back", "Sign in to your private study space."],
    signup: ["email-signup-form", "Create your account", "Make a planner that fits the way you study."],
    "link-google": ["link-google-form", "Link your Google account", "Confirm your StudyFlow password to connect the same planner."],
    "link-email-password": ["email-signup-form", "Add password sign-in", "Sign in with Google once to add a password to this same planner."],
    forgot: ["forgot-password-form", "Reset your password", "We’ll send a secure reset link if the account exists."],
    reset: ["reset-password-form", "Choose a new password", "Choose a new password to secure your account."],
  };
  const [formId, title, copy] = modes[mode] || modes.login;
  document.getElementById("auth-dialog-title").textContent = title;
  document.querySelector(".auth-panel-copy").textContent = copy;

  for (const id of ["email-login-form", "email-signup-form", "link-google-form", "forgot-password-form", "reset-password-form"]) {
    document.getElementById(id).classList.toggle("hidden", id !== formId);
  }
  const showTabs = mode === "login" || mode === "signup";
  document.getElementById("auth-tabs").classList.toggle("hidden", !showTabs);
  const showProviders = mode === "login" || mode === "link-email-password";
  document.getElementById("auth-provider-options").classList.toggle("hidden", !showProviders);
  const signupHint = document.getElementById("email-signup-hint");
  signupHint.textContent =
    mode === "link-email-password"
      ? "Continue with Google below to add password sign-in to the existing planner."
      : "Use at least 12 characters. Your account opens as soon as you sign up.";
  document
    .querySelector("#email-signup-form button[type=submit]")
    .classList.toggle("hidden", mode === "link-email-password");
  document.querySelectorAll("[data-auth-tab]").forEach((tab) => {
    const active = tab.dataset.authTab === mode;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-selected", String(active));
  });
  updateEmailAuthNotice();
  showAuthMessage(
    mode === "signup" ? "New accounts start with email and a password." : authSetupMessage
  );
  renderGoogleButton();
}

function openAuthDialog(mode = "login") {
  document.getElementById("auth-dialog").classList.remove("hidden");
  setAuthMode(mode);
  const formId = {
    login: "email-login-form",
    signup: "email-signup-form",
    "link-google": "link-google-form",
    "link-email-password": "email-signup-form",
    forgot: "forgot-password-form",
    reset: "reset-password-form",
  }[mode];
  document.querySelector(`#${formId} input`)?.focus();
}

function openPublicSupport(page) {
  const title = page === "contact" ? "Contact Us" : "Report a Bug";
  openModal(
    title,
    `<div class="app-shell public-support-shell"><div id="public-support-root"></div></div>`,
    () => renderSupport(document.getElementById("public-support-root"), null, page)
  );
}

function closeAuthDialog() {
  document.getElementById("auth-dialog").classList.add("hidden");
  pendingGoogleCredential = "";
  pendingPasswordLink = null;
}

function clearStoredAccessToken() {
  sessionStorage.removeItem(ACCESS_TOKEN_KEY);
  sessionStorage.removeItem(LEGACY_GOOGLE_TOKEN_KEY);
  setAccessToken("");
}

function clearAuthLinkFromUrl() {
  const url = new URL(window.location.href);
  url.searchParams.delete("verify_email");
  url.searchParams.delete("reset_password");
  window.history.replaceState({}, "", `${url.pathname}${url.search}${url.hash}`);
}

async function handleAuthLink() {
  const url = new URL(window.location.href);
  const verificationToken = url.searchParams.get("verify_email");
  const resetToken = url.searchParams.get("reset_password");
  if (verificationToken) {
    openAuthDialog("login");
    try {
      const result = await api.verifyEmail(verificationToken);
      showAuthMessage(result.message);
    } catch (err) {
      showAuthMessage(err.message || "Email verification failed.");
    }
    clearAuthLinkFromUrl();
    return true;
  }
  if (resetToken) {
    passwordResetToken = resetToken;
    openAuthDialog("reset");
    clearAuthLinkFromUrl();
    return true;
  }
  return false;
}

async function completeAuthentication(token) {
  sessionStorage.setItem(ACCESS_TOKEN_KEY, token);
  sessionStorage.removeItem(LEGACY_GOOGLE_TOKEN_KEY);
  setAccessToken(token);
  showAuthMessage("Signing in and loading your planner…");
  try {
    await loadPlanner();
  } catch (err) {
    clearStoredAccessToken();
    showSignInScreen();
    openAuthDialog("login");
    showAuthMessage(err.message || "Sign-in failed. Please try again.");
  }
}

async function handleGoogleCredential(credential) {
  if (activeAuthMode === "link-email-password") {
    if (!pendingPasswordLink) {
      showAuthMessage("Enter your email and password details first, then continue with Google.");
      return;
    }
    try {
      showAuthMessage("Checking your Google account…");
      const result = await api.linkEmailPassword({
        ...pendingPasswordLink,
        credential,
      });
      pendingPasswordLink = null;
      await completeAuthentication(result.token);
    } catch (err) {
      showAuthMessage(err.message || "Unable to link password sign-in.");
    }
    return;
  }

  try {
    showAuthMessage("Checking your Google account…");
    const result = await api.googleLogin({ credential });
    await completeAuthentication(result.token);
  } catch (err) {
    if (err.code === "account_not_found") {
      showAuthMessage(err.message, "error");
      return;
    }
    if (err.code === "email_account_link_required") {
      pendingGoogleCredential = credential;
      setAuthMode("link-google");
      showAuthMessage("Enter your existing StudyFlow password to connect this Google account.");
      return;
    }
    showAuthMessage(err.message || "Google sign-in failed. Please try again.");
  }
}

function initAuthDialog() {
  document.querySelectorAll("[data-public-support]").forEach((trigger) => {
    trigger.onclick = (event) => {
      event.preventDefault();
      openPublicSupport(trigger.dataset.publicSupport);
    };
  });
  document.querySelectorAll("[data-auth-open]").forEach((trigger) => {
    trigger.onclick = (event) => {
      event.preventDefault();
      openAuthDialog(trigger.dataset.authOpen);
    };
  });
  document.querySelectorAll("[data-auth-close]").forEach((trigger) => {
    trigger.onclick = closeAuthDialog;
  });
  document.querySelectorAll("[data-auth-tab]").forEach((tab) => {
    tab.onclick = () => setAuthMode(tab.dataset.authTab);
  });
  document.querySelectorAll("[data-auth-mode]").forEach((button) => {
    button.onclick = () => setAuthMode(button.dataset.authMode);
  });
  document.querySelectorAll("[data-password-toggle]").forEach((button) => {
    button.onclick = () => {
      const input = button.closest(".password-input-control")?.querySelector("input");
      if (!input) return;
      const visible = input.type === "password";
      input.type = visible ? "text" : "password";
      button.textContent = visible ? "Hide" : "Show";
      button.setAttribute("aria-label", `${visible ? "Hide" : "Show"} password`);
      button.setAttribute("aria-pressed", String(visible));
    };
  });
  window.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeAuthDialog();
  });

  document.getElementById("email-login-form").onsubmit = async (event) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    try {
      const result = await api.emailLogin({
        email: form.get("email"),
        password: form.get("password"),
      });
      await completeAuthentication(result.token);
    } catch (err) {
      showAuthMessage(err.message || "Unable to sign in.");
    }
  };

  document.getElementById("email-signup-form").onsubmit = async (event) => {
    event.preventDefault();
    if (activeAuthMode === "link-email-password") return;
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password") || "");
    if (password !== form.get("confirm_password")) {
      showAuthMessage("The passwords do not match.");
      return;
    }
    try {
      const result = await api.emailSignup({
        name: form.get("name"),
        email: form.get("email"),
        password,
      });
      await completeAuthentication(result.token);
    } catch (err) {
      if (err.code === "google_account_exists") {
        pendingPasswordLink = {
          name: String(form.get("name") || ""),
          email: String(form.get("email") || ""),
          password,
        };
        setAuthMode("link-email-password");
        showAuthMessage("This email already has a Google planner. Continue with Google to add password sign-in to that same planner.");
        return;
      }
      showAuthMessage(err.message || "Unable to create the account.");
    }
  };

  document.getElementById("link-google-form").onsubmit = async (event) => {
    event.preventDefault();
    if (!pendingGoogleCredential) {
      showAuthMessage("Please start Google sign-in again to continue linking.");
      return;
    }
    const form = new FormData(event.currentTarget);
    try {
      const result = await api.linkGoogle({
        credential: pendingGoogleCredential,
        password: form.get("password"),
      });
      pendingGoogleCredential = "";
      await completeAuthentication(result.token);
    } catch (err) {
      showAuthMessage(err.message || "Unable to link Google sign-in.");
    }
  };

  document.getElementById("forgot-password-form").onsubmit = async (event) => {
    event.preventDefault();
    if (!passwordRecoveryEnabled) {
      updateEmailAuthNotice();
      return;
    }
    const form = new FormData(event.currentTarget);
    try {
      const result = await api.requestPasswordReset(form.get("email"));
      showAuthMessage(result.message);
    } catch (err) {
      showAuthMessage(err.message || "Unable to request a reset link.");
    }
  };

  document.getElementById("reset-password-form").onsubmit = async (event) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password") || "");
    if (password !== form.get("confirm_password")) {
      showAuthMessage("The passwords do not match.");
      return;
    }
    try {
      const result = await api.resetPassword(passwordResetToken, password);
      passwordResetToken = "";
      clearAuthLinkFromUrl();
      setAuthMode("login");
      showAuthMessage(result.message);
    } catch (err) {
      showAuthMessage(err.message || "Unable to reset the password.");
    }
  };
}

function showSignInScreen() {
  document.querySelector(".app-shell").classList.add("hidden");
  document.getElementById("auth-screen").classList.remove("hidden");
}

async function loadPlanner() {
  const data = await api.bootstrap();
  Object.assign(state, data);
  state.studyStats = data.study_stats;
  state.completedTimetableSlots = data.completed_timetable_slots;
  state.accountStartedDate = data.account_started_date;
  const accountTheme = data.settings.theme === "dark" ? "dark" : "light";
  const savedTheme = getSavedTheme();
  const theme = savedTheme || accountTheme;
  state.settings.theme = theme;
  applyTheme(theme);
  if (savedTheme && savedTheme !== accountTheme) void saveThemeToAccount(theme);
  closeAuthDialog();
  document.getElementById("auth-screen").classList.add("hidden");
  document.querySelector(".app-shell").classList.remove("hidden");
  renderAccountActions();
  renderCurrentView();

  if (state.settings.has_seen_guide === "0") {
    openGuideModal(true);
  }
}

function renderAccountActions() {
  const account = document.getElementById("account-actions");
  account.innerHTML = `
    <span class="account-email" title="${esc(state.user?.email || "")}">${esc(state.user?.name || state.user?.email || "Signed in")}</span>
    <button class="btn btn-ghost btn-sm" id="btn-sign-out" type="button">Sign out</button>
  `;
  document.getElementById("btn-sign-out").onclick = async () => {
    const token = sessionStorage.getItem(ACCESS_TOKEN_KEY) || sessionStorage.getItem(LEGACY_GOOGLE_TOKEN_KEY) || "";
    if (token.startsWith("sf1_")) {
      try {
        await api.logout();
      } catch (err) {
        toast(`Could not securely sign out: ${err.message}`, "error");
        return;
      }
    }
    clearStoredAccessToken();
    window.google?.accounts?.id?.disableAutoSelect();
    window.location.reload();
  };
}

function waitForGoogleIdentity() {
  if (window.google?.accounts?.id) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const script = document.getElementById("google-identity-sdk");
    const timeout = setTimeout(() => reject(new Error("Google sign-in could not be loaded. Check your connection and reload.")), 10000);
    script.addEventListener("load", () => {
      clearTimeout(timeout);
      if (window.google?.accounts?.id) resolve();
      else reject(new Error("Google sign-in did not initialize."));
    }, { once: true });
    script.addEventListener("error", () => {
      clearTimeout(timeout);
      reject(new Error("Google sign-in could not be loaded. Check your connection and reload."));
    }, { once: true });
  });
}

async function init() {
  hydrateIcons();
  const savedTheme = getSavedTheme();
  applyTheme(savedTheme || "light", Boolean(savedTheme));
  initAuthDialog();

  document.querySelectorAll(".nav-item[data-view]").forEach((btn) => {
    btn.onclick = () => navigate(btn.dataset.view);
  });

  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");
  const menuButton = document.getElementById("btn-menu");
  document.getElementById("btn-menu").onclick = () => {
    sidebar.classList.add("open");
    backdrop.classList.remove("hidden");
    menuButton.setAttribute("aria-expanded", "true");
    menuButton.setAttribute("aria-label", "Close navigation menu");
  };
  backdrop.onclick = () => {
    sidebar.classList.remove("open");
    backdrop.classList.add("hidden");
    menuButton.setAttribute("aria-expanded", "false");
    menuButton.setAttribute("aria-label", "Open navigation menu");
  };
  const sidebarToggle = document.getElementById("btn-sidebar-toggle");
  sidebarToggle.onclick = () => {
    const collapsed = document.querySelector(".app-shell").classList.toggle("sidebar-collapsed");
    const label = collapsed ? "Show navigation sidebar" : "Hide navigation sidebar";
    sidebarToggle.setAttribute("aria-expanded", String(!collapsed));
    sidebarToggle.setAttribute("aria-label", label);
    sidebarToggle.title = label;
  };

  document.getElementById("btn-guide").onclick = () => openGuideModal(false);

  document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
    button.onclick = toggleTheme;
  });
  document.getElementById("btn-settings").onclick = openSettingsModal;
  window.addEventListener("studyflow:auth-expired", () => {
    clearStoredAccessToken();
    showSignInScreen();
    openAuthDialog("login");
    showAuthMessage("Your sign-in expired. Please sign in again.");
  });

  showSignInScreen();
  let config = {};
  try {
    config = await api.authConfig();
  } catch (err) {
    authSetupMessage = err.message || "Could not load sign-in configuration.";
    showAuthMessage(authSetupMessage);
  }
  passwordRecoveryEnabled = Boolean(config.password_recovery_enabled);
  googleClientId = String(config.client_id || "");
  updateEmailAuthNotice();

  if (googleClientId) {
    try {
      await waitForGoogleIdentity();
      window.google.accounts.id.initialize({
        client_id: googleClientId,
        callback: async ({ credential }) => handleGoogleCredential(credential),
      });
      renderGoogleButton();
      authSetupMessage = "";
      showAuthMessage(authSetupMessage);
    } catch (err) {
      authSetupMessage = err.message || "Google sign-in could not be initialized.";
      showAuthMessage(authSetupMessage);
    }
  } else if (!authSetupMessage) {
    authSetupMessage = "Google sign-in is not configured. Set GOOGLE_CLIENT_ID to your Google OAuth Web client ID.";
    showAuthMessage(authSetupMessage);
  }

  const authLinkHandled = await handleAuthLink();
  const savedToken =
    sessionStorage.getItem(ACCESS_TOKEN_KEY) || sessionStorage.getItem(LEGACY_GOOGLE_TOKEN_KEY);
  if (!authLinkHandled && savedToken) {
    setAccessToken(savedToken);
    try {
      await loadPlanner();
      return;
    } catch {
      clearStoredAccessToken();
    }
  }
}

init();
