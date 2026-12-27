/**
 * "You could also ask": questions under an answer that this portfolio can
 * answer too (`related` from `app.ask()`).
 */

import { el } from "./dom.js";
import { t } from "./i18n.js";

/**
 * The questions as buttons, or null without any. Unstyled apart from
 * `className`, which goes on each button; `.kit-related` wraps them and
 * `.kit-related-label` is the line above. Call it for every new answer, also
 * one without any: it takes away the ones under earlier answers, which would
 * otherwise pile up through the conversation.
 *
 * @param {string[]} questions
 * @param {{onPick: (question: string) => void, className?: string}} options
 */
export function relatedQuestions(questions, { onPick, className = "" }) {
  document.querySelectorAll(".kit-related").forEach((node) => node.remove());
  if (!questions?.length) return null;
  const label = t("You could also ask");
  return el("div", { className: "kit-related", attrs: { role: "group", "aria-label": label } }, [
    el("p", { className: "kit-related-label", text: label, attrs: { "aria-hidden": "true" } }),
    ...questions.map((question) =>
      el("button", {
        type: "button",
        className: `kit-related-button ${className}`.trim(),
        text: question,
        on: { click: () => onPick(question) },
      })
    ),
  ]);
}
