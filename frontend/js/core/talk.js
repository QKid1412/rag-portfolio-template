/** The conversation: questions, answers, and what comes with an answer. */

import {
  announce, el, icon, ICON_NAMES, isSafeHref, prefersReducedMotion, relatedQuestions, t, wantButton,
} from "./kit.js";

const ACTION_TYPES = new Set(["external_link", "contact"]);
const ALIASES = { email: "mail", "e-mail": "mail", website: "globe", site: "globe", web: "globe", homepage: "globe" };

/** An icon for a contact or link; an unknown platform gets a plain link. */
export function linkIcon(name) {
  const key = (name || "").trim().toLowerCase();
  const known = ALIASES[key] ?? key;
  return icon(ICON_NAMES.includes(known) ? known : "link", { size: "sm" });
}

export class Talk {
  constructor() {
    this.node = el("div", { className: "cp-talk", attrs: { tabindex: "-1" } });
    this.anchor = null;
    this.places = new Map(); // question -> its element, to come back to
  }

  addUser(text) {
    this.anchor = el("div", { className: "cp-question", text });
    this.places.set(text, this.anchor);
    this._append(this.anchor);
  }

  /** `silent`: a message from an earlier visit, which isn't read out. */
  addAnswer(reply, { onPick = null, silent = false } = {}) {
    const actions = (reply.actions ?? []).filter((action) => ACTION_TYPES.has(action.type) && isSafeHref(action.url));
    const node = el("div", { className: "cp-answer" }, [
      el("div", { className: "cp-answer-text", text: reply.answer }),
      actions.length
        ? el("div", { className: "cp-actions" }, actions.map((action) =>
            el("a", {
              className: "cp-btn",
              href: action.url,
              attrs: {
                target: "_blank",
                rel: "noopener noreferrer",
                "aria-label": t("{label} (opens in a new tab)", { label: action.label }),
              },
            }, [linkIcon(action.icon || action.type), action.label])
          ))
        : null,
      reply.want ? wantButton(reply.want, { className: "cp-btn" }) : null,
      reply.sources?.length ? sourceList(reply.sources) : null,
      reply.notice ? el("p", { className: "cp-notice", text: reply.notice }) : null,
      silent ? null : relatedQuestions(reply.related, { onPick }),
    ]);
    this._append(node);
    if (!silent) announce(`${reply.answer} ${reply.notice ?? ""}`.trim());
    return node;
  }

  /** An empty answer, for one that is still being written (`draftAnswer`). */
  startDraft() {
    const text = el("div", { className: "cp-answer-text" });
    const node = el("div", { className: "cp-answer" }, [text]);
    this._append(node);
    return { node, text };
  }

  addNote(text, { error = false } = {}) {
    this._append(el("p", { className: `cp-note${error ? " is-error" : ""}`, text }));
    if (error) announce(text);
  }

  addNode(node) {
    this._append(node);
  }

  startPending() {
    const label = el("span", { text: t("Searching the portfolio") });
    const node = el("div", { className: "cp-pending", attrs: { role: "status" } }, [
      label,
      el("span", { className: "cp-dots", attrs: { "aria-hidden": "true" } }, [el("i"), el("i"), el("i")]),
    ]);
    const timer = setTimeout(() => (label.textContent = t("Thinking")), 2400);
    this._append(node);
    return () => {
      clearTimeout(timer);
      node.remove();
    };
  }

  /** Bring an asked question and its answer back into view. */
  goTo(question) {
    const node = this.places.get(question);
    if (!node) return;
    this.keepInView(node);
    node.setAttribute("tabindex", "-1");
    node.focus({ preventScroll: true });
  }

  /** An earlier visit's messages, above this visit's. */
  showEarlier(messages) {
    const now = [...this.node.childNodes];
    for (const { role, content, sources, actions } of messages) {
      if (role === "user") this.node.append(el("div", { className: "cp-question", text: content }));
      else if (role === "assistant") this.addAnswer({ answer: content, sources, actions }, { silent: true });
      else this.addNote(content);
    }
    this.node.append(el("p", { className: "cp-divider", text: t("This visit") }), ...now);
    this.anchor = null;
    this.node.scrollTo({ top: this.node.scrollHeight });
  }

  _append(node) {
    this.node.append(node);
    this.keepInView(this.anchor ?? node);
  }

  /** The latest question stays at the top, so a long answer starts on screen. */
  keepInView(node = this.anchor) {
    if (!node) return;
    this.node.scrollTo({
      top: this.node.scrollTop + node.getBoundingClientRect().top - this.node.getBoundingClientRect().top - 12,
      behavior: prefersReducedMotion() ? "auto" : "smooth",
    });
  }
}

function sourceList(sources) {
  return el("details", { className: "cp-sources" }, [
    el("summary", { text: t("Sources") }),
    ...sources.map((source) =>
      el("div", { className: "cp-source" }, [
        el("p", { className: "cp-source-name", text: [source.filename, source.level_name].filter(Boolean).join(" · ") }),
        source.snippet ? el("p", { text: source.snippet }) : null,
      ])
    ),
  ]);
}
