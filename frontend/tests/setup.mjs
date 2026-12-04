/**
 * Just enough of a browser for the frontend's logic modules to run in Node.
 *
 *   node --test --import ./frontend/tests/setup.mjs frontend/tests/
 *
 * No DOM library: these tests cover logic (conversation, answers, links,
 * text layout), not drawing. The page itself is checked in a browser.
 * `/static/...` imports, as skins write them, resolve to `frontend/`.
 */

import { register } from "node:module";

register("./resolve-static.mjs", import.meta.url);

/** A localStorage stand-in; tests call `localStorage.clear()` between cases. */
class MemoryStorage {
  #items = new Map();
  getItem(key) {
    return this.#items.has(key) ? this.#items.get(key) : null;
  }
  setItem(key, value) {
    this.#items.set(key, String(value));
  }
  removeItem(key) {
    this.#items.delete(key);
  }
  clear() {
    this.#items.clear();
  }
  get length() {
    return this.#items.size;
  }
}

const localStorage = new MemoryStorage();
const events = new EventTarget();

globalThis.localStorage = localStorage;
globalThis.document = {
  documentElement: { dataset: {} },
  addEventListener: events.addEventListener.bind(events),
  removeEventListener: events.removeEventListener.bind(events),
  dispatchEvent: events.dispatchEvent.bind(events),
};
globalThis.window = {
  localStorage,
  location: { href: "http://localhost/", hash: "", search: "", pathname: "/" },
  history: { replaceState() {} },
  addEventListener() {},
  removeEventListener() {},
  matchMedia: () => ({ matches: false, addEventListener() {} }),
};
