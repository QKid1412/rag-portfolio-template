/**
 * Classic: a chat with a knowledge rail. The reference skin.
 *
 * Layout: masthead (identity, colour menu, contents button on mobile), a
 * rail beside the conversation — the portfolio, optional areas to explore,
 * anything the visitor was invited to — a composer, and a slim footer.
 * Everything it knows comes from `app` (see /static/js/core/app.js); the
 * other files in this folder are its parts.
 *
 * To build a new skin, start from skins-guide.md, not from a copy of this:
 * classic has grown details (sheets, nudges, staged loading) a first skin
 * doesn't need.
 */

import { announce, applyAccent, createThemePicker, el, icon } from "/static/js/core/kit.js";
import { renderInlineChallenge, renderLevelPanel } from "./challenges.js";
import { renderFooter } from "./footer.js";
import { Rail } from "./rail.js";
import { Sheet } from "./sheet.js";
import { Thread } from "./thread.js";

export function mount(root, app) {
  const dom = buildShell();
  root.replaceChildren(dom.shell);

  const thread = new Thread(dom.thread, dom.threadInner, {
    speaker: app.owner?.name || app.siteName,
  });
  const sheet = new Sheet();
  const railSheet = new Sheet();
  const rail = new Rail(dom.rail, openLevel, openInvite);
  let openLevelId = null;

  const handlers = {
    onAttempt: attempt,
    onHint: (level, challenge) => app.hint(level.id, challenge.id),
  };

  /* ---------------------------------------------------------- render -- */

  function renderIdentity() {
    const { branding, owner } = app;
    dom.name.textContent = app.siteName;
    document.title = app.siteName;

    const subline = owner.headline || branding.tagline;
    dom.tagline.textContent = subline || "";
    dom.tagline.hidden = !subline;

    const avatarUrl = app.state.avatar_url;
    if (avatarUrl) {
      const image = el("img", { className: "avatar", src: avatarUrl, alt: "", loading: "eager" });
      dom.avatar.replaceWith(image);
      dom.avatar = image;
      const favicon = document.getElementById("favicon");
      if (favicon) favicon.href = avatarUrl;
    } else {
      const initialFrom = owner.name || app.siteName;
      dom.avatar.textContent = initialFrom.trim().charAt(0).toUpperCase() || "·";
    }
  }

  function render() {
    const { branding } = app;
    // Set by the server: the saved accent, or the console preview's.
    applyAccent(document.documentElement.dataset.accent);
    renderIdentity();
    renderFooter(dom.footer, app.footer, branding, app.owner);
    dom.input.placeholder = app.copy("chat_placeholder");

    // Knowledge mode: no levels, no progression chrome, chat takes everything.
    const showProgression = app.showProgression;
    dom.shell.dataset.mode = showProgression ? "portfolio" : "knowledge";
    dom.railTrigger.hidden = !showProgression;
    if (showProgression) rail.render(app.state);

    if (railSheet.isOpen && showProgression) railSheet.setContent(buildRailSheetContent());
    if (sheet.isOpen && openLevelId) {
      const level = app.level(openLevelId);
      if (level) sheet.open(level.name, renderLevelPanel(level, { ...handlers, copy: branding }));
    }

    dom.hint.textContent = app.privacyNote;
  }

  function buildRailSheetContent() {
    const container = el("div", { className: "rail rail-in-sheet" });
    const sheetRail = new Rail(
      container,
      (level) => {
        railSheet.close();
        openLevel(level);
      },
      () => {
        railSheet.close();
        openInvite();
      }
    );
    sheetRail.setActive(rail.activeId);
    sheetRail.render(app.state);
    return container;
  }

  /* -------------------------------------------------------- behaviour -- */

  function openLevel(level) {
    openLevelId = level.id;
    rail.setActive(level.id);
    rail.render(app.state);
    sheet.open(level.name, renderLevelPanel(level, { ...handlers, copy: app.branding }));
  }

  /** The invitation-code form, in the same sheet the tiers open in. */
  function openInvite() {
    openLevelId = null;
    const input = el("input", {
      id: "invite-code",
      attrs: { autocomplete: "off", autocapitalize: "characters", spellcheck: "false", maxlength: "128" },
    });
    const status = el("p", { className: "small challenge-feedback", attrs: { role: "status" } });
    const submit = el("button", { type: "submit", className: "btn btn-primary" }, ["Use code"]);
    const form = el("form", { className: "invite-form" }, [
      el("p", {
        className: "muted",
        text: "If you were given an invitation code, enter it here. It opens what was shared with you.",
      }),
      el("label", { attrs: { for: "invite-code" }, text: "Invitation code" }),
      input,
      submit,
      status,
    ]);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      submit.disabled = true;
      status.textContent = "";
      status.classList.remove("is-wrong");
      try {
        const result = await app.redeem(input.value);
        sheet.close();
        showInvitation({ ok: true, ...result });
      } catch (error) {
        status.textContent = error.message;
        status.classList.add("is-wrong");
        input.focus();
      } finally {
        submit.disabled = false;
      }
    });
    sheet.open("Have an invitation?", form);
    input.focus();
  }

  function showInvitation(outcome) {
    if (!outcome) return;
    if (!outcome.ok) {
      thread.addError(outcome.message);
      return;
    }
    const names = outcome.opened_names;
    thread.addUnlock(
      names.length ? names : [outcome.label],
      app.branding,
      names.length ? null : "Invitation accepted"
    );
  }

  async function attempt(level, challenge, answer) {
    const result = await app.attempt(level.id, challenge.id, answer);
    if (result.newly_unlocked_names.length) {
      sheet.close();
      thread.addUnlock(result.newly_unlocked_names, app.branding);
    }
    return result;
  }

  async function ask(question) {
    const text = question.trim();
    if (!text) return;

    dom.input.value = "";
    dom.input.style.height = "auto";
    thread.addUser(text);
    dom.send.disabled = true;
    dom.input.disabled = true;
    const stop = thread.startPending();

    try {
      const reply = await app.ask(text);
      stop();
      thread.addAssistant(reply.answer, reply.sources, reply.actions);
      if (reply.offer) {
        const node = renderInlineChallenge(reply.offer.level, {
          ...handlers,
          copy: app.branding,
          lockedName: reply.offer.lockedName,
          next: (levelId) => app.nextChallenge(levelId),
        });
        if (node) thread.addChallenge(node);
      }
      if (reply.nudge) {
        thread.addNudge(reply.nudge, () => openLevel(reply.nudge), app.branding);
      }
    } catch (error) {
      stop();
      // Errors aren't stored: replaying "the server was down" next week helps nobody.
      thread.addError(error.message);
    } finally {
      dom.send.disabled = false;
      dom.input.disabled = false;
      focusComposer();
    }
  }

  /**
   * Put the cursor back in the question box — unless the visitor is typing
   * somewhere else, such as a challenge answer.
   */
  function focusComposer() {
    const active = document.activeElement;
    const busy =
      active &&
      active !== dom.input &&
      (active.tagName === "INPUT" || active.tagName === "TEXTAREA" || active.isContentEditable);
    if (!busy) dom.input.focus();
  }

  function wireComposer() {
    // On touch devices this would raise the keyboard before a word is read.
    if (window.matchMedia("(pointer: fine)").matches) focusComposer();

    // Clicking the transcript is a read gesture: land the caret back in the box.
    dom.thread.addEventListener("click", (event) => {
      if (event.target.closest("a, button, input, textarea, select, label")) return;
      if (window.getSelection()?.toString()) return;
      focusComposer();
    });

    dom.form.addEventListener("submit", (event) => {
      event.preventDefault();
      ask(dom.input.value);
    });

    // Enter sends; Shift+Enter makes a new line.
    dom.input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        dom.form.requestSubmit();
      }
    });

    // Grow the textarea with its content, up to the CSS max-height.
    dom.input.addEventListener("input", () => {
      dom.input.style.height = "auto";
      dom.input.style.height = `${Math.min(dom.input.scrollHeight, 144)}px`;
    });
  }

  /* ------------------------------------------------------------ start -- */

  wireComposer();
  dom.railTrigger.addEventListener("click", () => {
    railSheet.open("Contents", buildRailSheetContent());
  });

  if (!app.state) {
    thread.addError(`Couldn't load the portfolio: ${app.loadError?.message || "unknown error"}`);
    announce("The portfolio failed to load.");
    return;
  }

  // Colours only: the theme itself is the owner's choice.
  const colors = app.colors;
  if (colors.canChange) {
    dom.masthead.prepend(createThemePicker({ colors: colors.list, onChoose: colors.choose }));
  }

  render();
  app.on("state", render);

  // Every visit opens clean. An earlier conversation is kept, one click away.
  thread.renderWelcome(
    { ...app.branding, welcome_message: app.copy("welcome_message") },
    (question) => {
      dom.input.value = question;
      ask(question);
    }
  );
  if (app.isEmpty) {
    // Keep the welcome visible — this notice explains the empty portfolio.
    thread.addSystem(
      "There's nothing here to ask about yet. If this is your portfolio, add documents from the admin console.",
      { keepWelcome: true }
    );
  }
  const startOver = () => {
    app.clearHistory();
    // Open tiers live in the signed token, so starting over keeps them.
    window.location.reload();
  };
  const earlier = app.earlier;
  if (earlier.length) {
    const asked = earlier.filter((message) => message.role === "user").length;
    thread.addEarlierNotice(asked || earlier.length, {
      onShow: () => {
        thread.showEarlier(app.revealEarlier(), { onClear: startOver });
        announce("Your earlier conversation is shown.");
      },
      onClear: startOver,
    });
  }

  // An invitation link this page was opened with.
  showInvitation(app.invitation);
}

/** The static frame: masthead, rail, conversation, composer, footer. */
function buildShell() {
  const avatar = el("div", { className: "avatar avatar-fallback", attrs: { "aria-hidden": "true" }, text: "·" });
  const name = el("div", { className: "identity-name" });
  const tagline = el("div", { className: "identity-tagline", hidden: true });
  const railBadge = el("span", { className: "rail-trigger-badge", text: "Contents" });
  const railTrigger = el(
    "button",
    {
      type: "button",
      className: "btn btn-ghost rail-trigger",
      attrs: { "aria-label": "Open the contents" },
    },
    [icon("layers"), railBadge]
  );
  const masthead = el("div", { className: "masthead-actions" }, [railTrigger]);
  const rail = el("aside", { className: "rail", attrs: { "aria-label": "Contents" } });
  const threadInner = el("div", { className: "thread-inner", attrs: { "aria-live": "polite" } });
  const thread = el("div", { className: "thread", attrs: { tabindex: "-1" } }, [threadInner]);
  const input = el("textarea", {
    id: "ask",
    rows: 1,
    attrs: { maxlength: "2000", placeholder: "Ask a question…", autocomplete: "off" },
  });
  const send = el(
    "button",
    { type: "submit", className: "btn btn-primary", attrs: { "aria-label": "Send question" } },
    [icon("send")]
  );
  const form = el("form", { className: "composer-inner" }, [
    el("label", { className: "sr-only", attrs: { for: "ask" }, text: "Ask a question" }),
    input,
    send,
  ]);
  const hint = el("p", { className: "composer-hint" });
  // Outside the thread on purpose: contact links belong to the site, so they
  // stay put instead of scrolling away between two answers.
  const footer = el("footer", { className: "site-footer", hidden: true });

  const shell = el("div", { className: "app" }, [
    el("header", { className: "masthead" }, [
      el("div", { className: "identity" }, [
        avatar,
        el("div", { className: "identity-text" }, [name, tagline]),
      ]),
      masthead,
    ]),
    el("div", { className: "workspace" }, [
      rail,
      el("main", { className: "conversation" }, [
        thread,
        el("div", { className: "composer" }, [form, hint]),
        footer,
      ]),
    ]),
  ]);

  return {
    shell, avatar, name, tagline, masthead, railTrigger, railBadge, rail,
    thread, threadInner, form, input, send, hint, footer,
  };
}
