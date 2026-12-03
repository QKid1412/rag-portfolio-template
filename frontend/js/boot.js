/**
 * Page start: load the chosen skin and hand it the app.
 *
 * <html data-skin> names the skin (set by the server, possibly replaced by
 * the visitor's saved choice in index.html). A skin is two files under
 * /static/skins/<id>/: skin.css and skin.js, which exports
 * `mount(root, app)`. If the chosen skin fails to load, the owner's default
 * is tried, then "classic", so a broken skin never means a blank page.
 *
 * The skin and the portfolio state load in parallel; `mount` runs once both
 * are ready. See skins-guide.md.
 */

import { PortfolioApp } from "./core/app.js";

const SKIN_ID = /^[a-z0-9][a-z0-9-]{0,31}$/;
const html = document.documentElement;
const root = document.getElementById("app");

function loadStyle(id) {
  return new Promise((resolve, reject) => {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = `/static/skins/${id}/skin.css`;
    link.dataset.skin = id;
    link.onload = () => resolve(link);
    link.onerror = () => {
      link.remove();
      reject(new Error(`skin.css for "${id}" did not load`));
    };
    document.head.append(link);
  });
}

async function loadSkin(id) {
  const [module] = await Promise.all([import(`/static/skins/${id}/skin.js`), loadStyle(id)]);
  if (typeof module.mount !== "function") {
    throw new Error(`skin "${id}" does not export mount(root, app)`);
  }
  return module;
}

async function firstWorkingSkin() {
  const candidates = [html.dataset.skin, html.dataset.skinDefault, "classic"].filter(
    (id, index, all) => SKIN_ID.test(id || "") && all.indexOf(id) === index
  );
  for (const id of candidates) {
    try {
      return { id, skin: await loadSkin(id) };
    } catch (error) {
      console.warn(`Skin "${id}" failed to load; trying the next one.`, error);
      document.querySelectorAll(`link[data-skin="${id}"]`).forEach((link) => link.remove());
    }
  }
  return { id: null, skin: null };
}

async function start() {
  const app = new PortfolioApp();
  const [{ id, skin }] = await Promise.all([firstWorkingSkin(), app.load()]);

  root.removeAttribute("aria-busy");
  if (!skin) {
    root.replaceChildren(
      Object.assign(document.createElement("p"), {
        className: "boot-error",
        textContent: "This page couldn't load. Please refresh, or try again later.",
      })
    );
    return;
  }
  html.dataset.skin = id;
  await skin.mount(root, app);
}

start();
