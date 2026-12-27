/**
 * Interview: the portfolio as a magazine Q&A feature.
 *
 * The visitor is the interviewer. The page opens on a cover (folio line,
 * nameplate, headline), then an editor's letter with questions to start
 * with. Each question is set as a big serif "Q", each answer as body copy:
 * the first one opens with a drop cap, long ones flow into two columns on
 * wide screens with a pull quote across them, and sources are footnotes.
 *
 * A showcase skin (see skins-guide.md, Checklist): it answers from what the
 * visitor can already open and leaves out levels, challenges and invitation
 * codes. Access is decided on the server either way.
 */

import {
  announce,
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
import { blocks, inline, issueDate, LONG_ANSWER, prose, pullQuote } from "./typeset.js";

/** A first paragraph shorter than this gets a run-in "A", not a drop cap. */
const DROPCAP_MIN = 120;

/** Wait stages, so a slow answer still reads as progress. */
const STAGES = [
  { after: 0, text: "Looking through the files" },
  { after: 1200, text: "Reading what turned up" },
  { after: 3200, text: "Setting the answer in type" },
];

export function mount(root, app) {
  const dom = buildPage();
  root.replaceChildren(dom.page);
  applyAccent(dom.page);
  watchScroll(dom);

  if (!app.state) {
    dom.thread.append(
      note(`Couldn't load the portfolio: ${app.loadError?.message || "unknown error"}`, "error")
    );
    announce("The portfolio failed to load.");
    dom.input.disabled = true;
    dom.send.disabled = true;
    dom.form.addEventListener("submit", (event) => event.preventDefault());
    return;
  }

  let busy = false;
  let archiveOffer = null;

  /* ------------------------------------------------------------ cover -- */

  function renderCover() {
    const { owner, branding } = app;
    dom.nameplate.textContent = app.siteName;
    dom.runName.textContent = app.siteName;
    const headline = owner.name ? `In conversation with ${owner.name}` : "The interview";
    dom.runTitle.textContent = headline;
    // One span per word, so the headline can be set word by word.
    clear(
      dom.headline,
      ...headline.split(/\s+/).flatMap((word, index) => [
        index ? " " : null,
        el("span", { className: "iv-word", text: word, attrs: { style: `--i: ${index}` } }),
      ])
    );
    dom.headline.setAttribute("aria-label", headline);
    const standfirst = owner.headline || branding.tagline || "";
    dom.standfirst.textContent = standfirst;
    dom.standfirst.hidden = !standfirst;
    dom.input.placeholder = app.copy("chat_placeholder");
    dom.privacy.textContent = app.privacyNote;
  }

  /* ---------------------------------------------------------- welcome -- */

  function renderWelcome() {
    const { branding } = app;
    const letter = [branding.intro, app.owner.bio].filter(Boolean);
    const questions = (branding.suggested_questions || []).filter(Boolean);
    const parts = [
      el("p", { className: "iv-lede", text: app.copy("welcome_message") }),
      ...letter.map((text, index) =>
        el("p", { className: `iv-intro${index === 0 && text.length >= DROPCAP_MIN ? " has-dropcap" : ""}`, text })
      ),
    ];
    const intro = introButton(app, { className: "iv-btn" });
    if (intro) parts.push(el("p", {}, [intro]));
    if (app.isEmpty) {
      parts.push(
        note(
          "There's nothing here to ask about yet. If this is your portfolio, add documents from the admin console."
        )
      );
    }
    if (questions.length) {
      parts.push(
        el("h2", { className: "iv-section-label", text: "Questions to start with" }),
        el(
          "ol",
          { className: "iv-starters" },
          questions.map((text, index) =>
            el("li", { attrs: { style: `--i: ${index}` } }, [
              el("button", {
                type: "button",
                className: "iv-starter",
                text,
                on: { click: () => ask(text) },
              }),
            ])
          )
        )
      );
    }
    clear(dom.welcome, ...parts);
    renderArchiveOffer();
  }

  /** On a return visit: offer the earlier conversation, or a clean slate. */
  function renderArchiveOffer() {
    archiveOffer?.remove();
    archiveOffer = null;
    const earlier = app.earlier;
    if (!earlier.length) return;
    const asked = earlier.filter((message) => message.role === "user").length;
    archiveOffer = el("aside", { className: "iv-archive-offer", attrs: { "aria-label": "Earlier visit" } }, [
      el("p", { className: "iv-kicker", text: "From the archive" }),
      el("p", {
        text: asked
          ? `You asked ${asked} ${asked === 1 ? "question" : "questions"} on an earlier visit.`
          : "There's a conversation from an earlier visit.",
      }),
      el("div", { className: "iv-archive-actions" }, [
        el("button", {
          type: "button",
          className: "iv-btn",
          text: "Show the earlier conversation",
          on: { click: showEarlier },
        }),
        el("button", { type: "button", className: "iv-link-btn", text: "Start over", on: { click: startOver } }),
      ]),
    ]);
    dom.welcome.append(archiveOffer);
  }

  function showEarlier() {
    const messages = app.revealEarlier();
    const heading = el("h2", {
      className: "iv-section-label",
      text: "From your last visit",
      attrs: { tabindex: "-1" },
    });
    let first = true;
    const entries = [];
    let entry = null;
    for (const message of messages) {
      if (message.role === "user") {
        entry = el("article", { className: "iv-entry" }, [question(message.content)]);
        entries.push(entry);
      } else if (message.role === "assistant") {
        const node = answer(message.content, message.sources, message.actions, { dropcap: first });
        first = false;
        if (entry) entry.append(node);
        else entries.push(el("article", { className: "iv-entry" }, [node]));
        entry = null;
      } else {
        entries.push(editorsNote(message.content));
        entry = null;
      }
    }
    clear(
      dom.archive,
      heading,
      ...entries,
      el("p", { className: "iv-archive-end" }, [
        el("span", { text: "Today's interview" }),
      ])
    );
    dom.archive.hidden = false;
    archiveOffer?.remove();
    archiveOffer = null;
    heading.focus({ preventScroll: true });
    heading.scrollIntoView({ behavior: smooth(), block: "start" });
    announce("Your earlier conversation is shown above today's.");
  }

  function startOver() {
    if (busy) return; // the pending answer would land in the fresh page
    app.clearHistory();
    clear(dom.thread);
    clear(dom.archive);
    dom.archive.hidden = true;
    archiveOffer?.remove();
    archiveOffer = null;
    updateStartOver();
    dom.welcome.scrollIntoView({ behavior: smooth(), block: "start" });
    dom.input.focus({ preventScroll: true });
    announce("Started over. Ask a new question.");
  }

  function updateStartOver() {
    dom.startOver.hidden = !app.history.length;
  }

  /* ------------------------------------------------------- the feature -- */

  function question(text) {
    return el("div", { className: "iv-q" }, [
      el("span", { className: "iv-q-mark", text: "Q", attrs: { "aria-hidden": "true" } }),
      el("p", { className: "iv-q-text" }, [el("span", { className: "sr-only", text: "Question: " }), text]),
    ]);
  }

  /**
   * An answer as printed copy. `dropcap` opens it with a drop cap when it
   * starts with a real paragraph; otherwise it gets a run-in "A".
   */
  function answer(text, sources = [], actions = [], { dropcap = false, notice = "", want = null, related = [] } = {}) {
    const parts = blocks(text);
    const paras = prose(parts);
    const long = String(text).length >= LONG_ANSWER;
    const capped = dropcap && parts[0]?.kind === "p" && parts[0].text.length >= DROPCAP_MIN;
    const body = el("div", {
      className: `iv-a-body${long ? " is-long" : ""}${capped ? " has-dropcap" : ""}`,
    });
    const quote = paras.length > 1 ? pullQuote(paras) : "";
    const quoteAfter = parts.findIndex((block) => block.kind === "p");
    parts.forEach((block, index) => {
      const style = { style: `--i: ${index}` };
      if (block.kind === "p") {
        const lead =
          index === 0 && !capped
            ? [el("span", { className: "iv-a-mark", text: "A ", attrs: { "aria-hidden": "true" } })]
            : [];
        body.append(el("p", { attrs: style }, [...lead, ...inline(block.text)]));
      } else if (block.kind === "h") {
        body.append(el("p", { className: "iv-a-head", attrs: style }, inline(block.text)));
      } else {
        if (index === 0) body.append(el("p", { className: "iv-a-mark", text: "A", attrs: { "aria-hidden": "true" } }));
        body.append(
          el(
            block.kind,
            {
              className: "iv-list",
              attrs: { ...style, start: block.kind === "ol" && block.start > 1 ? String(block.start) : null },
            },
            block.items.map((item) => el("li", {}, inline(item)))
          )
        );
      }
      if (quote && index === quoteAfter) {
        // A repeat of a sentence below, so screen readers skip it.
        body.append(
          el("figure", { className: "iv-pull", attrs: { "aria-hidden": "true" } }, [
            el("p", { text: quote }),
          ])
        );
      }
    });

    const links = (actions || []).filter((action) => action && isSafeHref(action.url));
    const notes = app.showSources ? sources || [] : [];
    return el("div", { className: "iv-a" }, [
      el("span", { className: "sr-only", text: "Answer:" }),
      body,
      links.length ? further(links) : null,
      wantButton(want, { className: "iv-btn" }),
      notes.length ? footnotes(notes) : null,
      notice ? note(notice) : null,
      relatedQuestions(related, { onPick: ask, className: "iv-btn" }),
    ]);
  }

  function further(links) {
    return el("p", { className: "iv-further" }, [
      el("span", { className: "iv-further-label", text: "Further reading" }),
      ...links.flatMap((action, index) => {
        const external = !/^mailto:/i.test(String(action.url));
        return [
          index ? el("span", { className: "iv-sep", text: " / ", attrs: { "aria-hidden": "true" } }) : " ",
          el("a", {
            href: action.url,
            text: action.label || action.url,
            attrs: external
              ? {
                  target: "_blank",
                  rel: "noopener noreferrer",
                  "aria-label": `${action.label || action.url} (opens in a new tab)`,
                }
              : {},
          }),
        ];
      }),
    ]);
  }

  function footnotes(sources) {
    return el("div", { className: "iv-notes" }, [
      el("p", { className: "iv-further-label", text: "Sources" }),
      el(
        "ol",
        { className: "iv-notes-list", attrs: { "aria-label": "Sources" } },
        sources.map((source) => {
          const where = source.level_name ? el("span", { className: "iv-muted", text: ` · ${source.level_name}` }) : null;
          if (!source.snippet) {
            return el("li", {}, [el("span", { className: "iv-note-name", text: source.filename }), where]);
          }
          const excerpt = el("span", {
            className: "iv-note-excerpt",
            text: source.snippet,
            hidden: true,
          });
          const toggle = el("button", {
            type: "button",
            className: "iv-note-btn",
            text: source.filename,
            attrs: { "aria-expanded": "false" },
            on: {
              click: () => {
                const open = toggle.getAttribute("aria-expanded") === "true";
                toggle.setAttribute("aria-expanded", String(!open));
                excerpt.hidden = open;
              },
            },
          });
          return el("li", {}, [toggle, where, excerpt]);
        })
      ),
    ]);
  }

  function editorsNote(text) {
    return el("p", { className: "iv-editors-note" }, [
      el("span", { className: "iv-kicker", text: "Editor's note" }),
      " ",
      text,
    ]);
  }

  function note(text, kind = "") {
    return el("p", {
      className: `iv-notice${kind ? ` is-${kind}` : ""}`,
      text,
      attrs: kind === "error" ? { role: "alert" } : {},
    });
  }

  /** "Looking through the files…", with stages; returns a stop function. */
  function waiting(entry) {
    const label = el("span", { text: STAGES[0].text });
    const node = el("p", { className: "iv-waiting", attrs: { role: "status" } }, [
      label,
      el("span", { className: "iv-dots", attrs: { "aria-hidden": "true" } }, [
        el("span", { text: "." }),
        el("span", { text: "." }),
        el("span", { text: "." }),
      ]),
    ]);
    entry.append(node);
    const timers = STAGES.slice(1).map((stage) =>
      setTimeout(() => {
        label.textContent = stage.text;
      }, stage.after)
    );
    return () => {
      timers.forEach(clearTimeout);
      node.remove();
    };
  }

  /* -------------------------------------------------------------- ask -- */

  async function ask(text) {
    const value = String(text ?? "").trim();
    if (!value || busy) return;
    dom.input.value = "";
    autosize();

    const dropcap = !dom.thread.querySelector(".iv-a");
    const entry = el("article", { className: "iv-entry is-new" }, [question(value)]);
    dom.thread.append(entry);
    entry.scrollIntoView({ behavior: smooth(), block: "start" });
    const draft = draftAnswer(waiting(entry), () => {
      const copy = el("p", { className: "iv-draft" });
      const node = el("div", { className: "iv-a" }, [el("div", { className: "iv-a-body" }, [copy])]);
      entry.append(node);
      return { node, text: copy };
    });
    setBusy(true);
    try {
      const reply = await app.ask(value, { onText: draft.show });
      const printed = answer(reply.answer, reply.sources, reply.actions, {
        dropcap,
        notice: reply.notice,
        want: reply.want,
        related: reply.related,
      });
      entry.append(printed);
      draft.end(printed);
      announce(`Answer: ${plain(reply.answer).slice(0, 300)} ${reply.notice}`.trim());
    } catch (error) {
      draft.end();
      entry.append(note(error.message || "Something went wrong. Try again.", "error"));
      if (!dom.input.value) {
        dom.input.value = value;
        autosize();
      }
    } finally {
      setBusy(false);
      updateStartOver();
      dom.input.focus({ preventScroll: true });
    }
  }

  function setBusy(next) {
    busy = next;
    dom.send.disabled = next;
    dom.startOver.disabled = next;
    dom.input.readOnly = next;
    dom.form.setAttribute("aria-busy", String(next));
    dom.send.textContent = next ? "Asking…" : "Ask";
  }

  function autosize() {
    dom.input.style.height = "auto";
    if (dom.input.value) dom.input.style.height = `${Math.min(dom.input.scrollHeight + 2, 176)}px`;
  }

  /* --------------------------------------------------------- colophon -- */

  function renderColophon() {
    const footer = app.footer;
    const contacts = footer.show ? (footer.contacts || []).filter((contact) => isSafeHref(contact.href)) : [];
    const name = app.owner.name || app.siteName;
    const choices = colorChoices(app.colors, { legend: "Print colours" });
    clear(
      dom.colophon,
      el("div", { className: "iv-colophon-grid" }, [
        el("div", {}, [
          el("h2", { className: "iv-section-label", text: "Colophon" }),
          footer.show && footer.tagline ? el("p", { text: footer.tagline }) : null,
          footer.show && footer.note ? el("p", { className: "iv-muted", text: footer.note }) : null,
          el("p", { className: "iv-muted", text: `© ${new Date().getFullYear()} ${name}` }),
        ]),
        contacts.length
          ? el("nav", { className: "iv-contacts", attrs: { "aria-label": "Contact" } }, [
              el("h2", { className: "iv-section-label", text: "Write in" }),
              el(
                "ul",
                {},
                contacts.map((contact) =>
                  el("li", {}, [
                    el("a", {
                      href: contact.href,
                      text: contact.label || contact.href,
                      attrs:
                        contact.kind === "url" ||
                        /^https?:/i.test(String(contact.href))
                          ? { target: "_blank", rel: "noopener noreferrer" }
                          : {},
                    }),
                  ])
                )
              ),
            ])
          : null,
        choices
          ? el("div", { className: "iv-colors" }, [
              // The fieldset's own legend names it for screen readers.
              el("p", { className: "iv-section-label", text: "Print colours", attrs: { "aria-hidden": "true" } }),
              choices,
            ])
          : null,
      ])
    );
  }

  /** An invitation link the page was opened with: said once, then gone. */
  function showInvitation(outcome) {
    if (!outcome) return;
    if (outcome.ok) {
      const names = (outcome.opened_names || []).join(" and ");
      dom.thread.append(
        editorsNote(
          names
            ? `Your invitation opened ${names}. ${app.copy("unlock_message")}`
            : `Invitation accepted${outcome.label ? `: ${outcome.label}` : ""}.`
        )
      );
      announce(names ? `${names} opened.` : "Invitation accepted.");
    } else {
      dom.thread.append(note(outcome.message, "error"));
    }
  }

  /* ------------------------------------------------------------ start -- */

  dom.form.addEventListener("submit", (event) => {
    event.preventDefault();
    ask(dom.input.value);
  });
  dom.input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      dom.form.requestSubmit();
    }
  });
  dom.input.addEventListener("input", autosize);
  dom.startOver.addEventListener("click", startOver);

  renderCover();
  renderWelcome();
  renderColophon();
  updateStartOver();
  showInvitation(app.invitation);
}

/* ------------------------------------------------------------- frame -- */

/** An answer as plain words for screen readers: no markdown markers. */
function plain(text) {
  return String(text ?? "")
    .replace(/\*\*/g, "")
    .replace(/^\s*#{1,6}\s+/gm, "")
    .replace(/^\s*(?:[-*•]|\d+[.)])\s+/gm, "");
}

function smooth() {
  return prefersReducedMotion() ? "auto" : "smooth";
}

/** The owner's accent tints the rules and marks (decoration, not text). */
function applyAccent(page) {
  const accent = document.documentElement.dataset.accent;
  if (accent && /^#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.test(accent)) {
    // On the root too: the page's ambient background reads it there.
    document.documentElement.style.setProperty("--iv-flair", accent);
    page.style.setProperty("--iv-flair", accent);
  }
}

/** The running head appears once the cover scrolls away; it shows progress. */
function watchScroll(dom) {
  if ("IntersectionObserver" in window) {
    new IntersectionObserver(
      ([entry]) => dom.runhead.classList.toggle("is-shown", !entry.isIntersecting),
      { rootMargin: "-48px 0px 0px 0px" }
    ).observe(dom.cover);
  }
  let queued = false;
  const update = () => {
    queued = false;
    const doc = document.documentElement;
    const range = doc.scrollHeight - window.innerHeight;
    const progress = range > 0 ? Math.min(1, Math.max(0, window.scrollY / range)) : 0;
    dom.page.style.setProperty("--iv-progress", progress.toFixed(4));
  };
  const queue = () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(update);
  };
  window.addEventListener("scroll", queue, { passive: true });
  window.addEventListener("resize", queue, { passive: true });
  update();
}

function buildPage() {
  const nameplate = el("p", { className: "iv-nameplate" });
  const headline = el("h1", { className: "iv-headline" });
  const standfirst = el("p", { className: "iv-standfirst" });
  const cover = el("header", { className: "iv-cover" }, [
    el("div", { className: "iv-cover-art", attrs: { "aria-hidden": "true" } }, [
      el("span", { text: "Q&A" }),
    ]),
    el("p", { className: "iv-folio" }, [
      el("span", { text: issueDate() }),
      el("span", { className: "iv-folio-mid", text: "The interview issue" }),
      el("span", { text: "Questions by you" }),
    ]),
    nameplate,
    el("div", { className: "iv-rule", attrs: { "aria-hidden": "true" } }),
    headline,
    standfirst,
  ]);

  const runName = el("span", { className: "iv-run-name" });
  const runTitle = el("span", { className: "iv-run-title" });
  const runhead = el("div", { className: "iv-runhead", attrs: { "aria-hidden": "true" } }, [
    el("div", { className: "iv-runhead-inner" }, [runName, runTitle]),
    el("div", { className: "iv-progress" }, [el("span", { className: "iv-progress-bar" })]),
  ]);

  const welcome = el("section", { className: "iv-welcome", attrs: { "aria-label": "Welcome" } });
  const archive = el("section", {
    className: "iv-archive",
    hidden: true,
    attrs: { "aria-label": "Earlier conversation" },
  });
  const thread = el("div", { className: "iv-thread" });

  const input = el("textarea", {
    id: "ask",
    rows: 1,
    className: "iv-input",
    attrs: { maxlength: "2000", autocomplete: "off", enterkeyhint: "send" },
  });
  const send = el("button", { type: "submit", className: "iv-send", text: "Ask" });
  const form = el("form", { className: "iv-form" }, [
    el("label", { className: "iv-form-label", attrs: { for: "ask" }, text: "Your question" }),
    el("div", { className: "iv-form-row" }, [input, send]),
  ]);
  const privacy = el("p", { className: "iv-privacy" });
  const startOver = el("button", { type: "button", className: "iv-link-btn iv-start-over", text: "Start over", hidden: true });

  const colophon = el("footer", { className: "iv-colophon" });

  const page = el("div", { className: "iv" }, [
    runhead,
    cover,
    el("main", { className: "iv-main" }, [
      el("div", { className: "iv-article" }, [welcome, archive, thread]),
      el("div", { className: "iv-composer" }, [
        form,
        el("div", { className: "iv-composer-meta" }, [privacy, startOver]),
      ]),
    ]),
    colophon,
  ]);
  return {
    page, cover, nameplate, headline, standfirst, runhead, runName, runTitle,
    welcome, archive, thread, form, input, send, privacy, startOver, colophon,
  };
}
