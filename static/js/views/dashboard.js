import { api } from "../api.js";
import { icon } from "../icons.js";
import { DAYS, daysUntil, esc, getSubject, state, subjectBadge, toast, todayDayIndex, todayIso } from "../state.js";

const pendingTimetableUpdates = new Map();
let confirmedTimetableSlots = null;
let savingTimetableUpdates = false;

function formatStudyDuration(minutes) {
  const hours = Math.floor(minutes / 60);
  const remainingMinutes = minutes % 60;
  if (hours && remainingMinutes) return `${hours}h ${remainingMinutes}m`;
  if (hours) return `${hours}h`;
  return `${remainingMinutes}m`;
}

function updateDashboardProgress(root, todayBlocks) {
  const completedSlots = new Set((state.completedTimetableSlots || []).map(Number));
  const completedCount = todayBlocks.filter(({ slot }) => completedSlots.has(Number(slot.id))).length;
  const count = root.querySelector("#dashboard-plan-completed-count");
  const footerCount = root.querySelector("#dashboard-plan-footer-count");
  if (count) count.textContent = String(completedCount);
  if (footerCount) footerCount.textContent = String(completedCount);
  root.querySelectorAll(".timetable-completion").forEach((checkbox) => {
    checkbox.checked = completedSlots.has(Number(checkbox.dataset.slotId));
  });
}

function updateDashboardStreaks(root) {
  const focusStreak = Number(state.studyStats?.focus_streak_days || 0);
  const scheduleStreak = Number(state.studyStats?.schedule_streak_days || 0);
  const focusCount = root.querySelector("#dashboard-focus-streak-count");
  const scheduleCount = root.querySelector("#dashboard-schedule-streak-count");
  if (focusCount) focusCount.textContent = `${focusStreak} ${focusStreak === 1 ? "day" : "days"}`;
  if (scheduleCount) {
    scheduleCount.textContent = `${scheduleStreak} ${scheduleStreak === 1 ? "day" : "days"}`;
  }
}

async function savePendingTimetableUpdates(root, todayBlocks) {
  if (savingTimetableUpdates) return;
  savingTimetableUpdates = true;
  try {
    while (pendingTimetableUpdates.size) {
      const [slotId, completed] = pendingTimetableUpdates.entries().next().value;
      pendingTimetableUpdates.delete(slotId);
      if (confirmedTimetableSlots.has(slotId) === completed) continue;

      const result = await api.setTimetableCompletion(slotId, completed);
      confirmedTimetableSlots = new Set(result.completed_timetable_slots.map(Number));
      state.studyStats = result.study_stats;

      const visibleSlots = new Set(confirmedTimetableSlots);
      for (const [pendingId, pendingValue] of pendingTimetableUpdates) {
        if (pendingValue) visibleSlots.add(pendingId);
        else visibleSlots.delete(pendingId);
      }
      state.completedTimetableSlots = [...visibleSlots];
      updateDashboardProgress(root, todayBlocks);
      updateDashboardStreaks(root);
    }
  } catch (error) {
    pendingTimetableUpdates.clear();
    state.completedTimetableSlots = [...confirmedTimetableSlots];
    updateDashboardProgress(root, todayBlocks);
    toast(error.message, "error");
  } finally {
    savingTimetableUpdates = false;
  }
}

export function renderDashboard(root, actionsEl, rerender, navigate) {
  actionsEl.innerHTML = `
    <button class="btn btn-primary" id="dashboard-add-goal" type="button">${icon("plus", 15)} Set a goal</button>
  `;

  const today = todayIso();
  const todayIndex = todayDayIndex();
  const todayGoals = state.goals.filter((goal) => goal.scope === "daily");
  const completedGoals = todayGoals.filter((goal) => goal.completed).length;
  const todayFocusMinutes = state.sessions
    .filter((session) => session.session_date === today && session.mode === "focus")
    .reduce((total, session) => total + Number(session.duration_minutes || 0), 0);

  const todayBlocks = state.timetable.slots
    .map((slot) => {
      const cell = state.timetable.cells.find(
        (item) => Number(item.slot_id) === Number(slot.id) && Number(item.day_index) === todayIndex
      );
      if (!cell || (!cell.title && !cell.subject_id)) return null;
      return { slot, cell, subject: getSubject(cell.subject_id) };
    })
    .filter(Boolean);

  const completedSlots = new Set((state.completedTimetableSlots || []).map(Number));
  const completedBlocks = todayBlocks.filter(({ slot }) => completedSlots.has(Number(slot.id))).length;
  const planHtml = todayBlocks.length
    ? todayBlocks
        .map(({ slot, cell, subject }) => {
          const color = subject?.color || "#7464df";
          return `
            <div class="dashboard-plan-row" style="--plan-accent:${esc(color)}">
              <div class="dashboard-plan-time">${esc(slot.label)}</div>
              <div class="dashboard-plan-copy">
                <strong>${esc(cell.title || subject?.name || "Study session")}</strong>
                ${subjectBadge(cell.subject_id)}
              </div>
              <label class="dashboard-plan-check">
                <input type="checkbox" class="check-box timetable-completion" data-slot-id="${Number(slot.id)}"
                  ${completedSlots.has(Number(slot.id)) ? "checked" : ""}
                  aria-label="Mark ${esc(cell.title || subject?.name || "study block")} complete" />
                <span>Done</span>
              </label>
            </div>
          `;
        })
        .join("")
    : `
      <div class="dashboard-empty">
        <p>No study sessions planned for ${DAYS[todayIndex]}.</p>
        <button class="btn btn-secondary btn-sm" id="dashboard-add-schedule" type="button">Build today’s plan</button>
      </div>
    `;

  const focusStreak = Number(state.studyStats?.focus_streak_days || 0);
  const scheduleStreak = Number(state.studyStats?.schedule_streak_days || 0);
  const studyHistory = [...(state.studyStats?.study_history || [])].sort((a, b) => b.date.localeCompare(a.date));
  const pendingTodos = state.todos.filter((todo) => !todo.completed);
  const todoPreview = pendingTodos.slice(0, 4);
  const todoPreviewHtml = todoPreview.length
    ? todoPreview
        .map((todo) => {
          const value = String(todo.priority || "medium").toLowerCase();
          const priority = ["high", "medium", "low"].includes(value) ? value : "medium";
          const metadata = [
            `${priority} priority`,
            todo.due_date ? `Due ${todo.due_date}` : "",
          ].filter(Boolean);
          return `
            <li class="dashboard-todo-row">
              <span class="dashboard-todo-priority ${esc(priority)}">${esc(priority)}</span>
              <div class="dashboard-todo-copy">
                <strong>${esc(todo.title)}</strong>
                <small>${esc(metadata.join(" · "))}</small>
              </div>
            </li>
          `;
        })
        .join("")
    : `<li class="dashboard-todo-empty">${state.todos.length ? "You’re all caught up. Nice work." : "No tasks yet. Add a to-do to get started."}</li>`;
  const visibleHistory = state.ui.studyHistoryExpanded ? studyHistory : studyHistory.slice(0, 7);
  const historyMaxMinutes = Math.max(1, ...visibleHistory.map((entry) => Number(entry.duration_minutes || 0)));
  const historyMinutes = visibleHistory.reduce(
    (total, entry) => total + Number(entry.duration_minutes || 0),
    0
  );
  const historyHtml = visibleHistory
    .map((entry) => {
      const entryDate = new Date(`${entry.date}T00:00:00`);
      const label =
        entry.date === today
          ? "Today"
          : entryDate.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
      const minutes = Number(entry.duration_minutes || 0);
      const width = minutes ? Math.max(4, Math.round((minutes / historyMaxMinutes) * 100)) : 0;
      return `
        <div class="study-history-row ${minutes ? "has-study" : "no-study"}">
          <div class="study-history-date">${esc(label)}</div>
          <div class="study-history-track"><span style="width:${width}%;"></span></div>
          <strong>${minutes ? esc(formatStudyDuration(minutes)) : "No study"}</strong>
        </div>
      `;
    })
    .join("");
  const historyStartLabel = state.accountStartedDate
    ? new Date(`${state.accountStartedDate}T00:00:00`).toLocaleDateString(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
      })
    : "your first sign-in";
  const daysLeft = daysUntil(state.settings.exam_date);
  const targetText =
    daysLeft === null
      ? "Add a target date in settings"
      : `${Math.max(0, daysLeft)} ${daysLeft === 1 ? "day" : "days"} to ${state.settings.exam_name || "your target"}`;
  const dateLabel = new Date().toLocaleDateString(undefined, {
    weekday: "long",
    month: "long",
    day: "numeric",
  });

  root.innerHTML = `
    <section class="dashboard-welcome card">
      <div>
        <p class="dashboard-eyebrow">${esc(dateLabel)}</p>
        <h2>Start with the next thing.</h2>
        <p>You don’t need a perfect routine. Just choose what comes next.</p>
      </div>
      <div class="dashboard-target">
        <span>${icon("target", 16)} YOUR TARGET</span>
        <strong>${esc(targetText)}</strong>
      </div>
    </section>

    <section class="dashboard-metrics" aria-label="Today at a glance">
      <article class="dashboard-metric">
        <span>FOCUS TIME</span>
        <strong>${esc(formatStudyDuration(todayFocusMinutes))}</strong>
        <small>Studied today</small>
      </article>
      <article class="dashboard-metric">
        <span>TODAY’S PLAN</span>
        <strong><span id="dashboard-plan-completed-count">${completedBlocks}</span><i> / ${todayBlocks.length}</i></strong>
        <small>Sessions completed</small>
      </article>
      <article class="dashboard-metric">
        <span>DAILY GOALS</span>
        <strong>${completedGoals}<i> / ${todayGoals.length}</i></strong>
        <small>${todayGoals.length - completedGoals} left to complete</small>
      </article>
    </section>

    <section class="dashboard-main-grid">
      <section class="card dashboard-plan-card">
        <div class="card-header">
          <div>
            <p class="dashboard-section-eyebrow">ON THE PLAN</p>
            <h2 class="card-title">Today’s plan</h2>
          </div>
          <button class="btn btn-ghost btn-sm" id="dashboard-edit-plan" type="button">Edit timetable</button>
        </div>
        <div class="dashboard-plan-list">${planHtml}</div>
        ${todayBlocks.length
          ? `<p class="dashboard-plan-footer"><span id="dashboard-plan-footer-count">${completedBlocks}</span> of ${todayBlocks.length} sessions complete</p>`
          : ""}
      </section>

      <section class="card dashboard-rhythm-card">
        <div class="card-header">
          <div>
            <p class="dashboard-section-eyebrow">A RECORD OF THE WORK</p>
            <h2 class="card-title">Your rhythm</h2>
          </div>
          <span class="dashboard-history-total">${esc(formatStudyDuration(historyMinutes))}</span>
        </div>
        <div class="dashboard-streaks">
          <div class="dashboard-streak">
            <span class="focus-fire-icon" aria-hidden="true">🔥</span>
            <div><strong id="dashboard-focus-streak-count">${focusStreak} ${focusStreak === 1 ? "day" : "days"}</strong><small>Focus streak</small></div>
          </div>
          <div class="dashboard-streak">
            <span class="schedule-fire-icon" aria-hidden="true">🔥</span>
            <div><strong id="dashboard-schedule-streak-count">${scheduleStreak} ${scheduleStreak === 1 ? "day" : "days"}</strong><small>Plan streak</small></div>
          </div>
        </div>
        <div class="dashboard-history-heading">
          <strong>Study history</strong>
          <span>Since ${esc(historyStartLabel)}</span>
        </div>
        <div class="study-history-list">${historyHtml || `<div class="study-history-empty">Your focus sessions will appear here.</div>`}</div>
        ${studyHistory.length > 7
          ? `<button class="btn btn-ghost btn-sm study-history-more" id="study-history-toggle" type="button">${state.ui.studyHistoryExpanded ? "Show recent days" : `See full history · ${studyHistory.length} days`}</button>`
          : ""}
      </section>

      <section class="card dashboard-todo-card">
        <div class="card-header">
          <div>
            <p class="dashboard-section-eyebrow">YOUR NEXT STEPS</p>
            <h2 class="card-title">To-do list</h2>
          </div>
          <button class="btn btn-ghost btn-sm" id="dashboard-view-todos" type="button">
            ${pendingTodos.length ? `View all · ${pendingTodos.length}` : "Manage tasks"}
          </button>
        </div>
        <ul class="dashboard-todo-list">${todoPreviewHtml}</ul>
      </section>
    </section>

    <nav class="dashboard-shortcuts" aria-label="Study tools">
      <button class="dashboard-shortcut" type="button" data-shortcut="goals">${icon("target", 17)} Goals <span>→</span></button>
      <button class="dashboard-shortcut" type="button" data-shortcut="todos">${icon("checkSquare", 17)} To-Do List <span>→</span></button>
      <button class="dashboard-shortcut" type="button" data-shortcut="notes">${icon("folder", 17)} Notes Vault <span>→</span></button>
    </nav>
  `;

  document.getElementById("dashboard-add-goal").onclick = () => navigate("goals");
  document.getElementById("dashboard-edit-plan").onclick = () => navigate("timetable");
  document.getElementById("dashboard-view-todos").onclick = () => navigate("todos");
  document.getElementById("dashboard-add-schedule")?.addEventListener("click", () => navigate("timetable"));
  root.querySelectorAll("[data-shortcut]").forEach((button) => {
    button.onclick = () => navigate(button.dataset.shortcut);
  });
  document.getElementById("study-history-toggle")?.addEventListener("click", () => {
    state.ui.studyHistoryExpanded = !state.ui.studyHistoryExpanded;
    rerender();
  });

  root.querySelectorAll(".timetable-completion").forEach((checkbox) => {
    checkbox.onchange = async () => {
      const slotId = Number(checkbox.dataset.slotId);
      const completed = checkbox.checked;
      if (!confirmedTimetableSlots) {
        confirmedTimetableSlots = new Set((state.completedTimetableSlots || []).map(Number));
      }
      const completedSlots = new Set((state.completedTimetableSlots || []).map(Number));
      if (completed) completedSlots.add(slotId);
      else completedSlots.delete(slotId);
      state.completedTimetableSlots = [...completedSlots];
      pendingTimetableUpdates.set(slotId, completed);
      updateDashboardProgress(root, todayBlocks);
      void savePendingTimetableUpdates(root, todayBlocks);
    };
  });
}
