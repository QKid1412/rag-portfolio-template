/**
 * "Want to know? Tell me": the button under a reply that had no answer. It
 * puts the question on the owner's to-answer list.
 */

import { announce, el } from "./dom.js";

/**
 * The button for `want` from `app.ask()`, or null when there is nothing to
 * ask for. Once sent it stays in place, disabled, and says so; a failure is
 * shown beside it and it can be pressed again. Unstyled apart from
 * `className`, which goes on the button; `.kit-want` wraps it and
 * `.kit-want-error` is the failure line.
 *
 * @param {{label: string, thanks: string, send: () => Promise}|null} want
 * @param {{className?: string}} [options]
 */
export function wantButton(want, { className = "" } = {}) {
  if (!want) return null;
  let locked = false;
  const error = el("span", { className: "kit-want-error", attrs: { role: "alert" } });
  const button = el("button", {
    type: "button",
    className: `kit-want-button ${className}`.trim(),
    text: want.label,
    on: {
      click: async () => {
        if (locked) return;
        locked = true;
        error.textContent = "";
        // aria-disabled, not disabled: the button keeps keyboard focus.
        button.setAttribute("aria-disabled", "true");
        try {
          await want.send();
          button.textContent = want.thanks;
          button.classList.add("is-sent");
          announce(want.thanks);
        } catch (failure) {
          error.textContent = failure.message;
          button.removeAttribute("aria-disabled");
          locked = false;
        }
      },
    },
  });
  return el("div", { className: "kit-want" }, [button, error]);
}
