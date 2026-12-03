/**
 * Browser storage keys, in one place.
 *
 * Everything this app keeps in the visitor's browser lives under one neutral
 * prefix: the colours they picked, their signed progress token, their chat
 * transcript, and the random id their browser made for itself. Nothing
 * secret is ever stored — no admin key, no API key, no provider setting.
 */

const PREFIX = "portfolio.";

/**
 * Where the visitor's things are kept: localStorage, or, in the owner's
 * console preview, memory that is gone when the preview reloads, so trying
 * a theme never touches the owner's own conversation or progress.
 */
function memoryStore() {
  const items = new Map();
  return {
    getItem: (key) => (items.has(key) ? items.get(key) : null),
    setItem: (key, value) => items.set(key, String(value)),
    removeItem: (key) => items.delete(key),
  };
}

export const isPreview = document.documentElement.dataset.preview === "true";
function browserStore() {
  try {
    return window.localStorage; // throws where site data is blocked
  } catch {
    return memoryStore();
  }
}

export const store = isPreview ? memoryStore() : browserStore();

export function storageKey(name) {
  return PREFIX + name;
}
