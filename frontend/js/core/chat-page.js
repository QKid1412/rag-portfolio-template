/**
 * The parts that the Wheel and Star map themes share: tiers, invitations,
 * contacts, the colour menu, the question box and the conversation.
 *
 * A theme builds its own frame around `page.dom`, puts `cp` on it, and imports
 * /static/css/chat-page.css for the shared look (its --cp-* colours are the
 * theme's to set). `leaveHome` is the theme's: it swaps the home page for the
 * conversation.
 */

import { Talk, linkIcon } from "./talk.js";
import { announce, challengeCard, clear, createThemePicker, draftAnswer, el, icon, introButton, isSafeHref, t } from "./kit.js";

/**
 * @param {import("./app.js").PortfolioApp} app
 * @param {object} theme
 * @param {(id: string) => string | undefined} theme.schemeName - a colour scheme in the visitor's language
 * @param {(swatch: HTMLElement, id: string) => void} theme.drawSwatch - a scheme's picture in the menu
 * @param {(options?: {still?: boolean}) => void} theme.leaveHome
 * @param {(question: string) => void} theme.onAsk
 * @param {(question: string, reply: object | null) => void} theme.onReply - `null` when asking failed
 */
export function createChatPage(app, { schemeName, drawSwatch, leaveHome, onAsk, onReply }) {
  const dom = buildParts();
  const talk = new Talk();
  const sheet = buildSheet();
  let sending = false;

  /** Every question the owner suggests that this visitor may ask. */
  function questions() {
    return [...new Set([
      ...(app.branding.suggested_questions ?? []),
      ...app.levels.filter((level) => level.unlocked).flatMap((level) => level.suggested_questions ?? []),
    ])];
  }

  /* ---------------------------------------------------------------- draw -- */

  /** Every word outside the conversation, in the visitor's language. */
  function render() {
    const { owner, branding } = app;
    const subline = owner.headline || branding.tagline || "";
    document.title = owner.headline && owner.headline !== app.siteName ? `${app.siteName} — ${owner.headline}` : app.siteName;
    dom.name.textContent = app.siteName;
    dom.role.textContent = subline;
    dom.role.hidden = !subline;
    dom.input.placeholder = app.copy("chat_placeholder");
    dom.askLabel.textContent = t("Ask a question");
    dom.send.setAttribute("aria-label", t("Send question"));
    dom.privacy.textContent = app.privacyNote;
    sheet.close.setAttribute("aria-label", t("Close"));
    clear(dom.intro, introButton(app, { className: "cp-btn cp-btn-main" }));
    renderTiers();
    renderContacts();
    renderPalette();
  }

  function renderAvatar() {
    const url = app.state.avatar_url;
    if (!url) {
      dom.avatar.textContent = (app.owner.name || app.siteName).trim().charAt(0).toUpperCase() || "·";
      return;
    }
    dom.avatar.append(el("img", { src: url, alt: "" }));
    const favicon = document.getElementById("favicon");
    if (favicon) favicon.href = url;
  }

  function renderTiers() {
    const tiers = app.showProgression ? app.levels : [];
    dom.tiers.hidden = !tiers.length;
    dom.tiers.setAttribute("aria-label", t("Contents"));
    clear(dom.tiers, [
      ...tiers.map((level) => {
        const how = level.unlocked
          ? level.access === "public" ? t("Open to everyone") : t("Open")
          : level.requirement || t("Not open yet");
        return el("button", {
          type: "button",
          className: `cp-tier${level.unlocked ? "" : " is-locked"}`,
          attrs: { "aria-haspopup": "dialog", "aria-label": `${level.name}. ${level.unlocked ? "" : `${t("Locked")}. `}${how}` },
          on: { click: () => openTier(level.id) },
        }, [
          el("span", { className: "cp-tier-name", text: level.name }),
          el("span", { className: "cp-tier-how", text: how }),
          level.unlocked ? null : icon("lock", { size: "sm" }),
        ]);
      }),
      tiers.length
        ? el("button", {
            type: "button",
            className: "cp-invite",
            attrs: { "aria-haspopup": "dialog", "aria-label": t("Have an invitation?") },
            on: { click: openInvite },
          }, [icon("key", { size: "sm" }), el("span", { text: t("Have an invitation?") })])
        : null,
    ]);
  }

  function renderContacts() {
    const footer = app.footer;
    const contacts = footer?.show ? (footer.contacts ?? []).filter((contact) => isSafeHref(contact.href)) : [];
    dom.contacts.hidden = !contacts.length;
    dom.contacts.setAttribute("aria-label", t("Contact"));
    clear(dom.contacts, contacts.map((contact) =>
      el("a", {
        href: contact.href,
        attrs: {
          "aria-label": contact.label,
          ...(contact.kind === "url" ? { target: "_blank", rel: "noopener noreferrer" } : {}),
        },
      }, [linkIcon(contact.icon || contact.kind), el("span", { text: contact.label })])
    ));
  }

  /** The toolbar's palette, when the owner lets visitors choose colours. */
  function renderPalette() {
    const colors = app.colors;
    if (!colors.canChange) return clear(dom.toolbar);
    const picker = createThemePicker({
      colors: colors.list.map((color) => ({ ...color, name: schemeName(color.id) ?? color.name })),
      onChoose: colors.choose,
    });
    const button = picker.querySelector("button");
    button.classList.add("cp-tool");
    button.setAttribute("aria-label", t("Change colours"));
    const menu = picker.querySelector("[role=menu]");
    menu.setAttribute("aria-label", t("Change colours"));
    picker.querySelectorAll(".theme-swatch").forEach((swatch, i) => drawSwatch(swatch, colors.list[i].id));
    // The choices form a grid, so sideways arrows move too.
    menu.addEventListener("keydown", (event) => {
      const key = { ArrowRight: "ArrowDown", ArrowLeft: "ArrowUp" }[event.key];
      if (!key) return;
      event.preventDefault();
      document.dispatchEvent(new KeyboardEvent("keydown", { key }));
    });
    return clear(dom.toolbar, picker);
  }

  /* --------------------------------------------------------------- tiers -- */

  const cardOptions = { onAttempt: attempt, onHint: (level, challenge) => app.hint(level.id, challenge.id) };

  function openTier(id) {
    const level = app.level(id);
    if (!level) return;
    const parts = [level.description ? el("p", { text: level.description }) : null];
    if (level.unlocked) {
      const until = level.open_until
        ? ` ${t("Open until {date}", { date: new Date(level.open_until * 1000).toLocaleDateString() })}`
        : "";
      const how =
        level.access === "public"
          ? t("Open to everyone.")
          : level.invited || level.access === "invitation"
            ? t("Open to you through an invitation.")
            : t("You've opened this.");
      parts.push(el("p", { text: `${how}${until} ${t("Ask about it in the conversation.")}` }));
      parts.push(el("div", { className: "cp-sheet-questions" }, (level.suggested_questions ?? []).map((question) =>
        el("button", { type: "button", className: "cp-btn", text: question, on: { click: () => { sheet.node.close(); ask(question); } } })
      )));
    } else if (level.challenges.length) {
      parts.push(el("p", { text: app.copy("challenge_prompt") }), el("p", { className: "cp-quiet", text: lockLine(level) }));
      if (level.tries_left !== 0) parts.push(...level.challenges.map((challenge) => challengeCard(level, challenge, cardOptions)));
    } else {
      parts.push(el("p", { text: app.copy("locked_message") }));
      if (level.requirement) parts.push(el("p", { className: "cp-quiet", text: level.requirement }));
    }
    sheet.open(level.name, parts);
  }

  function lockLine(level) {
    const answered = level.challenges.filter((challenge) => challenge.solved).length;
    return [
      level.requirement,
      answered ? t("{count} of {needed} answered", { count: answered, needed: level.required_count }) : "",
      app.triesText(level),
    ].filter(Boolean).join(" · ");
  }

  /** A closed tier's next question, right where it was asked about. */
  function inlineChallenge({ level, challenge, lockedName }) {
    const name = lockedName || level.name;
    const box = el("div", { className: "cp-offer" }, [
      el("p", { className: "cp-offer-title" }, [icon("lock", { size: "sm" }), name]),
      el("p", {
        className: "cp-quiet",
        text: level.tries_left === 0
          ? app.triesText(level)
          : t("“{name}” is optional. Answer this to open it.", { name }),
      }),
    ]);
    const add = (item) =>
      box.append(challengeCard(level, item, {
        ...cardOptions,
        onAttempt: async (...args) => {
          const result = await attempt(...args);
          const next = result.correct && !result.newly_unlocked.length ? app.nextChallenge(level.id) : null;
          if (next) add(next);
          return result;
        },
      }));
    if (challenge && level.tries_left !== 0) add(challenge);
    return box;
  }

  async function attempt(level, challenge, answer) {
    const result = await app.attempt(level.id, challenge.id, answer);
    if (result.newly_unlocked_names.length) {
      sheet.node.close();
      sayOpened(t("{names} is open", { names: result.newly_unlocked_names.join(t(" and ")) }));
    }
    return result;
  }

  function sayOpened(title) {
    leaveHome();
    talk.anchor = null;
    talk.addNode(el("div", { className: "cp-opened" }, [
      icon("unlock"),
      el("div", {}, [el("strong", { text: title }), el("p", { text: app.copy("unlock_message") })]),
    ]));
    announce(title);
  }

  function openInvite() {
    const input = el("input", {
      id: "cp-code",
      className: "kit-answer",
      attrs: { autocomplete: "off", autocapitalize: "characters", spellcheck: "false", maxlength: "128" },
    });
    const status = el("p", { className: "kit-feedback is-wrong", attrs: { role: "status" } });
    const submit = el("button", { type: "submit", className: "cp-btn cp-btn-main", text: t("Use code") });
    const form = el("form", { className: "cp-form" }, [
      el("p", { text: t("If you were given an invitation code, enter it here. It opens what was shared with you.") }),
      el("label", { attrs: { for: "cp-code" }, text: t("Invitation code") }),
      input, submit, status,
    ]);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      submit.disabled = true;
      status.textContent = "";
      try {
        const result = await app.redeem(input.value);
        sheet.node.close();
        showInvitation({ ok: true, ...result });
      } catch (error) {
        status.textContent = error.message;
        input.focus();
      } finally {
        submit.disabled = false;
      }
    });
    sheet.open(t("Have an invitation?"), [form]);
    input.focus();
  }

  function showInvitation(outcome) {
    if (!outcome) return;
    if (outcome.ok) {
      const names = outcome.opened_names;
      sayOpened(names.length ? t("{names} is open", { names: names.join(t(" and ")) }) : t("Invitation accepted"));
    } else {
      leaveHome({ still: true });
      talk.addNote(outcome.message, { error: true });
    }
  }

  /* -------------------------------------------------------------- asking -- */

  async function ask(question) {
    const text = question.trim();
    if (!text || sending) return;
    sending = true;
    app.followLanguage(text); // so that "Searching…" is already in it
    leaveHome();
    onAsk(text);
    dom.input.value = "";
    dom.input.style.height = "auto";
    dom.send.disabled = true;
    talk.addUser(text);
    const draft = draftAnswer(talk.startPending(), () => talk.startDraft());
    try {
      const reply = await app.ask(text, { onText: draft.show });
      draft.end(talk.addAnswer(reply, { onPick: ask }));
      onReply(text, reply);
      if (reply.offer) talk.addNode(inlineChallenge(reply.offer));
      if (reply.nudge) talk.addNode(nudge(reply.nudge));
    } catch (error) {
      draft.end();
      onReply(text, null);
      talk.addNote(error.message, { error: true });
    } finally {
      sending = false;
      dom.send.disabled = false;
      focusInput();
    }
  }

  /** A closed tier, mentioned once in passing. */
  function nudge(level) {
    return el("div", { className: "cp-offer" }, [
      el("p", {
        text: t("There's an optional part of this portfolio: {name}. {requirement} to open it.", {
          name: level.name, requirement: level.requirement,
        }),
      }),
      el("button", { type: "button", className: "cp-btn", text: t("Explore it"), on: { click: () => openTier(level.id) } }),
    ]);
  }

  /** Not on touch screens, where it raises the keyboard over the answer. */
  function focusInput() {
    const active = document.activeElement;
    const elsewhere = active && active !== document.body && active !== dom.input && active.isConnected && !active.disabled;
    if (window.matchMedia("(pointer: fine)").matches && !elsewhere) dom.input.focus();
  }

  dom.form.addEventListener("submit", (event) => {
    event.preventDefault();
    ask(dom.input.value);
  });
  dom.input.addEventListener("keydown", (event) => {
    // Enter sends, except while an input method is still composing a word.
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    dom.form.requestSubmit();
  });
  dom.input.addEventListener("input", () => {
    dom.input.style.height = "auto";
    dom.input.style.height = `${Math.min(dom.input.scrollHeight, 132)}px`;
  });

  /* --------------------------------------------------------------- start -- */

  /** An earlier visit's conversation is kept, one click away; `null` without one. */
  function earlierBar() {
    const earlier = app.earlier;
    if (!earlier.length) return null;
    const asked = earlier.filter((message) => message.role === "user").length || earlier.length;
    const button = (text, click) => el("button", { type: "button", className: "cp-link", text, on: { click } });
    const bar = el("div", { className: "cp-earlier", attrs: { role: "group", "aria-label": t("Earlier conversation") } }, [
      el("span", {
        text: asked === 1 ? t("You asked 1 question last time.") : t("You asked {count} questions last time.", { count: asked }),
      }),
      button(t("Show it"), () => {
        bar.remove();
        leaveHome({ still: true });
        talk.showEarlier(app.revealEarlier());
        announce(t("Your earlier conversation is shown."));
      }),
      button(t("Start over"), () => {
        app.clearHistory();
        window.location.reload();
      }),
    ]);
    return bar;
  }

  /** What to say on a site without documents, or `null`. */
  function emptyNote() {
    if (!app.isEmpty) return null;
    return el("p", {
      className: "cp-note",
      text: t("There's nothing here to ask about yet. If this is your portfolio, add documents from the admin console."),
    });
  }

  /** The site could not be loaded: say why, in place of everything else. */
  function showLoadError() {
    leaveHome({ still: true });
    talk.addNote(t("Couldn't load the portfolio: {reason}", { reason: app.loadError?.message || "" }), { error: true });
  }

  /** Call when the theme has drawn its home page. */
  function start() {
    showInvitation(app.invitation);
    focusInput();
  }

  if (app.state) {
    renderAvatar();
    app.on("state", renderTiers);
    app.on("language", render);
  }

  return { dom, talk, sheet: sheet.node, render, questions, ask, earlierBar, emptyNote, showLoadError, start };
}

/* ------------------------------------------------------------------ parts -- */

/** The pieces a theme places in its frame. */
function buildParts() {
  const avatar = el("div", { className: "cp-avatar", attrs: { "aria-hidden": "true" } });
  const name = el("p", { className: "cp-name" });
  const role = el("p", { className: "cp-role", hidden: true });
  const input = el("textarea", { id: "ask", rows: 1, attrs: { maxlength: "2000", autocomplete: "off" } });
  const askLabel = el("label", { className: "sr-only", attrs: { for: "ask" } });
  const send = el("button", { type: "submit", className: "cp-send" }, [icon("arrowUp")]);
  const form = el("form", { className: "cp-ask" }, [askLabel, input, send]);
  return {
    avatar, name, role, input, askLabel, send, form,
    who: el("div", { className: "cp-who" }, [avatar, el("div", {}, [name, role])]),
    intro: el("div", { className: "cp-intro" }),
    tiers: el("nav", { className: "cp-tiers", hidden: true }),
    contacts: el("nav", { className: "cp-contacts", hidden: true }),
    toolbar: el("div", { className: "cp-toolbar" }),
    askRow: el("div", { className: "cp-ask-row" }, [form]),
    privacy: el("p", { className: "cp-privacy" }),
  };
}

/** One dialog for tiers and invitations; <dialog> traps focus and handles Esc. */
function buildSheet() {
  const title = el("h2");
  const body = el("div", { className: "cp-sheet-body" });
  const close = el("button", { type: "button", className: "cp-tool", on: { click: () => node.close() } }, [icon("x")]);
  const node = el("dialog", { className: "cp-sheet" }, [el("div", { className: "cp-sheet-head" }, [title, close]), body]);
  node.addEventListener("click", (event) => {
    if (event.target === node) node.close();
  });
  return {
    node,
    close,
    open(heading, parts) {
      title.textContent = heading;
      clear(body, parts);
      if (!node.open) node.showModal();
    },
  };
}
