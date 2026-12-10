import { api } from "../api.js";
import { icon } from "../icons.js";
import { esc, getSubject, state, subjectBadge, toast } from "../state.js";

const STATUS_META = {
  not_started: { label: "Not Started", bg: "#e2e8f0", color: "#475569" },
  studying: { label: "Studying", bg: "#dbeafe", color: "#2563eb" },
  revised: { label: "Revised", bg: "#fef3c7", color: "#d97706" },
  mastered: { label: "Mastered", bg: "#d1fae5", color: "#059669" },
};

export function renderSyllabus(root, actionsEl, rerender) {
  const filterOpts = [
    `<option value="all">All Subjects</option>`,
    ...state.subjects.map(
      (s) => `<option value="${s.id}" ${String(state.ui.syllabusSubjectFilter) === String(s.id) ? "selected" : ""}>${esc(s.name)}</option>`
    ),
  ].join("");

  actionsEl.innerHTML = `
    <select class="select" id="syl-filter" style="width:200px;">${filterOpts}</select>
  `;
  document.getElementById("syl-filter").onchange = (e) => {
    state.ui.syllabusSubjectFilter = e.target.value;
    rerender();
  };

  // Per-subject mastery summary cards
  const summaryHtml = state.subjects
    .map((s) => {
      const topics = state.syllabus.filter((t) => Number(t.subject_id) === Number(s.id));
      if (!topics.length) return "";
      const done = topics.filter((t) => t.status === "revised" || t.status === "mastered").length;
      const pct = Math.round((done / topics.length) * 100);
      return `
      <div class="card" style="padding:14px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <span style="font-weight:700;font-size:13.5px;color:${esc(s.color)};">${esc(s.name)}</span>
          <span style="font-size:12px;font-weight:700;">${done}/${topics.length} (${pct}%)</span>
        </div>
        <div class="progress-track">
          <div class="progress-fill" style="width:${pct}%;background:${esc(s.color)};"></div>
        </div>
      </div>
    `;
    })
    .filter(Boolean)
    .join("");

  const filteredTopics = state.syllabus.filter((t) =>
    state.ui.syllabusSubjectFilter === "all"
      ? true
      : Number(t.subject_id) === Number(state.ui.syllabusSubjectFilter)
  );

  const topicRowsHtml = filteredTopics
    .map((t) => {
      const st = STATUS_META[t.status] || STATUS_META.not_started;
      return `
      <div class="todo-item" style="align-items:center;">
        <div class="item-body">
          <div class="item-title">${esc(t.chapter)}</div>
          <div class="item-meta">
            ${subjectBadge(t.subject_id)}
            <span class="badge" style="background:${st.bg};color:${st.color};">${st.label}</span>
            ${t.needs_revision && t.next_revision_date ? `<span>Next Rev: ${esc(t.next_revision_date)}</span>` : ""}
          </div>
        </div>
        <select class="select syl-status-sel" data-id="${t.id}" style="width:140px;padding:6px 8px;font-size:12px;">
          <option value="not_started" ${t.status === "not_started" ? "selected" : ""}>Not Started</option>
          <option value="studying" ${t.status === "studying" ? "selected" : ""}>Studying</option>
          <option value="revised" ${t.status === "revised" ? "selected" : ""}>Revised</option>
          <option value="mastered" ${t.status === "mastered" ? "selected" : ""}>Mastered</option>
        </select>
        <button class="btn btn-secondary btn-sm syl-rev-btn" data-id="${t.id}" title="Schedule / Advance Spaced Revision">
          ${icon("refresh", 14)} ${t.needs_revision ? "Mark Revised" : "Add Rev"}
        </button>
        <button class="icon-btn syl-del-btn" data-id="${t.id}" title="Delete Chapter">${icon("trash", 14)}</button>
      </div>
    `;
    })
    .join("");

  const addSubjectOpts = state.subjects
    .map((s) => `<option value="${s.id}">${esc(s.name)}</option>`)
    .join("");

  root.innerHTML = `
    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px;margin-bottom:18px;">
      ${summaryHtml}
    </div>

    <form id="add-syl-form" class="card" style="margin-bottom:18px;">
      <div style="display:grid;grid-template-columns:210px 1fr auto;gap:10px;align-items:center;" class="syl-form-grid">
        <select class="select" name="subject_id">${addSubjectOpts}</select>
        <input class="input" name="chapter" placeholder="Add syllabus chapter or module (e.g. Organic Chemistry, Dynamic Programming)..." required />
        <button class="btn btn-primary" type="submit">${icon("plus", 15)} Add Chapter</button>
      </div>
    </form>

    <div class="card" style="display:flex;flex-direction:column;gap:10px;">
      ${topicRowsHtml || `<div style="padding:24px;text-align:center;color:var(--text-muted);">No chapters in this filter.</div>`}
    </div>
    <style>
      @media (max-width: 820px) {
        .syl-form-grid { grid-template-columns: 1fr !important; }
      }
    </style>
  `;

  document.getElementById("add-syl-form").onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const created = await api.createSyllabusTopic({
        subject_id: Number(fd.get("subject_id")),
        chapter: fd.get("chapter"),
      });
      state.syllabus.push(created);
      toast("Chapter added to syllabus!", "success");
      rerender();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  root.querySelectorAll(".syl-status-sel").forEach((sel) => {
    sel.onchange = async () => {
      const id = Number(sel.dataset.id);
      try {
        const updated = await api.updateSyllabusTopic(id, { status: sel.value });
        const idx = state.syllabus.findIndex((t) => Number(t.id) === id);
        if (idx >= 0) state.syllabus[idx] = updated;
        rerender();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });

  root.querySelectorAll(".syl-rev-btn").forEach((btn) => {
    btn.onclick = async () => {
      const id = Number(btn.dataset.id);
      try {
        const updated = await api.updateSyllabusTopic(id, { action: "mark_revised" });
        const idx = state.syllabus.findIndex((t) => Number(t.id) === id);
        if (idx >= 0) state.syllabus[idx] = updated;
        toast(`Revision logged! Next review on ${updated.next_revision_date}`, "success");
        rerender();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });

  root.querySelectorAll(".syl-del-btn").forEach((btn) => {
    btn.onclick = async () => {
      const id = Number(btn.dataset.id);
      try {
        await api.deleteSyllabusTopic(id);
        state.syllabus = state.syllabus.filter((t) => Number(t.id) !== id);
        toast("Chapter removed");
        rerender();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
}
