import { api } from "../api.js";
import { icon } from "../icons.js";
import { DAYS, esc, getSubject, openModal, state, toast } from "../state.js";

function findCell(slotId, dayIndex) {
  return state.timetable.cells.find(
    (c) => Number(c.slot_id) === Number(slotId) && Number(c.day_index) === Number(dayIndex)
  );
}

export function renderTimetable(root, actionsEl, rerender) {
  const isEdit = state.ui.timetableEditMode;
  const todayIdx = (new Date().getDay() + 6) % 7;

  actionsEl.innerHTML = isEdit
    ? `
      <button class="btn btn-secondary" id="tt-add-slot">${icon("plus", 15)} Add Time Slot</button>
      <button class="btn btn-secondary" id="tt-cancel-edit">Cancel</button>
      <button class="btn btn-success" id="tt-save">${icon("checkSquare", 15)} Save Colourful Timetable</button>
    `
    : `
      <button class="btn btn-secondary" id="tt-add-subject">${icon("plus", 15)} Custom Subject</button>
      <button class="btn btn-primary" id="tt-enter-edit">${icon("edit", 15)} Edit Timetable Grid</button>
    `;

  const legendHtml = state.subjects
    .map(
      (s) => `
      <span class="legend-chip" style="background:${esc(s.bg_tint)};color:${esc(s.color)};border-color:${esc(s.color)}44;">
        <span class="legend-dot" style="background:${esc(s.color)};"></span>
        ${esc(s.name)}
      </span>`
    )
    .join("");

  const headerCols = DAYS.map(
    (day, idx) =>
      `<th class="${idx === todayIdx ? "today-col" : ""}">${day}${idx === todayIdx ? " • Today" : ""}</th>`
  ).join("");

  const rowsHtml = state.timetable.slots
    .map((slot) => {
      const slotHeader = isEdit
        ? `
          <div style="display:flex;flex-direction:column;gap:6px;">
            <input class="input tt-slot-input" data-slot-id="${slot.id}" value="${esc(slot.label)}" style="padding:6px 8px;font-size:12px;" />
            <button class="btn btn-danger btn-sm tt-del-slot" data-slot-id="${slot.id}" type="button">Remove</button>
          </div>
        `
        : `<div style="display:flex;align-items:center;gap:6px;">${icon("clock", 14)}<span>${esc(slot.label)}</span></div>`;

      const cellsHtml = DAYS.map((_, dayIdx) => {
        const cell = findCell(slot.id, dayIdx);
        const subj = cell?.subject_id ? getSubject(cell.subject_id) : null;
        const todayCls = dayIdx === todayIdx ? "today-col" : "";

        if (isEdit) {
          const subjectOpts = [
            `<option value="">-- Subject Colour --</option>`,
            ...state.subjects.map(
              (s) =>
                `<option value="${s.id}" ${Number(cell?.subject_id) === Number(s.id) ? "selected" : ""}>${esc(s.name)}</option>`
            ),
          ].join("");
          return `
            <td class="${todayCls}">
              <div class="tt-edit-box">
                <input type="text" class="tt-cell-title" data-slot-id="${slot.id}" data-day="${dayIdx}" placeholder="Topic / Study block..." value="${esc(cell?.title || "")}" />
                <select class="tt-cell-subj" data-slot-id="${slot.id}" data-day="${dayIdx}">
                  ${subjectOpts}
                </select>
              </div>
            </td>
          `;
        }

        if (!cell || (!cell.title && !subj)) {
          return `<td class="${todayCls}"><div class="tt-empty">Free / Rest</div></td>`;
        }

        const color = subj?.color || "#4f46e5";
        const tint = subj?.bg_tint || "#eef2ff";
        return `
          <td class="${todayCls}">
            <div class="tt-card" style="--cell-color:${esc(color)};--cell-bg:${esc(tint)};">
              <div class="tt-card-title">${esc(cell.title || subj?.name || "Study Block")}</div>
              ${subj ? `<span class="tt-card-subj">${esc(subj.name)}</span>` : ""}
            </div>
          </td>
        `;
      }).join("");

      return `
        <tr>
          <td class="slot-label-cell">${slotHeader}</td>
          ${cellsHtml}
        </tr>
      `;
    })
    .join("");

  root.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;margin-bottom:14px;">
      <div class="timetable-legend" style="margin-bottom:0;">${legendHtml}</div>
      <span style="font-size:12.5px;color:var(--text-muted);">
        ${isEdit ? "Type into any cell, choose a subject colour, then click <strong>Save Colourful Timetable</strong>." : "Click <strong>Edit Timetable Grid</strong> anytime to customize slots &amp; colours."}
      </span>
    </div>
    <div class="timetable-wrap">
      <table class="timetable-table">
        <thead>
          <tr>
            <th>Time Slot</th>
            ${headerCols}
          </tr>
        </thead>
        <tbody>
          ${rowsHtml || `<tr><td colspan="8" style="text-align:center;padding:32px;color:var(--text-muted);">No time slots yet. Enter Edit Mode to add your first slot!</td></tr>`}
        </tbody>
      </table>
    </div>
  `;

  if (!isEdit) {
    document.getElementById("tt-enter-edit").onclick = () => {
      state.ui.timetableEditMode = true;
      rerender();
    };
    document.getElementById("tt-add-subject").onclick = () => openNewSubjectModal(rerender);
  } else {
    document.getElementById("tt-cancel-edit").onclick = () => {
      state.ui.timetableEditMode = false;
      rerender();
    };
    document.getElementById("tt-add-slot").onclick = () => openNewSlotModal(rerender);
    root.querySelectorAll(".tt-del-slot").forEach((btn) => {
      btn.onclick = async () => {
        const slotId = Number(btn.dataset.slotId);
        try {
          await api.deleteSlot(slotId);
          state.timetable.slots = state.timetable.slots.filter((s) => Number(s.id) !== slotId);
          state.timetable.cells = state.timetable.cells.filter((c) => Number(c.slot_id) !== slotId);
          toast("Slot removed");
          rerender();
        } catch (err) {
          toast(err.message, "error");
        }
      };
    });
    document.getElementById("tt-save").onclick = async () => {
      const updatedSlots = [...root.querySelectorAll(".tt-slot-input")].map((inp) => ({
        id: Number(inp.dataset.slotId),
        label: inp.value.trim() || "Study Slot",
      }));
      const cellMap = new Map();
      root.querySelectorAll(".tt-cell-title").forEach((inp) => {
        const key = `${inp.dataset.slotId}_${inp.dataset.day}`;
        cellMap.set(key, {
          slot_id: Number(inp.dataset.slotId),
          day_index: Number(inp.dataset.day),
          title: inp.value.trim(),
          subject_id: null,
        });
      });
      root.querySelectorAll(".tt-cell-subj").forEach((sel) => {
        const key = `${sel.dataset.slotId}_${sel.dataset.day}`;
        const entry = cellMap.get(key);
        if (entry) {
          entry.subject_id = sel.value ? Number(sel.value) : null;
        }
      });

      const timetableDraft = {
        slots: updatedSlots,
        cells: [...cellMap.values()],
      };
      state.timetable = timetableDraft;
      state.ui.timetableEditMode = false;
      rerender();

      try {
        const res = await api.saveTimetable(updatedSlots, [...cellMap.values()]);
        state.timetable = res;
        toast("Timetable saved with vibrant colours!", "success");
      } catch (err) {
        state.ui.timetableEditMode = true;
        toast(err.message, "error");
      } finally {
        rerender();
      }
    };
  }
}

function openNewSlotModal(rerender) {
  const quickSlots = ["05:30 - 07:00", "11:30 - 13:00", "16:30 - 18:00", "22:00 - 23:30"];
  openModal(
    "Add Custom Time Slot",
    `
    <form id="new-slot-form" style="display:flex;flex-direction:column;gap:14px;">
      <div>
        <div style="font-size:12px;font-weight:700;color:var(--text-muted);margin-bottom:8px;">QUICK PRESETS</div>
        <div style="display:flex;flex-wrap:wrap;gap:8px;">
          ${quickSlots.map((q) => `<button type="button" class="btn btn-secondary btn-sm slot-preset-btn" data-val="${q}">${q}</button>`).join("")}
        </div>
      </div>
      <div class="grid-2">
        <div>
          <label style="font-size:12px;font-weight:700;">Start Time</label>
          <input class="input" type="time" id="slot-start-time" value="22:00" />
        </div>
        <div>
          <label style="font-size:12px;font-weight:700;">End Time</label>
          <input class="input" type="time" id="slot-end-time" value="23:30" />
        </div>
      </div>
      <div>
        <label style="font-size:12px;font-weight:700;">Slot Label (Editable)</label>
        <input class="input" id="slot-label-input" name="label" value="22:00 - 23:30" placeholder="e.g. 22:00 - 23:30 or Night Revision" required />
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;">
        <button type="submit" class="btn btn-primary">${icon("plus", 15)} Add Time Slot</button>
      </div>
    </form>
  `,
    (close) => {
      const startInp = document.getElementById("slot-start-time");
      const endInp = document.getElementById("slot-end-time");
      const labelInp = document.getElementById("slot-label-input");
      const syncLabel = () => {
        if (startInp.value && endInp.value) {
          labelInp.value = `${startInp.value} - ${endInp.value}`;
        }
      };
      startInp.onchange = syncLabel;
      endInp.onchange = syncLabel;
      document.querySelectorAll(".slot-preset-btn").forEach((btn) => {
        btn.onclick = () => {
          const [s, e] = btn.dataset.val.split(" - ");
          startInp.value = s;
          endInp.value = e;
          labelInp.value = btn.dataset.val;
        };
      });
      document.getElementById("new-slot-form").onsubmit = async (e) => {
        e.preventDefault();
        const label = labelInp.value.trim();
        if (!label) return;
        try {
          const created = await api.createSlot(label);
          state.timetable.slots.push(created);
          toast("Time slot added!", "success");
          close();
          rerender();
        } catch (err) {
          toast(err.message, "error");
        }
      };
    }
  );
}

function openNewSubjectModal(rerender) {
  const palette = [
    ["Coral", "#ff5c35", "#ffe8e0"],
    ["Indigo", "#4f46e5", "#e0e7ff"],
    ["Emerald", "#059669", "#d1fae5"],
    ["Sky", "#0284c7", "#e0f2fe"],
    ["Violet", "#7c3aed", "#ede9fe"],
    ["Amber", "#d97706", "#fef3c7"],
    ["Rose", "#e11d48", "#ffe4e6"],
    ["Teal", "#0d9488", "#ccfbf1"],
  ];
  let selectedIdx = 0;
  openModal(
    "Add Custom Subject Colour",
    `
    <form id="new-subj-form" style="display:flex;flex-direction:column;gap:14px;">
      <div>
        <label style="font-size:12px;font-weight:700;">Subject / Track Name</label>
        <input class="input" name="name" placeholder="e.g. Organic Chemistry, Aptitude, Python..." required />
      </div>
      <div>
        <label style="font-size:12px;font-weight:700;display:block;margin-bottom:8px;">Pick Colour Theme</label>
        <div style="display:flex;flex-wrap:wrap;gap:8px;" id="subj-swatches">
          ${palette
            .map(
              ([n, c, bg], i) => `
            <button type="button" class="btn btn-sm swatch-btn" data-idx="${i}"
              style="background:${bg};color:${c};border:2px solid ${i === 0 ? c : "transparent"};">
              <span style="width:9px;height:9px;border-radius:50%;background:${c};"></span> ${n}
            </button>`
            )
            .join("")}
        </div>
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
        <button type="submit" class="btn btn-primary">Add Subject</button>
      </div>
    </form>
  `,
    (close) => {
      document.querySelectorAll(".swatch-btn").forEach((btn) => {
        btn.onclick = () => {
          selectedIdx = Number(btn.dataset.idx);
          document.querySelectorAll(".swatch-btn").forEach((b, i) => {
            const [, c] = palette[i];
            b.style.borderColor = i === selectedIdx ? c : "transparent";
          });
        };
      });
      document.getElementById("new-subj-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        const [, color, bg_tint] = palette[selectedIdx];
        try {
          const created = await api.createSubject({ name: fd.get("name"), color, bg_tint });
          state.subjects.push(created);
          toast("Subject added!", "success");
          close();
          rerender();
        } catch (err) {
          toast(err.message, "error");
        }
      };
    }
  );
}
