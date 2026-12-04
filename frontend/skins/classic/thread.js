/**
 * Conversation thread: messages, staged loading states, citations, and the
 * actions an answer can offer.
 *
 * Sources render inline beneath the answer that used them (not in a detached
 * sidebar) so a citation stays attached to its claim in scrollback and reads
 * identically on mobile. Only sources returned by retrieval are ever shown —
 * nothing is synthesized.
 *
 * Actions are structured data, never markup: the server sends a type, a
 * label, and a URL it resolved from the owner's own configuration, and this
 * file decides how that looks. No HTML from a model is ever rendered.
 */

import { announce, clear, el, scrollToEnd } from "/static/js/core/dom.js";
import { icon } from "/static/js/core/icons.js";
import { contactIcon } from "./footer.js";

/** Action types this client knows how to render. Anything else is ignored. */
const ACTION_TYPES = new Set(["external_link", "contact"]);

/** Wait stages, so the visitor knows which part is taking time. */
const STAGES = [
  { after: 0, text: "Searching the portfolio" },
  { after: 900, text: "Reading what it found" },
  { after: 2400, text: "Thinking" },
];

export class Thread {
  /** @param {HTMLElement} scroller @param {HTMLElement} inner */
  constructor(scroller, inner, { speaker = "" } = {}) {
    this.scroller = scroller;
    this.inner = inner;
    this.pending = null;
    /** Who answers, shown above each answer in the "cards" message style. */
    this.speaker = speaker;
  }

  /**
   * A quiet bar at the top: an earlier visit's conversation is kept but not
   * shown, so the page opens clean. Showing it puts it back above this visit.
   */
  addEarlierNotice(count, { onShow, onClear }) {
    const label = count === 1 ? "You asked 1 question last time." : `You asked ${count} questions last time.`;
    const notice = el("div", { className: "earlier-notice", attrs: { role: "group", "aria-label": "Earlier conversation" } }, [
      el("span", { className: "earlier-label", text: label }),
      el("span", { className: "earlier-actions" }, [
        el("button", { type: "button", className: "btn btn-ghost btn-sm", on: { click: onShow } }, ["Show it"]),
        el("button", { type: "button", className: "btn btn-ghost btn-sm", on: { click: onClear } }, ["Start over"]),
      ]),
    ]);
    this.inner.prepend(notice);
  }

  /** Replace the notice with the earlier messages, above this visit's. */
  showEarlier(messages, { onClear } = {}) {
    const box = el("div", { className: "earlier" });
    const inner = this.inner;
    this.inner = box;
    this.restore(messages, { onClear });
    this.inner = inner;
    inner.querySelector(".welcome")?.remove();
    const notice = inner.querySelector(".earlier-notice");
    if (notice) notice.replaceWith(box);
    else inner.prepend(box);
    if (box.nextElementSibling) {
      box.after(el("div", { className: "resumed", attrs: { role: "separator" } }, [
        el("span", { className: "eyebrow", text: "This visit" }),
      ]));
    }
    scrollToEnd(this.scroller);
  }

  /** Render the first-visit welcome state. */
  renderWelcome(branding, onPick) {
    const heading = branding.welcome_message || "Ask me anything.";
    const intro = branding.intro || "";
    const questions = branding.suggested_questions || [];

    const suggestions = questions.length
      ? el(
          "div",
          { className: "suggestions" },
          questions.map((question) =>
            el("button", {
              type: "button",
              className: "suggestion",
              text: question,
              on: { click: () => onPick(question) },
            })
          )
        )
      : null;

    clear(
      this.inner,
      el("section", { className: "welcome" }, [
        el("p", { className: "eyebrow", text: "Start here" }),
        el("h1", { text: heading }),
        intro && el("p", { text: intro }),
        suggestions,
      ])
    );
  }

  addUser(text) {
    this._append(
      el("div", { className: "message message-user", dataset: { speaker: "You" } }, [
        el("div", { className: "bubble", text }),
      ])
    );
  }

  /**
   * @param {string} text
   * @param {Array} [sources] - citations, rendered under the answer
   * @param {Array} [actions] - offered links, rendered as buttons
   * @param {{silent?: boolean}} [options] - `silent` skips the screen-reader
   *   announcement, for messages being replayed from storage rather than
   *   arriving now.
   */
  addAssistant(text, sources = [], actions = [], { silent = false } = {}) {
    const usable = actions.filter(
      (action) => ACTION_TYPES.has(action.type) && isSafeHref(action.url)
    );

    this._append(
      el("div", { className: "message message-assistant", dataset: { speaker: this.speaker } }, [
        el("div", { className: "bubble", text }),
        usable.length ? renderActions(usable) : null,
        sources.length ? renderSources(sources) : null,
      ])
    );
    if (!silent) announce(text.slice(0, 300));
  }

  /**
   * Replay a stored conversation, exactly as it was shown before.
   *
   * A quiet marker goes above it: without one, a returning visitor is dropped
   * mid-conversation with no way to tell that any of it is old, and no way
   * back to a blank slate.
   */
  restore(messages, { onClear } = {}) {
    this._append(
      el("div", { className: "resumed", attrs: { role: "separator" } }, [
        el("span", { className: "eyebrow", text: "Earlier conversation" }),
        onClear
          ? el(
              "button",
              {
                type: "button",
                className: "btn btn-ghost btn-sm",
                on: { click: onClear },
              },
              ["Start over"]
            )
          : null,
      ])
    );

    for (const message of messages) {
      if (message.role === "user") {
        this.addUser(message.content);
      } else if (message.role === "assistant") {
        this.addAssistant(
          message.content,
          message.sources || [],
          message.actions || [],
          { silent: true }
        );
      } else {
        this.addSystem(message.content);
      }
    }
  }

  /**
   * Offer a level's challenge right where the question was asked.
   *
   * This is the difference between "access denied, go find the quiz" and a
   * conversation that hands you the next step. The card is the same one the
   * level sheet uses, so answering here behaves identically.
   */
  addChallenge(node) {
    this._append(el("div", { className: "message" }, [node]));
  }

  addSystem(text, { keepWelcome = false } = {}) {
    this._append(
      el("div", { className: "message message-system" }, [
        el("div", { className: "bubble", text }),
      ]),
      { keepWelcome }
    );
  }

  addError(text) {
    this._append(
      el("div", { className: "message message-system message-error" }, [
        el("div", { className: "bubble" }, [icon("alert", { size: "sm" }), ` ${text}`]),
      ])
    );
    announce(text);
  }

  /**
   * Mention an optional area once, after a few questions. Reads as a
   * continuation of the conversation, not a modal interruption, and asks
   * nothing of a visitor who only came for the portfolio.
   */
  addNudge(level, onOpen, copy = {}) {
    this._append(
      el("div", { className: "message" }, [
        el("div", { className: "nudge" }, [
          el("div", {}, [
            el("p", {
              className: "eyebrow",
              text: copy.challenge_prompt || "Curious for more?",
            }),
            el("p", {
              text: `There's an optional part of this portfolio: ${level.name}. ${level.requirement} to open it.`,
            }),
          ]),
          el(
            "button",
            { type: "button", className: "btn btn-sm", on: { click: onOpen } },
            [icon("compass", { size: "sm" }), "Explore it"]
          ),
        ]),
      ])
    );
  }

  /** Say that a tier just opened, inline in the conversation. */
  addUnlock(names, copy = {}, title = null) {
    const label = names.length === 1 ? names[0] : names.join(" and ");
    this._append(
      el("div", { className: "message" }, [
        el("div", { className: "unlock-banner", attrs: { role: "status" } }, [
          icon("unlock"),
          el("div", {}, [
            el("div", { className: "unlock-title", text: title || `${label} is open` }),
            el("div", {
              className: "small muted",
              text:
                copy.unlock_message ||
                "Its documents are now part of the conversation. Ask about them.",
            }),
          ]),
        ]),
      ])
    );
    announce(title || `${label} is open.`);
  }

  /** Show the staged waiting indicator. Returns a function that clears it. */
  startPending() {
    this.stopPending();

    const label = el("span", { text: STAGES[0].text });
    const node = el("div", { className: "message message-assistant" }, [
      el("div", { className: "bubble" }, [
        el("div", { className: "thinking", attrs: { role: "status" } }, [
          label,
          el("span", { className: "thinking-dots" }, [
            el("span"),
            el("span"),
            el("span"),
          ]),
        ]),
      ]),
    ]);

    const timers = STAGES.slice(1).map((stage) =>
      setTimeout(() => {
        label.textContent = stage.text;
      }, stage.after)
    );

    this.pending = { node, timers };
    this._append(node);
    return () => this.stopPending();
  }

  stopPending() {
    if (!this.pending) return;
    this.pending.timers.forEach(clearTimeout);
    this.pending.node.remove();
    this.pending = null;
  }

  /**
   * @param {Node} node
   * @param {{keepWelcome?: boolean}} [options] - `keepWelcome` appends without
   *   clearing the welcome state, for notices that are *about* the empty
   *   portfolio rather than a turn in the conversation. Without it a
   *   first-run notice would wipe the headline it is trying to explain.
   */
  _append(node, { keepWelcome = false } = {}) {
    if (!keepWelcome) {
      // The welcome state is a section; the first real message replaces it.
      this.inner.querySelector(".welcome")?.remove();
    }
    this.inner.append(node);
    scrollToEnd(this.scroller);
  }
}

/**
 * Whether a URL is safe to put in an href.
 *
 * The server only ever sends owner-configured http(s) and mailto links, but
 * restored conversations are read back from browser storage, which this page
 * does not control. Checking the scheme here means a tampered transcript can
 * never turn an action into a `javascript:` link.
 */
function isSafeHref(url) {
  try {
    const { protocol } = new URL(url, window.location.href);
    return protocol === "https:" || protocol === "http:" || protocol === "mailto:";
  } catch {
    return false;
  }
}

/**
 * Offered actions, as a row of links.
 *
 * Every one opens in a new tab: the visitor is mid-conversation, and
 * navigating away from it to read a LinkedIn profile loses their place. The
 * `rel` is not optional — `target="_blank"` without it hands the opened page
 * a handle back to this one.
 */
function renderActions(actions) {
  return el(
    "div",
    { className: "answer-actions" },
    actions.map((action) =>
      el(
        "a",
        {
          className: "answer-action",
          href: action.url,
          attrs: {
            target: "_blank",
            rel: "noopener noreferrer",
            // Says where it goes, and that it leaves the page, without
            // putting "(opens in a new tab)" in the visible label.
            "aria-label": `${action.label} (opens in a new tab)`,
          },
        },
        [
          icon(contactIcon(action.icon || action.type), { size: "sm" }),
          el("span", { text: action.label }),
        ]
      )
    )
  );
}

/** Source cards: name, level, rank, and an expandable excerpt. */
function renderSources(sources) {
  return el("div", { className: "sources" }, [
    el("p", { className: "sources-label", text: "Sources" }),
    el(
      "div",
      { className: "source-list" },
      sources.map((source, index) => renderSourceCard(source, index))
    ),
  ]);
}

/**
 * Rank, not percentage. Raw cosine similarity is a distance in embedding
 * space, not a confidence — surfacing it as "13% match" reads as "probably
 * wrong" even for a correct citation. Order is the honest signal.
 */
function rankLabel(index) {
  return index === 0 ? "Closest match" : `Also cited · #${index + 1}`;
}

function renderSourceCard(source, index) {
  const snippet = el("div", {
    className: "source-snippet",
    text: source.snippet || "",
    hidden: true,
  });

  const meta = [source.level_name, rankLabel(index)].filter(Boolean).join(" · ");

  const card = el(
    "button",
    {
      type: "button",
      className: "source-card",
      attrs: {
        "aria-expanded": "false",
        "aria-label": `Source: ${source.filename}. Show excerpt.`,
      },
      on: {
        click: () => {
          const open = card.getAttribute("aria-expanded") === "true";
          card.setAttribute("aria-expanded", String(!open));
          snippet.hidden = open;
        },
      },
    },
    [
      el("span", { className: "source-name" }, [
        icon("fileText", { size: "sm" }),
        ` ${source.filename}`,
      ]),
      meta && el("span", { className: "source-meta", text: meta }),
    ]
  );

  return el("div", { style: "max-width:100%" }, [card, snippet]);
}
