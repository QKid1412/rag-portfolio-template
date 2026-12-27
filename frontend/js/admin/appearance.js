/**
 * Appearance: the theme every visitor sees, its colour palette, and a few
 * presets for layout and motion.
 *
 * Nothing here changes the live site until Save. The preview is the real
 * visitor page loaded with the unsaved choices as query parameters, which
 * the server honours only for the signed-in owner; in that mode the page
 * keeps its conversation and progress in memory and its questions out of the
 * visitor log, so trying things here leaves no trace.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { guarded, panelHead, toast } from "./shared.js";

const HEX = /^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$/;

/** The defaults, matching the server's Appearance model. */
const DEFAULTS = {
  visitor_palettes: true,
  accent: "",
  density: "comfortable",
  width: "standard",
  sidebar: "show",
  motion: "subtle",
  background: "ambient",
  chat: "reading",
};
const KEYS = ["skin", "palette", "visitor_palettes", "accent", ...Object.keys(DEFAULTS).slice(2)];

/** Presets, each shown only when the selected theme declares it. */
const CHAT = {
  key: "chat",
  label: "Message style",
  hint: "Reading lays answers out like an interview. Bubbles and Cards look like a chat app: Bubbles puts the visitor's messages on the right, Cards keeps everyone on the left with a name above each message.",
  choices: [["reading", "Reading"], ["bubbles", "Bubbles"], ["cards", "Cards"]],
};
const LAYOUT = [
  {
    key: "density",
    label: "Density",
    hint: "Spacing around messages, levels and panels.",
    choices: [["comfortable", "Comfortable"], ["compact", "Compact"]],
  },
  {
    key: "width",
    label: "Content width",
    hint: "How wide the conversation may grow on large screens.",
    choices: [["standard", "Standard"], ["wide", "Wide"]],
  },
  {
    key: "sidebar",
    label: "Level sidebar",
    hint: "Hidden, the levels open from the header instead. Phones always use the header.",
    choices: [["show", "Show"], ["hide", "Hide"]],
  },
];
const BACKGROUND = {
  key: "background",
  label: "Background",
  hint: "A quiet backdrop behind the content, or a plain one.",
  choices: [["ambient", "Ambient"], ["none", "Plain"]],
};
const MOTION = {
  key: "motion",
  label: "Motion",
  hint: "Subtle fades things in. Standard adds small movements, such as the unlock. Visitors whose device asks for reduced motion always get none.",
  choices: [["off", "Off"], ["subtle", "Subtle"], ["standard", "Standard"]],
};

/** The preview's device frames, in CSS pixels. */
const DEVICES = [
  { id: "desktop", label: "Desktop", width: 1280, height: 800 },
  { id: "tablet", label: "Tablet", width: 768, height: 1024 },
  { id: "phone", label: "Phone", width: 390, height: 844 },
];

const pick = (source) =>
  Object.fromEntries(KEYS.map((key) => [key, key === "accent" ? source.accent || "" : source[key]]));
const same = (a, b) => KEYS.every((key) => a[key] === b[key]);

export async function renderAppearance(mount) {
  const response = await api.appearance();
  const skins = response.skins;
  let saved = pick(response);
  let draft = { ...saved };

  const skinById = (id) => skins.find((skin) => skin.id === id) || skins[0];
  const supports = (option) => (skinById(draft.skin)?.options || []).includes(option);

  /* ------------------------------------------------------------ themes -- */

  const themeGrid = el("div", { className: "ap-themes" });

  function themeThumb(skin) {
    if (skin.thumbnail) {
      return el("img", { className: "ap-thumb", src: skin.thumbnail, alt: "", attrs: { loading: "lazy" } });
    }
    const color = skin.colors[0] || {};
    return el("span", {
      className: "ap-thumb ap-thumb-plain",
      attrs: { "aria-hidden": "true", style: `background:${color.background || "#f4f4f4"};color:${color.text || "#111"}` },
    }, [el("span", { text: "Aa" }), el("span", { className: "ap-thumb-chip", attrs: { style: `background:${color.swatch || "currentColor"}` } })]);
  }

  function drawThemes() {
    clear(
      themeGrid,
      ...skins.map((skin) =>
        el("label", { className: `ap-theme${skin.id === draft.skin ? " is-selected" : ""}` }, [
          el("input", {
            type: "radio",
            className: "sr-only",
            value: skin.id,
            checked: skin.id === draft.skin,
            attrs: { name: "ap-skin" },
            on: { change: () => chooseSkin(skin.id) },
          }),
          themeThumb(skin),
          el("span", { className: "ap-theme-body" }, [
            el("span", { className: "ap-theme-name" }, [
              skin.name,
              skin.id === saved.skin ? el("span", { className: "pill", text: "Live" }) : null,
            ]),
            el("span", { className: "ap-theme-desc", text: skin.description }),
          ]),
        ])
      )
    );
  }

  function chooseSkin(id) {
    const skin = skinById(id);
    const palettes = skin.colors.map((color) => color.id);
    // Keep the saved palette when going back to the live theme.
    const palette = id === saved.skin ? saved.palette : palettes[0] || "";
    update({ skin: id, palette: palettes.includes(draft.palette) ? draft.palette : palette });
    drawThemes();
    drawOptions();
  }

  /* ------------------------------------------------- per-theme options -- */

  const optionsSlot = el("div", { className: "ap-options" });

  function segmented({ key, label, hint, choices }) {
    return el("fieldset", { className: "ap-field" }, [
      el("legend", { className: "ap-legend", text: label }),
      el(
        "div",
        { className: "segmented" },
        choices.map(([value, text]) =>
          el("label", { className: "segmented-option" }, [
            el("input", {
              type: "radio",
              value,
              checked: draft[key] === value,
              attrs: { name: `ap-${key}` },
              on: { change: () => update({ [key]: value }) },
            }),
            el("span", { text }),
          ])
        )
      ),
      el("p", { className: "hint", text: hint }),
    ]);
  }

  function paletteCard() {
    const skin = skinById(draft.skin);
    if (!skin.colors.length && !supports("accent")) return null;

    const palettes = skin.colors.length
      ? el("fieldset", { className: "ap-field" }, [
          el("legend", { className: "ap-legend", text: `Palettes for ${skin.name}` }),
          el(
            "div",
            { className: "ap-palettes" },
            skin.colors.map((color) => {
              const bg = color.background || "#ffffff";
              const fg = color.text || "#111111";
              const accent = color.swatch || fg;
              return el("label", { className: "ap-palette" }, [
                el("input", {
                  type: "radio",
                  className: "sr-only",
                  value: color.id,
                  checked: color.id === draft.palette,
                  attrs: { name: "ap-palette" },
                  on: { change: () => update({ palette: color.id }) },
                }),
                el("span", { className: "theme-preview", attrs: { "aria-hidden": "true", style: `background:${bg};border-color:${bg}` } }, [
                  el("span", { className: "tp-body" }, [
                    el("span", { className: "tp-title", text: "Aa", attrs: { style: `color:${fg}` } }),
                    el("span", { className: "tp-line", attrs: { style: `background:${fg};width:80%` } }),
                    el("span", { className: "tp-line", attrs: { style: `background:${fg};width:56%` } }),
                    el("span", { className: "tp-chip", attrs: { style: `background:${accent}` } }),
                  ]),
                ]),
                el("span", { className: "ap-palette-name", text: color.name }),
              ]);
            })
          ),
        ])
      : null;

    const visitorToggle =
      skin.colors.length > 1
        ? el("label", { className: "inline-check" }, [
            el("input", {
              type: "checkbox",
              checked: draft.visitor_palettes,
              on: { change: (event) => update({ visitor_palettes: event.target.checked }) },
            }),
            el("span", { text: "Let visitors switch to another of these palettes. Never the theme." }),
          ])
        : null;

    return el("section", { className: "card ap-card", attrs: { "aria-labelledby": "ap-colour-title" } }, [
      el("h3", { className: "eyebrow", attrs: { id: "ap-colour-title" }, text: "Colour" }),
      palettes,
      visitorToggle,
      supports("accent") ? accentField(skin) : null,
    ]);
  }

  function accentField(skin) {
    const palette = skin.colors.find((color) => color.id === draft.palette) || skin.colors[0];
    const fallback = palette?.swatch || "#9a3412";
    const error = el("p", { className: "field-error", attrs: { id: "ap-accent-error", role: "alert" } });
    const text = el("input", {
      type: "text",
      value: draft.accent,
      attrs: {
        id: "ap-accent",
        placeholder: "Palette default",
        maxlength: "7",
        spellcheck: "false",
        autocomplete: "off",
        "aria-describedby": "ap-accent-hint ap-accent-error",
      },
    });
    const picker = el("input", {
      type: "color",
      value: expandHex(draft.accent) || expandHex(fallback) || "#9a3412",
      attrs: { "aria-label": "Pick an accent colour" },
    });
    const clearButton = el("button", {
      type: "button",
      className: "btn btn-ghost btn-sm",
      text: "Use palette accent",
      hidden: !draft.accent,
    });

    const sync = (value) => {
      const valid = !value || HEX.test(value);
      text.setAttribute("aria-invalid", String(!valid));
      error.textContent = valid ? "" : "Use a hex colour such as #9a3412.";
      clearButton.hidden = !value;
      update({ accent: value }, { valid });
    };
    text.addEventListener("input", () => {
      const value = text.value.trim();
      if (HEX.test(value)) picker.value = expandHex(value);
      sync(value);
    });
    picker.addEventListener("input", () => {
      text.value = picker.value;
      sync(picker.value);
    });
    clearButton.addEventListener("click", () => {
      text.value = "";
      picker.value = expandHex(fallback) || "#9a3412";
      sync("");
      text.focus();
    });

    return el("div", { className: "ap-field" }, [
      el("label", { className: "ap-legend", attrs: { for: "ap-accent" }, text: "Accent override" }),
      el("div", { className: "ap-accent" }, [picker, text, clearButton]),
      el("p", {
        className: "hint",
        attrs: { id: "ap-accent-hint" },
        text: "Optional. Replaces the palette's accent for links, buttons and the current level. Keep it dark enough to read on the palette's background.",
      }),
      error,
    ]);
  }

  function drawOptions() {
    const layout = LAYOUT.filter((option) => supports(option.key));
    clear(
      optionsSlot,
      paletteCard(),
      supports("chat")
        ? el("section", { className: "card ap-card", attrs: { "aria-labelledby": "ap-chat-title" } }, [
            el("h3", { className: "eyebrow", attrs: { id: "ap-chat-title" }, text: "Conversation" }),
            segmented(CHAT),
          ])
        : null,
      layout.length
        ? el("section", { className: "card ap-card", attrs: { "aria-labelledby": "ap-layout-title" } }, [
            el("h3", { className: "eyebrow", attrs: { id: "ap-layout-title" }, text: "Layout" }),
            ...layout.map(segmented),
          ])
        : null,
      el("section", { className: "card ap-card", attrs: { "aria-labelledby": "ap-effects-title" } }, [
        el("h3", { className: "eyebrow", attrs: { id: "ap-effects-title" }, text: "Effects" }),
        supports("background") ? segmented(BACKGROUND) : null,
        segmented(MOTION),
      ])
    );
  }

  /* ----------------------------------------------------------- preview -- */

  // Start with the frame closest to the screen the owner is using.
  let device = window.innerWidth < 700 ? DEVICES[2] : DEVICES[0];
  const frame = el("iframe", {
    className: "ap-frame",
    title: "Preview of the visitor page with these settings",
  });
  const viewport = el("div", { className: "ap-viewport" }, [frame]);
  const stage = el("div", { className: "ap-stage is-loading" }, [
    viewport,
    el("p", { className: "ap-stage-note", attrs: { "aria-hidden": "true" }, text: "Loading preview…" }),
  ]);
  const openLink = el("a", {
    className: "btn btn-ghost btn-sm",
    attrs: { target: "_blank", rel: "noopener" },
    text: "Open in a new tab",
  });
  const deviceButtons = DEVICES.map((item) =>
    el("button", {
      type: "button",
      className: "btn btn-sm",
      text: item.label,
      attrs: { "aria-pressed": String(item === device) },
      on: {
        click: () => {
          device = item;
          for (const button of deviceButtons) {
            button.setAttribute("aria-pressed", String(button.textContent === item.label));
          }
          fit();
        },
      },
    })
  );

  frame.addEventListener("load", () => stage.classList.remove("is-loading"));

  function previewUrl(values) {
    const params = new URLSearchParams({ skin: values.skin });
    if (values.palette) params.set("palette", values.palette);
    if (values.accent && HEX.test(values.accent)) params.set("accent", values.accent);
    for (const key of ["density", "width", "sidebar", "motion", "background", "chat"]) params.set(key, values[key]);
    return `/?${params}`;
  }

  let previewTimer = null;
  let previewed = "";
  function refreshPreview({ now = false } = {}) {
    clearTimeout(previewTimer);
    const url = previewUrl(draft);
    openLink.href = url;
    if (url === previewed) return;
    previewTimer = setTimeout(() => {
      previewed = url;
      stage.classList.add("is-loading");
      frame.src = url;
    }, now ? 0 : 350);
  }

  /** Render the page at the device's real width and scale it to fit. */
  function fit() {
    if (!stage.isConnected) {
      observer.disconnect();
      return;
    }
    const room = stage.clientWidth;
    const tallest = Math.min(window.innerHeight * 0.72, 760);
    const scale = Math.min(1, room / device.width, tallest / device.height);
    frame.style.width = `${device.width}px`;
    frame.style.height = `${device.height}px`;
    frame.style.transform = `scale(${scale})`;
    viewport.style.width = `${Math.floor(device.width * scale)}px`;
    viewport.style.height = `${Math.floor(device.height * scale)}px`;
    stage.dataset.device = device.id;
  }
  const observer = new ResizeObserver(() => fit());
  observer.observe(stage);

  /* -------------------------------------------------- state and saving -- */

  const status = el("p", { className: "ap-status", attrs: { role: "status" } });
  const discardButton = el("button", {
    type: "button",
    className: "btn btn-ghost",
    text: "Discard changes",
  });
  const resetButton = el("button", {
    type: "button",
    className: "btn btn-ghost",
    text: "Reset to defaults",
  });
  const saveButton = el("button", { type: "button", className: "btn btn-primary" }, [
    icon("check"),
    "Save and publish",
  ]);
  let accentValid = true;
  const bar = el("div", { className: "ap-bar" }, [
    status,
    el("div", { className: "ap-bar-actions" }, [resetButton, discardButton, saveButton]),
  ]);

  function update(changes, { valid } = {}) {
    Object.assign(draft, changes);
    if (valid !== undefined) accentValid = valid;
    drawState();
    refreshPreview();
  }

  function drawState() {
    const dirty = !same(draft, saved);
    mount.dataset.unsaved = String(dirty);
    status.textContent = !accentValid
      ? "Fix the accent colour to save."
      : dirty
        ? "Unsaved changes. Visitors still see the published look."
        : "Published. This is what visitors see.";
    status.classList.toggle("is-dirty", dirty);
    bar.classList.toggle("is-dirty", dirty);
    saveButton.disabled = !dirty || !accentValid;
    discardButton.disabled = !dirty;
    const defaults = { ...draft, ...DEFAULTS, palette: skinById(draft.skin).colors[0]?.id || "" };
    resetButton.disabled = same(draft, defaults);
  }

  function redraw() {
    accentValid = true;
    drawThemes();
    drawOptions();
    drawState();
    refreshPreview({ now: true });
  }

  discardButton.addEventListener("click", () => {
    draft = { ...saved };
    redraw();
    toast("Changes discarded");
    saveButton.focus();
  });

  resetButton.addEventListener("click", () => {
    draft = { ...draft, ...DEFAULTS, palette: skinById(draft.skin).colors[0]?.id || "" };
    redraw();
    toast("Defaults restored in the preview. Save to publish them.");
  });

  saveButton.addEventListener(
    "click",
    guarded(async () => {
      saveButton.disabled = true;
      try {
        const result = await api.saveAppearance({ ...draft, accent: draft.accent || null });
        saved = pick(result);
        draft = { ...saved };
        drawThemes();
        drawState();
        toast(`${skinById(saved.skin).name} is live`);
      } finally {
        drawState();
      }
    })
  );

  /* ------------------------------------------------------------ layout -- */

  clear(
    mount,
    panelHead(
      "Appearance",
      "The theme every visitor sees and how it looks. Only you choose it. The preview updates as you go; nothing changes for visitors until you save."
    ),
    el("div", { className: "ap-layout" }, [
      el("div", { className: "ap-controls" }, [
        el("section", { className: "card ap-card", attrs: { "aria-labelledby": "ap-theme-title" } }, [
          el("h3", { className: "eyebrow", attrs: { id: "ap-theme-title" }, text: "Theme" }),
          el("p", {
            className: "small muted",
            text: "A whole interface: layout, interaction and style. The conversation, levels and challenges work the same in each.",
          }),
          el("div", { attrs: { role: "radiogroup", "aria-labelledby": "ap-theme-title" } }, [themeGrid]),
        ]),
        optionsSlot,
      ]),
      el("section", { className: "ap-preview", attrs: { "aria-label": "Preview" } }, [
        el("div", { className: "ap-preview-head" }, [
          el("div", { className: "ap-devices", attrs: { role: "group", "aria-label": "Preview size" } }, deviceButtons),
          openLink,
        ]),
        stage,
        el("p", {
          className: "small muted",
          text: "A working preview: ask questions and try challenges. Nothing you do in it is saved or logged.",
        }),
      ]),
    ]),
    bar
  );

  redraw();
  fit();
}

/** #abc → #aabbcc, for <input type="color">. */
function expandHex(value) {
  if (!value || !HEX.test(value)) return "";
  if (value.length === 7) return value.toLowerCase();
  return `#${[...value.slice(1)].map((char) => char + char).join("")}`.toLowerCase();
}
