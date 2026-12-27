/**
 * Shell: the portfolio as a terminal.
 *
 * Type a question and press Enter, or a command: `help`, `ls`,
 * `explore`, `invite <code>`, `cite 1`, `contact`, `color`. Challenges run inline as a
 * prompt. A different interface over the same `app` as every other skin —
 * see skins-guide.md for the contract.
 */

import { announce, draftAnswer, el, isSafeHref, prefersReducedMotion, relatedQuestions, wantButton } from "/static/js/core/kit.js";

const SPINNER = ["|", "/", "-", "\\"];

export function mount(root, app) {
  /* ------------------------------------------------------------ frame -- */

  const status = el("div", { className: "sh-status" });
  const screen = el("div", {
    className: "sh-screen",
    attrs: { "aria-label": "Terminal output", tabindex: "-1" },
  });
  const promptLabel = el("span", { className: "sh-prompt", attrs: { "aria-hidden": "true" } });
  const input = el("input", {
    id: "ask",
    type: "text",
    className: "sh-input",
    attrs: {
      autocomplete: "off",
      autocapitalize: "off",
      spellcheck: "false",
      maxlength: "2000",
      "aria-label": "Question or command",
    },
  });
  const form = el("form", { className: "sh-line sh-input-line" }, [promptLabel, input]);
  const footer = el("footer", { className: "sh-footer" });

  const shell = el("div", { className: "sh" }, [
    status,
    el("main", { className: "sh-main" }, [screen, form]),
    footer,
  ]);
  root.replaceChildren(shell);
  applyAccent(document.documentElement.dataset.accent);

  /* ------------------------------------------------------------ state -- */

  const user = slug(app.owner.name || app.siteName) || "portfolio";
  const recall = []; // this session's typed lines, for ArrowUp / ArrowDown
  let recallAt = 0;
  let busy = false;
  let lastSources = [];
  let suggestions = [];
  let challenge = null; // { level, item } while answering one
  let skipTyping = null;

  /* ----------------------------------------------------------- output -- */

  function line(parts = [], className = "") {
    const node = el("div", { className: `sh-line ${className}`.trim() }, parts);
    screen.append(node);
    screen.scrollTop = screen.scrollHeight;
    return node;
  }

  const text = (value, className = "") => el("span", { className, text: value });
  const blank = () => line([text(" ")]);

  function echo(value) {
    return line([text(promptLabel.textContent, "sh-prompt"), text(` ${value}`)], "sh-echo");
  }

  /** A clickable token that runs a command, so mouse and touch work too. */
  function command(label, run = label) {
    return el("button", {
      type: "button",
      className: "sh-cmd",
      text: label,
      on: { click: () => submit(run) },
    });
  }

  /** Print an answer; typed out a few characters at a time only when the
   *  owner chose Standard motion and the visitor hasn't asked for less. */
  function typeOut(value, className = "sh-answer") {
    const node = line([], className);
    const typing = document.documentElement.dataset.motion === "standard" && !prefersReducedMotion();
    if (!typing || value.length > 1600) {
      node.textContent = value;
      return Promise.resolve();
    }
    return new Promise((resolve) => {
      let shown = 0;
      const step = Math.max(2, Math.ceil(value.length / 70)); // ~1s whatever the length
      const finish = () => {
        node.textContent = value;
        skipTyping = null;
        screen.scrollTop = screen.scrollHeight;
        resolve();
      };
      skipTyping = finish;
      const tick = () => {
        if (!skipTyping) return;
        shown += step;
        if (shown >= value.length) return finish();
        node.textContent = value.slice(0, shown);
        screen.scrollTop = screen.scrollHeight;
        requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });
  }

  function spinner(label) {
    const glyph = text(SPINNER[0], "sh-accent");
    const node = line([glyph, text(` ${label}`, "sh-dim")]);
    let frame = 0;
    const timer = prefersReducedMotion()
      ? null
      : setInterval(() => {
          frame = (frame + 1) % SPINNER.length;
          glyph.textContent = SPINNER[frame];
        }, 120);
    return () => {
      clearInterval(timer);
      node.remove();
    };
  }

  function printSources(sources) {
    lastSources = sources;
    if (!sources.length) return;
    line([
      text("sources ", "sh-dim"),
      ...sources.flatMap((source, index) => [
        command(`[${index + 1}] ${source.filename}`, `cite ${index + 1}`),
        text(" "),
      ]),
    ]);
  }

  function printActions(actions) {
    for (const action of actions) {
      if (!isSafeHref(action.url)) continue;
      line([
        text("→ ", "sh-accent"),
        el("a", {
          href: action.url,
          text: action.label,
          attrs: { target: "_blank", rel: "noopener noreferrer" },
        }),
      ]);
    }
  }

  function printReply(reply, { live = true } = {}) {
    const done = live ? typeOut(reply.answer) : (line([], "sh-answer").textContent = reply.answer);
    return Promise.resolve(done).then(() => {
      printActions(reply.actions ?? []);
      const want = wantButton(reply.want, { className: "sh-cmd" });
      if (want) line([text("→ ", "sh-accent"), want], "sh-want");
      printSources(reply.sources ?? []);
      if (reply.notice) line([text(`note: ${reply.notice}`, "sh-warn")]);
      const related = relatedQuestions(reply.related, { onPick: submit, className: "sh-cmd" });
      if (related) line([related]);
    });
  }

  /* --------------------------------------------------------- commands -- */

  const COMMANDS = {
    help: {
      about: "list commands",
      run() {
        const rows = [
          ["<question>", "ask anything, in plain words"],
          ["whoami", "who this portfolio belongs to"],
          ...(app.intro ? [["tldr", "about me in 30 seconds"]] : []),
          ...(app.showProgression
            ? [
                ["ls", "the portfolio, and what else there is"],
                ...(app.exploreTiers.length && app.state.levels_enabled
                  ? [["explore [n]", "answer the questions that open an optional area"]]
                  : []),
              ]
            : []),
          ["invite <code>", "use an invitation code"],
          ...(app.showSources ? [["cite <n>", "show the passage behind source n"]] : []),
          ["contact", "ways to reach me"],
          ...(app.colors.canChange ? [["color [name]", "list or change the colours"]] : []),
          ...(app.earlier.length ? [["history", "show your earlier conversation"]] : []),
          ["clear", "clear the screen"],
          ["reset", "forget this conversation (keeps what you opened)"],
        ];
        for (const [name, about] of rows) {
          // Commands that need nothing more run on click; the rest are shown.
          const runnable = /^[a-z?]+$/.test(name) ? command(name) : text(name, "sh-accent");
          line([runnable, text(about, "sh-dim")], "sh-row");
        }
        blank();
        line([text("keys", "sh-dim"), text("↑ ↓ earlier lines · Tab completes · Ctrl+L clears · Esc leaves a question", "sh-dim")], "sh-row");
      },
    },
    whoami: {
      run() {
        const { owner } = app;
        line([text(owner.name || app.siteName, "sh-strong")]);
        if (owner.headline) line([text(owner.headline)]);
        if (owner.bio) line([text(owner.bio, "sh-dim")]);
        if (!owner.name && !owner.headline && !owner.bio) {
          line([text("No profile yet. Ask a question instead.", "sh-dim")]);
        }
      },
    },
    tldr: {
      run() {
        const { intro } = app;
        if (!intro) return line([text("Nothing here. Ask a question instead.", "sh-dim")]);
        line([text(intro.title, "sh-strong")]);
        for (const item of intro.items) {
          line([item.label ? text(`${item.label}: `, "sh-accent") : null, text(item.text)].filter(Boolean));
        }
        announce(intro.items.map((item) => `${item.label} ${item.text}`).join(" "));
        return COMMANDS.contact.run();
      },
    },
    levels: {
      run() {
        if (!app.showProgression) {
          line([text("Everything is open here. Just ask.", "sh-dim")]);
          return;
        }
        const row = (level) => {
          const n = String(app.levels.indexOf(level) + 1).padStart(2, "0");
          const state = level.unlocked ? (level.invited ? "invited" : "open") : "closed";
          const detail = level.unlocked
            ? level.document_count
              ? `  ${level.document_count} ${level.document_count === 1 ? "document" : "documents"}`
              : ""
            : `  ${level.requirement}`;
          line([
            text(`${n} ${state}`, level.unlocked ? "sh-ok" : "sh-dim"),
            el("span", {}, [
              text(level.name, level.unlocked ? "sh-strong" : ""),
              text(detail, "sh-dim"),
            ]),
          ], "sh-row sh-row-level");
        };
        line([text("portfolio", "sh-dim")]);
        app.portfolioTiers.forEach(row);
        if (app.state.levels_enabled && app.exploreTiers.length) {
          line([text("explore more · optional", "sh-dim")]);
          app.exploreTiers.forEach(row);
        }
        if (app.invitedTiers.length) {
          line([text("invited", "sh-dim")]);
          app.invitedTiers.forEach(row);
        }
        if (app.levels.some((item) => app.nextChallenge(item.id))) {
          line([text("open one: ", "sh-dim"), command("explore")]);
        }
      },
    },
    explore: {
      args: true,
      run(arg) {
        if (!app.state.levels_enabled || !app.exploreTiers.length) {
          line([text("There's nothing optional to explore here.", "sh-dim")]);
          return;
        }
        let level;
        if (arg) {
          level = app.levels[Number(arg) - 1];
          if (!level) return line([text(`No item ${arg}. Try \`ls\`.`, "sh-warn")]);
        } else {
          level = app.exploreTiers.find((item) => app.nextChallenge(item.id));
          if (!level) return line([text("Everything optional is already open.", "sh-dim")]);
        }
        if (level.unlocked) {
          line([text(`${level.name} is already open. Ask about it.`, "sh-dim")]);
          return;
        }
        if (level.access !== "challenge" || !app.nextChallenge(level.id)) {
          line([text(`${level.name} isn't opened by questions.`, "sh-dim")]);
          return;
        }
        line([text(`${level.name} is optional. ${level.requirement}.`, "sh-dim")]);
        startChallenge(level);
      },
    },
    invite: {
      args: true,
      async run(arg) {
        if (!arg) {
          line([text("usage: invite <code>", "sh-warn")]);
          return;
        }
        const stop = spinner("checking the code");
        try {
          const result = await app.redeem(arg).finally(stop);
          showInvitation({ ok: true, ...result });
        } catch (error) {
          showInvitation({ ok: false, message: error.message });
        }
      },
    },
    cite: {
      args: true,
      run(arg) {
        const source = lastSources[Number(arg) - 1];
        if (!source) return line([text("No such source. Ask something first.", "sh-warn")]);
        line([text(`── ${source.filename}${source.level_name ? ` · ${source.level_name}` : ""}`, "sh-dim")]);
        line([text(source.snippet || "(no excerpt)")], "sh-quote");
      },
    },
    contact: {
      run() {
        const contacts = app.footer.contacts ?? [];
        if (!contacts.length) return line([text("No contact details listed.", "sh-dim")]);
        for (const contact of contacts) {
          if (!isSafeHref(contact.href)) continue;
          line([
            text(`${contact.label.padEnd(12)} `, "sh-dim"),
            el("a", {
              href: contact.href,
              text: contact.href.replace(/^mailto:/, ""),
              attrs: contact.kind === "url" ? { target: "_blank", rel: "noopener noreferrer" } : {},
            }),
          ]);
        }
      },
    },
    color: {
      args: true,
      run(arg) {
        const colors = app.colors;
        if (!colors.canChange) return line([text("The owner has fixed the colours.", "sh-dim")]);
        if (!arg) {
          for (const color of colors.list) {
            const active = color.id === document.documentElement.dataset.theme;
            line([
              text(active ? "* " : "  ", "sh-accent"),
              active ? text(color.id, "sh-strong") : command(color.id, `color ${color.id}`),
              text(`  ${color.name}`, "sh-dim"),
            ]);
          }
          return;
        }
        if (!colors.list.some((color) => color.id === arg)) {
          return line([text(`No colours called ${arg}. Try \`color\`.`, "sh-warn")]);
        }
        colors.choose(arg);
        line([text(`Colours: ${arg}.`, "sh-ok")]);
      },
    },
    history: {
      about: "show your earlier conversation",
      run() {
        const earlier = app.earlier;
        if (!earlier.length) return line([text("No earlier conversation.", "sh-dim")]);
        replay(app.revealEarlier());
      },
    },
    clear: {
      run() {
        screen.replaceChildren();
      },
    },
    reset: {
      run() {
        app.clearHistory();
        screen.replaceChildren();
        line([text("Conversation forgotten. What you opened stays open.", "sh-dim")]);
        welcome();
      },
    },
  };
  COMMANDS.ls = COMMANDS.levels;
  COMMANDS.unlock = COMMANDS.explore;
  COMMANDS["?"] = COMMANDS.help;

  /**
   * A one-word line that is nearly a command ("levles") is a typo, not a
   * question: say so instead of searching the portfolio for it.
   */
  function nearCommand(value) {
    const word = value.trim().toLowerCase();
    if (!/^[a-z]{3,12}$/.test(word) || COMMANDS[word]) return null;
    const limit = word.length >= 6 ? 2 : 1;
    return Object.keys(COMMANDS).find((name) => name.length > 2 && distance(word, name) <= limit) || null;
  }

  /** A command, or null when the line is a question. */
  function parse(value) {
    const [word, ...rest] = value.trim().split(/\s+/);
    const name = word.toLowerCase();
    const arg = rest.join(" ");
    if (name === "ask" && arg) return { question: arg };
    const entry = COMMANDS[name];
    if (!entry) return null;
    if (!arg) return { entry, arg: "" };
    // "help me with x" is a question, not `help`.
    return entry.args && rest.length === 1 ? { entry, arg: rest[0].toLowerCase() } : null;
  }

  /* ------------------------------------------------------- challenges -- */

  function startChallenge(level) {
    const item = app.nextChallenge(level.id);
    challenge = { level, item };
    setPrompt();
    line([text(`── ${level.name}: ${app.copy("challenge_prompt")}`, "sh-accent")]);
    line([text(item.prompt, "sh-strong")]);
    if (item.type === "yes_no") line([text("(y/n)", "sh-dim")]);
    if (item.type === "multiple_choice") {
      item.options.forEach((option, index) => {
        line([command(`${index + 1})`, String(index + 1)), text(` ${option.text}`)]);
      });
    }
    line([
      text("Type your answer. ", "sh-dim"),
      ...(item.has_hint ? [command("hint"), text(" ")] : []),
      command("cancel"),
    ]);
  }

  function endChallenge() {
    challenge = null;
    setPrompt();
  }

  /** Turn what was typed into what the server expects for this question type. */
  function normalise(item, value) {
    const answer = value.trim();
    if (item.type === "yes_no") {
      if (/^(y|yes)$/i.test(answer)) return "yes";
      if (/^(n|no)$/i.test(answer)) return "no";
      return null;
    }
    if (item.type === "multiple_choice") {
      const byNumber = item.options[Number(answer) - 1];
      const byId = item.options.find((o) => o.id.toLowerCase() === answer.toLowerCase());
      const byText = item.options.find((o) => o.text.toLowerCase() === answer.toLowerCase());
      return (byNumber || byId || byText)?.id ?? null;
    }
    return answer || null;
  }

  async function answerChallenge(value) {
    const { level, item } = challenge;
    const word = value.trim().toLowerCase();
    if (word === "cancel" || word === "exit") {
      line([text("Left the challenge.", "sh-dim")]);
      return endChallenge();
    }
    if (word === "hint" && item.has_hint) {
      const { hint } = await app.hint(level.id, item.id);
      return line([text(`hint: ${hint}`, "sh-dim")]);
    }
    const answer = normalise(item, value);
    if (!answer) {
      const expected = {
        yes_no: "Answer with y or n.",
        multiple_choice: `Answer with an option's number, 1 to ${item.options.length}.`,
        number: "Answer with a number.",
      }[item.type] || "Type an answer, or cancel.";
      return line([text(expected, "sh-warn")]);
    }

    const stop = spinner("checking");
    const result = await app.attempt(level.id, item.id, answer).finally(stop);
    line([text(result.feedback || (result.correct ? "Correct." : "Not quite."), result.correct ? "sh-ok" : "sh-warn")]);
    announce(result.feedback || "");
    if (!result.correct) return;

    if (result.newly_unlocked_names.length) {
      const names = result.newly_unlocked_names.join(" and ");
      line([text(" opened ", "sh-grant"), text(` ${names}`, "sh-strong")], "sh-unlock");
      line([text(app.copy("unlock_message"), "sh-dim")]);
      line([text("See what's open: ", "sh-dim"), command("ls")]);
      announce(`${names} opened.`);
      return endChallenge();
    }
    const refreshed = app.level(level.id);
    if (refreshed && app.nextChallenge(level.id)) {
      startChallenge(refreshed);
    } else {
      endChallenge();
    }
  }

  /* ------------------------------------------------------------ input -- */

  async function ask(question) {
    const asked = screen.lastElementChild; // the echoed question
    let typed = false; // shown while it was written, so not typed out again
    const draft = draftAnswer(spinner("searching the portfolio"), () => {
      typed = true;
      const node = line([], "sh-answer");
      return { node, text: node };
    });
    try {
      const reply = await app.ask(question, {
        onText(answer) {
          draft.show(answer);
          screen.scrollTop = screen.scrollHeight;
        },
      });
      draft.end();
      await printReply(reply, { live: !typed });
      announce(`${reply.answer.slice(0, 300)} ${reply.notice}`.trim());
      if (reply.offer) {
        const { level } = reply.offer;
        line([
          text(`"${level.name}" is optional. ${level.requirement} to open it: `, "sh-dim"),
          command("explore", `explore ${app.levels.indexOf(level) + 1}`),
        ]);
      } else if (reply.nudge) {
        line([
          text(`There's more if you're curious: "${reply.nudge.name}". `, "sh-dim"),
          command("explore", `explore ${app.levels.indexOf(reply.nudge) + 1}`),
        ]);
      }
      // A long answer ends below the fold: show it from its question instead.
      if (asked) screen.scrollTop = Math.min(screen.scrollTop, Math.max(0, asked.offsetTop - 12));
    } catch (error) {
      draft.end();
      line([text(`error: ${error.message}`, "sh-warn")]);
      announce(error.message);
    }
  }

  async function submit(raw) {
    const value = String(raw ?? "").trim();
    if (!value || busy) return;
    if (skipTyping) skipTyping();
    recall.push(value);
    recallAt = recall.length;
    input.value = "";
    echo(value);

    busy = true;
    try {
      if (challenge) {
        await answerChallenge(value);
      } else if (/^\d+$/.test(value) && suggestions[Number(value) - 1]) {
        await ask(suggestions[Number(value) - 1]);
      } else {
        const parsed = parse(value);
        const typo = parsed ? null : nearCommand(value);
        if (parsed?.question) await ask(parsed.question);
        else if (parsed) await parsed.entry.run(parsed.arg);
        else if (typo) {
          line([text(`${value}: not a command.`, "sh-warn")]);
          line([text("Did you mean ", "sh-dim"), command(typo), text("? Or ask it: ", "sh-dim"), command(`ask ${value}`)]);
        } else await ask(value);
      }
    } catch (error) {
      line([text(`error: ${error.message}`, "sh-warn")]);
    } finally {
      busy = false;
      if (!input.matches(":focus")) focusInput();
    }
  }

  function setPrompt() {
    promptLabel.textContent = challenge ? "answer>" : `guest@${user}:~$`;
  }

  function focusInput() {
    // Don't raise a phone's keyboard over the screen before anything is read.
    if (window.matchMedia("(pointer: fine)").matches) input.focus();
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    submit(input.value);
  });

  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowUp" && recall.length) {
      event.preventDefault();
      recallAt = Math.max(0, recallAt - 1);
      input.value = recall[recallAt];
    } else if (event.key === "ArrowDown" && recall.length) {
      event.preventDefault();
      recallAt = Math.min(recall.length, recallAt + 1);
      input.value = recall[recallAt] ?? "";
    } else if (event.key === "Tab" && input.value && !input.value.includes(" ")) {
      const match = Object.keys(COMMANDS).find((name) => name.startsWith(input.value.toLowerCase()));
      if (match) {
        event.preventDefault();
        input.value = `${match} `;
      }
    } else if (event.key === "l" && event.ctrlKey) {
      event.preventDefault();
      screen.replaceChildren();
    } else if (event.key === "Escape" && challenge) {
      submit("cancel");
    } else if (skipTyping) {
      skipTyping();
    }
  });

  // Clicking the screen is "I want to type", unless it was a link, a
  // button, or a text selection.
  shell.addEventListener("click", (event) => {
    if (event.target.closest("a, button, input")) return;
    if (window.getSelection()?.toString()) return;
    if (skipTyping) skipTyping();
    input.focus();
  });

  /* ------------------------------------------------------------ frame -- */

  function renderStatus() {
    const parts = [text(`● ${app.siteName}`, "sh-strong")];
    if (app.showProgression && app.state) {
      parts.push(
        el("button", {
          type: "button",
          className: "sh-cmd",
          attrs: { "aria-label": "Show what's here" },
          on: { click: () => submit("ls") },
        }, [text("ls")])
      );
    }
    if (app.colors.canChange && app.state) parts.push(command("color"));
    parts.push(command("help"));
    status.replaceChildren(...parts);
  }

  function renderFooter() {
    const { show, contacts = [], note } = app.footer;
    footer.hidden = !show;
    if (!show) return;
    const year = new Date().getFullYear();
    footer.replaceChildren(
      ...contacts
        .filter((contact) => isSafeHref(contact.href))
        .map((contact) =>
          el("a", {
            href: contact.href,
            text: contact.label,
            attrs: contact.kind === "url" ? { target: "_blank", rel: "noopener noreferrer" } : {},
          })
        ),
      text(note || `© ${year} ${app.owner.name || app.siteName}`, "sh-dim")
    );
  }

  function welcome() {
    const { branding, owner } = app;
    line([text(app.siteName, "sh-title")]);
    const sub = owner.headline || branding.tagline;
    if (sub) line([text(sub, "sh-dim")]);
    blank();
    line([text(app.copy("welcome_message"))]);
    if (branding.intro) line([text(branding.intro, "sh-dim")]);
    blank();
    if (app.intro) {
      line([text("In a hurry? ", "sh-dim"), command("tldr"), text(` ${app.intro.title}`, "sh-dim")]);
      blank();
    }
    suggestions = branding.suggested_questions ?? [];
    if (suggestions.length) {
      line([text("Pick one, or type its number:", "sh-dim")]);
      suggestions.forEach((question, index) => {
        screen.append(
          el("button", { type: "button", className: "sh-pick", on: { click: () => submit(String(index + 1)) } }, [
            text(String(index + 1)),
            text(question),
          ])
        );
      });
      blank();
    }
    line([text("Type a question, or ", "sh-dim"), command("help"), text(" for commands.", "sh-dim")]);
    line([text(app.privacyNote, "sh-dim sh-small")]);
    if (app.isEmpty) {
      line([text("There's nothing here to ask about yet. If this is your portfolio, add documents from the admin console.", "sh-warn")]);
    }
  }

  function replay(history) {
    line([text("── earlier conversation ── type ", "sh-dim"), command("reset"), text(" to forget it", "sh-dim")]);
    for (const message of history) {
      if (message.role === "user") echo(message.content);
      else if (message.role === "assistant") {
        printReply({ answer: message.content, sources: message.sources, actions: message.actions }, { live: false });
      }
      else line([text(message.content, "sh-ok")]);
    }
    line([text("── end of earlier conversation ──", "sh-dim")]);
    blank();
  }

  /* ------------------------------------------------------------ start -- */

  setPrompt();
  if (!app.state) {
    line([text(`error: couldn't load the portfolio (${app.loadError?.message || "unknown"})`, "sh-warn")]);
    return;
  }
  renderStatus();
  renderFooter();
  app.on("state", renderStatus);
  welcome();
  // Each visit starts clean; the earlier conversation is one command away.
  const earlierAsked = app.earlier.filter((message) => message.role === "user").length;
  if (earlierAsked) {
    line([
      text(`You asked ${earlierAsked === 1 ? "1 question" : `${earlierAsked} questions`} last time. Type `, "sh-dim"),
      command("history"),
      text(" to see them.", "sh-dim"),
    ]);
  }
  showInvitation(app.invitation);
  focusInput();

  function showInvitation(outcome) {
    if (!outcome) return;
    if (!outcome.ok) {
      line([text(`invite: ${outcome.message}`, "sh-warn")]);
      announce(outcome.message);
      return;
    }
    const names = outcome.opened_names.join(" and ");
    line(
      [text(" invited ", "sh-grant"), text(` ${names || outcome.label}`, "sh-strong")],
      "sh-unlock"
    );
    if (names) line([text("See what's open: ", "sh-dim"), command("ls")]);
    announce(names ? `${names} opened.` : "Invitation accepted.");
  }
}

/** Edit distance, for "did you mean". Words here are a dozen letters at most. */
function distance(a, b) {
  const row = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i += 1) {
    let previous = row[0];
    row[0] = i;
    for (let j = 1; j <= b.length; j += 1) {
      const kept = row[j];
      row[j] = Math.min(row[j] + 1, row[j - 1] + 1, previous + (a[i - 1] === b[j - 1] ? 0 : 1));
      previous = kept;
    }
  }
  return row[b.length];
}

function slug(value) {
  return String(value).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 24);
}

/** The owner's accent colour, if they set one, replaces the phosphor green. */
function applyAccent(accent) {
  if (accent && /^#[0-9a-f]{3,8}$/i.test(accent)) {
    document.documentElement.style.setProperty("--sh-accent", accent);
  }
}
