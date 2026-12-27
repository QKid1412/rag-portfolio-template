/**
 * A visitor's own choice of colour scheme.
 *
 * Only the owner chooses the theme ("skin"). Each skin lists its colour
 * schemes in skin.json; the server writes the owner's choice into
 * `<html data-theme>`, the skin's scheme ids into `data-colors`, and whether
 * visitors may pick their own into `data-color-choice` (see serve_index in
 * backend/app/main.py). The inline script in index.html applies a saved
 * choice before first paint; this module records a new one.
 */

import { storageKey, store } from "./storage.js";

/** Where a visitor's colour choice for one skin is kept. */
function colorKey(skinId) {
  return storageKey(`color.${skinId}`);
}

/** The colour scheme ids the current skin offers. */
function colorIds() {
  return (document.documentElement.dataset.colors || "").split(" ").filter(Boolean);
}

/**
 * Switch to one of the skin's colour schemes and remember it for this
 * visitor. Returns false when the id isn't offered or choice is off.
 * Fires `colorchange` on document with the id.
 */
export function chooseColor(colorId) {
  const data = document.documentElement.dataset;
  if (data.colorChoice !== "true" || !colorIds().includes(colorId)) return false;
  data.theme = colorId;
  try {
    const key = colorKey(data.skin);
    if (colorId === data.themeDefault) store.removeItem(key);
    else store.setItem(key, colorId);
  } catch {
    // Storage blocked: the choice lasts until the page is reloaded.
  }
  document.dispatchEvent(new CustomEvent("colorchange", { detail: colorId }));
  return true;
}
