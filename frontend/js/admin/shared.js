/** Small shared pieces used by more than one console section. */

import { el } from "../core/dom.js";
import { icon } from "../core/icons.js";

let toastTimer = null;

/** Transient confirmation or error, announced to screen readers. */
export function toast(message, kind = "success") {
  const node = document.getElementById("toast");
  if (!node) return;

  node.className = `toast is-${kind}`;
  node.replaceChildren(
    icon(kind === "error" ? "alert" : "checkCircle", { size: "sm" }),
    el("span", { text: message })
  );
  node.hidden = false;

  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    node.hidden = true;
  }, kind === "error" ? 6000 : 3200);
}

export function panelHead(title, description) {
  return el("header", { className: "panel-head" }, [
    el("h2", { text: title }),
    description ? el("p", { text: description }) : null,
  ]);
}

export function field(label, control, hint) {
  return el("label", { className: "field" }, [
    el("span", { text: label }),
    control,
    hint ? el("span", { className: "hint", text: hint }) : null,
  ]);
}

export function textInput(value = "", attrs = {}) {
  return el("input", { type: "text", value, attrs });
}

export function textArea(value = "", rows = 3, attrs = {}) {
  const node = el("textarea", { rows, attrs });
  node.value = value;
  return node;
}

/** A <select> bound to a list of {value,label} options. */
export function select(options, value) {
  const node = el(
    "select",
    {},
    options.map((option) =>
      el("option", { value: option.value, text: option.label })
    )
  );
  node.value = value ?? options[0]?.value ?? "";
  return node;
}

/** The up and down buttons of a list the owner can reorder. */
export function moveButtons(name, index, count, move) {
  const button = (direction, step, disabled) =>
    el(
      "button",
      {
        type: "button",
        className: "btn btn-ghost btn-sm",
        attrs: { "aria-label": `Move ${name} ${direction}`, disabled },
        on: { click: () => move(step) },
      },
      [icon(step < 0 ? "arrowUp" : "arrowDown", { size: "sm" })]
    );
  return [
    button("up", -1, index === 0),
    button("down", 1, index === count - 1),
  ];
}

export function skeletonList(count = 3) {
  return el(
    "div",
    { className: "doc-list" },
    Array.from({ length: count }, () => el("div", { className: "skeleton" }))
  );
}

export function emptyState(iconName, title, description, action) {
  return el("div", { className: "empty-state" }, [
    icon(iconName),
    el("p", { text: title }),
    description ? el("p", { className: "small", text: description }) : null,
    action || null,
  ]);
}

/** Redirect to sign-in when the session has expired. */
export function handleAuthError(error) {
  if (error.status === 401) {
    window.location.assign("/admin/login");
    return true;
  }
  return false;
}

/**
 * Mark a section as having unsaved edits from the first change until the
 * returned `saved()` is called. The console asks before leaving a section
 * marked this way. File pickers are left out: they upload straight away.
 */
export function trackUnsaved(mount) {
  const mark = (event) => {
    if (event.target?.type !== "file") mount.dataset.unsaved = "true";
  };
  mount.addEventListener("input", mark);
  mount.addEventListener("change", mark);
  return () => delete mount.dataset.unsaved;
}

/** Wrap an async handler so failures surface as a toast, not a silent no-op. */
export function guarded(fn) {
  return async (...args) => {
    try {
      return await fn(...args);
    } catch (error) {
      if (!handleAuthError(error)) toast(error.message, "error");
      return undefined;
    }
  };
}

export function slugify(text) {
  return (
    text
      .toLowerCase()
      .trim()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 48) || "level"
  );
}
