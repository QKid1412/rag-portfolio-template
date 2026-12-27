/**
 * Helpers for skins, in one import:
 *
 *   import { el, clear, icon, announce, isSafeHref } from "/static/js/core/kit.js";
 *
 * Also: `colorChoices(app.colors)` for the visitor's colour swatches, and
 * `challengeCard()` for a challenge question (see challenge.js), and
 * `wantButton()` for a question with no answer yet (see want.js), and
 * `relatedQuestions()` for what to ask next (see related.js), and
 * `draftAnswer()` to show an answer as it is written (see draft.js), and
 * `introButton()` for the 30-second introduction (see intro.js). `t()` puts a
 * skin's own words in the visitor's language (see i18n.js).
 *
 * Build every element with `el()` (or textContent). Never assign answer,
 * document, or owner text to innerHTML: it is untrusted.
 */

export { announce, clear, el, prefersReducedMotion, qs, qsa, scrollToEnd, svg } from "./dom.js";
export { challengeCard } from "./challenge.js";
export { draftAnswer } from "./draft.js";
export { introButton } from "./intro.js";
export { isSafeHref } from "./links.js";
export { relatedQuestions } from "./related.js";
export { wantButton } from "./want.js";
export { pick, t } from "./i18n.js";
export { icon, ICON_NAMES } from "./icons.js";
export { applyAccent, colorChoices, createThemePicker, currentTheme } from "./theme.js";
