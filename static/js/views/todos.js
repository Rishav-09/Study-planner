import { api } from "../api.js";
import { icon } from "../icons.js";
import { esc, state, subjectBadge, toast, todayIso } from "../state.js";

const PRIO_STYLE = {
  high: { bg: "#ffe4e6", color: "#e11d48", label: "High" },
  medium: { bg: "#fef3c7", color: "#d97706", label: "Medium" },
  low: { bg: "#d1fae5", color: "#059669", label: "Low" },
};

const pendingTodoUpdates = new Set();

export function renderTodos(root, actionsEl, rerender) {
  const completedCount = state.todos.filter((t) => t.completed).length;

  actionsEl.innerHTML = `
    <div class="tab-pills">
      <button class="tab-pill ${state.ui.todosFilter === "all" ? "active" : ""}" data-tfilter="all">All (${state.todos.length})</button>
      <button class="tab-pill ${state.ui.todosFilter === "active" ? "active" : ""}" data-tfilter="active">Active (${state.todos.length - completedCount})</button>
      <button class="tab-pill ${state.ui.todosFilter === "done" ? "active" : ""}" data-tfilter="done">Done (${completedCount})</button>
    </div>
    ${completedCount ? `<button class="btn btn-secondary btn-sm" id="clear-done-todos">Clear Completed</button>` : ""}
  `;

  actionsEl.querySelectorAll("[data-tfilter]").forEach((btn) => {
    btn.onclick = () => {
      state.ui.todosFilter = btn.dataset.tfilter;
      rerender();
    };
  });
  const clearBtn = document.getElementById("clear-done-todos");
  if (clearBtn) {
    clearBtn.onclick = async () => {
      try {
        await api.clearCompletedTodos();
        state.todos = state.todos.filter((t) => !t.completed);
        toast("Cleared completed tasks");
        rerender();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  }

  const subjectOpts = [
    `<option value="">No Subject</option>`,
    ...state.subjects.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`),
  ].join("");

  const filtered = state.todos.filter((t) => {
    if (state.ui.todosFilter === "active") return !t.completed;
    if (state.ui.todosFilter === "done") return Boolean(t.completed);
    return true;
  });

  const listHtml = filtered.length
    ? filtered
        .map((t) => {
          const p = PRIO_STYLE[t.priority] || PRIO_STYLE.medium;
          return `
          <div class="todo-item ${t.completed ? "done" : ""}">
            <input type="checkbox" class="check-box todo-toggle" data-id="${t.id}" ${t.completed ? "checked" : ""}
              ${pendingTodoUpdates.has(Number(t.id)) ? "disabled" : ""} />
            <div class="item-body">
              <div class="item-title">${esc(t.title)}</div>
              <div class="item-meta">
                <span class="badge" style="background:${p.bg};color:${p.color};">${p.label} Priority</span>
                ${subjectBadge(t.subject_id)}
                ${t.due_date ? `<span>Due: ${esc(t.due_date)}</span>` : ""}
              </div>
            </div>
            <button class="icon-btn todo-del" data-id="${t.id}" title="Delete task">${icon("trash", 15)}</button>
          </div>
        `;
        })
        .join("")
    : `<div style="padding:28px;text-align:center;color:var(--text-muted);border:1px dashed var(--border);border-radius:14px;">Nothing here — add a study task above!</div>`;

  root.innerHTML = `
    <form id="add-todo-form" class="card" style="margin-bottom:18px;">
      <div style="display:grid;grid-template-columns:1fr 140px 180px 150px auto;gap:10px;align-items:center;" class="todo-form-grid">
        <input class="input" name="title" placeholder="Add a study task (e.g. Revise Biology Reproduction diagrams)..." required />
        <select class="select" name="priority">
          <option value="high">High Priority</option>
          <option value="medium" selected>Medium Priority</option>
          <option value="low">Low Priority</option>
        </select>
        <select class="select" name="subject_id">${subjectOpts}</select>
        <input class="input" type="date" name="due_date" value="${todayIso()}" />
        <button class="btn btn-primary" type="submit">${icon("plus", 15)} Add Task</button>
      </div>
    </form>

    <div class="card" style="display:flex;flex-direction:column;gap:10px;">
      ${listHtml}
    </div>
    <style>
      @media (max-width: 900px) {
        .todo-form-grid { grid-template-columns: 1fr !important; }
      }
    </style>
  `;

  document.getElementById("add-todo-form").onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const created = await api.createTodo({
        title: fd.get("title"),
        priority: fd.get("priority"),
        subject_id: fd.get("subject_id") || null,
        due_date: fd.get("due_date") || "",
      });
      state.todos.unshift(created);
      toast("Task added!", "success");
      rerender();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  root.querySelectorAll(".todo-toggle").forEach((cb) => {
    cb.onchange = async () => {
      const id = Number(cb.dataset.id);
      const idx = state.todos.findIndex((t) => Number(t.id) === id);
      if (idx < 0) return;
      const previous = state.todos[idx];
      state.todos[idx] = { ...previous, completed: cb.checked };
      pendingTodoUpdates.add(id);
      rerender();

      try {
        const updated = await api.updateTodo(id, { completed: cb.checked });
        const updatedIdx = state.todos.findIndex((t) => Number(t.id) === id);
        if (updatedIdx >= 0) state.todos[updatedIdx] = updated;
      } catch (err) {
        const currentIdx = state.todos.findIndex((t) => Number(t.id) === id);
        if (currentIdx >= 0) state.todos[currentIdx] = previous;
        toast(err.message, "error");
      } finally {
        pendingTodoUpdates.delete(id);
        rerender();
      }
    };
  });

  root.querySelectorAll(".todo-del").forEach((btn) => {
    btn.onclick = async () => {
      const id = Number(btn.dataset.id);
      try {
        await api.deleteTodo(id);
        state.todos = state.todos.filter((t) => Number(t.id) !== id);
        toast("Task removed");
        rerender();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
}
