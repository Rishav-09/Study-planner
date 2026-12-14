import { api } from "../api.js";
import { icon } from "../icons.js";
import { esc, state, subjectBadge, toast, todayIso } from "../state.js";

const SCOPES = [
  { key: "daily", label: "Daily Goals", desc: "Today's focused study targets", accent: "#059669" },
  { key: "weekly", label: "Weekly Goals", desc: "Chapters & units to finish this week", accent: "#2563eb" },
  { key: "monthly", label: "Monthly Goals", desc: "Big milestones & mock targets", accent: "#7c3aed" },
];

const pendingGoalUpdates = new Set();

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
              ${pendingGoalUpdates.has(Number(g.id)) ? "disabled" : ""} />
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
      <section class="card" style="display:flex;flex-direction:column;gap:12px;">
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <h3 style="margin:0;font-size:16px;display:flex;align-items:center;gap:8px;">
              <span style="width:10px;height:10px;border-radius:50%;background:${scopeInfo.accent};"></span>
              ${scopeInfo.label}
            </h3>
            <span class="badge" style="background:var(--surface-2);border:1px solid var(--border);">
              ${doneCount}/${allInScope.length} (${pct}%)
            </span>
          </div>
          <p style="margin:3px 0 8px;font-size:12px;color:var(--text-muted);">${scopeInfo.desc}</p>
          <div class="progress-track">
            <div class="progress-fill" style="width:${pct}%;background:${scopeInfo.accent};"></div>
          </div>
        </div>
        <div style="display:flex;flex-direction:column;gap:9px;">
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
      state.goals[idx] = { ...previous, completed: cb.checked };
      pendingGoalUpdates.add(id);
      rerender();

      try {
        const updated = await api.updateGoal(id, { completed: cb.checked });
        const updatedIdx = state.goals.findIndex((g) => Number(g.id) === id);
        if (updatedIdx >= 0) state.goals[updatedIdx] = updated;
        toast(cb.checked ? "Goal achieved! Keep going!" : "Goal reopened", cb.checked ? "success" : "default");
      } catch (err) {
        const currentIdx = state.goals.findIndex((g) => Number(g.id) === id);
        if (currentIdx >= 0) state.goals[currentIdx] = previous;
        toast(err.message, "error");
      } finally {
        pendingGoalUpdates.delete(id);
        rerender();
      }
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
