/**
 * Colour palettes and colour menus.
 *
 * Palettes are pure token swaps (see css/tokens.css) used by Classic and the
 * console. Every skin may list its own colour schemes in skin.json; a
 * visitor's choice among them goes through `app.colors` (core/colors.js).
 */

import { el } from "./dom.js";
import { icon } from "./icons.js";
import { storageKey } from "./storage.js";

const STORAGE_KEY = storageKey("theme");

/**
 * The console's own palettes, listed in its colour menu. A palette is a
 * token block in css/tokens.css plus a row here.
 */
const THEMES = [
  { id: "editorial", name: "Editorial", swatch: "#9a3412" },
  { id: "minimal", name: "Minimal", swatch: "#1d4ed8" },
  { id: "midnight", name: "Midnight", swatch: "#e0a458" },
  { id: "playful", name: "Playful", swatch: "#d1345b" },
  { id: "terminal", name: "Terminal", swatch: "#4ade80" },
];

const VALID = new Set(THEMES.map((theme) => theme.id));

// Renamed themes, so a config saved before the rename still resolves.
const ALIASES = { dark: "midnight" };

function resolveThemeId(themeId) {
  const id = ALIASES[themeId] || themeId;
  return VALID.has(id) ? id : null;
}

/** Apply a theme to the document. `persist` records a visitor's own choice. */
function applyTheme(themeId, { persist = false } = {}) {
  const theme = resolveThemeId(themeId) || "editorial";
  document.documentElement.dataset.theme = theme;
  if (persist) {
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      /* choice just won't persist */
    }
  }
  document.dispatchEvent(new CustomEvent("themechange", { detail: theme }));
  return theme;
}

/**
 * Set the owner's accent colour over the palette, or clear it.
 * Used by Classic, whose palettes read `--color-accent`.
 */
export function applyAccent(accent) {
  const root = document.documentElement;
  if (accent && /^#[0-9a-f]{3,8}$/i.test(accent)) {
    root.style.setProperty("--accent-override", accent);
    root.setAttribute("data-accent-override", "");
  } else {
    root.style.removeProperty("--accent-override");
    root.removeAttribute("data-accent-override");
  }
}

export function currentTheme() {
  return document.documentElement.dataset.theme || "editorial";
}

/**
 * Build a colour menu: a button that opens a list of colour schemes.
 *
 * With no options it lists the console palettes and saves the choice for
 * the console. A skin passes its own: `createThemePicker({colors:
 * app.colors.list, onChoose: app.colors.choose})`.
 * @param {{colors?: Array<{id, name, swatch}>, onChoose?: (id) => void}} [options]
 */
export function createThemePicker({ colors = null, onChoose = null } = {}) {
  const list = colors ?? THEMES;
  const choose = onChoose ?? ((id) => applyTheme(id, { persist: true }));

  const menu = el("div", {
    className: "theme-menu",
    hidden: true,
    attrs: { role: "menu", "aria-label": "Colours" },
  });

  const button = el(
    "button",
    {
      type: "button",
      className: "btn btn-ghost",
      attrs: {
        "aria-haspopup": "true",
        "aria-expanded": "false",
        "aria-label": "Change colours",
      },
    },
    [icon("palette")]
  );

  const options = list.map((color) =>
    el(
      "button",
      {
        type: "button",
        className: "theme-option",
        attrs: { role: "menuitemradio", "aria-checked": "false" },
        dataset: { theme: color.id },
        on: {
          click: () => {
            choose(color.id);
            syncChecked();
            close();
            button.focus();
          },
        },
      },
      [
        el("span", {
          className: "theme-swatch",
          attrs: { style: `background:${color.swatch || "currentColor"}` },
        }),
        color.name,
      ]
    )
  );
  menu.append(...options);

  function syncChecked() {
    const active = currentTheme();
    for (const option of options) {
      option.setAttribute("aria-checked", String(option.dataset.theme === active));
    }
  }

  function open() {
    syncChecked();
    menu.hidden = false;
    button.setAttribute("aria-expanded", "true");
    // Start on the scheme in use, so the focus ring never looks like the choice.
    (options.find((option) => option.getAttribute("aria-checked") === "true") ?? options[0])?.focus();
    document.addEventListener("click", onOutsideClick, true);
    document.addEventListener("keydown", onKeydown);
  }

  function close() {
    menu.hidden = true;
    button.setAttribute("aria-expanded", "false");
    document.removeEventListener("click", onOutsideClick, true);
    document.removeEventListener("keydown", onKeydown);
  }

  function onOutsideClick(event) {
    if (!wrapper.contains(event.target)) close();
  }

  function onKeydown(event) {
    if (event.key === "Escape") {
      close();
      button.focus();
      return;
    }
    if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
    event.preventDefault();
    const index = options.indexOf(document.activeElement);
    const next = event.key === "ArrowDown" ? index + 1 : index - 1;
    options[(next + options.length) % options.length].focus();
  }

  button.addEventListener("click", () => (menu.hidden ? open() : close()));
  document.addEventListener("themechange", syncChecked);
  document.addEventListener("colorchange", syncChecked);

  const wrapper = el("div", { className: "theme-picker" }, [button, menu]);
  syncChecked();
  return wrapper;
}

/**
 * The visitor's colour choice as a row of swatches: a real radio group, so
 * arrow keys move between schemes and screen readers announce one question.
 * Returns null when the visitor can't change colours. Style it under your
 * skin's root class: `.kit-colors`, `.kit-color`, `.kit-swatch`,
 * `.kit-color-name` (visually hidden unless you show it).
 * @param {{list, current, canChange, choose}} colors - `app.colors`
 */
export function colorChoices(colors, { legend = "Colours", showNames = false } = {}) {
  if (!colors?.canChange) return null;
  const name = `kit-color-${Math.random().toString(36).slice(2, 8)}`;
  const inputs = colors.list.map((color) =>
    el("input", {
      type: "radio",
      name,
      value: color.id,
      className: "kit-color-input",
      checked: color.id === colors.current,
      on: { change: () => colors.choose(color.id) },
    })
  );
  const sync = () => {
    const active = currentTheme();
    for (const input of inputs) input.checked = input.value === active;
  };
  document.addEventListener("colorchange", sync);
  return el("fieldset", { className: "kit-colors" }, [
    el("legend", { className: showNames ? "kit-colors-legend" : "sr-only", text: legend }),
    ...colors.list.map((color, index) =>
      el("label", { className: "kit-color", attrs: { title: color.name } }, [
        inputs[index],
        el("span", {
          className: "kit-swatch",
          attrs: { "aria-hidden": "true", style: `--swatch:${color.swatch || "currentColor"}` },
        }),
        el("span", { className: showNames ? "kit-color-name" : "sr-only", text: color.name }),
      ])
    ),
  ]);
}
