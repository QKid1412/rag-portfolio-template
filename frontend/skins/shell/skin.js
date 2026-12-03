/**
 * Shell: the portfolio as a terminal.
 *
 * Type a question and press Enter, or a command: `help`, `levels`,
 * `unlock`, `cite 1`, `contact`, `theme`. Challenges run inline as a
 * prompt. A different interface over the same `app` as every other skin —
 * see skins-guide.md for the contract.
 */

import { announce, el, isSafeHref, prefersReducedMotion } from "/static/js/core/kit.js";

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
  applyAccent(app.branding.accent);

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
    line([text(promptLabel.textContent, "sh-prompt"), text(` ${value}`)], "sh-echo");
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

  /** Print text a few characters at a time, unless motion is reduced. */
  function typeOut(value, className = "sh-answer") {
    const node = line([], className);
    if (prefersReducedMotion() || value.length > 1600) {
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
        }, 90);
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
      printSources(reply.sources ?? []);
    });
  }

  /* --------------------------------------------------------- commands -- */

  const COMMANDS = {
    help: {
      about: "list commands",
      run() {
        const rows = [
          ["<question>", "ask anything about me"],
          ["whoami", "who this portfolio belongs to"],
          ...(app.showProgression
            ? [
                ["levels", "what's open and what's locked"],
                ["unlock [n]", "answer the questions that open the next level"],
              ]
            : []),
          ...(app.showSources ? [["cite <n>", "show the passage behind source n"]] : []),
          ["contact", "ways to reach me"],
          ["theme [name]", "list or switch themes"],
          ["clear", "clear the screen"],
          ["reset", "forget this conversation (keeps unlocked levels)"],
        ];
        for (const [name, about] of rows) {
          line([text(name.padEnd(14), "sh-accent"), text(about, "sh-dim")]);
        }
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
    levels: {
      run() {
        if (!app.showProgression) {
          line([text("Everything is open here. Just ask.", "sh-dim")]);
          return;
        }
        app.levels.forEach((level, index) => {
          const n = String(index + 1).padStart(2, "0");
          const progress = level.challenge_count
            ? ` ${level.solved_count}/${level.challenge_count} answered`
            : "";
          line([
            text(`[${n}] `, "sh-dim"),
            text(level.unlocked ? "open   " : "locked ", level.unlocked ? "sh-ok" : "sh-warn"),
            text(level.name, "sh-strong"),
            text(level.unlocked ? progress : `  ${level.requirement || ""}`, "sh-dim"),
          ]);
        });
        line([
          text(`${app.state.unlocked_count}/${app.state.total_levels} open. `, "sh-dim"),
          command("unlock"),
        ]);
      },
    },
    unlock: {
      args: true,
      run(arg) {
        if (!app.showProgression) {
          line([text("Nothing is locked here.", "sh-dim")]);
          return;
        }
        let level;
        if (arg) {
          level = app.levels[Number(arg) - 1];
          if (!level) return line([text(`No level ${arg}. Try \`levels\`.`, "sh-warn")]);
        } else {
          level = app.levels.find((item) => app.nextChallenge(item.id));
        }
        if (!level?.unlocked) {
          line([text("That level is still locked. ", "sh-warn"), text(level?.requirement || "")]);
          return;
        }
        if (!app.nextChallenge(level.id)) {
          line([text(`Nothing left to answer in ${level.name}.`, "sh-dim")]);
          return;
        }
        startChallenge(level);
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
    theme: {
      args: true,
      run(arg) {
        const skins = app.skins;
        if (!arg) {
          for (const skin of skins.list) {
            line([
              text(skin.id === skins.current ? "* " : "  ", "sh-accent"),
              skins.canSwitch && skin.id !== skins.current ? command(skin.id, `theme ${skin.id}`) : text(skin.id, "sh-strong"),
              text(`  ${skin.description}`, "sh-dim"),
            ]);
          }
          if (!skins.canSwitch) line([text("The owner has fixed the theme.", "sh-dim")]);
          return;
        }
        if (!skins.canSwitch) return line([text("The owner has fixed the theme.", "sh-warn")]);
        if (!skins.list.some((skin) => skin.id === arg)) {
          return line([text(`No theme called ${arg}. Try \`theme\`.`, "sh-warn")]);
        }
        line([text(`Switching to ${arg}…`, "sh-dim")]);
        skins.choose(arg);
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
        line([text("Conversation forgotten. Unlocked levels are kept.", "sh-dim")]);
        welcome();
      },
    },
  };
  COMMANDS.ls = COMMANDS.levels;
  COMMANDS["?"] = COMMANDS.help;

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
      const expected = item.type === "yes_no" ? "y or n" : "the number of an option";
      return line([text(`Answer with ${expected}.`, "sh-warn")]);
    }

    const stop = spinner("checking");
    const result = await app.attempt(level.id, item.id, answer).finally(stop);
    line([text(result.feedback || (result.correct ? "Correct." : "Not quite."), result.correct ? "sh-ok" : "sh-warn")]);
    announce(result.feedback || "");
    if (!result.correct) return;

    if (result.newly_unlocked_names.length) {
      const names = result.newly_unlocked_names.join(" and ");
      line([text(`*** ACCESS GRANTED: ${names} ***`, "sh-grant")]);
      line([text(app.copy("unlock_message"), "sh-dim")]);
      announce(`${names} unlocked.`);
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
    const stop = spinner("searching the portfolio");
    try {
      const reply = await app.ask(question);
      stop();
      await printReply(reply);
      announce(reply.answer.slice(0, 300));
      if (reply.offer) {
        const target = reply.offer.lockedName ? `"${reply.offer.lockedName}"` : "it";
        line([
          text(`That's locked. Answer a question from ${reply.offer.level.name} to open ${target}: `, "sh-dim"),
          command("unlock", `unlock ${app.levels.indexOf(app.level(reply.offer.level.id)) + 1}`),
        ]);
      } else if (reply.nudge) {
        line([text("Ready to go deeper? ", "sh-dim"), command("unlock")]);
      }
    } catch (error) {
      stop();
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
        if (parsed?.question) await ask(parsed.question);
        else if (parsed) await parsed.entry.run(parsed.arg);
        else await ask(value);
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
      parts.push(text(`levels ${app.state.unlocked_count}/${app.state.total_levels}`, "sh-dim"));
    }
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
    suggestions = branding.suggested_questions ?? [];
    if (suggestions.length) {
      line([text("Try one (type its number):", "sh-dim")]);
      suggestions.forEach((question, index) => {
        line([command(`  ${index + 1}`, String(index + 1)), text(` ${question}`)]);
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
    line([text("── restored session ── type ", "sh-dim"), command("reset"), text(" to start over", "sh-dim")]);
    for (const message of history) {
      if (message.role === "user") echo(message.content);
      else if (message.role === "assistant") {
        printReply({ answer: message.content, sources: message.sources, actions: message.actions }, { live: false });
      }
      else line([text(message.content, "sh-ok")]);
    }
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
  if (app.history.length) replay(app.history);
  focusInput();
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
