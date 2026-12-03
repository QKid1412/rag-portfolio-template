/** Documents section: upload, assign to a tier, rename, reorder, retry, download, delete. */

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
const STATUS_LABEL = {
  pending: "waiting",
  uploading: "storing",
  processing: "indexing",
  ready: "ready",
  failed: "failed",
};

export async function renderDocuments(mount) {
  const list = el("div", { className: "doc-list" }, [skeletonList(3)]);
  // Shown when documents are missing from the search index (a host that
  // wiped its disk) or a rebuild is running.
  const notice = el("div", { attrs: { "aria-live": "polite" } });
  let missing = new Set();
  const uploadLevel = el("select");
  const status = el("p", { className: "small muted", attrs: { "aria-live": "polite" } });

  let levels = [];
  let invitations = [];
  const ACCESS_LABEL = { public: "public", challenge: "optional", invitation: "invitation" };
  const tierLabel = (level) => `${level.name} · ${ACCESS_LABEL[level.access] || level.access}`;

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
      el("p", { className: "small muted", text: "PDF · DOCX · TXT · MD · up to 10 MB" }),
    ]
  );

  const upload = guarded(async (file) => {
    if (!file) return;
    status.textContent = `Preparing “${file.name}” — storing it, extracting text and building the index…`;
    try {
      const result = await api.uploadDocument(file, uploadLevel.value);
      status.textContent = result.message;
      if (result.document.status === "ready") toast(`Added ${result.document.filename}`);
      else toast(result.message, "error");
    } catch (error) {
      status.textContent = "";
      throw error;
    } finally {
      fileInput.value = "";
    }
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
      "Everything a visitor can ask about. A document is searchable only by visitors who can open its tier. In an invitation tier you can also reserve a document for one invitation."
    ),
    el("div", { className: "card" }, [
      dropzone,
      fileInput,
      el("div", { className: "grid-2", style: "margin-top:1rem" }, [
        field("Add to tier", uploadLevel),
      ]),
      status,
    ]),
    notice,
    list
  );

  async function refresh() {
    const [levelsPayload, documentsPayload, invitationsPayload, index] = await Promise.all([
      api.levels(),
      api.documents(),
      api.invitations(),
      api.indexStatus(),
    ]);
    levels = levelsPayload.levels;
    invitations = invitationsPayload.invitations;
    missing = new Set(index.missing);
    renderNotice(index);

    clear(uploadLevel, ...levels.map((level) => el("option", { value: level.id, text: tierLabel(level) })));

    renderList(documentsPayload.documents);
  }

  const rebuild = guarded(async () => {
    clear(notice, el("div", { className: "card" }, [
      el("p", { text: "Rebuilding the search index from the stored files…" }),
    ]));
    const result = await api.rebuildIndex();
    const parts = [`Rebuilt ${result.rebuilt.length} of ${result.total}.`];
    if (result.missing_files.length) parts.push(`${result.missing_files.length} original(s) missing.`);
    if (result.errors.length) parts.push(`${result.errors.length} couldn't be rebuilt.`);
    toast(parts.join(" "), result.missing_files.length || result.errors.length ? "error" : "success");
    await refresh();
  });

  function renderNotice(index) {
    if (index.running) {
      clear(notice, el("div", { className: "card" }, [
        el("p", { text: `Rebuilding the search index from the stored files: ${index.done} of ${index.total} done.` }),
      ]));
      return;
    }
    if (!index.missing.length) {
      clear(notice);
      return;
    }
    const count = index.missing.length;
    clear(notice, el("div", { className: "card" }, [
      el("p", {
        text: `${count} document${count === 1 ? " is" : "s are"} missing from the search index, so visitors can't find ${count === 1 ? "it" : "them"}. This happens when the host wipes its disk; the originals are still stored.`,
      }),
      index.blocked
        ? el("p", { className: "doc-error", text: index.blocked })
        : el(
            "button",
            { type: "button", className: "btn btn-sm", style: "margin-top:0.75rem", on: { click: rebuild } },
            [icon("refresh", { size: "sm" }), "Rebuild the index"]
          ),
    ]));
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

    // A document without a tier belongs to the first public one.
    const entry = levels.find((level) => level.access === "public" && level.enabled !== false);
    const levelSelect = select(
      levels.map((level) => ({ value: level.id, label: tierLabel(level) })),
      doc.level_id || entry?.id || levels[0]?.id
    );
    levelSelect.setAttribute("aria-label", `Tier for ${doc.filename}`);

    const reservedFor = invitations.find((item) => item.id === doc.invitation_id);
    const inviteSelect = select(
      [
        { value: "", label: "Everyone who can open the tier" },
        ...invitations
          .filter((item) => item.status === "active" || item.id === doc.invitation_id)
          .map((item) => ({
            value: item.id,
            label: `Only “${item.label}”${item.status === "active" ? "" : ` (${item.status})`}`,
          })),
      ],
      doc.invitation_id || ""
    );
    inviteSelect.setAttribute("aria-label", `Who in the tier can read ${doc.filename}`);
    const inviteField = field(
      "Readable by",
      inviteSelect,
      "Reserve it for one invitation: other invited people won't see it."
    );
    const syncInviteField = () => {
      const tier = levels.find((level) => level.id === levelSelect.value);
      inviteField.hidden = !doc.invitation_id && tier?.access !== "invitation";
    };
    syncInviteField();

    const save = guarded(async () => {
      await api.updateDocument(doc.id, {
        display_name: nameInput.value.trim() || doc.filename,
        level_id: levelSelect.value,
        invitation_id: inviteSelect.value,
      });
      toast("Document updated");
      await refresh();
    });

    nameInput.addEventListener("change", save);
    levelSelect.addEventListener("change", () => {
      syncInviteField();
      save();
    });
    inviteSelect.addEventListener("change", save);

    const move = guarded(async (delta) => {
      const ids = all.map((item) => item.id);
      const target = index + delta;
      if (target < 0 || target >= ids.length) return;
      [ids[index], ids[target]] = [ids[target], ids[index]];
      await api.reorderDocuments(ids);
      await refresh();
    });

    const retry = guarded(async () => {
      const result = await api.retryDocument(doc.id);
      if (result.document.status === "ready") toast(`Indexed ${result.document.filename}`);
      else toast(result.message, "error");
      await refresh();
    });

    const remove = guarded(async () => {
      if (!confirm(`Delete “${doc.display_name || doc.filename}”? Its file and its index entries are removed.`)) return;
      await api.deleteDocument(doc.id);
      toast("Document removed");
      await refresh();
    });

    return el("div", { className: "doc-row" }, [
      el("div", { className: "doc-main" }, [
        el("div", { className: "doc-name", text: doc.filename }),
        el("div", {
          className: "doc-meta",
          text: `${formatBytes(doc.size_bytes)} · ${doc.chunk_count} chunks · ${STATUS_LABEL[doc.status] || doc.status}${
            reservedFor ? ` · only “${reservedFor.label}”` : doc.invitation_id ? " · reserved for a deleted invitation" : ""
          }${missing.has(doc.id) ? " · not in the search index" : ""}`,
        }),
        doc.status === "failed" && doc.error
          ? el("p", { className: "doc-error", attrs: { role: "status" }, text: doc.error })
          : null,
        doc.summary ? el("p", { className: "doc-summary", text: doc.summary }) : null,
        el("div", { className: "doc-controls" }, [
          field("Display name", nameInput),
          field("Tier", levelSelect),
          inviteField,
        ]),
      ]),
      el("div", { className: "doc-actions" }, [
        doc.status === "failed"
          ? el(
              "button",
              {
                type: "button",
                className: "btn btn-sm",
                attrs: { "aria-label": `Retry indexing ${doc.filename}` },
                on: { click: retry },
              },
              [icon("refresh", { size: "sm" }), "Retry"]
            )
          : null,
        el(
          "a",
          {
            className: "btn btn-ghost btn-sm",
            href: api.documentFileUrl(doc.id),
            attrs: { download: "", "aria-label": `Download ${doc.filename}` },
          },
          ["Download"]
        ),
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
