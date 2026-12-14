import { api } from "../api.js";
import { icon } from "../icons.js";
import { esc, state, subjectBadge, toast, todayIso } from "../state.js";

const PRIO_STYLE = {
  high: { bg: "#ffe4e6", color: "#e11d48", label: "High" },
  medium: { bg: "#fef3c7", color: "#d97706", label: "Medium" },
  low: { bg: "#d1fae5", color: "#059669", label: "Low" },
};

const pendingTodoUpdates = new Map();
const confirmedTodoUpdates = new Map();
const savingTodoUpdates = new Set();

function updateTodoFilterCounts(actionsEl) {
  const completed = state.todos.filter((todo) => todo.completed).length;
  const counts = {
    all: state.todos.length,
    active: state.todos.length - completed,
    done: completed,
  };
  for (const [filter, count] of Object.entries(counts)) {
    const element = actionsEl.querySelector(`[data-tfilter-count="${filter}"]`);
    if (element) element.textContent = String(count);
  }
}

function updateTodoRow(root, todo, completed) {
  const row = root.querySelector(`.todo-toggle[data-id="${todo.id}"]`)?.closest(".todo-item");
  if (!row) return;
  const shouldHide =
    (state.ui.todosFilter === "active" && completed) ||
    (state.ui.todosFilter === "done" && !completed);
  if (shouldHide) {
    row.remove();
    const list = root.querySelector("#todo-list");
    if (list && !list.querySelector(".todo-item")) {
      list.innerHTML = `<div data-todo-empty style="padding:28px;text-align:center;color:var(--text-muted);border:1px dashed var(--border);border-radius:14px;">Nothing here — add a study task above!</div>`;
    }
  } else {
    row.classList.toggle("done", completed);
  }
}

async function saveTodoUpdates(id, root, actionsEl, rerender) {
  if (savingTodoUpdates.has(id)) return;
  savingTodoUpdates.add(id);
  try {
    while (pendingTodoUpdates.has(id)) {
      const completed = pendingTodoUpdates.get(id);
      pendingTodoUpdates.delete(id);
      if (confirmedTodoUpdates.get(id) === completed) continue;

      const updated = await api.updateTodo(id, { completed });
      confirmedTodoUpdates.set(id, Boolean(updated.completed));
      const idx = state.todos.findIndex((todo) => Number(todo.id) === id);
      if (idx >= 0) {
        state.todos[idx] = {
          ...updated,
          completed: pendingTodoUpdates.has(id) ? pendingTodoUpdates.get(id) : Boolean(updated.completed),
        };
      }
      updateTodoFilterCounts(actionsEl);
    }
  } catch (err) {
    pendingTodoUpdates.delete(id);
    const idx = state.todos.findIndex((todo) => Number(todo.id) === id);
    if (idx >= 0 && confirmedTodoUpdates.has(id)) {
      state.todos[idx] = { ...state.todos[idx], completed: confirmedTodoUpdates.get(id) };
    }
    if (state.ui.todosFilter === "all") {
      const todo = state.todos.find((item) => Number(item.id) === id);
      const checkbox = root.querySelector(`.todo-toggle[data-id="${id}"]`);
      if (checkbox && todo) checkbox.checked = Boolean(todo.completed);
      checkbox?.closest(".todo-item")?.classList.toggle("done", Boolean(todo?.completed));
    } else {
      rerender();
    }
    updateTodoFilterCounts(actionsEl);
    toast(err.message, "error");
  } finally {
    savingTodoUpdates.delete(id);
    if (!pendingTodoUpdates.has(id)) confirmedTodoUpdates.delete(id);
  }
}

export function renderTodos(root, actionsEl, rerender) {
  const completedCount = state.todos.filter((t) => t.completed).length;

  actionsEl.innerHTML = `
    <div class="tab-pills">
      <button class="tab-pill ${state.ui.todosFilter === "all" ? "active" : ""}" data-tfilter="all">All (<span data-tfilter-count="all">${state.todos.length}</span>)</button>
      <button class="tab-pill ${state.ui.todosFilter === "active" ? "active" : ""}" data-tfilter="active">Active (<span data-tfilter-count="active">${state.todos.length - completedCount}</span>)</button>
      <button class="tab-pill ${state.ui.todosFilter === "done" ? "active" : ""}" data-tfilter="done">Done (<span data-tfilter-count="done">${completedCount}</span>)</button>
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
            />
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

    <div id="todo-list" class="card" style="display:flex;flex-direction:column;gap:10px;">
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
      const completed = cb.checked;
      if (!confirmedTodoUpdates.has(id)) confirmedTodoUpdates.set(id, Boolean(previous.completed));
      state.todos[idx] = { ...previous, completed };
      pendingTodoUpdates.set(id, completed);
      updateTodoRow(root, state.todos[idx], completed);
      updateTodoFilterCounts(actionsEl);
      void saveTodoUpdates(id, root, actionsEl, rerender);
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
