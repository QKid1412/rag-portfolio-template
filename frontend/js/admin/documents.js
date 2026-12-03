/** Documents section: upload, assign to a level, rename, reorder, delete. */

import { api, formatBytes } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import {
  emptyState,
  field,
  guarded,
  panelHead,
  select,
  skeletonList,
  toast,
} from "./shared.js";

const ACCEPT = ".pdf,.docx,.txt,.md";

export async function renderDocuments(mount) {
  const list = el("div", { className: "doc-list" }, [skeletonList(3)]);
  const uploadLevel = el("select");
  const status = el("p", { className: "small muted", attrs: { "aria-live": "polite" } });

  let levels = [];

  const fileInput = el("input", {
    type: "file",
    hidden: true,
    attrs: { accept: ACCEPT },
  });

  const dropzone = el(
    "div",
    {
      className: "dropzone",
      attrs: { role: "button", tabindex: "0", "aria-label": "Upload a document" },
    },
    [
      icon("upload"),
      el("p", { text: "Drop a file here, or click to browse" }),
      el("p", { className: "small muted", text: "PDF · DOCX · TXT · MD" }),
    ]
  );

  const upload = guarded(async (file) => {
    if (!file) return;
    status.textContent = `Preparing “${file.name}” — extracting text and building the index…`;
    const result = await api.uploadDocument(file, uploadLevel.value);
    status.textContent = result.message;
    toast(`Added ${result.document.filename}`);
    fileInput.value = "";
    await refresh();
  });

  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      fileInput.click();
    }
  });
  dropzone.addEventListener("dragover", (event) => {
    event.preventDefault();
    dropzone.classList.add("is-dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("is-dragover"));
  dropzone.addEventListener("drop", (event) => {
    event.preventDefault();
    dropzone.classList.remove("is-dragover");
    upload(event.dataTransfer?.files?.[0]);
  });
  fileInput.addEventListener("change", () => upload(fileInput.files[0]));

  clear(
    mount,
    panelHead(
      "Documents",
      "Everything a visitor can ask about. A document is only searchable once the level it belongs to is unlocked."
    ),
    el("div", { className: "card" }, [
      dropzone,
      fileInput,
      el("div", { className: "grid-2", style: "margin-top:1rem" }, [
        field("Add to level", uploadLevel),
      ]),
      status,
    ]),
    list
  );

  async function refresh() {
    const [levelsPayload, documentsPayload] = await Promise.all([
      api.levels(),
      api.documents(),
    ]);
    levels = levelsPayload.levels;

    clear(
      uploadLevel,
      ...levels.map((level) =>
        el("option", { value: level.id, text: `${level.name}${level.subtitle ? ` — ${level.subtitle}` : ""}` })
      )
    );

    renderList(documentsPayload.documents);
  }

  function renderList(documents) {
    if (!documents.length) {
      clear(
        list,
        emptyState(
          "fileText",
          "No documents yet",
          "Upload a resume, a project write-up, or notes. Text is extracted, chunked, and indexed automatically."
        )
      );
      return;
    }
    clear(list, ...documents.map((doc, index) => row(doc, index, documents)));
  }

  function row(doc, index, all) {
    const nameInput = el("input", {
      type: "text",
      value: doc.display_name || doc.filename,
      attrs: { "aria-label": `Display name for ${doc.filename}`, maxlength: "200" },
    });

    const levelSelect = select(
      levels.map((level) => ({ value: level.id, label: level.name })),
      doc.level_id || levels[0]?.id
    );
    levelSelect.setAttribute("aria-label", `Level for ${doc.filename}`);

    const save = guarded(async () => {
      await api.updateDocument(doc.id, {
        display_name: nameInput.value.trim() || doc.filename,
        level_id: levelSelect.value,
      });
      toast("Document updated");
      await refresh();
    });

    nameInput.addEventListener("change", save);
    levelSelect.addEventListener("change", save);

    const move = guarded(async (delta) => {
      const ids = all.map((item) => item.id);
      const target = index + delta;
      if (target < 0 || target >= ids.length) return;
      [ids[index], ids[target]] = [ids[target], ids[index]];
      await api.reorderDocuments(ids);
      await refresh();
    });

    const remove = guarded(async () => {
      if (!confirm(`Remove “${doc.display_name || doc.filename}” from the index?`)) return;
      await api.deleteDocument(doc.id);
      toast("Document removed");
      await refresh();
    });

    return el("div", { className: "doc-row" }, [
      el("div", { className: "doc-main" }, [
        el("div", { className: "doc-name", text: doc.filename }),
        el("div", {
          className: "doc-meta",
          text: `${formatBytes(doc.size_bytes)} · ${doc.chunk_count} chunks · ${doc.status}`,
        }),
        doc.summary ? el("p", { className: "doc-summary", text: doc.summary }) : null,
        el("div", { className: "doc-controls" }, [
          field("Display name", nameInput),
          field("Level", levelSelect),
        ]),
      ]),
      el("div", { className: "doc-actions" }, [
        el(
          "button",
          {
            type: "button",
            className: "btn btn-ghost btn-sm",
            attrs: { "aria-label": `Move ${doc.filename} up`, disabled: index === 0 },
            on: { click: () => move(-1) },
          },
          [icon("arrowUp", { size: "sm" })]
        ),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-ghost btn-sm",
            attrs: {
              "aria-label": `Move ${doc.filename} down`,
              disabled: index === all.length - 1,
            },
            on: { click: () => move(1) },
          },
          [icon("arrowDown", { size: "sm" })]
        ),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-danger btn-sm",
            attrs: { "aria-label": `Delete ${doc.filename}` },
            on: { click: remove },
          },
          [icon("trash", { size: "sm" }), "Delete"]
        ),
      ]),
    ]);
  }

  await guarded(refresh)();
}
