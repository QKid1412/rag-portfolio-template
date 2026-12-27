/**
 * Arcade: the portfolio as a retro game screen.
 *
 * A CRT cabinet: a HUD across the top (the site, then real counts for this
 * visit — questions asked, sources found, stages open), a world map of the
 * tiers ("stages") beside an RPG dialogue box where answers type in, and a
 * credits bar. Optional tiers are bonus stages whose questions are quests;
 * an invitation code is entered like a cheat code.
 *
 * Motion: new boxes fade in. Typing, flicker, the rolling refresh bar and
 * the power-on only run when the owner chose Standard motion and the visitor
 * hasn't asked for less; any click or Enter shows the whole answer at once.
 * See skins-guide.md for the contract; the map lives in map.js.
 */

import {
  announce,
  challengeCard,
  clear,
  colorChoices,
  draftAnswer,
  el,
  introButton,
  isSafeHref,
  prefersReducedMotion,
  relatedQuestions,
  wantButton,
} from "/static/js/core/kit.js";
import { StageMap } from "./map.js";

export function mount(root, app) {
  const dom = buildPage();
  root.replaceChildren(dom.page);
  if (document.documentElement.dataset.motion === "standard" && !prefersReducedMotion()) {
    dom.page.classList.add("is-booting");
    setTimeout(() => dom.page.classList.remove("is-booting"), 900);
  }

  /* ------------------------------------------------------- dialogue log -- */

  let skipTyping = null;
  const visit = { questions: 0, sources: new Set() };

  /** Whether the log scrolls by itself (desktop) or with the page (phones). */
  const logScrolls = () => getComputedStyle(dom.log).overflowY !== "visible";

  function reveal(node, where = "end") {
    const behavior = prefersReducedMotion() ? "auto" : "smooth";
    if (logScrolls()) {
      const top = where === "start" ? node.offsetTop - 16 : dom.log.scrollHeight;
      dom.log.scrollTo({ top: Math.max(0, top), behavior });
    } else {
      node.scrollIntoView({ block: where === "start" ? "start" : "end", behavior });
    }
  }

  function add(node, where = "end") {
    dom.log.append(node);
    reveal(node, where);
    return node;
  }

  /** A text box with a speaker tag, like an RPG dialogue window. */
  function box(kind, speaker, text, extra = []) {
    return el(
      "div",
      { className: `ar-box ar-box-${kind}`, attrs: kind === "error" ? { role: "alert" } : {} },
      [
        speaker ? el("p", { className: "ar-speaker", text: speaker }) : null,
        text ? el("p", { className: "ar-text", text }) : null,
        ...extra,
      ]
    );
  }

  const npcName = () => (app.owner.name || "Guide").toUpperCase();

  /**
   * Type `text` into `node`. The full text is laid out from the start (the
   * untyped part is invisible), so the box never jumps as it grows; screen
   * readers get the whole text at once from a hidden copy.
   */
  function typeInto(node, text) {
    const typing = document.documentElement.dataset.motion === "standard" && !prefersReducedMotion();
    if (!typing || text.length > 3000) {
      node.textContent = text;
      return Promise.resolve();
    }
    const shown = el("span", { className: "ar-typed" });
    const rest = el("span", { className: "ar-untyped", text });
    const visual = el("span", { attrs: { "aria-hidden": "true" } }, [shown, rest]);
    const spoken = el("span", { className: "sr-only", text });
    clear(node, visual, spoken);

    return new Promise((resolve) => {
      let at = 0;
      // About 60 characters a second, never longer than ~2.5 s in all.
      const step = Math.max(1, Math.ceil(text.length / 150));
      const finish = () => {
        skipTyping = null;
        node.textContent = text;
        resolve();
      };
      skipTyping = finish;
      const tick = () => {
        if (skipTyping !== finish) return;
        at += step;
        if (at >= text.length) return finish();
        shown.textContent = text.slice(0, at);
        rest.textContent = text.slice(at);
        requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });
  }

  function linksRow(actions) {
    const links = (actions || []).filter((action) => isSafeHref(action.url));
    if (!links.length) return null;
    return el("div", { className: "ar-warp" }, [
      el("p", { className: "ar-label", text: "Warp zone" }),
      el(
        "div",
        { className: "ar-row" },
        links.map((action) =>
          el("a", {
            className: "ar-btn ar-btn-small",
            href: action.url,
            text: action.label,
            attrs: {
              target: "_blank",
              rel: "noopener noreferrer",
              "aria-label": `${action.label} (opens in a new tab)`,
            },
          })
        )
      ),
    ]);
  }

  function itemList(sources) {
    if (!app.showSources || !sources?.length) return null;
    return el("div", { className: "ar-items" }, [
      el("p", { className: "ar-label", text: "Sources found" }),
      el(
        "ul",
        {},
        sources.map((source) => {
          const excerpt = el("div", { className: "ar-excerpt", hidden: true }, [
            source.level_name ? el("p", { className: "ar-dim ar-small", text: source.level_name }) : null,
            el("p", { text: source.snippet || "No excerpt." }),
          ]);
          const marker = el("span", { className: "ar-item-mark", text: "+", attrs: { "aria-hidden": "true" } });
          const toggle = el(
            "button",
            {
              type: "button",
              className: "ar-item",
              attrs: { "aria-expanded": "false" },
              on: {
                click: () => {
                  const open = toggle.getAttribute("aria-expanded") === "true";
                  toggle.setAttribute("aria-expanded", String(!open));
                  marker.textContent = open ? "+" : "-";
                  excerpt.hidden = open;
                },
              },
            },
            [marker, el("span", { text: source.filename })]
          );
          return el("li", {}, [toggle, excerpt]);
        })
      ),
    ]);
  }

  /** An answer box. `live` types it in; a replayed one appears at once. */
  function answerBox(text, sources, actions, { live = false, notice = "", want = null, related = [] } = {}) {
    const body = el("p", { className: "ar-text" });
    const more = el("span", { className: "ar-more", text: "▼", attrs: { "aria-hidden": "true" } });
    const extras = el("div", { className: "ar-extras" }, [
      linksRow(actions),
      wantButton(want, { className: "ar-btn ar-btn-small" }),
      itemList(sources),
      notice ? el("p", { className: "ar-notice", text: notice }) : null,
      relatedQuestions(related, { onPick: ask, className: "ar-btn ar-btn-small" }),
    ]);
    const node = el("div", { className: "ar-box ar-box-npc" }, [
      el("p", { className: "ar-speaker", text: npcName() }),
      body,
      extras,
      more,
    ]);
    if (!live) {
      body.textContent = text;
      return { node };
    }
    extras.hidden = true;
    node.classList.add("is-live");
    return {
      node,
      start: () =>
        typeInto(body, text).then(() => {
          extras.hidden = false;
          node.classList.remove("is-live");
        }),
    };
  }

  /* -------------------------------------------------------------- hud -- */

  const pad = (value, size = 3) => String(value).padStart(size, "0");

  function setStat(stat, value, spoken) {
    if (stat.value.textContent === value) return;
    stat.value.textContent = value;
    stat.spoken.textContent = spoken;
    stat.node.classList.remove("is-bumped");
    void stat.node.offsetWidth; // restart the pop
    stat.node.classList.add("is-bumped");
  }

  function renderHud() {
    const q = visit.questions;
    const s = visit.sources.size;
    setStat(dom.stats.questions, pad(q), `${q} ${q === 1 ? "question" : "questions"} asked this visit`);
    setStat(dom.stats.sources, pad(s), `${s} ${s === 1 ? "source" : "sources"} found this visit`);
    dom.stats.sources.node.hidden = !app.showSources;
    const progression = Boolean(app.state) && app.showProgression;
    dom.stats.stages.node.hidden = !progression;
    dom.mapToggle.hidden = !progression;
    if (progression) {
      const open = app.levels.filter((level) => level.unlocked).length;
      setStat(dom.stats.stages, `${open}/${app.levels.length}`, `${open} of ${app.levels.length} stages open`);
    }
    dom.newGame.hidden = !(visit.questions || app.earlier.length);
  }

  /* --------------------------------------------------------- welcome -- */

  function welcome() {
    const { branding, owner } = app;
    const sub = owner.headline || branding.tagline;
    const avatar = app.state.avatar_url && isSafeHref(app.state.avatar_url)
      ? el("img", { className: "ar-avatar", src: app.state.avatar_url, alt: "" })
      : null;
    dom.log.append(
      el("section", { className: "ar-title", attrs: { "aria-label": "Title screen" } }, [
        avatar,
        el("h1", { className: "ar-logo", text: app.siteName }),
        sub ? el("p", { className: "ar-sub", text: sub }) : null,
        el("button", {
          type: "button",
          className: "ar-start",
          text: "Press start",
          attrs: { "aria-label": "Start: go to the question box" },
          on: { click: () => dom.input.focus() },
        }),
      ])
    );
    const lines = [app.copy("welcome_message"), branding.intro].filter(Boolean).join("\n\n");
    dom.log.append(box("npc", npcName(), lines));

    const intro = introButton(app, { className: "ar-btn" });
    if (intro) dom.log.append(el("p", {}, [intro]));

    const questions = branding.suggested_questions || [];
    if (questions.length) {
      dom.log.append(
        el("div", { className: "ar-choices" }, [
          el("p", { className: "ar-label", id: "ar-choose", text: "Choose a question" }),
          el(
            "ul",
            { attrs: { "aria-labelledby": "ar-choose" } },
            questions.map((text) =>
              el("li", {}, [
                el("button", {
                  type: "button",
                  className: "ar-choice",
                  text,
                  on: { click: () => ask(text) },
                }),
              ])
            )
          ),
        ])
      );
    }
    if (app.isEmpty) {
      dom.log.append(
        box(
          "system",
          "No data",
          "There's nothing here to ask about yet. If this is your portfolio, add documents from the admin console."
        )
      );
    }
  }

  /** On a return visit: offer the saved conversation, don't replay it unasked. */
  function offerEarlier() {
    const count = app.earlier.filter((message) => message.role === "user").length;
    if (!app.earlier.length) return;
    const node = box(
      "system",
      "Continue?",
      `A saved game from your last visit: ${count} ${count === 1 ? "question" : "questions"}.`,
      [
        el("div", { className: "ar-row" }, [
          el("button", {
            type: "button",
            className: "ar-btn ar-btn-small",
            text: "Continue",
            on: { click: () => showEarlier(node) },
          }),
          el("button", {
            type: "button",
            className: "ar-btn ar-btn-small ar-btn-ghost",
            text: "Start over",
            on: { click: startOver },
          }),
        ]),
      ]
    );
    dom.log.prepend(node);
  }

  function showEarlier(placeholder) {
    const messages = app.revealEarlier();
    const heading = el("p", {
      className: "ar-divider",
      text: "Saved game",
      attrs: { tabindex: "-1" },
    });
    const nodes = [heading];
    for (const message of messages) {
      if (message.role === "user") nodes.push(box("player", "You", message.content));
      else if (message.role === "assistant") {
        nodes.push(answerBox(message.content, message.sources, message.actions).node);
      } else nodes.push(box("system", "System", message.content));
    }
    nodes.push(el("p", { className: "ar-divider", text: "This visit" }));
    placeholder.replaceWith(...nodes);
    heading.focus({ preventScroll: true });
    reveal(heading, "start");
    announce(`Showing your earlier conversation: ${messages.length} messages.`);
  }

  function startOver() {
    if (dom.input.disabled) return; // a question is on its way; its answer would land in the new game
    if (skipTyping) skipTyping();
    app.clearHistory();
    visit.questions = 0;
    visit.sources.clear();
    dom.log.replaceChildren();
    welcome();
    renderHud();
    dom.log.scrollTo({ top: 0 });
    announce("New game. The conversation was cleared; anything you opened stays open.");
    focusInput();
  }

  /* ----------------------------------------------------------- asking -- */

  function setBusy(busy) {
    dom.input.disabled = busy;
    dom.send.disabled = busy;
    dom.newGame.disabled = busy;
    dom.form.classList.toggle("is-busy", busy);
  }

  async function ask(raw) {
    const question = String(raw ?? "").trim();
    if (!question || dom.input.disabled || !app.state) return;
    if (skipTyping) skipTyping();
    dom.input.value = "";
    dom.log.querySelector(".ar-choices")?.remove();
    const asked = add(box("player", "You", question));
    visit.questions += 1;
    renderHud();

    const loading = add(
      el("p", { className: "ar-loading", attrs: { role: "status" } }, [
        el("span", { text: "Now loading" }),
        el("span", { className: "ar-dots", attrs: { "aria-hidden": "true" } }, [
          el("span", { text: "." }),
          el("span", { text: "." }),
          el("span", { text: "." }),
        ]),
      ])
    );
    setBusy(true);
    let typed = false; // shown while it was written, so not typed out again
    const draft = draftAnswer(() => loading.remove(), () => {
      typed = true;
      const node = add(box("npc", npcName(), "", [el("p", { className: "ar-text" })]));
      reveal(asked, "start");
      return { node, text: node.querySelector(".ar-text") };
    });
    let reply;
    try {
      reply = await app.ask(question, { onText: draft.show });
    } catch (error) {
      draft.end();
      add(box("error", "Error", error.message)); // role="alert" announces it
      setBusy(false);
      focusInput();
      return;
    }
    for (const source of reply.sources) visit.sources.add(source.filename);
    renderHud();
    setBusy(false);
    focusInput();

    const answer = answerBox(reply.answer, reply.sources, reply.actions, {
      live: !typed,
      notice: reply.notice,
      want: reply.want,
      related: reply.related,
    });
    dom.log.querySelector(".ar-box-npc.is-latest")?.classList.remove("is-latest");
    answer.node.classList.add("is-latest");
    dom.log.append(answer.node);
    draft.end(answer.node);
    reveal(asked, "start");
    // Placed now, shown once the answer has typed in, so a quick follow-up
    // question still lands after it.
    const followUp = reply.offer ? offerBox(reply.offer) : reply.nudge ? nudgeBox(reply.nudge) : null;
    if (followUp) {
      followUp.hidden = true;
      dom.log.append(followUp);
    }
    announce(`${reply.answer} ${reply.notice}`.trim());
    await answer.start?.();
    if (followUp) {
      followUp.hidden = false;
    }
    // Typed out, the answer has its full height: read it from the question.
    if (asked === [...dom.log.querySelectorAll(".ar-box-player")].at(-1)) reveal(asked, "start");
  }

  /* ----------------------------------------------------------- quests -- */

  async function attempt(level, challenge, answer) {
    const result = await app.attempt(level.id, challenge.id, answer);
    if (result.newly_unlocked_names.length) {
      stageClear(result.newly_unlocked_names, "Stage clear!");
    }
    return result;
  }

  const handlers = {
    onAttempt: attempt,
    onHint: (level, challenge) => app.hint(level.id, challenge.id),
    submitLabel: "Check answer",
    hintLabel: "Hint?",
  };

  function stageClear(names, title) {
    const text = `${names.join(" and ")} opened.`;
    const node = el("div", { className: "ar-clear" }, [
      el("p", { className: "ar-clear-title", text: title }),
      el("p", { text: `${text} ${app.copy("unlock_message")}` }),
    ]);
    // Answered in the map panel: note it in the log, but leave the view on the panel.
    if (dom.quests.contains(document.activeElement)) dom.log.append(node);
    else add(node);
    announce(`${title} ${text}`);
  }

  /** The question that opens the optional tier holding this answer. */
  function offerBox({ level, challenge, lockedName }) {
    const intro = `That's in “${lockedName}”, an optional stage. ${level.requirement || app.copy("locked_message")}`;
    const slot = el("div", { className: "ar-quest-slot" });
    const node = box("quest", "Optional quest", intro, [slot]);
    const show = (item) => {
      clear(
        slot,
        challengeCard(level, item, {
          ...handlers,
          onAttempt: async (lv, ch, answer) => {
            const result = await attempt(lv, ch, answer);
            const next = result.correct && !result.newly_unlocked_names.length ? app.nextChallenge(lv.id) : null;
            if (next) setTimeout(() => slot.isConnected && show(next), 900);
            return result;
          },
        })
      );
    };
    show(challenge);
    return node;
  }

  function nudgeBox(level) {
    return box("system", "Bonus stage", `There's more if you're curious: “${level.name}” is optional.`, [
      el("button", {
        type: "button",
        className: "ar-btn ar-btn-small",
        text: "View stage",
        on: { click: () => map.open(level) },
      }),
    ]);
  }

  /* ------------------------------------------------------ invitations -- */

  function openCode() {
    const existing = dom.log.querySelector(".ar-code input");
    if (existing) {
      reveal(existing.closest(".ar-box"), "start");
      existing.focus();
      return;
    }
    const id = "ar-code-input";
    const input = el("input", {
      id,
      type: "text",
      className: "ar-field",
      attrs: { autocomplete: "off", autocapitalize: "characters", spellcheck: "false", maxlength: "128" },
    });
    const status = el("p", { className: "ar-small", attrs: { role: "status" } });
    const enter = el("button", { type: "submit", className: "ar-btn ar-btn-small", text: "Enter" });
    const node = box("system", "Enter code", "Were you given an invitation code? Enter it to open what was shared with you.", [
      el(
        "form",
        {
          className: "ar-code",
          on: {
            submit: async (event) => {
              event.preventDefault();
              enter.disabled = true;
              status.textContent = "Checking…";
              status.className = "ar-small ar-dim";
              try {
                const result = await app.redeem(input.value);
                node.remove();
                showInvitation({ ok: true, ...result });
              } catch (error) {
                status.textContent = error.message;
                status.className = "ar-small ar-warn";
                input.focus();
              } finally {
                enter.disabled = false;
              }
            },
          },
        },
        [
          el("label", { className: "ar-label", attrs: { for: id }, text: "Invitation code" }),
          el("div", { className: "ar-row ar-row-field" }, [input, enter]),
          status,
        ]
      ),
    ]);
    add(node, "start");
    input.focus();
  }

  function showInvitation(outcome) {
    if (!outcome) return;
    if (!outcome.ok) {
      add(box("error", "Code", outcome.message));
      return;
    }
    const names = outcome.opened_names.length ? outcome.opened_names : [outcome.label || "Invitation"];
    stageClear(names, "Code accepted!");
  }

  /* ----------------------------------------------------------- credits -- */

  function renderCredits() {
    const { show, tagline, note, contacts = [] } = app.footer;
    dom.credits.hidden = !show;
    if (!show) return;
    const links = contacts.filter((contact) => isSafeHref(contact.href));
    clear(
      dom.credits,
      el("p", { className: "ar-label ar-credits-title", text: "Credits" }),
      tagline ? el("p", { className: "ar-small", text: tagline }) : null,
      links.length
        ? el(
            "nav",
            { className: "ar-row", attrs: { "aria-label": "Contact" } },
            links.map((contact) => {
              const external = !/^mailto:/i.test(contact.href);
              return el("a", {
                className: "ar-link",
                href: contact.href,
                text: contact.label,
                attrs: external ? { target: "_blank", rel: "noopener noreferrer" } : {},
              });
            })
          )
        : null,
      el("p", { className: "ar-small ar-dim", text: note || `© ${new Date().getFullYear()} ${app.owner.name || app.siteName}` })
    );
  }

  /* ------------------------------------------------------------ input -- */

  function focusInput() {
    // On touch screens this would raise the keyboard over what was just said.
    const active = document.activeElement;
    const typingElsewhere =
      active && active !== dom.input && (active.tagName === "INPUT" || active.tagName === "TEXTAREA");
    if (!typingElsewhere && window.matchMedia("(pointer: fine)").matches) dom.input.focus();
  }

  dom.form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (skipTyping) skipTyping();
    ask(dom.input.value);
  });
  dom.input.addEventListener("keydown", (event) => {
    if (skipTyping && event.key !== "Enter" && event.key !== "Tab" && event.key !== "Shift") skipTyping();
  });
  // Clicking the dialogue, or Enter / Space on it, shows the whole answer.
  dom.log.addEventListener("click", (event) => {
    if (!skipTyping || event.target.closest("a, button, input, label, textarea")) return;
    skipTyping();
  });
  dom.log.addEventListener("keydown", (event) => {
    if (skipTyping && event.target === dom.log && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      skipTyping();
    }
  });
  dom.newGame.addEventListener("click", startOver);
  dom.code.addEventListener("click", openCode);

  /* ------------------------------------------------------------ start -- */

  if (!app.state) {
    dom.player.textContent = "No signal";
    add(box("error", "System", `Couldn't load the portfolio: ${app.loadError?.message || "unknown error"}`));
    announce("The portfolio failed to load.");
    dom.code.hidden = true;
    dom.stats.questions.node.hidden = true;
    dom.stats.sources.node.hidden = true;
    dom.stats.stages.node.hidden = true;
    dom.mapToggle.hidden = true;
    dom.newGame.hidden = true;
    dom.input.disabled = true;
    dom.send.disabled = true;
    return;
  }

  const map = new StageMap(app, dom, handlers, { onCode: openCode });
  document.title = app.siteName;
  dom.player.textContent = app.siteName;
  dom.input.placeholder = app.copy("chat_placeholder");
  dom.privacy.textContent = app.privacyNote;
  const palette = colorChoices(app.colors, { legend: "Palette" });
  if (palette) dom.hudEnd.append(palette);

  const render = () => {
    dom.page.dataset.mode = app.showProgression ? "portfolio" : "knowledge";
    map.render();
    renderHud();
  };
  render();
  renderCredits();
  app.on("state", render);

  welcome();
  offerEarlier();
  dom.log.scrollTo({ top: 0 });
  showInvitation(app.invitation);
  focusInput();
}

/** The static frame: HUD, the map and dialogue, the question box, credits. */
function buildPage() {
  const stat = (label, title) => {
    const value = el("span", { className: "ar-value", attrs: { "aria-hidden": "true" } });
    const spoken = el("span", { className: "sr-only" });
    const node = el("p", { className: "ar-stat", attrs: { title } }, [
      el("span", { className: "ar-label", text: label, attrs: { "aria-hidden": "true" } }),
      value,
      spoken,
    ]);
    return { node, value, spoken };
  };

  const player = el("span", { className: "ar-player-name" });
  const stats = {
    questions: stat("Asked", "Questions asked this visit"),
    sources: stat("Sources", "Different sources cited this visit"),
    stages: stat("Stages", "Stages open to you"),
  };
  const mapToggle = el("button", {
    type: "button",
    className: "ar-btn ar-btn-small ar-map-toggle",
    text: "Map",
    hidden: true,
    attrs: { "aria-expanded": "false", "aria-controls": "ar-map" },
  });
  const code = el("button", {
    type: "button",
    className: "ar-btn ar-btn-small ar-btn-ghost",
    text: "Code",
    attrs: { "aria-label": "Enter an invitation code" },
  });
  const newGame = el("button", {
    type: "button",
    className: "ar-btn ar-btn-small ar-btn-ghost",
    text: "New game",
    hidden: true,
    attrs: { "aria-label": "New game: forget this conversation" },
  });
  const hudEnd = el("div", { className: "ar-hud-end" }, [mapToggle, code, newGame]);

  const stages = el("div", { className: "ar-stages" });
  const quests = el("section", {
    className: "ar-panel ar-quests",
    hidden: true,
    attrs: { tabindex: "-1", "aria-label": "Stage" },
  });
  const map = el("nav", { className: "ar-map", id: "ar-map", attrs: { "aria-label": "Stages" } }, [
    el("div", { className: "ar-panel ar-map-panel" }, [el("h2", { className: "ar-label ar-panel-title", text: "World map" }), stages]),
    quests,
  ]);

  const log = el("section", {
    className: "ar-log",
    attrs: { tabindex: "0", "aria-label": "Dialogue" },
  });
  const input = el("input", {
    id: "ask",
    type: "text",
    className: "ar-input",
    attrs: { maxlength: "2000", autocomplete: "off", enterkeyhint: "send" },
  });
  const send = el("button", {
    type: "submit",
    className: "ar-btn ar-btn-a",
    text: "A",
    attrs: { "aria-label": "Send question" },
  });
  const form = el("form", { className: "ar-form" }, [
    el("label", { className: "ar-prompt", attrs: { for: "ask" } }, [
      el("span", { className: "ar-caret", attrs: { "aria-hidden": "true" }, text: "▶" }),
      el("span", { className: "sr-only", text: "Ask a question" }),
    ]),
    input,
    send,
  ]);
  const privacy = el("p", { className: "ar-privacy" });
  const credits = el("footer", { className: "ar-credits", hidden: true });

  const page = el("div", { className: "ar" }, [
    // Decoration only: a starfield and a grid floor behind everything, and
    // the CRT's scanlines and refresh bar over it (never catching clicks).
    el("div", { className: "ar-backdrop", attrs: { "aria-hidden": "true" } }, [
      el("span", { className: "ar-stars" }),
      el("span", { className: "ar-floor" }),
    ]),
    el("div", { className: "ar-crt", attrs: { "aria-hidden": "true" } }, [el("span", { className: "ar-roll" })]),
    el("header", { className: "ar-hud" }, [
      el("p", { className: "ar-player" }, [
        el("span", { className: "ar-label ar-1up", text: "1UP", attrs: { "aria-hidden": "true" } }),
        player,
      ]),
      el("div", { className: "ar-stats" }, [stats.questions.node, stats.sources.node, stats.stages.node]),
      hudEnd,
    ]),
    el("div", { className: "ar-screen" }, [
      map,
      el("main", { className: "ar-dialogue" }, [log, el("div", { className: "ar-dock" }, [form, privacy])]),
    ]),
    credits,
  ]);

  return { page, player, stats, mapToggle, code, newGame, hudEnd, map, stages, quests, log, form, input, send, privacy, credits };
}
