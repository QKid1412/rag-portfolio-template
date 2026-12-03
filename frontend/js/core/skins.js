/**
 * A visitor's own choice of theme ("skin").
 *
 * The server decides which skin a page starts with and whether visitors may
 * choose (see serve_index in backend/app/main.py). The choice itself is a
 * browser preference, applied before first paint by the inline script in
 * index.html, so this module only records it and reloads into it.
 */

import { storageKey } from "./storage.js";

export const SKIN_KEY = storageKey("skin");
const SKIN_ID = /^[a-z0-9][a-z0-9-]{0,31}$/;

/** Save the visitor's choice and reload the page into that skin. */
export function chooseSkin(skinId) {
  if (!SKIN_ID.test(skinId || "")) return;
  const url = new URL(window.location.href);
  url.searchParams.delete("skin");
  try {
    if (skinId === document.documentElement.dataset.skinDefault) {
      localStorage.removeItem(SKIN_KEY);
    } else {
      localStorage.setItem(SKIN_KEY, skinId);
    }
  } catch {
    // Storage blocked: show it this once through the URL instead.
    url.searchParams.set("skin", skinId);
  }
  window.location.assign(url.toString());
}
