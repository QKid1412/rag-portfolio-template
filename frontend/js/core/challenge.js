/**
 * One challenge question, ready to answer: the prompt, an input suited to
 * its type, "Check answer", an optional hint, and feedback.
 *
 * Shared by skins so every question type behaves the same everywhere. It
 * carries no styling of its own: style these classes under your skin's root.
 *
 *   .kit-challenge            the whole card; also .is-solved
 *   .kit-challenge-prompt     the question
 *   .kit-challenge-form       the form
 *   .kit-choices / .kit-choice / .kit-choice-text   yes/no and multiple choice
 *   .kit-answer               a text or number input
 *   .kit-challenge-actions    the buttons row
 *   .kit-btn, .kit-btn-primary, .kit-btn-hint
 *   .kit-hint                 the hint text, once asked for
 *   .kit-feedback             with .is-correct / .is-wrong / .is-busy
 *
 * The hint is fetched only when asked for, so it never sits in the page.
 */

import { el } from "./dom.js";
import { t } from "./i18n.js";

let counter = 0;

/**
 * @param {object} level - an unlocked level from `app.levels`
 * @param {object} challenge - one of its `challenges`
 * @param {{onAttempt: (level, challenge, answer) => Promise<{correct, feedback}>,
 *          onHint?: (level, challenge) => Promise<{hint}>,
 *          submitLabel?: string, hintLabel?: string}} options
 */
export function challengeCard(level, challenge, options) {
  const { onAttempt, onHint, submitLabel = t("Check answer"), hintLabel = t("Need a hint?") } = options;
  const prompt = el("p", { className: "kit-challenge-prompt", text: challenge.prompt });

  if (challenge.solved) {
    return el("div", { className: "kit-challenge is-solved" }, [
      prompt,
      el("p", { className: "kit-feedback is-correct", text: t("Answered.") }),
    ]);
  }

  counter += 1;
  const name = `kit-q-${counter}`;
  const input = buildInput(name, challenge);
  const feedback = el("p", {
    className: "kit-feedback",
    hidden: true,
    attrs: { "aria-live": "polite" },
  });
  const submit = el("button", {
    type: "submit",
    className: "kit-btn kit-btn-primary",
    text: submitLabel,
  });

  const say = (state, text) => {
    feedback.hidden = false;
    feedback.className = `kit-feedback ${state}`;
    feedback.textContent = text;
  };
  const setBusy = (busy) => {
    submit.disabled = busy;
    input.setDisabled(busy);
  };

  const form = el(
    "form",
    {
      className: "kit-challenge-form",
      on: {
        submit: async (event) => {
          event.preventDefault();
          const answer = input.getValue();
          if (!answer) {
            say("is-wrong", t("Choose or write an answer first."));
            input.focus();
            return;
          }
          setBusy(true);
          say("is-busy", t("Checking your answer…"));
          try {
            const result = await onAttempt(level, challenge, answer);
            say(result.correct ? "is-correct" : "is-wrong", result.feedback || (result.correct ? t("Correct.") : t("Not quite.")));
            // No tries left today: another answer wouldn't be looked at.
            if (!result.correct && result.tries_left !== 0) {
              setBusy(false);
              input.focus();
            }
          } catch (error) {
            say("is-wrong", error.message);
            setBusy(false);
          }
        },
      },
    },
    [
      input.node,
      el("div", { className: "kit-challenge-actions" }, [
        submit,
        challenge.has_hint && onHint ? hintButton(level, challenge, onHint, hintLabel) : null,
      ]),
      feedback,
    ]
  );

  // Name the input after the prompt, so it is announced with its question.
  prompt.id = `${name}-prompt`;
  form.setAttribute("aria-labelledby", prompt.id);

  return el("div", { className: "kit-challenge" }, [prompt, form]);
}

function hintButton(level, challenge, onHint, label) {
  const text = el("p", { className: "kit-hint", hidden: true, attrs: { "aria-live": "polite" } });
  const button = el("button", {
    type: "button",
    className: "kit-btn kit-btn-hint",
    text: label,
    attrs: { "aria-expanded": "false" },
  });
  button.addEventListener("click", async () => {
    if (button.getAttribute("aria-expanded") === "true") {
      button.setAttribute("aria-expanded", "false");
      button.textContent = label;
      text.hidden = true;
      return;
    }
    button.disabled = true;
    try {
      const { hint } = await onHint(level, challenge);
      text.textContent = hint;
      button.setAttribute("aria-expanded", "true");
      button.textContent = t("Hide hint");
    } catch (error) {
      text.textContent = error.message;
    } finally {
      text.hidden = false;
      button.disabled = false;
    }
  });
  return el("span", { className: "kit-hint-wrap" }, [button, text]);
}

/** Returns {node, getValue, focus, setDisabled}. */
function buildInput(name, challenge) {
  if (challenge.type === "yes_no") {
    return choices(name, [
      { id: "yes", text: t("Yes") },
      { id: "no", text: t("No") },
    ]);
  }
  if (challenge.type === "multiple_choice") return choices(name, challenge.options || []);

  const field =
    challenge.type === "free_text"
      ? el("textarea", { id: name, rows: 3, className: "kit-answer", attrs: { maxlength: "2000" } })
      : el("input", {
          id: name,
          type: "text",
          className: "kit-answer",
          inputMode: challenge.type === "number" ? "decimal" : "text",
          attrs: {
            maxlength: challenge.type === "number" ? "40" : "300",
            autocomplete: "off",
            placeholder: challenge.type === "number" ? t("A number") : t("Your answer"),
          },
        });
  return {
    node: el("div", {}, [
      el("label", { className: "sr-only", attrs: { for: name }, text: t("Your answer") }),
      field,
    ]),
    getValue: () => field.value.trim(),
    focus: () => field.focus(),
    setDisabled: (value) => {
      field.disabled = value;
    },
  };
}

function choices(name, options) {
  const inputs = [];
  const node = el(
    "div",
    { className: "kit-choices", attrs: { role: "radiogroup" } },
    options.map((option) => {
      const input = el("input", { type: "radio", name, value: option.id });
      inputs.push(input);
      return el("label", { className: "kit-choice" }, [
        input,
        el("span", { className: "kit-choice-text", text: option.text }),
      ]);
    })
  );
  return {
    node,
    getValue: () => inputs.find((input) => input.checked)?.value || "",
    focus: () => inputs[0]?.focus(),
    setDisabled: (value) => inputs.forEach((input) => (input.disabled = value)),
  };
}
