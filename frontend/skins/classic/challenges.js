/**
 * Tier panel — what a visitor sees when they open a tier from the rail.
 *
 * Open tiers say so and send the visitor back to the conversation. A closed
 * optional tier shows its own questions: they are the way in, and answering
 * enough of them opens it. Expected answers never leave the server.
 *
 * Each question type gets an input suited to it, so a yes/no question is two
 * buttons rather than a text box someone has to guess the format of.
 */

import { el } from "/static/js/core/dom.js";
import { t } from "/static/js/core/i18n.js";
import { icon } from "/static/js/core/icons.js";

/**
 * Build the body of the tier sheet.
 * @param {object} copy - owner-configured wording; blank falls back to default.
 */
export function renderLevelPanel(level, { onAttempt, onHint, copy = {}, triesText = () => "" }) {
  const parts = [];

  if (level.subtitle) {
    parts.push(el("p", { className: "eyebrow", text: level.subtitle }));
  }
  if (level.description) {
    parts.push(el("p", { className: "muted", text: level.description }));
  }

  if (level.unlocked) {
    const how =
      level.access === "public"
        ? t("Open to everyone.")
        : level.invited || level.access === "invitation"
          ? t("Open to you through an invitation.")
          : t("You've opened this.");
    const until = level.open_until
      ? ` ${t("Open until {date}", { date: new Date(level.open_until * 1000).toLocaleDateString() })}`
      : "";
    parts.push(
      el("div", { className: "card" }, [
        el("p", { className: "small" }, [
          icon(level.access === "public" ? "fileText" : "checkCircle", { size: "sm" }),
          ` ${how}${until} ${t("Ask about it in the conversation.")}`,
        ]),
      ])
    );
    return el("div", { className: "challenge-panel" }, parts);
  }

  if (!level.challenges.length) {
    parts.push(renderLockedState(level, copy));
    return el("div", { className: "challenge-panel" }, parts);
  }

  const answered = level.challenges.filter((c) => c.solved).length;
  const needed = level.required_count || level.challenges.length;
  const tries = el("span");
  const showTries = (left) => {
    const text = left ? triesText({ ...level, tries_left: left }) : "";
    tries.textContent = text && ` · ${text}`;
  };
  showTries(level.tries_left);

  parts.push(
    el("div", {}, [
      el("p", { className: "eyebrow" }, [icon("lock", { size: "sm" }), ` ${t("Locked")}`]),
      el("p", { text: copy.challenge_prompt || t("Curious for more?") }),
      el("p", { className: "muted small" }, [
        [level.requirement, answered ? t("{count} of {needed} answered", { count: answered, needed }) : ""]
          .filter(Boolean)
          .join(" · "),
        tries,
      ]),
    ])
  );

  if (level.tries_left === 0) {
    parts.push(el("div", { className: "card" }, [el("p", { text: triesText(level) })]));
    return el("div", { className: "challenge-panel" }, parts);
  }

  parts.push(
    ...level.challenges.map((challenge) =>
      renderChallengeCard(level, challenge, {
        onHint,
        onAttempt: async (...attempt) => {
          const result = await onAttempt(...attempt);
          showTries(result.tries_left); // the reply says it too, but this line stays
          return result;
        },
      })
    )
  );

  return el("div", { className: "challenge-panel" }, parts);
}

/**
 * One question, offered inline in the conversation.
 *
 * Same card as the tier sheet uses, so answering here behaves identically
 * and opens the tier immediately. The point of putting it in the thread is
 * that exploring should read as something the conversation offers — not as
 * a quiz the visitor has to go and find.
 *
 * @returns {HTMLElement|null} null when the tier has nothing left to ask.
 */
export function renderInlineChallenge(level, { onAttempt, onHint, copy = {}, lockedName = "", next = null, triesText = () => "" }) {
  const challenge = (level.challenges || []).find((item) => !item.solved);
  if (!challenge) return null;
  const name = lockedName || level.name;
  if (level.tries_left === 0) {
    return el("div", { className: "inline-challenge" }, [
      el("p", { className: "eyebrow" }, [icon("lock", { size: "sm" }), ` ${name}`]),
      el("p", { className: "small", text: triesText(level) }),
    ]);
  }
  const remaining = Math.max(
    1,
    (level.required_count || 1) - level.challenges.filter((c) => c.solved).length
  );

  // "Here's the first": after a right answer that doesn't open the tier yet,
  // the next question follows here, so the visitor never has to go looking.
  const chain = async (lv, ch, answer) => {
    const result = await onAttempt(lv, ch, answer);
    const following = result.correct && !result.newly_unlocked_names?.length && next ? next(lv.id) : null;
    if (following) {
      setTimeout(() => {
        if (!box.isConnected) return;
        const card = renderChallengeCard(lv, following, { onAttempt: chain, onHint });
        box.append(card);
        card.scrollIntoView({ block: "nearest" });
      }, 900);
    }
    return result;
  };

  const box = el("div", { className: "inline-challenge" }, [
    el("p", { className: "eyebrow" }, [
      icon("unlock", { size: "sm" }),
      ` ${copy.challenge_prompt || t("Curious for more?")}`,
    ]),
    el("p", {
      className: "small muted",
      text:
        remaining > 1
          ? t("“{name}” is optional. Answer {count} questions to open it; here's the first.", { name, count: remaining })
          : t("“{name}” is optional. Answer this to open it.", { name }),
    }),
    renderChallengeCard(level, challenge, { onAttempt: chain, onHint }),
  ]);
  return box;
}

function renderLockedState(level, copy = {}) {
  return el("div", { className: "card" }, [
    el("p", { className: "eyebrow" }, [icon("lock", { size: "sm" }), ` ${t("Not open yet")}`]),
    el("p", { text: copy.locked_message || t("Answer its questions to open it.") }),
    level.requirement
      ? el("p", { className: "muted small", text: t("To open it: {requirement}.", { requirement: level.requirement }) })
      : null,
  ]);
}

/* ------------------------------------------------------------- inputs -- */

/**
 * The same question can be on screen twice (offered in the conversation and
 * open in the level sheet), so every rendering gets its own ids and radio
 * group name. Shared names would make the two copies one radio group.
 */
let serial = 0;

/**
 * Build the input for a question type, labelled by the question's prompt.
 * Returns { node, getValue, focus, setDisabled }.
 */
function buildInput(name, promptId, challenge) {
  if (challenge.type === "yes_no") {
    return buildChoice(name, promptId, [
      { id: "yes", text: t("Yes") },
      { id: "no", text: t("No") },
    ]);
  }

  if (challenge.type === "multiple_choice") {
    return buildChoice(name, promptId, challenge.options || []);
  }

  if (challenge.type === "number") {
    const input = el("input", {
      type: "text",
      inputMode: "decimal",
      id: name,
      attrs: { placeholder: t("A number"), autocomplete: "off", maxlength: "40", "aria-describedby": promptId },
    });
    return wrapText(input, name);
  }

  // A short answer is one line, so Enter checks it; a longer one may need several.
  const input =
    challenge.type === "free_text"
      ? el("textarea", {
          id: name,
          rows: 3,
          attrs: { placeholder: t("Your answer…"), maxlength: "2000", "aria-describedby": promptId },
        })
      : el("input", {
          type: "text",
          id: name,
          attrs: { placeholder: t("Your answer"), maxlength: "200", autocomplete: "off", "aria-describedby": promptId },
        });
  return wrapText(input, name);
}

function wrapText(input, name) {
  return {
    node: el("div", {}, [
      el("label", { className: "sr-only", attrs: { for: name } }, [t("Your answer")]),
      input,
    ]),
    getValue: () => input.value.trim(),
    focus: () => input.focus(),
    setDisabled: (value) => {
      input.disabled = value;
    },
  };
}

/** A radio group named by the question, so it is announced as one question. */
function buildChoice(name, promptId, options) {
  const inputs = [];

  const list = el(
    "div",
    { className: "choice-list", attrs: { role: "radiogroup", "aria-labelledby": promptId } },
    options.map((option, index) => {
      const id = `${name}-${option.id}`;
      const input = el("input", {
        type: "radio",
        id,
        name,
        value: option.id,
        className: "choice-input",
      });
      inputs.push(input);
      return el("label", { className: "choice", attrs: { for: id } }, [
        input,
        el("span", { className: "choice-marker", attrs: { "aria-hidden": "true" } }),
        el("span", { className: "choice-text", text: option.text }),
      ]);
    })
  );

  return {
    node: list,
    getValue: () => inputs.find((input) => input.checked)?.value || "",
    focus: () => inputs[0]?.focus(),
    setDisabled: (value) => inputs.forEach((input) => (input.disabled = value)),
  };
}

/* --------------------------------------------------------------- card -- */

function renderChallengeCard(level, challenge, { onAttempt, onHint }) {
  const name = `q-${level.id}-${challenge.id}-${++serial}`;
  const promptId = `${name}-prompt`;

  if (challenge.solved) {
    return el("div", { className: "challenge-card is-solved" }, [
      el("p", { className: "challenge-prompt", text: challenge.prompt }),
      el("p", { className: "challenge-solved-flag" }, [
        icon("checkCircle", { size: "sm", label: t("Answered") }),
        el("span", { text: t("Answered") }),
      ]),
    ]);
  }

  const input = buildInput(name, promptId, challenge);

  const feedback = el("p", {
    className: "challenge-feedback",
    attrs: { "aria-live": "polite" },
    hidden: true,
  });

  const submit = el("button", { type: "submit", className: "btn btn-primary btn-sm" }, [
    t("Check answer"),
  ]);

  const form = el(
    "form",
    {
      className: "challenge-form",
      on: {
        submit: async (event) => {
          event.preventDefault();
          const answer = input.getValue();
          if (!answer) {
            feedback.hidden = false;
            feedback.className = "challenge-feedback is-wrong";
            feedback.replaceChildren(
              icon("info", { size: "sm" }),
              el("span", { text: ` ${t("Choose or write an answer first.")}` })
            );
            input.focus();
            return;
          }

          submit.disabled = true;
          input.setDisabled(true);
          feedback.hidden = false;
          feedback.className = "challenge-feedback muted";
          feedback.replaceChildren(t("Checking your answer…"));

          try {
            const result = await onAttempt(level, challenge, answer);
            feedback.className = `challenge-feedback ${
              result.correct ? "is-correct" : "is-wrong"
            }`;
            feedback.replaceChildren(
              icon(result.correct ? "checkCircle" : "info", { size: "sm" }),
              el("span", { text: ` ${result.feedback}` })
            );
            // No tries left today: another answer wouldn't be looked at.
            if (!result.correct && result.tries_left !== 0) {
              submit.disabled = false;
              input.setDisabled(false);
              input.focus();
            }
          } catch (error) {
            feedback.className = "challenge-feedback is-wrong";
            feedback.replaceChildren(
              icon("alert", { size: "sm" }),
              el("span", { text: ` ${error.message}` })
            );
            submit.disabled = false;
            input.setDisabled(false);
          }
        },
      },
    },
    [
      input.node,
      el("div", { className: "challenge-actions" }, [
        submit,
        challenge.has_hint && onHint ? hintControl(level, challenge, onHint) : null,
      ]),
      feedback,
    ]
  );

  return el("div", { className: "challenge-card" }, [
    el("p", { className: "challenge-prompt", text: challenge.prompt, attrs: { id: promptId } }),
    form,
  ]);
}

/**
 * "Need a hint?" — progressive disclosure. The hint is fetched only when
 * asked for, so it never sits in the page waiting to be read out of the DOM.
 */
function hintControl(level, challenge, onHint) {
  const text = el("p", { className: "challenge-hint", hidden: true });

  const button = el(
    "button",
    {
      type: "button",
      className: "btn btn-ghost btn-sm hint-button",
      attrs: { "aria-expanded": "false" },
      on: {
        click: async () => {
          if (button.getAttribute("aria-expanded") === "true") {
            button.setAttribute("aria-expanded", "false");
            text.hidden = true;
            button.replaceChildren(icon("compass", { size: "sm" }), t("Need a hint?"));
            return;
          }

          button.disabled = true;
          try {
            const { hint } = await onHint(level, challenge);
            text.replaceChildren(
              icon("compass", { size: "sm" }),
              el("span", { text: ` ${hint}` })
            );
            text.hidden = false;
            button.setAttribute("aria-expanded", "true");
            button.replaceChildren(icon("compass", { size: "sm" }), t("Hide hint"));
          } catch (error) {
            text.replaceChildren(el("span", { text: error.message }));
            text.hidden = false;
          } finally {
            button.disabled = false;
          }
        },
      },
    },
    [icon("compass", { size: "sm" }), t("Need a hint?")]
  );

  return el("div", { className: "hint-wrap" }, [button, text]);
}
