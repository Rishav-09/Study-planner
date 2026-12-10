import { api } from "../api.js";
import { icon } from "../icons.js";
import { DAYS, daysUntil, esc, getSubject, state, subjectBadge, toast, todayDayIndex, todayIso } from "../state.js";

function renderWeeklyHoursSvg() {
  const days = [];
  const today = new Date();
  for (let i = 6; i >= 0; i--) {
    const d = new Date(today);
    d.setDate(today.getDate() - i);
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    const iso = `${y}-${m}-${day}`;
    const mins = state.sessions
      .filter((s) => s.session_date === iso)
      .reduce((acc, s) => acc + Number(s.duration_minutes || 0), 0);
    days.push({
      label: d.toLocaleDateString(undefined, { weekday: "short" }),
      hours: +(mins / 60).toFixed(1),
    });
  }
  const maxH = Math.max(2, ...days.map((d) => d.hours));
  const bars = days
    .map((d, idx) => {
      const h = Math.round((d.hours / maxH) * 90);
      const x = 18 + idx * 52;
      const y = 108 - h;
      return `
        <rect x="${x}" y="${y}" width="32" height="${Math.max(4, h)}" rx="7" fill="url(#barGrad)" />
        <text x="${x + 16}" y="${y - 5}" text-anchor="middle" font-size="10" font-weight="700" fill="currentColor">${d.hours}h</text>
        <text x="${x + 16}" y="126" text-anchor="middle" font-size="10.5" fill="var(--text-muted)">${d.label}</text>
      `;
    })
    .join("");

  return `
    <svg viewBox="0 0 390 136" style="width:100%;height:150px;display:block;">
      <defs>
        <linearGradient id="barGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#4f46e5" />
          <stop offset="100%" stop-color="#06b6d4" />
        </linearGradient>
      </defs>
      ${bars}
    </svg>
  `;
}

export function renderDashboard(root, actionsEl, rerender, navigate) {
  actionsEl.innerHTML = `
    <button class="btn btn-secondary" id="dash-go-tt">${icon("calendar", 15)} Open Full Timetable</button>
    <button class="btn btn-primary" id="dash-go-notes">${icon("upload", 15)} Upload Notes</button>
  `;

  const daysLeft = daysUntil(state.settings.exam_date);
  const dailyGoals = state.goals.filter((g) => g.scope === "daily");
  const dailyDone = dailyGoals.filter((g) => g.completed).length;
  const activeTodos = state.todos.filter((t) => !t.completed).length;

  const today = todayIso();
  const totalWeekMins = state.sessions
    .filter((s) => daysUntil(s.session_date) !== null && daysUntil(s.session_date) >= -6)
    .reduce((acc, s) => acc + Number(s.duration_minutes || 0), 0);

  const masteredCount = state.syllabus.filter((t) => t.status === "mastered" || t.status === "revised").length;
  const syllabusPct = state.syllabus.length ? Math.round((masteredCount / state.syllabus.length) * 100) : 0;

  const todayIdx = todayDayIndex();
  const todayBlocks = state.timetable.slots
    .map((slot) => {
      const cell = state.timetable.cells.find(
        (c) => Number(c.slot_id) === Number(slot.id) && Number(c.day_index) === todayIdx
      );
      if (!cell || (!cell.title && !cell.subject_id)) return null;
      return { slot: slot.label, cell, subject: getSubject(cell.subject_id) };
    })
    .filter(Boolean);

  const todayScheduleHtml = todayBlocks.length
    ? todayBlocks
        .map(({ slot, cell, subject }) => {
          const color = subject?.color || "#4f46e5";
          const tint = subject?.bg_tint || "#eef2ff";
          return `
          <div class="tt-card" style="--cell-color:${esc(color)};--cell-bg:${esc(tint)};min-height:auto;flex-direction:row;align-items:center;">
            <div>
              <div style="font-size:11px;font-weight:700;opacity:0.75;">${esc(slot)}</div>
              <div class="tt-card-title">${esc(cell.title || subject?.name)}</div>
            </div>
            ${subject ? `<span class="tt-card-subj">${esc(subject.name)}</span>` : ""}
          </div>
        `;
        })
        .join("")
    : `<div style="padding:20px;text-align:center;color:var(--text-muted);border:1px dashed var(--border);border-radius:12px;">No blocks scheduled for ${DAYS[todayIdx]}. Add some in Timetable!</div>`;

  const dueRevisions = [
    ...state.notes
      .filter((n) => n.needs_revision && (!n.next_revision_date || n.next_revision_date <= today))
      .map((n) => ({ kind: "note", id: n.id, title: n.title, date: n.next_revision_date || today })),
    ...state.syllabus
      .filter((t) => t.needs_revision && (!t.next_revision_date || t.next_revision_date <= today))
      .map((t) => ({ kind: "syllabus", id: t.id, title: t.chapter, date: t.next_revision_date || today })),
  ];

  const revHtml = dueRevisions.length
    ? dueRevisions
        .slice(0, 5)
        .map(
          (r) => `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 12px;background:var(--surface-2);border-radius:10px;border:1px solid var(--border);">
          <div>
            <div style="font-size:13px;font-weight:600;">${esc(r.title)}</div>
            <div style="font-size:11px;color:var(--text-muted);">${r.kind === "note" ? "Note" : "Chapter"} • Due ${esc(r.date)}</div>
          </div>
          <button class="btn btn-success btn-sm dash-mark-rev" data-kind="${r.kind}" data-id="${r.id}">Revised</button>
        </div>
      `
        )
        .join("")
    : `<div style="padding:18px;text-align:center;font-size:13px;color:var(--text-muted);">All caught up on revisions!</div>`;

  const niceDate = new Date().toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" });

  root.innerHTML = `
    <div class="hero-banner">
      <div>
        <div style="font-size:12px;font-weight:800;letter-spacing:0.06em;text-transform:uppercase;color:var(--primary);margin-bottom:4px;">
          ${esc(niceDate)} • ${esc(state.settings.exam_name || "My Target Goal")}
        </div>
        <h2 style="margin:0;font-size:24px;font-weight:900;letter-spacing:-0.03em;">
          Ready to lock in today?
        </h2>
        <p style="margin:4px 0 0;font-size:13.5px;color:var(--text-muted);">
          You have <strong>${todayBlocks.length} study blocks</strong> planned today and <strong>${dailyGoals.length - dailyDone} daily goals</strong> left to crush.
        </p>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;">
        <button class="btn btn-secondary" id="hero-open-goals">${icon("target", 15)} Check Goals</button>
        <button class="btn btn-primary" id="hero-open-tt">${icon("calendar", 15)} View Colourful Timetable</button>
      </div>
    </div>

    <div class="grid-4" style="margin-bottom:18px;">
      <div class="stat-card">
        <div class="stat-pill-icon" style="background:rgba(255,92,53,0.12);color:#ff5c35;">${icon("compass", 18)}</div>
        <div class="stat-label">Target Countdown</div>
        <div class="stat-value">${daysLeft !== null ? `${Math.max(0, daysLeft)} Days` : "Set Date"}</div>
        <div class="stat-sub">${esc(state.settings.exam_date || "No target date")}</div>
      </div>
      <div class="stat-card">
        <div class="stat-pill-icon" style="background:rgba(13,148,136,0.12);color:#0d9488;">${icon("checkSquare", 18)}</div>
        <div class="stat-label">Daily Goals</div>
        <div class="stat-value">${dailyDone}/${dailyGoals.length}</div>
        <div class="stat-sub">${activeTodos} active to-do tasks</div>
      </div>
      <div class="stat-card">
        <div class="stat-pill-icon" style="background:rgba(8,145,178,0.12);color:#0891b2;">${icon("clock", 18)}</div>
        <div class="stat-label">7-Day Study Time</div>
        <div class="stat-value">${(totalWeekMins / 60).toFixed(1)} hrs</div>
        <div class="stat-sub">Logged via Focus Timer</div>
      </div>
      <div class="stat-card">
        <div class="stat-pill-icon" style="background:rgba(124,58,237,0.12);color:#7c3aed;">${icon("book", 18)}</div>
        <div class="stat-label">Syllabus Mastery</div>
        <div class="stat-value">${syllabusPct}%</div>
        <div class="stat-sub">${masteredCount}/${state.syllabus.length} chapters done</div>
      </div>
    </div>

    <div class="grid-2" style="margin-bottom:18px;">
      <section class="card">
        <div class="card-header">
          <h2 class="card-title">${icon("calendar", 18)} Today's Study Plan (${DAYS[todayIdx]})</h2>
          <button class="btn btn-ghost btn-sm" id="dash-edit-tt">Edit</button>
        </div>
        <div style="display:flex;flex-direction:column;gap:9px;">
          ${todayScheduleHtml}
        </div>
      </section>

      <section class="card">
        <div class="card-header">
          <h2 class="card-title">${icon("clock", 18)} Weekly Focus Hours</h2>
          <span class="badge" style="background:var(--primary-soft);color:var(--primary);">Last 7 Days</span>
        </div>
        ${renderWeeklyHoursSvg()}
        <div style="margin-top:12px;">
          <div style="font-size:12px;font-weight:700;color:var(--text-muted);margin-bottom:8px;">SPACED REVISION DUE</div>
          <div style="display:flex;flex-direction:column;gap:8px;">${revHtml}</div>
        </div>
      </section>
    </div>

    <div class="grid-2">
      <section class="card">
        <div class="card-header">
          <h2 class="card-title">${icon("target", 18)} Quick Goals Check-In</h2>
          <button class="btn btn-ghost btn-sm" id="dash-all-goals">View All</button>
        </div>
        <div style="display:flex;flex-direction:column;gap:8px;">
          ${
            state.goals
              .slice(0, 5)
              .map(
                (g) => `
              <div class="goal-item ${g.completed ? "done" : ""}" style="padding:9px 12px;">
                <input type="checkbox" class="check-box dash-goal-toggle" data-id="${g.id}" ${g.completed ? "checked" : ""} />
                <div class="item-body">
                  <div class="item-title" style="font-size:13.5px;">${esc(g.title)}</div>
                  <div class="item-meta">
                    <span class="badge" style="background:var(--surface);border:1px solid var(--border);text-transform:capitalize;">${esc(g.scope)}</span>
                    ${subjectBadge(g.subject_id)}
                  </div>
                </div>
              </div>
            `
              )
              .join("") || `<div style="color:var(--text-muted);font-size:13px;">No goals added yet.</div>`
          }
        </div>
      </section>

      <section class="card">
        <div class="card-header">
          <h2 class="card-title">${icon("checkSquare", 18)} Quick To-Do List</h2>
          <button class="btn btn-ghost btn-sm" id="dash-all-todos">View All</button>
        </div>
        <div style="display:flex;flex-direction:column;gap:8px;">
          ${
            state.todos
              .slice(0, 5)
              .map(
                (t) => `
              <div class="todo-item ${t.completed ? "done" : ""}" style="padding:9px 12px;">
                <input type="checkbox" class="check-box dash-todo-toggle" data-id="${t.id}" ${t.completed ? "checked" : ""} />
                <div class="item-body">
                  <div class="item-title" style="font-size:13.5px;">${esc(t.title)}</div>
                  <div class="item-meta">${subjectBadge(t.subject_id)}</div>
                </div>
              </div>
            `
              )
              .join("") || `<div style="color:var(--text-muted);font-size:13px;">No tasks added yet.</div>`
          }
        </div>
      </section>
    </div>
  `;

  document.getElementById("hero-open-tt").onclick = () => navigate("timetable");
  document.getElementById("hero-open-goals").onclick = () => navigate("goals");
  document.getElementById("dash-go-tt").onclick = () => navigate("timetable");
  document.getElementById("dash-edit-tt").onclick = () => {
    state.ui.timetableEditMode = true;
    navigate("timetable");
  };
  document.getElementById("dash-go-notes").onclick = () => navigate("notes");
  document.getElementById("dash-all-goals").onclick = () => navigate("goals");
  document.getElementById("dash-all-todos").onclick = () => navigate("todos");

  root.querySelectorAll(".dash-goal-toggle").forEach((cb) => {
    cb.onchange = async () => {
      const id = Number(cb.dataset.id);
      const updated = await api.updateGoal(id, { completed: cb.checked });
      const idx = state.goals.findIndex((g) => Number(g.id) === id);
      if (idx >= 0) state.goals[idx] = updated;
      rerender();
    };
  });

  root.querySelectorAll(".dash-todo-toggle").forEach((cb) => {
    cb.onchange = async () => {
      const id = Number(cb.dataset.id);
      const updated = await api.updateTodo(id, { completed: cb.checked });
      const idx = state.todos.findIndex((t) => Number(t.id) === id);
      if (idx >= 0) state.todos[idx] = updated;
      rerender();
    };
  });

  root.querySelectorAll(".dash-mark-rev").forEach((btn) => {
    btn.onclick = async () => {
      const id = Number(btn.dataset.id);
      try {
        if (btn.dataset.kind === "note") {
          const updated = await api.updateNote(id, { action: "mark_revised" });
          const idx = state.notes.findIndex((n) => Number(n.id) === id);
          if (idx >= 0) state.notes[idx] = updated;
        } else {
          const updated = await api.updateSyllabusTopic(id, { action: "mark_revised" });
          const idx = state.syllabus.findIndex((t) => Number(t.id) === id);
          if (idx >= 0) state.syllabus[idx] = updated;
        }
        toast("Marked revised! Next spaced review scheduled.", "success");
        rerender();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
}
