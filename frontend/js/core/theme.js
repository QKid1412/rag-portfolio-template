/**
 * Theme system.
 *
 * Themes are pure token swaps (see css/tokens.css) — switching one changes no
 * application logic and touches no component rule. The owner's configured
 * theme is the default; a visitor's explicit choice overrides it for them.
 */

import { el, qsa } from "./dom.js";
import { icon } from "./icons.js";
import { storageKey } from "./storage.js";

const STORAGE_KEY = storageKey("theme");

/**
 * The catalogue drives both the visitor switcher and the admin preview cards,
 * so a new theme is added in exactly two places: a token block in tokens.css
 * and a row here.
 */
export const THEMES = [
  {
    id: "editorial",
    name: "Editorial",
    blurb: "Warm paper and ink. Typography-forward, magazine-like.",
    swatch: "#9a3412",
    preview: { bg: "#f7f5f0", surface: "#fffefb", text: "#1b1a17", muted: "#6b665c", border: "#e2ddd1", accent: "#9a3412", font: "'Playfair Display', Georgia, serif", radius: "8px" },
  },
  {
    id: "minimal",
    name: "Minimal",
    blurb: "Cool neutral, near-invisible chrome. Clean and modern.",
    swatch: "#1d4ed8",
    preview: { bg: "#ffffff", surface: "#ffffff", text: "#16181d", muted: "#61656e", border: "#e4e6ea", accent: "#1d4ed8", font: "'Inter', system-ui, sans-serif", radius: "10px" },
  },
  {
    id: "midnight",
    name: "Midnight",
    blurb: "Dark and sophisticated. Developer-oriented, not neon.",
    swatch: "#e0a458",
    preview: { bg: "#0d0f13", surface: "#14171d", text: "#e7e9ee", muted: "#9aa1af", border: "#262b35", accent: "#e0a458", font: "'Playfair Display', Georgia, serif", radius: "10px" },
  },
  {
    id: "playful",
    name: "Playful",
    blurb: "Expressive and colourful, still typographic.",
    swatch: "#d1345b",
    preview: { bg: "#fdf7f2", surface: "#ffffff", text: "#23181a", muted: "#7a6167", border: "#f2ded2", accent: "#d1345b", font: "'Inter', system-ui, sans-serif", radius: "20px" },
  },
  {
    id: "terminal",
    name: "Terminal",
    blurb: "Monospace throughout, phosphor accent, hard corners.",
    swatch: "#4ade80",
    preview: { bg: "#07090a", surface: "#0d1113", text: "#cfe3d4", muted: "#6f8a78", border: "#1d2a22", accent: "#4ade80", font: "'JetBrains Mono', monospace", radius: "2px" },
  },
];

const VALID = new Set(THEMES.map((theme) => theme.id));

// Renamed themes, so a config saved before the rename still resolves.
const ALIASES = { dark: "midnight" };

function resolveThemeId(themeId) {
  const id = ALIASES[themeId] || themeId;
  return VALID.has(id) ? id : null;
}

function storedTheme() {
  try {
    return resolveThemeId(localStorage.getItem(STORAGE_KEY));
  } catch {
    return null;
  }
}

/** Apply a theme to the document. `persist` records a visitor's own choice. */
export function applyTheme(themeId, { persist = false } = {}) {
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
 * Set the owner's configured theme. A visitor's saved preference wins, so
 * changing the site theme never overrides someone's deliberate choice —
 * unless the owner turned visitor choice off (`allowVisitor: false`).
 */
export function applyConfiguredTheme(configuredTheme, accent, { allowVisitor = true } = {}) {
  applyTheme((allowVisitor && storedTheme()) || configuredTheme);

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
 * Build the look switcher: a menu of colour palettes and, when `skins` has
 * more than one entry, of whole themes too.
 * @param {{skins?: Array<{id, name}>, currentSkin?: string, onSkin?: (id) => void}} [options]
 */
export function createThemePicker({ skins = [], currentSkin = "", onSkin = null } = {}) {
  const menu = el("div", {
    className: "theme-menu",
    hidden: true,
    attrs: { role: "menu", "aria-label": "Theme and colours" },
  });

  const button = el(
    "button",
    {
      type: "button",
      className: "btn btn-ghost",
      attrs: {
        "aria-haspopup": "true",
        "aria-expanded": "false",
        "aria-label": "Change theme or colours",
      },
    },
    [icon("palette")]
  );

  const skinOptions =
    skins.length > 1 && onSkin
      ? skins.map((skin) =>
          el(
            "button",
            {
              type: "button",
              className: "theme-option",
              attrs: {
                role: "menuitemradio",
                "aria-checked": String(skin.id === currentSkin),
              },
              on: { click: () => onSkin(skin.id) },
            },
            [el("span", { className: "theme-swatch theme-swatch-skin" }), skin.name]
          )
        )
      : [];

  const options = THEMES.map((theme) =>
    el(
      "button",
      {
        type: "button",
        className: "theme-option",
        attrs: { role: "menuitemradio", "aria-checked": "false" },
        dataset: { theme: theme.id },
        on: {
          click: () => {
            applyTheme(theme.id, { persist: true });
            close();
            button.focus();
          },
        },
      },
      [
        el("span", {
          className: "theme-swatch",
          attrs: { style: `background:${theme.swatch}` },
        }),
        theme.name,
      ]
    )
  );
  if (skinOptions.length) {
    menu.append(
      el("p", { className: "theme-menu-label", text: "Theme" }),
      ...skinOptions,
      el("p", { className: "theme-menu-label", text: "Colours" })
    );
  }
  menu.append(...options);

  function syncChecked() {
    const active = currentTheme();
    for (const option of options.filter((node) => node.dataset.theme)) {
      option.setAttribute("aria-checked", String(option.dataset.theme === active));
    }
  }

  function open() {
    syncChecked();
    menu.hidden = false;
    button.setAttribute("aria-expanded", "true");
    allOptions[0]?.focus();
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
    const index = allOptions.indexOf(document.activeElement);
    const next = event.key === "ArrowDown" ? index + 1 : index - 1;
    allOptions[(next + allOptions.length) % allOptions.length].focus();
  }

  const allOptions = [...skinOptions, ...options];
  button.addEventListener("click", () => (menu.hidden ? open() : close()));
  document.addEventListener("themechange", syncChecked);

  const wrapper = el("div", { className: "theme-picker" }, [button, menu]);
  syncChecked();
  return wrapper;
}

/** Apply the stored preference immediately, before first paint. */
export function bootTheme() {
  applyTheme(storedTheme() || "editorial");
}

export { qsa };
