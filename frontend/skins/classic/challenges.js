/**
 * Challenge panel — what a visitor sees when they open a level.
 *
 * Unlocked levels show their questions. Locked levels show what it takes to
 * open them and nothing else: the server never sends a locked level's prompts,
 * and expected answers never leave the server at all.
 *
 * Each question type gets an input suited to it, so a yes/no question is two
 * buttons rather than a text box someone has to guess the format of.
 */

import { el } from "/static/js/core/dom.js";
import { icon } from "/static/js/core/icons.js";

/**
 * Build the body of the level sheet.
 * @param {object} copy - owner-configured wording; blank falls back to default.
 */
export function renderLevelPanel(level, { onAttempt, onHint, copy = {} }) {
  const parts = [];

  if (level.subtitle) {
    parts.push(el("p", { className: "eyebrow", text: level.subtitle }));
  }
  if (level.description) {
    parts.push(el("p", { className: "muted", text: level.description }));
  }

  if (!level.unlocked) {
    parts.push(renderLockedState(level, copy));
    return el("div", { className: "challenge-panel" }, parts);
  }

  if (!level.challenges.length) {
    parts.push(
      el("div", { className: "card" }, [
        el("p", { className: "muted small" }, [
          icon("info", { size: "sm" }),
          " This level has no unlock challenge yet — it's open to explore. Ask about it in the conversation.",
        ]),
      ])
    );
    return el("div", { className: "challenge-panel" }, parts);
  }

  const remaining = level.challenges.filter((c) => !c.solved).length;
  parts.push(
    el("div", {}, [
      el("p", { className: "eyebrow", text: "Challenge" }),
      el("p", {
        text: remaining
          ? copy.challenge_prompt || "Ready to go deeper?"
          : "You've answered everything here.",
      }),
    ])
  );

  parts.push(
    ...level.challenges.map((challenge) =>
      renderChallengeCard(level, challenge, { onAttempt, onHint })
    )
  );

  return el("div", { className: "challenge-panel" }, parts);
}

/**
 * One question, offered inline in the conversation.
 *
 * Same card as the level sheet uses, so answering here behaves identically
 * and unlocks immediately. The point of putting it in the thread is that a
 * challenge should read as the next thing the conversation offers — not as a
 * quiz application the visitor has to go and open.
 *
 * @returns {HTMLElement|null} null when the level has nothing left to ask.
 */
export function renderInlineChallenge(level, { onAttempt, onHint, copy = {}, lockedName = "" }) {
  const challenge = (level.challenges || []).find((item) => !item.solved);
  if (!challenge) return null;

  return el("div", { className: "inline-challenge" }, [
    el("p", { className: "eyebrow" }, [
      icon("unlock", { size: "sm" }),
      ` ${copy.challenge_prompt || "Want to go deeper?"}`,
    ]),
    el("p", {
      className: "small muted",
      text: lockedName
        ? `Answer this and “${lockedName}” opens.`
        : `Answer this to open what's next.`,
    }),
    renderChallengeCard(level, challenge, { onAttempt, onHint }),
  ]);
}

function renderLockedState(level, copy = {}) {
  return el("div", { className: "card" }, [
    el("p", { className: "eyebrow" }, [icon("lock", { size: "sm" }), " Locked"]),
    el("p", { text: copy.locked_message || "Explore the previous level to continue." }),
    level.requirement
      ? el("p", { className: "muted small", text: `To open it: ${level.requirement}.` })
      : null,
  ]);
}

/* ------------------------------------------------------------- inputs -- */

/**
 * Build the input for a question type.
 * Returns { node, getValue, focus, setDisabled }.
 */
function buildInput(level, challenge) {
  const name = `q-${level.id}-${challenge.id}`;

  if (challenge.type === "yes_no") {
    return buildChoice(name, [
      { id: "yes", text: "Yes" },
      { id: "no", text: "No" },
    ]);
  }

  if (challenge.type === "multiple_choice") {
    return buildChoice(name, challenge.options || []);
  }

  if (challenge.type === "number") {
    const input = el("input", {
      type: "text",
      inputMode: "decimal",
      id: name,
      attrs: { placeholder: "A number", autocomplete: "off", maxlength: "40" },
    });
    return wrapText(input, name);
  }

  const rows = challenge.type === "free_text" ? 3 : 1;
  const input = el("textarea", {
    id: name,
    rows,
    attrs: {
      placeholder: challenge.type === "short_text" ? "Your answer" : "Your answer…",
      maxlength: "2000",
    },
  });
  return wrapText(input, name);
}

function wrapText(input, name) {
  return {
    node: el("div", {}, [
      el("label", { className: "sr-only", attrs: { for: name } }, ["Your answer"]),
      input,
    ]),
    getValue: () => input.value.trim(),
    focus: () => input.focus(),
    setDisabled: (value) => {
      input.disabled = value;
    },
  };
}

/** Radio group — a real fieldset, so screen readers announce it as one question. */
function buildChoice(name, options) {
  const inputs = [];

  const list = el(
    "div",
    { className: "choice-list" },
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
  if (challenge.solved) {
    return el("div", { className: "challenge-card is-solved" }, [
      el("p", { className: "challenge-prompt", text: challenge.prompt }),
      el("p", { className: "challenge-solved-flag" }, [
        icon("checkCircle", { size: "sm", label: "Answered" }),
        el("span", { text: "Answered" }),
      ]),
    ]);
  }

  const input = buildInput(level, challenge);

  const feedback = el("p", {
    className: "challenge-feedback",
    attrs: { "aria-live": "polite" },
    hidden: true,
  });

  const submit = el("button", { type: "submit", className: "btn btn-primary btn-sm" }, [
    "Check answer",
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
              el("span", { text: " Choose or write an answer first." })
            );
            input.focus();
            return;
          }

          submit.disabled = true;
          input.setDisabled(true);
          feedback.hidden = false;
          feedback.className = "challenge-feedback muted";
          feedback.replaceChildren("Checking your answer…");

          try {
            const result = await onAttempt(level, challenge, answer);
            feedback.className = `challenge-feedback ${
              result.correct ? "is-correct" : "is-wrong"
            }`;
            feedback.replaceChildren(
              icon(result.correct ? "checkCircle" : "info", { size: "sm" }),
              el("span", { text: ` ${result.feedback}` })
            );
            if (!result.correct) {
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
    el("p", { className: "challenge-prompt", text: challenge.prompt }),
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
            button.replaceChildren(icon("compass", { size: "sm" }), "Need a hint?");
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
            button.replaceChildren(icon("compass", { size: "sm" }), "Hide hint");
          } catch (error) {
            text.replaceChildren(el("span", { text: error.message }));
            text.hidden = false;
          } finally {
            button.disabled = false;
          }
        },
      },
    },
    [icon("compass", { size: "sm" }), "Need a hint?"]
  );

  return el("div", { className: "hint-wrap" }, [button, text]);
}
