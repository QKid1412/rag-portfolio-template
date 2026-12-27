/**
 * Bento's chat tile: header, conversation, composer, privacy note.
 *
 * The conversation opens with the welcome on every visit. An earlier visit's
 * messages stay hidden until the visitor asks for them (`app.revealEarlier()`),
 * and "Start over" forgets everything (`app.clearHistory()`).
 *
 * Messages are drawn the same way for each `<html data-chat>` style; skin.css
 * turns them into prose ("reading"), bubbles, or name-labelled cards.
 * Every node is built with el(): answer and history text is never HTML.
 */

import { announce, draftAnswer, el, icon, introButton, isSafeHref, prefersReducedMotion, relatedQuestions, scrollToEnd, wantButton } from "/static/js/core/kit.js";

/** Wait stages, so the visitor can tell which part is taking time. */
const STAGES = [
  { after: 0, text: "Searching the portfolio" },
  { after: 1200, text: "Reading what it found" },
  { after: 3200, text: "Writing an answer" },
];

const EMPTY_NOTICE =
  "There's nothing here to ask about yet. If this is your portfolio, add documents from the admin console.";

/** Initial letter for an avatar without a picture. */
function initial(text) {
  return String(text || "").trim().charAt(0).toUpperCase() || "·";
}

/** A small avatar: the owner's picture, or their initial. */
export function avatar(app, className) {
  const url = app.state?.avatar_url;
  const letter = () => el("span", { text: initial(app.owner.name || app.siteName) });
  if (!(url && isSafeHref(url))) return el("span", { className, attrs: { "aria-hidden": "true" } }, [letter()]);
  const frame = el("span", { className, attrs: { "aria-hidden": "true" } });
  // A picture that fails to load falls back to the initial, not a broken image.
  const img = el("img", { src: url, alt: "", className: "bn-avatar-img", on: { error: () => frame.replaceChildren(letter()) } });
  frame.append(img);
  return frame;
}

export function createChat(app) {
  const speaker = () => app.owner.name || app.siteName;

  /* ------------------------------------------------------------ frame -- */

  const title = el("h2", { className: "bn-chat-title", text: speaker() });
  const subtitle = el("p", { className: "bn-chat-sub" });
  const earlierButton = el("button", { type: "button", className: "bn-ghost", hidden: true });
  const restartButton = el("button", { type: "button", className: "bn-ghost", hidden: true }, [
    icon("refresh"),
    el("span", { text: "Start over" }),
  ]);
  const earlierSlot = el("div", { className: "bn-earlier-slot" });
  const log = el("section", {
    className: "bn-log",
    attrs: { tabindex: "0", "aria-label": "Conversation" },
  });
  const input = el("input", {
    id: "ask",
    type: "text",
    className: "bn-input",
    attrs: { maxlength: "2000", autocomplete: "off", enterkeyhint: "send" },
  });
  const send = el(
    "button",
    { type: "submit", className: "bn-send", attrs: { "aria-label": "Send question" } },
    [icon("arrowUp")]
  );
  const form = el("form", { className: "bn-form" }, [
    el("label", { className: "sr-only", attrs: { for: "ask" }, text: "Ask a question" }),
    input,
    send,
  ]);
  const privacy = el("p", { className: "bn-privacy" });

  const node = el("main", { className: "bn-tile bn-chat", attrs: { "aria-labelledby": "bn-chat-title" } }, [
    el("header", { className: "bn-chat-head" }, [
      el("span", { className: "bn-chat-avatar-wrap" }, [
        avatar(app, "bn-avatar bn-avatar-sm"),
        el("span", { className: "bn-presence", attrs: { "aria-hidden": "true" } }),
      ]),
      el("div", { className: "bn-chat-id" }, [title, subtitle]),
      el("div", { className: "bn-chat-tools" }, [earlierButton, restartButton]),
    ]),
    log,
    el("div", { className: "bn-composer" }, [form, privacy]),
  ]);
  title.id = "bn-chat-title";

  let busy = false;
  let earlierShown = false;

  /* -------------------------------------------------------- messages -- */

  function add(child) {
    log.append(child);
    return child;
  }

  /** Bring the question into view, so its answer reads from the top. */
  function showStart(child) {
    const top = Math.max(0, child.offsetTop - 12);
    log.scrollTo({ top, behavior: prefersReducedMotion() ? "auto" : "smooth" });
  }

  function message(role, text, { sources = [], actions = [], notice = "", want = null, related = [] } = {}) {
    const links = (actions || []).filter((action) => action?.label && isSafeHref(action.url));
    const cited = app.showSources ? sources || [] : [];
    return el("article", { className: `bn-msg bn-msg-${role}` }, [
      el("p", { className: "bn-who", text: role === "user" ? "You" : speaker() }),
      el("p", { className: "bn-text", text }),
      links.length ? actionRow(links) : null,
      wantButton(want, { className: "bn-chip" }),
      cited.length ? sourceList(cited) : null,
      notice ? note(notice) : null,
      role === "user" ? null : relatedQuestions(related, { onPick: ask, className: "bn-chip" }),
    ]);
  }

  /** The links the owner configured for an answer. */
  function actionRow(links) {
    return el(
      "div",
      { className: "bn-actions" },
      links.map((action) => {
        const external = !/^mailto:/i.test(String(action.url));
        return el("a", {
          className: "bn-chip bn-chip-link",
          href: action.url,
          text: action.label,
          attrs: external
            ? { target: "_blank", rel: "noopener noreferrer", "aria-label": `${action.label} (opens in a new tab)` }
            : {},
        });
      })
    );
  }

  /** Citations: each one a button that shows the passage it came from. */
  function sourceList(sources) {
    return el("div", { className: "bn-sources" }, [
      el("p", { className: "bn-sources-label", text: sources.length === 1 ? "Source" : "Sources" }),
      el(
        "ul",
        { className: "bn-source-list" },
        sources.map((source) => {
          const excerpt = el("blockquote", { className: "bn-excerpt", text: source.snippet || "", hidden: true });
          const toggle = el(
            "button",
            {
              type: "button",
              className: "bn-source",
              attrs: { "aria-expanded": "false" },
              on: {
                click: () => {
                  const open = toggle.getAttribute("aria-expanded") === "true";
                  toggle.setAttribute("aria-expanded", String(!open));
                  excerpt.hidden = open;
                },
              },
            },
            [
              icon("fileText"),
              el("span", { className: "bn-source-name", text: source.filename || "Document" }),
              source.level_name ? el("span", { className: "bn-source-meta", text: source.level_name }) : null,
              el("span", { className: "sr-only", text: ". Show the passage." }),
            ]
          );
          return el("li", {}, [toggle, source.snippet ? excerpt : null]);
        })
      ),
    ]);
  }

  function note(text, { tone = "info" } = {}) {
    return el(
      "p",
      {
        className: `bn-note bn-note-${tone}`,
        attrs: tone === "error" ? { role: "alert" } : {},
      },
      [icon(tone === "error" ? "alert" : tone === "ok" ? "unlock" : "info"), el("span", { text })]
    );
  }

  function replay(item) {
    if (item.role === "user" || item.role === "assistant") {
      return message(item.role, item.content, { sources: item.sources, actions: item.actions });
    }
    return note(item.content);
  }

  /** Stage-by-stage "working on it". Returns a function that removes it. */
  function pending() {
    const label = el("span", { className: "bn-pending-text", text: STAGES[0].text });
    const child = add(
      el("article", { className: "bn-msg bn-msg-assistant bn-pending", attrs: { role: "status" } }, [
        el("p", { className: "bn-who", text: speaker() }),
        el("p", { className: "bn-text" }, [
          el("span", { className: "bn-dots", attrs: { "aria-hidden": "true" } }, [el("span"), el("span"), el("span")]),
          label,
        ]),
      ])
    );
    scrollToEnd(log);
    const timers = STAGES.slice(1).map((stage) =>
      setTimeout(() => {
        label.textContent = stage.text;
      }, stage.after)
    );
    return () => {
      timers.forEach(clearTimeout);
      child.remove();
    };
  }

  /* --------------------------------------------------------- welcome -- */

  function welcome() {
    const intro = app.branding.intro || "";
    const questions = (app.branding.suggested_questions || []).filter(Boolean);
    return el("section", { className: "bn-welcome", attrs: { "aria-labelledby": "bn-welcome-title" } }, [
      el("h3", { id: "bn-welcome-title", className: "bn-welcome-title", text: app.copy("welcome_message") }),
      intro ? el("p", { className: "bn-welcome-intro", text: intro }) : null,
      introButton(app, { className: "bn-chip" }),
      questions.length
        ? el(
            "ul",
            { className: "bn-starters", attrs: { "aria-label": "Suggested questions" } },
            questions.map((question) =>
              el("li", {}, [
                el(
                  "button",
                  {
                    type: "button",
                    className: "bn-starter",
                    on: { click: () => ask(question) },
                  },
                  [icon("sparkles"), el("span", { text: question })]
                ),
              ])
            )
          )
        : null,
    ]);
  }

  /** A fresh conversation: the welcome, and the empty notice when it applies. */
  function startFresh() {
    earlierShown = false;
    earlierSlot.replaceChildren();
    log.replaceChildren(earlierSlot, welcome());
    if (app.isEmpty) add(note(EMPTY_NOTICE));
    syncTools();
  }

  /* ---------------------------------------------- earlier / start over -- */

  function syncTools() {
    const earlier = earlierShown ? [] : app.earlier;
    const turns = earlier.filter((item) => item.role === "user").length;
    earlierButton.hidden = earlier.length === 0;
    earlierButton.replaceChildren(
      ...[
        icon("arrowUp"),
        el("span", { text: "Earlier chat" }),
        turns ? el("span", { className: "bn-count", text: String(turns) }) : null,
      ].filter(Boolean)
    );
    // Starts with the visible words, so "click Earlier chat" works by voice.
    earlierButton.setAttribute(
      "aria-label",
      turns ? `Earlier chat: ${turns} ${turns === 1 ? "question" : "questions"}` : "Earlier chat"
    );
    restartButton.hidden = app.history.length === 0;
  }

  function showEarlier() {
    const messages = app.revealEarlier();
    earlierShown = true;
    if (!messages.length) return syncTools();
    const heading = el("p", { className: "bn-divider", text: "Earlier conversation", attrs: { tabindex: "-1" } });
    earlierSlot.replaceChildren(
      el("div", { className: "bn-earlier" }, [
        heading,
        ...messages.map(replay),
        el("p", { className: "bn-divider", text: "This visit" }),
      ])
    );
    syncTools();
    log.scrollTo({ top: 0, behavior: "auto" });
    heading.focus({ preventScroll: true });
    announce(`Showing ${messages.length} earlier ${messages.length === 1 ? "message" : "messages"}.`);
  }

  function startOver() {
    if (busy) return; // the pending answer would land in the new conversation
    app.clearHistory();
    startFresh();
    input.value = "";
    focusComposer(false);
    announce("Started a new conversation.");
  }

  earlierButton.addEventListener("click", showEarlier);
  restartButton.addEventListener("click", startOver);

  /* -------------------------------------------------------------- ask -- */

  function setBusy(on) {
    busy = on;
    send.disabled = on;
    restartButton.disabled = on;
  }

  /** Back to the question box, unless the visitor is typing elsewhere. */
  function focusComposer(wasInInput) {
    const active = document.activeElement;
    const elsewhere = active && active !== input && (active.tagName === "INPUT" || active.tagName === "TEXTAREA");
    if (elsewhere) return;
    // On a phone, focusing would raise the keyboard over the answer.
    if (wasInInput || window.matchMedia("(pointer: fine)").matches) input.focus({ preventScroll: true });
  }

  async function ask(raw) {
    const text = String(raw ?? "").trim();
    if (!text || busy || !app.state) return;
    const wasInInput = document.activeElement === input;
    setBusy(true);
    input.value = "";
    const asked = add(message("user", text));
    restartButton.hidden = false;
    const draft = draftAnswer(pending(), () => {
      const node = add(message("assistant", ""));
      showStart(asked);
      return { node, text: node.querySelector(".bn-text") };
    });
    try {
      const reply = await app.ask(text, { onText: draft.show });
      draft.end(add(message("assistant", reply.answer, reply)));
      showStart(asked);
      announce(`${reply.answer.slice(0, 300)} ${reply.notice}`.trim());
    } catch (error) {
      draft.end();
      // Not stored: replaying "the server was busy" next visit helps nobody.
      add(note(error?.message || "Something went wrong. Try again.", { tone: "error" }));
      scrollToEnd(log);
      if (!input.value) input.value = text;
    } finally {
      setBusy(false);
      syncTools();
      focusComposer(wasInInput);
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    ask(input.value);
  });

  /* ------------------------------------------------------------ start -- */

  function render() {
    title.textContent = speaker();
    input.placeholder = app.copy("chat_placeholder");
    privacy.textContent = app.privacyNote;
    const count = app.state?.documents_available || 0;
    subtitle.textContent = !app.state
      ? "Offline"
      : count
        ? `Answers from ${count} ${count === 1 ? "document" : "documents"}`
        : "Nothing to ask about yet";
  }

  /** The portfolio didn't load: say why, and keep the box from pretending. */
  function failed(reason) {
    render();
    log.replaceChildren(note(`Couldn't load the portfolio: ${reason || "unknown error"}`, { tone: "error" }));
    input.disabled = true;
    send.disabled = true;
    privacy.textContent = "Refresh the page to try again.";
  }

  /** An invitation link this page was opened with, shown once. */
  function invitation(outcome) {
    if (!outcome) return;
    if (!outcome.ok) {
      add(note(outcome.message, { tone: "error" }));
      return;
    }
    const names = outcome.opened_names?.length ? outcome.opened_names.join(" and ") : outcome.label;
    const text = `Invitation accepted${names ? `: ${names} opened` : ""}. ${app.copy("unlock_message")}`;
    add(note(text, { tone: "ok" }));
    announce(text);
  }

  return {
    node,
    input,
    ask,
    render,
    failed,
    invitation,
    start() {
      render();
      startFresh();
    },
  };
}
