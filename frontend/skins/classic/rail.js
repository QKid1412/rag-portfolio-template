/**
 * The rail: the portfolio, then what there is to explore, then anything the
 * visitor was invited to.
 *
 *   Portfolio     always open — the professional part, no questions asked
 *   Explore more  optional areas, each opened by answering its own questions
 *   Invited       areas shared through an invitation, shown only to its holders
 *
 * There is no score or progress bar: exploring is optional, and the
 * portfolio is complete without it. Closed state is never signalled by colour
 * alone — each card carries a lock icon and says in words how to open it.
 */

import { clear, el } from "/static/js/core/dom.js";
import { t } from "/static/js/core/i18n.js";
import { icon } from "/static/js/core/icons.js";

export class Rail {
  /**
   * @param {HTMLElement} root
   * @param {(level: object) => void} onSelect - called when a tier is opened
   * @param {() => void} [onInvite] - called by "Have an invitation?"
   */
  constructor(root, onSelect, onInvite = null) {
    this.root = root;
    this.onSelect = onSelect;
    this.onInvite = onInvite;
    this.activeId = null;
    // Open tier ids from the last render, to mark ones that just opened.
    this.known = null;
  }

  render(state) {
    const levels = state.levels || [];
    const open = state.documents_available || 0;
    const portfolio = levels.filter((level) => level.access === "public");
    const invited = levels.filter((level) => level.access === "invitation" || level.invited);
    const explore = levels.filter((level) => level.access === "challenge" && !level.invited);
    // Only the first closed optional area says how to open it in the card.
    const next = explore.find((level) => !level.unlocked);
    const fresh = new Set(
      this.known ? levels.filter((l) => l.unlocked && !this.known.has(l.id)).map((l) => l.id) : []
    );
    this.known = new Set(levels.filter((level) => level.unlocked).map((level) => level.id));
    const card = (level) =>
      this._card(level, { isNext: level === next, isNew: fresh.has(level.id) });

    clear(
      this.root,
      el("div", { className: "rail-header" }, [
        el("p", { className: "eyebrow", text: t("Portfolio") }),
        el("span", {
          className: "progress-count",
          text: open === 1 ? t("1 document open") : t("{count} documents open", { count: open }),
        }),
      ]),
      el("div", { className: "level-list" }, portfolio.map(card)),

      state.levels_enabled && explore.length
        ? el("section", { className: "rail-section", attrs: { "aria-label": t("Explore more") } }, [
            el("p", { className: "eyebrow", text: t("Explore more") }),
            el("p", {
              className: "small muted rail-note",
              text: t("Optional. Answer a question or two to open each."),
            }),
            el("div", { className: "level-list" }, explore.map(card)),
          ])
        : null,

      invited.length
        ? el("section", { className: "rail-section", attrs: { "aria-label": t("Invited") } }, [
            el("p", { className: "eyebrow", text: t("Invited") }),
            el("div", { className: "level-list" }, invited.map(card)),
          ])
        : null,

      this.onInvite
        ? el(
            "button",
            { type: "button", className: "btn btn-ghost btn-sm rail-invite", on: { click: this.onInvite } },
            [icon("key", { size: "sm" }), t("Have an invitation?")]
          )
        : null
    );
  }

  setActive(levelId) {
    this.activeId = levelId;
  }

  _card(level, { isNext = false, isNew = false } = {}) {
    const isLocked = !level.unlocked;
    const classes = [
      "level-card",
      isLocked ? "is-locked" : "is-unlocked",
      level.id === this.activeId ? "is-active" : "",
      isNext ? "is-next" : "",
      isNew ? "is-new" : "",
    ]
      .filter(Boolean)
      .join(" ");

    const statusIcon = icon(isLocked ? "lock" : level.access === "public" ? "fileText" : "checkCircle", {
      size: "sm",
      label: isLocked ? t("Not open yet") : t("Open"),
    });
    statusIcon.classList.add("level-status-icon");

    const meta = [];
    if (level.document_count && !isLocked) {
      meta.push(level.document_count === 1 ? t("1 document") : t("{count} documents", { count: level.document_count }));
    }
    if (isLocked && level.solved_count) {
      meta.push(t("{count} of {needed} answered", { count: level.solved_count, needed: level.required_count }));
    }
    if (level.open_until) {
      meta.push(t("Open until {date}", { date: new Date(level.open_until * 1000).toLocaleDateString() }));
    }

    return el(
      "button",
      {
        type: "button",
        className: classes,
        attrs: {
          "aria-label": `${level.name}${level.subtitle ? `, ${level.subtitle}` : ""}. ${
            isLocked ? `${t("Not open yet")}. ${level.requirement}` : t("Open")
          }`,
        },
        on: { click: () => this.onSelect(level) },
      },
      [
        el("div", { className: "level-top" }, [
          el("span", { className: "level-name", text: level.name }),
          statusIcon,
        ]),
        level.subtitle && el("span", { className: "level-subtitle", text: level.subtitle }),
        meta.length ? el("div", { className: "level-meta", text: meta.join(" · ") }) : null,
        isNext && level.requirement
          ? el("span", { className: "level-requirement" }, [
              icon("info", { size: "sm" }),
              el("span", { text: level.requirement }),
            ])
          : null,
      ]
    );
  }
}
