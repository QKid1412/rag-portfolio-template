/**
 * "About me in 30 seconds": the owner's own short text, for a visitor in a
 * hurry. It is written in the console, never by the AI.
 */

import { el } from "./dom.js";
import { t } from "./i18n.js";
import { icon } from "./icons.js";

/**
 * The button that opens it, or null when the owner has it switched off. The
 * card is a <dialog> beside the button, so it takes the theme's font and
 * colours: set `--kit-surface`, `--kit-line` and `--kit-accent` for it.
 *
 * @param {import("./app.js").PortfolioApp} app
 * @param {{className?: string}} [options] - classes for the button
 */
export function introButton(app, { className = "" } = {}) {
  const intro = app.intro;
  if (!intro) return null;
  return el("button", {
    type: "button",
    className: `kit-intro-button ${className}`.trim(),
    text: intro.title,
    attrs: { "aria-haspopup": "dialog" },
    on: { click: (event) => open(event.currentTarget, intro) },
  });
}

function open(button, { title, items, contacts }) {
  const close = el("button", {
    type: "button",
    className: "kit-intro-close",
    attrs: { "aria-label": t("Close") },
    on: { click: () => card.close() },
  }, [icon("x", { size: "sm" })]);
  const card = el("dialog", { className: "kit-intro", attrs: { "aria-label": title } }, [
    el("div", { className: "kit-intro-head" }, [el("h2", { text: title }), close]),
    el("dl", {}, items.map((item) =>
      el("div", {}, [item.label ? el("dt", { text: item.label }) : null, el("dd", { text: item.text })])
    )),
    contacts.length
      ? el("p", { className: "kit-intro-links" }, contacts.map((contact) =>
          el("a", {
            href: contact.href,
            text: contact.label,
            attrs: contact.kind === "url" ? { target: "_blank", rel: "noopener noreferrer" } : {},
          })
        ))
      : null,
  ]);
  card.addEventListener("click", (event) => {
    if (event.target === card) card.close(); // the backdrop
  });
  card.addEventListener("close", () => card.remove());
  button.after(card);
  card.showModal();
}
