/**
 * Settings: the product-mode switch.
 *
 * This is a real backend setting, not a UI preference — retrieval consults it
 * on every query. Switching modes never deletes tier or document assignments,
 * so it is fully reversible.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { guarded, panelHead, toast } from "./shared.js";

const MODES = [
  {
    id: "portfolio",
    enabled: true,
    name: "Portfolio mode",
    tagline: "Portfolio first, more to explore",
    description:
      "The public tiers are open to everyone. Optional tiers open when a visitor answers their questions, and invitation tiers only for people you invite. Retrieval is limited to what each visitor can open.",
    points: [
      "Public tiers always open",
      "Optional tiers opened by their questions",
      "Invitation tiers only for invited people",
    ],
  },
  {
    id: "knowledge",
    enabled: false,
    name: "Knowledge mode",
    tagline: "Ask anything",
    description:
      "Questions are switched off: public and optional tiers are searchable straight away — the classic chat-with-my-documents experience. Invitation tiers still need an invitation.",
    points: [
      "No questions asked",
      "Optional tiers open to everyone",
      "Invitation tiers stay private",
    ],
  },
];

export async function renderSettings(mount) {
  let current = await api.settings();

  const body = el("div", { className: "mode-grid" });

  const choose = guarded(async (levelsEnabled) => {
    if (levelsEnabled === current.settings.levels_enabled) return;
    current = await api.saveSettings({ levels_enabled: levelsEnabled });
    toast(
      levelsEnabled
        ? "Portfolio mode on — tiers are enforced"
        : "Knowledge mode on — questions are off"
    );
    draw();
  });

  function draw() {
    const active = current.settings.levels_enabled;
    clear(
      body,
      ...MODES.map((mode) => {
        const selected = mode.enabled === active;
        return el(
          "button",
          {
            type: "button",
            className: `mode-card${selected ? " is-selected" : ""}`,
            attrs: { "aria-pressed": String(selected) },
            on: { click: () => choose(mode.enabled) },
          },
          [
            el("div", { className: "mode-head" }, [
              el("span", { className: "eyebrow", text: mode.tagline }),
              selected
                ? el("span", { className: "pill pill-ok" }, [
                    icon("check", { size: "sm" }),
                    "Active",
                  ])
                : null,
            ]),
            el("h3", { className: "mode-name", text: mode.name }),
            el("p", { className: "small muted", text: mode.description }),
            el(
              "ul",
              { className: "mode-points" },
              mode.points.map((point) =>
                el("li", {}, [icon("check", { size: "sm" }), el("span", { text: point })])
              )
            ),
          ]
        );
      })
    );
  }

  const sources = el("input", {
    type: "checkbox",
    checked: current.settings.show_sources !== false,
    on: {
      change: guarded(async () => {
        current = await api.saveSettings({ show_sources: sources.checked });
        toast(
          current.settings.show_sources
            ? "Sources on — answers show where they came from"
            : "Sources off — answers no longer include document names or excerpts"
        );
      }),
    },
  });

  clear(
    mount,
    panelHead(
      "Answers & mode",
      "Whether optional tiers ask their questions, and whether answers show their sources. Enforced by the retrieval layer, not just the interface."
    ),
    body,
    el("div", { className: "notice" }, [
      icon("info"),
      el("p", {
        text: "Switching to knowledge mode keeps every tier, question, invitation, and document assignment intact. Switch back at any time and everything resumes exactly as configured.",
      }),
    ]),
    el("div", { className: "card", style: "margin-top:1.5rem" }, [
      el("p", { className: "eyebrow", text: "Sources" }),
      el("label", { className: "inline-check", style: "margin-top:.75rem" }, [
        sources,
        el("span", { text: "Show sources under answers" }),
      ]),
      el("p", {
        className: "small muted",
        text: "When off, the server stops sending document names and excerpts with answers at all; they aren't just hidden. Your question log still records which documents answered.",
      }),
    ])
  );
  draw();
}
