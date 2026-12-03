/**
 * The knowledge rail: named levels, their state, and overall progression.
 *
 * Locked state is never signalled by color alone — each card carries a lock
 * icon, a dashed border, and the requirement in words.
 */

import { clear, el } from "/static/js/core/dom.js";
import { icon } from "/static/js/core/icons.js";

export class Rail {
  /**
   * @param {HTMLElement} root
   * @param {(level: object) => void} onSelect - called when a level is opened
   */
  constructor(root, onSelect) {
    this.root = root;
    this.onSelect = onSelect;
    this.activeId = null;
  }

  render(state) {
    const levels = state.levels || [];
    const unlocked = state.unlocked_count || 0;
    const total = state.total_levels || levels.length || 1;
    const percent = Math.round((unlocked / Math.max(total, 1)) * 100);

    clear(
      this.root,
      el("div", { className: "progress-block" }, [
        el("div", { className: "progress-meta" }, [
          el("p", { className: "eyebrow", text: "Discovered" }),
          el("span", {
            className: "progress-count",
            text: `${unlocked}/${total}`,
          }),
        ]),
        el(
          "div",
          {
            className: "progress-track",
            attrs: {
              role: "progressbar",
              "aria-valuenow": String(unlocked),
              "aria-valuemin": "0",
              "aria-valuemax": String(total),
              "aria-label": `${unlocked} of ${total} levels unlocked`,
            },
          },
          [el("div", { className: "progress-fill", attrs: { style: `width:${percent}%` } })]
        ),
        state.challenge_total
          ? el("p", {
              className: "small muted",
              text: `${state.solved_total} of ${state.challenge_total} questions answered`,
            })
          : null,
      ]),

      el("div", { className: "rail-header" }, [
        el("p", { className: "eyebrow", text: "The archive" }),
        el("span", {
          className: "progress-count",
          text: `${state.documents_available || 0} docs`,
        }),
      ]),

      el(
        "div",
        { className: "level-list" },
        levels.map((level, index) => this._card(level, index))
      )
    );
  }

  setActive(levelId) {
    this.activeId = levelId;
  }

  _card(level, index) {
    const isLocked = !level.unlocked;
    const classes = [
      "level-card",
      level.unlocked ? "is-unlocked" : "is-locked",
      level.id === this.activeId ? "is-active" : "",
    ]
      .filter(Boolean)
      .join(" ");

    const statusIcon = icon(level.unlocked ? "checkCircle" : "lock", {
      size: "sm",
      label: level.unlocked ? "Unlocked" : "Locked",
    });
    statusIcon.classList.add("level-status-icon");

    const meta = [];
    if (level.document_count) {
      meta.push(`${level.document_count} ${level.document_count === 1 ? "document" : "documents"}`);
    }
    if (level.unlocked && level.challenge_count) {
      meta.push(`${level.solved_count}/${level.challenge_count} answered`);
    }

    return el(
      "button",
      {
        type: "button",
        className: classes,
        attrs: {
          "aria-label": `${level.name}${level.subtitle ? `, ${level.subtitle}` : ""}. ${
            level.unlocked ? "Unlocked" : `Locked. ${level.requirement}`
          }`,
        },
        on: { click: () => this.onSelect(level) },
      },
      [
        el("div", { className: "level-top" }, [
          el("span", {
            className: "level-index",
            text: String(index + 1).padStart(2, "0"),
          }),
          level.subtitle && el("span", { className: "eyebrow", text: level.subtitle }),
          statusIcon,
        ]),
        el("span", { className: "level-name", text: level.name }),
        meta.length ? el("div", { className: "level-meta", text: meta.join(" · ") }) : null,
        isLocked && level.requirement
          ? el("span", { className: "level-requirement" }, [
              icon("info", { size: "sm" }),
              el("span", { text: level.requirement }),
            ])
          : null,
      ]
    );
  }
}
