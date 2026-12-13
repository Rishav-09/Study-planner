import { api } from "../api.js";
import { icon } from "../icons.js";
import { esc, formatBytes, openModal, renderMarkdown, state, toast } from "../state.js";

function buildFolderTree(folders, parentId = null, depth = 0) {
  const children = folders.filter((f) => (f.parent_id ?? null) === parentId);
  const rows = [];
  for (const f of children) {
    rows.push({ folder: f, depth });
    rows.push(...buildFolderTree(folders, f.id, depth + 1));
  }
  return rows;
}

function getFolderPath(folderId) {
  const parts = [];
  let cur = state.folders.find((f) => Number(f.id) === Number(folderId));
  while (cur) {
    parts.unshift(cur.name);
    cur = cur.parent_id ? state.folders.find((f) => Number(f.id) === Number(cur.parent_id)) : null;
  }
  return parts.join(" / ");
}

function collectDescendantIds(folderId) {
  const ids = new Set([Number(folderId)]);
  let added = true;
  while (added) {
    added = false;
    for (const f of state.folders) {
      if (f.parent_id && ids.has(Number(f.parent_id)) && !ids.has(Number(f.id))) {
        ids.add(Number(f.id));
        added = true;
      }
    }
  }
  return ids;
}

export function renderNotes(root, actionsEl, rerender) {
  if (!state.ui.selectedFolderId && state.folders.length) {
    state.ui.selectedFolderId = state.folders[0].id;
  }
  const activeFolder = state.folders.find((f) => Number(f.id) === Number(state.ui.selectedFolderId)) || null;

  actionsEl.innerHTML = `
    <button class="btn btn-secondary" id="notes-new-folder">${icon("plus", 15)} New Folder</button>
    <button class="btn btn-secondary" id="notes-new-md">${icon("edit", 15)} Write Note</button>
    <button class="btn btn-primary" id="notes-upload-btn">${icon("upload", 15)} Upload File</button>
  `;

  const treeRows = buildFolderTree(state.folders);
  const treeHtml = treeRows.length
    ? treeRows
        .map(({ folder, depth }) => {
          const isActive = activeFolder && Number(activeFolder.id) === Number(folder.id);
          const count = state.notes.filter((n) => Number(n.folder_id) === Number(folder.id)).length;
          return `
          <div class="folder-row ${isActive ? "active" : ""}" data-folder-id="${folder.id}" style="padding-left:${10 + depth * 18}px;">
            <span style="color:${esc(folder.color)};display:inline-flex;">${icon("folder", 16)}</span>
            <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(folder.name)}</span>
            <span style="font-size:11px;color:var(--text-muted);">${count}</span>
          </div>
        `;
        })
        .join("")
    : `<div style="padding:14px;font-size:13px;color:var(--text-muted);">No folders yet. Create one!</div>`;

  const search = state.ui.notesSearch.trim().toLowerCase();
  const visibleFolderIds = activeFolder ? collectDescendantIds(activeFolder.id) : null;

  const filteredNotes = state.notes.filter((n) => {
    if (search) {
      const hay = `${n.title} ${n.tags} ${n.file_name} ${n.content}`.toLowerCase();
      return hay.includes(search);
    }
    if (visibleFolderIds) {
      return visibleFolderIds.has(Number(n.folder_id));
    }
    return true;
  });

  const notesHtml = filteredNotes.length
    ? filteredNotes
        .map((n) => {
          const isFile = n.item_type === "file";
          const isImg = isFile && (n.mime_type || "").startsWith("image/");
          const isPdf = isFile && (n.mime_type || "").includes("pdf");
          const kindLabel = isImg ? "Image" : isPdf ? "PDF" : isFile ? "File" : "Markdown";
          const kindColor = isImg ? "#0891b2" : isPdf ? "#e11d48" : isFile ? "#d97706" : "#4f46e5";
          const folderPath = getFolderPath(n.folder_id);
          const tagsHtml = (n.tags || "")
            .split(",")
            .map((t) => t.trim())
            .filter(Boolean)
            .map((t) => `<span class="badge" style="background:var(--surface);border:1px solid var(--border);">#${esc(t)}</span>`)
            .join("");

          return `
          <div class="note-card">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
              <span class="badge" style="background:${kindColor}18;color:${kindColor};">${kindLabel}</span>
              <div style="display:flex;gap:4px;">
                <button class="icon-btn note-rev-toggle" data-id="${n.id}" title="${n.needs_revision ? "In Revision Queue" : "Add to Revision Queue"}" style="${n.needs_revision ? "color:#d97706;border-color:#d97706;" : ""}">
                  ${icon("refresh", 14)}
                </button>
                <button class="icon-btn note-del" data-id="${n.id}" title="Delete note">${icon("trash", 14)}</button>
              </div>
            </div>
            <div>
              <div style="font-weight:700;font-size:14.5px;margin-bottom:3px;word-break:break-word;">${esc(n.title)}</div>
              <div style="font-size:11.5px;color:var(--text-muted);">${esc(folderPath)}${isFile ? ` • ${formatBytes(n.file_size)}` : ""}</div>
            </div>
            ${!isFile && n.content ? `<div style="font-size:12.5px;color:var(--text-muted);display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;">${esc(n.content)}</div>` : ""}
            ${tagsHtml ? `<div style="display:flex;flex-wrap:wrap;gap:5px;">${tagsHtml}</div>` : ""}
            <div style="display:flex;gap:8px;margin-top:auto;padding-top:4px;">
              <button class="btn btn-secondary btn-sm note-preview" data-id="${n.id}" style="flex:1;">${icon("eye", 14)} Open</button>
              ${isFile ? `<button class="btn btn-secondary btn-sm note-download" data-id="${n.id}" type="button" aria-label="Download ${esc(n.file_name)}">${icon("download", 14)}</button>` : ""}
            </div>
          </div>
        `;
        })
        .join("")
    : `<div style="grid-column:1/-1;padding:32px;text-align:center;color:var(--text-muted);border:1px dashed var(--border);border-radius:14px;">
        No notes in this folder yet. Write a quick note or upload your PDF / handwritten note photos!
      </div>`;

  root.innerHTML = `
    <div class="notes-layout">
      <aside class="card" style="display:flex;flex-direction:column;gap:12px;">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <h3 style="margin:0;font-size:15px;">Subject Folders</h3>
          ${activeFolder ? `
            <div style="display:flex;gap:4px;">
              <button class="icon-btn" id="rename-folder-btn" title="Rename Folder">${icon("edit", 14)}</button>
              <button class="icon-btn" id="del-folder-btn" title="Delete Folder">${icon("trash", 14)}</button>
            </div>
          ` : ""}
        </div>
        <div class="folder-row ${!activeFolder && !search ? "active" : ""}" id="all-folders-row">
          <span>${icon("book", 16)}</span>
          <span style="flex:1;">All Notes</span>
          <span style="font-size:11px;color:var(--text-muted);">${state.notes.length}</span>
        </div>
        <div class="folder-tree">${treeHtml}</div>
      </aside>

      <section style="display:flex;flex-direction:column;gap:14px;">
        <div class="card" style="display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between;">
          <div>
            <div style="font-size:12px;color:var(--text-muted);font-weight:600;">CURRENT LOCATION</div>
            <div style="font-size:16px;font-weight:700;">
              ${search ? `Search results for "${esc(state.ui.notesSearch)}"` : activeFolder ? esc(getFolderPath(activeFolder.id)) : "All Folders"}
            </div>
          </div>
          <div style="position:relative;min-width:250px;flex:1;max-width:340px;">
            <input id="notes-search-input" class="input" placeholder="Search notes, tags, files..." value="${esc(state.ui.notesSearch)}" style="padding-left:34px;" />
            <span style="position:absolute;left:10px;top:9px;color:var(--text-muted);">${icon("search", 16)}</span>
          </div>
        </div>

        <div id="notes-dropzone" class="dropzone">
          <div style="font-weight:600;font-size:13.5px;display:flex;align-items:center;justify-content:center;gap:8px;">
            ${icon("upload", 18)} Drag &amp; drop PDFs, handwritten note photos, or click to upload into
            <span style="color:var(--primary);">${esc(activeFolder ? activeFolder.name : "a folder")}</span>
          </div>
          <input type="file" id="notes-hidden-file" class="hidden" />
        </div>

        <div class="notes-grid">${notesHtml}</div>
      </section>
    </div>
  `;

  // Folder selection
  document.getElementById("all-folders-row").onclick = () => {
    state.ui.selectedFolderId = null;
    state.ui.notesSearch = "";
    rerender();
  };
  root.querySelectorAll(".folder-row[data-folder-id]").forEach((row) => {
    row.onclick = () => {
      state.ui.selectedFolderId = Number(row.dataset.folderId);
      state.ui.notesSearch = "";
      rerender();
    };
  });

  // Search
  const searchInp = document.getElementById("notes-search-input");
  searchInp.oninput = (e) => {
    state.ui.notesSearch = e.target.value;
    rerender();
    const newInp = document.getElementById("notes-search-input");
    if (newInp) {
      newInp.focus();
      newInp.setSelectionRange(newInp.value.length, newInp.value.length);
    }
  };

  // Folder actions
  document.getElementById("notes-new-folder").onclick = () => openNewFolderModal(activeFolder, rerender);
  const renameBtn = document.getElementById("rename-folder-btn");
  if (renameBtn && activeFolder) {
    renameBtn.onclick = () => {
      openModal(
        "Rename Folder",
        `
        <form id="rename-folder-form" style="display:flex;flex-direction:column;gap:12px;">
          <div>
            <label style="font-size:12px;font-weight:700;">New Folder Name</label>
            <input class="input" name="name" value="${esc(activeFolder.name)}" required />
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;">
            <button type="submit" class="btn btn-primary">Save Name</button>
          </div>
        </form>
      `,
        (close) => {
          document.getElementById("rename-folder-form").onsubmit = async (e) => {
            e.preventDefault();
            const newName = new FormData(e.target).get("name").trim();
            if (!newName) return;
            try {
              const updated = await api.updateFolder(activeFolder.id, { name: newName });
              const idx = state.folders.findIndex((f) => Number(f.id) === Number(activeFolder.id));
              if (idx >= 0) state.folders[idx] = updated;
              toast("Folder renamed", "success");
              close();
              rerender();
            } catch (err) {
              toast(err.message, "error");
            }
          };
        }
      );
    };
  }
  const delFolderBtn = document.getElementById("del-folder-btn");
  if (delFolderBtn && activeFolder) {
    delFolderBtn.onclick = () => {
      openModal(
        "Delete Folder",
        `
        <p style="margin-top:0;">Are you sure you want to delete <strong>${esc(activeFolder.name)}</strong> and all notes inside it?</p>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="btn btn-secondary" id="cancel-del-folder">Cancel</button>
          <button type="button" class="btn btn-danger" id="confirm-del-folder">Delete Folder</button>
        </div>
      `,
        (close) => {
          document.getElementById("cancel-del-folder").onclick = close;
          document.getElementById("confirm-del-folder").onclick = async () => {
            try {
              await api.deleteFolder(activeFolder.id);
              const removedIds = collectDescendantIds(activeFolder.id);
              state.folders = state.folders.filter((f) => !removedIds.has(Number(f.id)));
              state.notes = state.notes.filter((n) => !removedIds.has(Number(n.folder_id)));
              state.ui.selectedFolderId = state.folders[0]?.id || null;
              toast("Folder deleted");
              close();
              rerender();
            } catch (err) {
              toast(err.message, "error");
            }
          };
        }
      );
    };
  }

  // New markdown note
  document.getElementById("notes-new-md").onclick = () => openNewMarkdownModal(activeFolder, rerender);

  // Upload handlers
  const triggerUpload = (file) => {
    if (!file) return;
    if (!activeFolder && !state.folders.length) {
      toast("Create a folder first!", "error");
      return;
    }
    const targetFolderId = activeFolder ? activeFolder.id : state.folders[0].id;
    openUploadDetailsModal(file, targetFolderId, rerender);
  };

  const hiddenFile = document.getElementById("notes-hidden-file");
  document.getElementById("notes-upload-btn").onclick = () => hiddenFile.click();
  const dz = document.getElementById("notes-dropzone");
  dz.onclick = () => hiddenFile.click();
  hiddenFile.onchange = () => triggerUpload(hiddenFile.files[0]);
  dz.ondragover = (e) => {
    e.preventDefault();
    dz.classList.add("dragover");
  };
  dz.ondragleave = () => dz.classList.remove("dragover");
  dz.ondrop = (e) => {
    e.preventDefault();
    dz.classList.remove("dragover");
    if (e.dataTransfer.files[0]) triggerUpload(e.dataTransfer.files[0]);
  };

  // Note card buttons
  root.querySelectorAll(".note-preview").forEach((btn) => {
    btn.onclick = async () => {
      const note = state.notes.find((n) => Number(n.id) === Number(btn.dataset.id));
      if (!note) return;
      try {
        await openNotePreviewModal(note, rerender);
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
  root.querySelectorAll(".note-download").forEach((btn) => {
    btn.onclick = async () => {
      const note = state.notes.find((item) => Number(item.id) === Number(btn.dataset.id));
      if (!note) return;
      try {
        const file = await api.getNoteFile(note.id);
        const url = URL.createObjectURL(file);
        const link = document.createElement("a");
        link.href = url;
        link.download = note.file_name;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
  root.querySelectorAll(".note-rev-toggle").forEach((btn) => {
    btn.onclick = async () => {
      const id = Number(btn.dataset.id);
      const note = state.notes.find((n) => Number(n.id) === id);
      if (!note) return;
      try {
        const updated = await api.updateNote(id, { needs_revision: !note.needs_revision });
        const idx = state.notes.findIndex((n) => Number(n.id) === id);
        if (idx >= 0) state.notes[idx] = updated;
        toast(updated.needs_revision ? "Added to Revision Queue" : "Removed from Revision Queue");
        rerender();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
  root.querySelectorAll(".note-del").forEach((btn) => {
    btn.onclick = async () => {
      const id = Number(btn.dataset.id);
      try {
        await api.deleteNote(id);
        state.notes = state.notes.filter((n) => Number(n.id) !== id);
        toast("Note deleted");
        rerender();
      } catch (err) {
        toast(err.message, "error");
      }
    };
  });
}

function openNewFolderModal(activeFolder, rerender) {
  const folderOpts = [
    `<option value="">Top-Level Folder</option>`,
    ...state.folders.map(
      (f) =>
        `<option value="${f.id}" ${activeFolder && Number(activeFolder.id) === Number(f.id) ? "selected" : ""}>Inside: ${esc(getFolderPath(f.id))}</option>`
    ),
  ].join("");
  openModal(
    "Create Notes Folder",
    `
    <form id="new-folder-form" style="display:flex;flex-direction:column;gap:12px;">
      <div>
        <label style="font-size:12px;font-weight:600;">Folder Name</label>
        <input class="input" name="name" placeholder="e.g. Reproduction, Optics, Trigonometry..." required />
      </div>
      <div>
        <label style="font-size:12px;font-weight:600;">Parent Location</label>
        <select class="select" name="parent_id">${folderOpts}</select>
      </div>
      <div>
        <label style="font-size:12px;font-weight:600;">Folder Colour</label>
        <input class="input" type="color" name="color" value="#059669" style="height:40px;padding:4px;" />
      </div>
      <div style="display:flex;justify-content:flex-end;">
        <button class="btn btn-primary" type="submit">Create Folder</button>
      </div>
    </form>
  `,
    (close) => {
      document.getElementById("new-folder-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        try {
          const created = await api.createFolder({
            name: fd.get("name"),
            parent_id: fd.get("parent_id") || null,
            color: fd.get("color"),
          });
          state.folders.push(created);
          state.ui.selectedFolderId = created.id;
          toast("Folder created!", "success");
          close();
          rerender();
        } catch (err) {
          toast(err.message, "error");
        }
      };
    }
  );
}

function openNewMarkdownModal(activeFolder, rerender) {
  if (!state.folders.length) {
    toast("Please create a folder first", "error");
    return;
  }
  const folderOpts = state.folders
    .map(
      (f) =>
        `<option value="${f.id}" ${activeFolder && Number(activeFolder.id) === Number(f.id) ? "selected" : ""}>${esc(getFolderPath(f.id))}</option>`
    )
    .join("");
  openModal(
    "Write Study Note",
    `
    <form id="new-md-form" style="display:flex;flex-direction:column;gap:12px;">
      <div>
        <label style="font-size:12px;font-weight:600;">Folder</label>
        <select class="select" name="folder_id">${folderOpts}</select>
      </div>
      <div>
        <label style="font-size:12px;font-weight:600;">Note Title</label>
        <input class="input" name="title" placeholder="e.g. Plant Reproduction Summary" required />
      </div>
      <div>
        <label style="font-size:12px;font-weight:600;">Content (Markdown supported)</label>
        <textarea class="textarea" name="content" rows="8" placeholder="# Key Points&#10;- Write bullet points, formulas, or short notes..."></textarea>
      </div>
      <div>
        <label style="font-size:12px;font-weight:600;">Tags (comma separated)</label>
        <input class="input" name="tags" placeholder="biology, ncert, formula" />
      </div>
      <label style="display:flex;align-items:center;gap:8px;font-size:13px;">
        <input type="checkbox" name="needs_revision" /> Add to Spaced Revision Queue
      </label>
      <div style="display:flex;justify-content:flex-end;">
        <button class="btn btn-primary" type="submit">Save Note</button>
      </div>
    </form>
  `,
    (close) => {
      document.getElementById("new-md-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        try {
          const created = await api.createMarkdownNote({
            folder_id: Number(fd.get("folder_id")),
            title: fd.get("title"),
            content: fd.get("content"),
            tags: fd.get("tags"),
            needs_revision: fd.get("needs_revision") === "on",
          });
          state.notes.unshift(created);
          state.ui.selectedFolderId = created.folder_id;
          toast("Note saved!", "success");
          close();
          rerender();
        } catch (err) {
          toast(err.message, "error");
        }
      };
    }
  );
}

function openUploadDetailsModal(file, defaultFolderId, rerender) {
  const folderOpts = state.folders
    .map(
      (f) =>
        `<option value="${f.id}" ${Number(f.id) === Number(defaultFolderId) ? "selected" : ""}>${esc(getFolderPath(f.id))}</option>`
    )
    .join("");
  openModal(
    "Upload Study Material",
    `
    <form id="upload-note-form" style="display:flex;flex-direction:column;gap:12px;">
      <div style="padding:10px 12px;background:var(--surface-2);border-radius:10px;font-size:13px;">
        Selected File: <strong>${esc(file.name)}</strong> (${formatBytes(file.size)})
      </div>
      <div>
        <label style="font-size:12px;font-weight:600;">Save Inside Folder</label>
        <select class="select" name="folder_id">${folderOpts}</select>
      </div>
      <div>
        <label style="font-size:12px;font-weight:600;">Display Title</label>
        <input class="input" name="title" value="${esc(file.name.replace(/\.[^.]+$/, ""))}" required />
      </div>
      <div>
        <label style="font-size:12px;font-weight:600;">Tags (optional)</label>
        <input class="input" name="tags" placeholder="handwritten, pyq, diagram" />
      </div>
      <label style="display:flex;align-items:center;gap:8px;font-size:13px;">
        <input type="checkbox" name="needs_revision" checked /> Add to Revision Queue
      </label>
      <div style="display:flex;justify-content:flex-end;">
        <button class="btn btn-primary" type="submit">${icon("upload", 15)} Upload &amp; Store</button>
      </div>
    </form>
  `,
    (close) => {
      document.getElementById("upload-note-form").onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        fd.append("file", file);
        if (!fd.get("needs_revision")) fd.set("needs_revision", "0");
        else fd.set("needs_revision", "1");
        try {
          const created = await api.uploadNoteFile(fd);
          state.notes.unshift(created);
          state.ui.selectedFolderId = created.folder_id;
          toast("File uploaded & organized!", "success");
          close();
          rerender();
        } catch (err) {
          toast(err.message, "error");
        }
      };
    }
  );
}

async function openNotePreviewModal(note, rerender) {
  if (note.item_type === "file") {
    const isImg = (note.mime_type || "").startsWith("image/");
    const isPdf = (note.mime_type || "").includes("pdf");
    const file = await api.getNoteFile(note.id);
    const fileUrl = URL.createObjectURL(file);
    let previewBody = `
      <div style="padding:24px;text-align:center;background:var(--surface-2);border-radius:12px;">
        <p style="margin-bottom:12px;">Preview is not embedded for this file type (${esc(note.file_name)}).</p>
        <a class="btn btn-primary" href="${fileUrl}" download="${esc(note.file_name)}">${icon("download", 15)} Download File</a>
      </div>
    `;
    if (isImg) {
      previewBody = `<img src="${fileUrl}" alt="${esc(note.title)}" style="max-width:100%;max-height:65vh;border-radius:12px;display:block;margin:0 auto;" />`;
    } else if (isPdf) {
      previewBody = `<iframe src="${fileUrl}" style="width:100%;height:68vh;border:1px solid var(--border);border-radius:12px;"></iframe>`;
    }
    const close = openModal(
      note.title,
      `
      <div style="display:flex;flex-direction:column;gap:12px;">
        <div style="font-size:12px;color:var(--text-muted);display:flex;justify-content:space-between;align-items:center;">
          <span>Folder: ${esc(getFolderPath(note.folder_id))} • ${formatBytes(note.file_size)}</span>
          <a class="btn btn-secondary btn-sm" href="${fileUrl}" download="${esc(note.file_name)}">${icon("download", 14)} Download</a>
        </div>
        ${previewBody}
      </div>
    `
    );
    const modalRoot = document.getElementById("modal-root");
    const dispose = () => {
      close();
      URL.revokeObjectURL(fileUrl);
    };
    document.getElementById("modal-close-btn").onclick = dispose;
    modalRoot.onclick = (event) => {
      if (event.target === modalRoot) dispose();
    };
    return;
  }

  openModal(
    note.title,
    `
    <div id="md-view-box">
      <div class="markdown-preview" style="padding:14px;background:var(--surface-2);border-radius:12px;border:1px solid var(--border);">
        ${renderMarkdown(note.content)}
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:12px;">
        <button class="btn btn-primary" id="switch-md-edit">${icon("edit", 14)} Edit Note</button>
      </div>
    </div>
    <form id="md-edit-form" class="hidden" style="display:flex;flex-direction:column;gap:10px;">
      <input class="input" name="title" value="${esc(note.title)}" required />
      <textarea class="textarea" name="content" rows="10">${esc(note.content)}</textarea>
      <input class="input" name="tags" value="${esc(note.tags || "")}" placeholder="Tags (comma separated)" />
      <div style="display:flex;justify-content:flex-end;gap:8px;">
        <button type="button" class="btn btn-secondary" id="cancel-md-edit">Cancel</button>
        <button type="submit" class="btn btn-success">Save Changes</button>
      </div>
    </form>
  `,
    (close) => {
      const viewBox = document.getElementById("md-view-box");
      const editForm = document.getElementById("md-edit-form");
      document.getElementById("switch-md-edit").onclick = () => {
        viewBox.classList.add("hidden");
        editForm.classList.remove("hidden");
      };
      document.getElementById("cancel-md-edit").onclick = () => {
        editForm.classList.add("hidden");
        viewBox.classList.remove("hidden");
      };
      editForm.onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(editForm);
        try {
          const updated = await api.updateNote(note.id, {
            title: fd.get("title"),
            content: fd.get("content"),
            tags: fd.get("tags"),
          });
          const idx = state.notes.findIndex((n) => Number(n.id) === Number(note.id));
          if (idx >= 0) state.notes[idx] = updated;
          toast("Note updated!", "success");
          close();
          rerender();
        } catch (err) {
          toast(err.message, "error");
        }
      };
    }
  );
}
