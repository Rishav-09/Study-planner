import { api } from "../api.js";
import { icon } from "../icons.js";
import { esc, state, toast, todayIso } from "../state.js";

function renderScoreChartSvg() {
  if (!state.mocks.length) {
    return `<div style="padding:32px;text-align:center;color:var(--text-muted);">Log your first mock test to see your score trend!</div>`;
  }
  const pts = state.mocks.map((m) => ({
    label: m.title.slice(0, 12),
    pct: Math.min(100, Math.max(0, Math.round((m.score / m.max_marks) * 100))),
  }));
  const width = 560;
  const height = 160;
  const stepX = pts.length > 1 ? (width - 80) / (pts.length - 1) : 0;

  const coords = pts.map((p, idx) => ({
    x: pts.length > 1 ? 40 + idx * stepX : width / 2,
    y: 125 - (p.pct / 100) * 95,
    ...p,
  }));

  const poly = coords.map((c) => `${c.x},${c.y}`).join(" ");
  const dots = coords
    .map(
      (c) => `
      <circle cx="${c.x}" cy="${c.y}" r="5.5" fill="#4f46e5" stroke="#fff" stroke-width="2" />
      <text x="${c.x}" y="${c.y - 10}" text-anchor="middle" font-size="11" font-weight="700" fill="currentColor">${c.pct}%</text>
      <text x="${c.x}" y="148" text-anchor="middle" font-size="10" fill="var(--text-muted)">${esc(c.label)}</text>
    `
    )
    .join("");

  return `
    <svg viewBox="0 0 ${width} ${height}" style="width:100%;height:175px;display:block;">
      <line x1="30" y1="30" x2="${width - 30}" y2="30" stroke="var(--border)" stroke-dasharray="4" />
      <line x1="30" y1="77" x2="${width - 30}" y2="77" stroke="var(--border)" stroke-dasharray="4" />
      <line x1="30" y1="125" x2="${width - 30}" y2="125" stroke="var(--border)" />
      ${pts.length > 1 ? `<polyline fill="none" stroke="#4f46e5" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" points="${poly}" />` : ""}
      ${dots}
    </svg>
  `;
}

export function renderMocks(root, actionsEl, rerender) {
  actionsEl.innerHTML = "";

  const rowsHtml = state.mocks
    .slice()
    .reverse()
    .map((m) => {
      const pct = Math.round((m.score / m.max_marks) * 100);
      const weakChips = (m.weak_topics || "")
        .split(",")
        .map((w) => w.trim())
        .filter(Boolean)
        .map(
          (w) => `
          <button class="btn btn-secondary btn-sm add-weak-goal" data-topic="${esc(w)}" title="Send to Weekly Goals">
            + Goal: ${esc(w)}
          </button>`
        )
        .join("");

      return `
      <div class="todo-item" style="justify-content:space-between;flex-wrap:wrap;">
        <div class="item-body">
          <div class="item-title">${esc(m.title)}</div>
          <div class="item-meta">
            <span class="badge" style="background:var(--primary-soft);color:var(--primary);">${esc(m.paper)}</span>
            <strong>${m.score} / ${m.max_marks} (${pct}%)</strong>
            <span>Accuracy: ${m.accuracy}%</span>
            <span>Date: ${esc(m.test_date)}</span>
          </div>
          ${weakChips ? `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;">${weakChips}</div>` : ""}
        </div>
        <button class="icon-btn mock-del" data-id="${m.id}" title="Delete mock entry">${icon("trash", 15)}</button>
      </div>
    `;
    })
    .join("");

  root.innerHTML = `
    <div class="card" style="margin-bottom:18px;">
      <div class="card-header">
        <h2 class="card-title">${icon("award", 18)} Score % Progression</h2>
        <span style="font-size:12px;color:var(--text-muted);">${state.mocks.length} Tests Logged</span>
      </div>
      ${renderScoreChartSvg()}
    </div>

    <form id="add-mock-form" class="card" style="margin-bottom:18px;">
      <div style="display:grid;grid-template-columns:1.3fr 140px 100px 100px 100px 140px;gap:10px;margin-bottom:10px;" class="mock-form-grid">
        <input class="input" name="title" placeholder="Test name (e.g. Full Practice Test #3)" required />
        <select class="select" name="paper">
          <option value="Full Test">Full Test</option>
          <option value="Sectional">Sectional</option>
          <option value="Quiz">Quick Quiz</option>
          <option value="PYQ">Previous Paper</option>
        </select>
        <input class="input" type="number" step="0.5" name="score" placeholder="Score" required />
        <input class="input" type="number" step="1" name="max_marks" value="300" placeholder="Max" required />
        <input class="input" type="number" step="0.5" name="accuracy" value="75" placeholder="Acc %" />
        <input class="input" type="date" name="test_date" value="${todayIso()}" />
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;">
        <input class="input" name="weak_topics" placeholder="Weak topics (comma separated, e.g. Mensuration, Optics) — turn them into Weekly Goals!" style="flex:1;min-width:240px;" />
        <button class="btn btn-primary" type="submit">${icon("plus", 15)} Log Mock Result</button>
      </div>
    </form>

    <div class="card" style="display:flex;flex-direction:column;gap:10px;">
      ${rowsHtml || `<div style="padding:24px;text-align:center;color:var(--text-muted);">No mock tests logged yet.</div>`}
    </div>
    <style>
      @media (max-width: 960px) {
        .mock-form-grid { grid-template-columns: 1fr 1fr !important; }
      }
    </style>
  `;

  document.getElementById("add-mock-form").onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const created = await api.createMock({
        title: fd.get("title"),
        paper: fd.get("paper"),
        score: Number(fd.get("score")),
        max_marks: Number(fd.get("max_marks")),
        accuracy: Number(fd.get("accuracy") || 0),
        test_date: fd.get("test_date"),
        weak_topics: fd.get("weak_topics"),
      });
      state.mocks.push(created);
      toast("Mock test logged!", "success");
      rerender();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  root.querySelectorAll(".add-weak-goal").forEach((btn) => {
    btn.onclick = async () => {
      const topic = btn.dataset.topic;
      try {
        const created = await api.createGoal({
          scope: "weekly",
          title: `Improve weak mock topic: ${topic}`,
          target_date: todayIso(),
        });
        state.goals.unshift(created);
        toast(`Added "${topic}" to Weekly Goals!`, "success");
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });

  root.querySelectorAll(".mock-del").forEach((btn) => {
    btn.onclick = async () => {
      const id = Number(btn.dataset.id);
      try {
        await api.deleteMock(id);
        state.mocks = state.mocks.filter((m) => Number(m.id) !== id);
        toast("Mock entry removed");
        rerender();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
}
