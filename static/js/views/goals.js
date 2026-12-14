import { api } from "../api.js";
import { icon } from "../icons.js";
import { esc, state, subjectBadge, toast, todayIso } from "../state.js";

const SCOPES = [
  { key: "daily", label: "Daily Goals", desc: "Today's focused study targets", accent: "#059669" },
  { key: "weekly", label: "Weekly Goals", desc: "Chapters & units to finish this week", accent: "#2563eb" },
  { key: "monthly", label: "Monthly Goals", desc: "Big milestones & mock targets", accent: "#7c3aed" },
];

const pendingGoalUpdates = new Map();
const confirmedGoalUpdates = new Map();
const savingGoalUpdates = new Set();

function updateGoalProgress(root) {
  for (const scopeInfo of SCOPES) {
    const card = root.querySelector(`[data-goal-scope="${scopeInfo.key}"]`);
    if (!card) continue;
    const goals = state.goals.filter((goal) => goal.scope === scopeInfo.key);
    const doneCount = goals.filter((goal) => goal.completed).length;
    const pct = goals.length ? Math.round((doneCount / goals.length) * 100) : 0;
    const count = card.querySelector("[data-goal-count]");
    const progress = card.querySelector("[data-goal-progress]");
    if (count) count.textContent = `${doneCount}/${goals.length} (${pct}%)`;
    if (progress) progress.style.width = `${pct}%`;
  }
}

function updateGoalRow(root, goal, completed) {
  const row = root.querySelector(`.goal-toggle[data-id="${goal.id}"]`)?.closest(".goal-item");
  if (!row) return;
  const shouldHide =
    (state.ui.goalsFilter === "pending" && completed) ||
    (state.ui.goalsFilter === "done" && !completed);
  if (shouldHide) {
    row.remove();
    const items = root.querySelector(`[data-goal-items="${goal.scope}"]`);
    if (items && !items.querySelector(".goal-item")) {
      items.innerHTML = `<div style="padding:20px;text-align:center;font-size:13px;color:var(--text-muted);border:1px dashed var(--border);border-radius:12px;">No goals in this view.</div>`;
    }
  } else {
    row.classList.toggle("done", completed);
  }
}

async function saveGoalUpdates(id, root, rerender) {
  if (savingGoalUpdates.has(id)) return;
  savingGoalUpdates.add(id);
  try {
    while (pendingGoalUpdates.has(id)) {
      const completed = pendingGoalUpdates.get(id);
      pendingGoalUpdates.delete(id);
      if (confirmedGoalUpdates.get(id) === completed) continue;

      const updated = await api.updateGoal(id, { completed });
      confirmedGoalUpdates.set(id, Boolean(updated.completed));
      const idx = state.goals.findIndex((goal) => Number(goal.id) === id);
      if (idx >= 0) {
        state.goals[idx] = {
          ...updated,
          completed: pendingGoalUpdates.has(id) ? pendingGoalUpdates.get(id) : Boolean(updated.completed),
        };
      }
      if (!pendingGoalUpdates.has(id)) {
        toast(completed ? "Goal achieved! Keep going!" : "Goal reopened", completed ? "success" : "default");
      }
      updateGoalProgress(root);
    }
  } catch (err) {
    pendingGoalUpdates.delete(id);
    const idx = state.goals.findIndex((goal) => Number(goal.id) === id);
    if (idx >= 0 && confirmedGoalUpdates.has(id)) {
      state.goals[idx] = { ...state.goals[idx], completed: confirmedGoalUpdates.get(id) };
    }
    if (state.ui.goalsFilter === "all") {
      const goal = state.goals.find((item) => Number(item.id) === id);
      const checkbox = root.querySelector(`.goal-toggle[data-id="${id}"]`);
      if (checkbox && goal) checkbox.checked = Boolean(goal.completed);
      checkbox?.closest(".goal-item")?.classList.toggle("done", Boolean(goal?.completed));
      updateGoalProgress(root);
    } else {
      rerender();
    }
    toast(err.message, "error");
  } finally {
    savingGoalUpdates.delete(id);
    if (!pendingGoalUpdates.has(id)) confirmedGoalUpdates.delete(id);
  }
}

export function renderGoals(root, actionsEl, rerender) {
  actionsEl.innerHTML = `
    <div class="tab-pills">
      <button class="tab-pill ${state.ui.goalsFilter === "all" ? "active" : ""}" data-gfilter="all">All</button>
      <button class="tab-pill ${state.ui.goalsFilter === "pending" ? "active" : ""}" data-gfilter="pending">Pending</button>
      <button class="tab-pill ${state.ui.goalsFilter === "done" ? "active" : ""}" data-gfilter="done">Achieved</button>
    </div>
  `;
  actionsEl.querySelectorAll("[data-gfilter]").forEach((btn) => {
    btn.onclick = () => {
      state.ui.goalsFilter = btn.dataset.gfilter;
      rerender();
    };
  });

  const subjectOpts = [
    `<option value="">No Subject Tag</option>`,
    ...state.subjects.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`),
  ].join("");

  const focusMinutesToday = state.sessions
    .filter((session) => session.session_date === todayIso() && session.mode === "focus")
    .reduce((total, session) => total + Number(session.duration_minutes || 0), 0);
  const focusHoursToday = Math.floor(focusMinutesToday / 60);
  const focusMinutesRemainder = focusMinutesToday % 60;
  const focusDurationLabel = focusHoursToday
    ? `${focusHoursToday}h ${focusMinutesRemainder}m`
    : `${focusMinutesToday}m`;

  const addBarHtml = `
    <section class="goal-focus-summary card">
      <div>
        <div class="goal-focus-title">${icon("clock", 17)} Today's focus time</div>
        <div class="goal-focus-caption">Automatically updates when you finish a timer session.</div>
      </div>
      <strong>${esc(focusDurationLabel)}</strong>
    </section>
    <form id="add-goal-form" class="card" style="margin-bottom:18px;">
      <div style="display:grid;grid-template-columns:150px 1fr 180px 150px auto;gap:10px;align-items:center;" class="goal-form-grid">
        <select class="select" name="scope">
          <option value="daily">Daily Goal</option>
          <option value="weekly" selected>Weekly Goal</option>
          <option value="monthly">Monthly Goal</option>
        </select>
        <input class="input" name="title" placeholder="e.g. Complete Probability till this Sunday..." required />
        <select class="select" name="subject_id">${subjectOpts}</select>
        <input class="input" type="date" name="target_date" value="${todayIso()}" />
        <button class="btn btn-primary" type="submit">${icon("plus", 15)} Add Goal</button>
      </div>
    </form>
  `;

  const columnsHtml = SCOPES.map((scopeInfo) => {
    const allInScope = state.goals.filter((g) => g.scope === scopeInfo.key);
    const doneCount = allInScope.filter((g) => g.completed).length;
    const pct = allInScope.length ? Math.round((doneCount / allInScope.length) * 100) : 0;

    const filtered = allInScope.filter((g) => {
      if (state.ui.goalsFilter === "pending") return !g.completed;
      if (state.ui.goalsFilter === "done") return Boolean(g.completed);
      return true;
    });

    const itemsHtml = filtered.length
      ? filtered
          .map(
            (g) => `
          <div class="goal-item ${g.completed ? "done" : ""}">
            <input type="checkbox" class="check-box goal-toggle" data-id="${g.id}" ${g.completed ? "checked" : ""}
            />
            <div class="item-body">
              <div class="item-title">${esc(g.title)}</div>
              <div class="item-meta">
                ${subjectBadge(g.subject_id)}
                ${g.target_date ? `<span>Target: ${esc(g.target_date)}</span>` : ""}
              </div>
            </div>
            <button class="icon-btn goal-del" data-id="${g.id}" title="Delete goal">${icon("trash", 15)}</button>
          </div>
        `
          )
          .join("")
      : `<div style="padding:20px;text-align:center;font-size:13px;color:var(--text-muted);border:1px dashed var(--border);border-radius:12px;">No goals in this view.</div>`;

    return `
      <section class="card" data-goal-scope="${scopeInfo.key}" style="display:flex;flex-direction:column;gap:12px;">
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <h3 style="margin:0;font-size:16px;display:flex;align-items:center;gap:8px;">
              <span style="width:10px;height:10px;border-radius:50%;background:${scopeInfo.accent};"></span>
              ${scopeInfo.label}
            </h3>
            <span class="badge" data-goal-count style="background:var(--surface-2);border:1px solid var(--border);">
              ${doneCount}/${allInScope.length} (${pct}%)
            </span>
          </div>
          <p style="margin:3px 0 8px;font-size:12px;color:var(--text-muted);">${scopeInfo.desc}</p>
          <div class="progress-track">
            <div class="progress-fill" data-goal-progress style="width:${pct}%;background:${scopeInfo.accent};"></div>
          </div>
        </div>
        <div data-goal-items="${scopeInfo.key}" style="display:flex;flex-direction:column;gap:9px;">
          ${itemsHtml}
        </div>
      </section>
    `;
  }).join("");

  root.innerHTML = `
    ${addBarHtml}
    <div class="grid-3">${columnsHtml}</div>
    <style>
      @media (max-width: 900px) {
        .goal-form-grid { grid-template-columns: 1fr !important; }
      }
    </style>
  `;

  document.getElementById("add-goal-form").onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const created = await api.createGoal({
        scope: fd.get("scope"),
        title: fd.get("title"),
        subject_id: fd.get("subject_id") || null,
        target_date: fd.get("target_date") || "",
      });
      state.goals.unshift(created);
      toast("Goal added!", "success");
      rerender();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  root.querySelectorAll(".goal-toggle").forEach((cb) => {
    cb.onchange = async () => {
      const id = Number(cb.dataset.id);
      const idx = state.goals.findIndex((g) => Number(g.id) === id);
      if (idx < 0) return;
      const previous = state.goals[idx];
      const completed = cb.checked;
      if (!confirmedGoalUpdates.has(id)) confirmedGoalUpdates.set(id, Boolean(previous.completed));
      state.goals[idx] = { ...previous, completed };
      pendingGoalUpdates.set(id, completed);
      updateGoalRow(root, state.goals[idx], completed);
      updateGoalProgress(root);
      void saveGoalUpdates(id, root, rerender);
    };
  });

  root.querySelectorAll(".goal-del").forEach((btn) => {
    btn.onclick = async () => {
      const id = Number(btn.dataset.id);
      try {
        await api.deleteGoal(id);
        state.goals = state.goals.filter((g) => Number(g.id) !== id);
        toast("Goal deleted");
        rerender();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
}
