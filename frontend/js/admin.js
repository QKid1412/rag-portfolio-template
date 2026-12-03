/** Console entry point: tab routing and section mounting. */

import { api } from "./core/api.js";
import { clear, el, qs } from "./core/dom.js";
import { icon } from "./core/icons.js";
import { createThemePicker } from "./core/theme.js";
import { renderAI } from "./admin/ai.js";
import { renderBranding } from "./admin/branding.js";
import { renderDocuments } from "./admin/documents.js";
import { renderFooterSection } from "./admin/footer.js";
import { renderLevels } from "./admin/levels.js";
import { renderOverview } from "./admin/overview.js";
import { renderQuestions } from "./admin/questions.js";
import { renderSettings } from "./admin/settings.js";
import { renderSetup } from "./admin/setup.js";
import { handleAuthError, skeletonList } from "./admin/shared.js";

/** Grouped so the console reads as a product, not a list of forms. */
const SECTIONS = [
  { id: "overview", label: "Dashboard", icon: "compass", group: "", render: renderOverview },
  { id: "setup", label: "Quick setup", icon: "sparkles", group: "", render: renderSetup },

  { id: "branding", label: "Profile & theme", icon: "palette", group: "Portfolio", render: renderBranding },
  { id: "footer", label: "Footer", icon: "quote", group: "Portfolio", render: renderFooterSection },

  { id: "documents", label: "Documents", icon: "fileText", group: "Knowledge", render: renderDocuments },
  { id: "levels", label: "Levels & questions", icon: "layers", group: "Knowledge", render: renderLevels },
  { id: "questions", label: "Visitor questions", icon: "quote", group: "Knowledge", render: renderQuestions },

  { id: "ai", label: "Provider & key", icon: "cpu", group: "AI", render: renderAI },

  { id: "settings", label: "Product mode", icon: "settings", group: "Settings", render: renderSettings },
];

const tabsEl = qs("#admin-tabs");
const panelEl = qs("#panel-content");
const buttons = new Map();

/** Read the section from the URL hash so a console view is linkable. */
function currentSection() {
  const id = window.location.hash.replace("#", "");
  return SECTIONS.some((section) => section.id === id) ? id : SECTIONS[0].id;
}

async function show(sectionId, { focus = false } = {}) {
  const section = SECTIONS.find((item) => item.id === sectionId) || SECTIONS[0];

  for (const [id, button] of buttons) {
    button.setAttribute("aria-selected", String(id === section.id));
    button.tabIndex = id === section.id ? 0 : -1;
  }

  clear(panelEl, skeletonList(3));
  if (focus) qs("#panel").focus();

  try {
    await section.render(panelEl, { goTo });
  } catch (error) {
    if (handleAuthError(error)) return;
    clear(
      panelEl,
      el("div", { className: "notice" }, [
        icon("alert"),
        el("div", {}, [
          el("p", { text: `Couldn't load ${section.label}.` }),
          el("p", { className: "small", text: error.message }),
          el(
            "button",
            {
              type: "button",
              className: "btn btn-sm",
              style: "margin-top:.5rem",
              on: { click: () => show(section.id) },
            },
            [icon("refresh", { size: "sm" }), "Try again"]
          ),
        ]),
      ])
    );
  }
}

function goTo(sectionId) {
  window.location.hash = sectionId;
}

function buildTabs() {
  const items = [];
  let lastGroup = null;

  for (const section of SECTIONS) {
    if (section.group && section.group !== lastGroup) {
      items.push(
        el("li", { className: "admin-group", attrs: { role: "presentation" } }, [
          el("span", { className: "eyebrow", text: section.group }),
        ])
      );
      lastGroup = section.group;
    }

    const button = el(
      "button",
      {
        type: "button",
        className: "admin-tab",
        attrs: { role: "tab", "aria-selected": "false", id: `tab-${section.id}` },
        on: { click: () => goTo(section.id) },
      },
      [icon(section.icon, { size: "sm" }), section.label]
    );
    buttons.set(section.id, button);
    items.push(el("li", { attrs: { role: "presentation" } }, [button]));
  }

  clear(tabsEl, ...items);

  // Arrow-key navigation between tabs, as the tablist pattern expects.
  tabsEl.addEventListener("keydown", (event) => {
    const keys = ["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"];
    if (!keys.includes(event.key)) return;
    event.preventDefault();

    const ids = SECTIONS.map((section) => section.id);
    const index = ids.indexOf(currentSection());
    const delta = ["ArrowDown", "ArrowRight"].includes(event.key) ? 1 : -1;
    const next = ids[(index + delta + ids.length) % ids.length];
    goTo(next);
    buttons.get(next)?.focus();
  });
}

function init() {
  qs("#masthead-actions").prepend(createThemePicker());

  qs("#logout").addEventListener("click", async () => {
    try {
      await api.logout();
    } catch {
      /* Sign out locally regardless of what the server says. */
    }
    window.location.assign("/");
  });

  buildTabs();
  window.addEventListener("hashchange", () => show(currentSection(), { focus: true }));
  show(currentSection());
}

init();
