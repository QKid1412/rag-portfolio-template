/**
 * Helpers for skins, in one import:
 *
 *   import { el, clear, icon, announce, isSafeHref } from "/static/js/core/kit.js";
 *
 * Also: `colorChoices(app.colors)` for the visitor's colour swatches, and
 * `challengeCard()` for a challenge question (see challenge.js).
 *
 * Build every element with `el()` (or textContent). Never assign answer,
 * document, or owner text to innerHTML: it is untrusted.
 */

export { announce, clear, el, prefersReducedMotion, qs, qsa, scrollToEnd } from "./dom.js";
export { challengeCard } from "./challenge.js";
export { icon, ICON_NAMES } from "./icons.js";
export { applyAccent, colorChoices, createThemePicker, currentTheme } from "./theme.js";

/**
 * Whether a URL may go in an href: http(s) and mailto only.
 *
 * The server only sends owner-configured links, but a replayed conversation
 * comes from browser storage, which the page doesn't control. Check every
 * link from `app.history` or an answer's `actions` with this.
 */
export function isSafeHref(url) {
  try {
    const { protocol } = new URL(url, window.location.href);
    return protocol === "https:" || protocol === "http:" || protocol === "mailto:";
  } catch {
    return false;
  }
}
