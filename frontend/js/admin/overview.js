/** Overview: what exists, what's configured, and anything that needs attention. */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { panelHead } from "./shared.js";

export async function renderOverview(mount, { goTo }) {
  const [overview, levelsPayload] = await Promise.all([api.overview(), api.levels()]);
  const levels = levelsPayload.levels;
  const ai = overview.ai;

  const stat = (value, label) =>
    el("div", { className: "stat" }, [
      el("span", { className: "stat-value", text: String(value) }),
      el("span", { className: "stat-label", text: label }),
    ]);

  const warnings = [];
  if (!overview.levels_enabled) {
    warnings.push({
      text: "Knowledge mode is on: questions are switched off and optional tiers are open to everyone. Invitation tiers still need an invitation. Tier configuration is preserved.",
      action: ["Product mode", "settings"],
    });
  }
  if (!overview.documents) {
    warnings.push({
      text: "No documents indexed yet — visitors have nothing to discover.",
      action: ["Documents", "documents"],
    });
  }
  if (overview.unassigned_documents) {
    warnings.push({
      text: `${overview.unassigned_documents} document(s) have no tier. Those without one belong to the first public tier; those whose tier was deleted stay closed until you move them.`,
      action: ["Documents", "documents"],
    });
  }
  const closedForGood = levels.filter(
    (level) =>
      level.enabled !== false &&
      level.access === "challenge" &&
      !(level.challenges || []).some((question) => question.enabled !== false)
  );
  if (overview.levels_enabled && closedForGood.length) {
    warnings.push({
      text: `${closedForGood.map((level) => `“${level.name}”`).join(", ")} ${
        closedForGood.length === 1 ? "is" : "are"
      } optional but ${closedForGood.length === 1 ? "has" : "have"} no questions, so nobody can open ${
        closedForGood.length === 1 ? "it" : "them"
      } yet.`,
      action: ["Access tiers", "levels"],
    });
  }
  if (!levels.some((level) => level.access === "public" && level.enabled !== false) && levels.length) {
    warnings.push({
      text: "There's no public tier, so a new visitor can't read anything.",
      action: ["Access tiers", "levels"],
    });
  }
  if (ai.reindex_required) {
    warnings.push({
      text: "The embedding model changed since the index was built. Re-index before trusting retrieval.",
      action: ["AI configuration", "ai"],
    });
  }
  if (overview.questions_unanswered) {
    // Not a misconfiguration — a to-do list written by the visitors
    // themselves, which makes it the most actionable thing on this page.
    warnings.push({
      text: `${overview.questions_unanswered} question${
        overview.questions_unanswered === 1 ? "" : "s"
      } went unanswered. Each one is a gap you could close.`,
      action: ["Visitor questions", "questions"],
    });
  }

  clear(
    mount,
    panelHead("Overview", "The state of this portfolio at a glance."),

    el("div", { className: "stat-grid" }, [
      stat(overview.documents, "Documents"),
      stat(overview.total_chunks, "Searchable chunks"),
      stat(overview.levels, "Tiers"),
      stat(overview.challenges, "Questions"),
      stat(overview.contacts, "Contacts"),
      stat(overview.questions_total, "Visitor questions"),
    ]),

    el("div", { className: "card" }, [
      el("div", { className: "status-row" }, [
        el("span", { className: "status-label", text: "Product mode" }),
        el("span", {
          className: `pill ${overview.levels_enabled ? "pill-ok" : "pill-warn"}`,
          text: overview.levels_enabled ? "Portfolio · tiers enforced" : "Knowledge · questions off",
        }),
      ]),
    ]),

    warnings.length
      ? el(
          "div",
          { style: "display:flex;flex-direction:column;gap:.75rem" },
          warnings.map((warning) =>
            el("div", { className: "notice" }, [
              icon("alert"),
              el("div", {}, [
                el("p", { text: warning.text }),
                el(
                  "button",
                  {
                    type: "button",
                    className: "btn btn-sm",
                    style: "margin-top:.5rem",
                    on: { click: () => goTo(warning.action[1]) },
                  },
                  [`Go to ${warning.action[0]}`]
                ),
              ]),
            ])
          )
        )
      : el("div", { className: "notice" }, [
          icon("checkCircle"),
          el("p", { text: "Everything is configured." }),
        ]),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Access tiers" }),
      levels.length
        ? el(
            "div",
            { style: "margin-top:.75rem" },
            levels.map((level, index) =>
              el("div", { className: "status-row" }, [
                el("span", { className: "status-label" }, [
                  el("span", { className: "eyebrow", text: String(index + 1).padStart(2, "0") }),
                  ` ${level.name}`,
                ]),
                el("span", { className: "status-value", text: describeAccess(level) }),
              ])
            )
          )
        : el("p", { className: "small muted", text: "No tiers configured: everything is public." }),
    ]),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Engine" }),
      el("div", { style: "margin-top:.75rem" }, [
        el("div", { className: "status-row" }, [
          el("span", { className: "status-label", text: "Answering with" }),
          answeringPill(ai),
        ]),
        el("div", { className: "status-row" }, [
          el("span", { className: "status-label", text: "API keys" }),
          el("span", {
            className: `pill ${configuredCount(ai) ? "pill-ok" : "pill-off"}`,
            text: configuredCount(ai) ? configuredLabels(ai) : "not set",
          }),
        ]),
        el("div", { className: "status-row" }, [
          el("span", { className: "status-label", text: "Local processor" }),
          el("span", {
            className: `pill ${ai.local_processor_available ? "pill-ok" : "pill-off"}`,
            text: ai.local_processor_available ? "available" : "disabled",
          }),
        ]),
        el("div", { className: "status-row" }, [
          el("span", { className: "status-label", text: "Active theme" }),
          el("span", { className: "status-value", text: overview.theme }),
        ]),
      ]),
    ])
  );
}

/** One line on who can open a tier, matching what the server enforces. */
/** Which provider answers, and its model. Labels come from the server. */
function answeringPill(ai) {
  const id = ai.active_provider || ai.effective_provider;
  const active = (ai.providers || []).find((p) => p.id === id);
  return el("span", {
    className: `pill ${active ? "pill-ok" : "pill-warn"}`,
    text: active ? `${active.label} · ${active.model}` : "Local processor",
  });
}

function configuredCount(ai) {
  return (ai.providers || []).filter((p) => p.configured).length;
}

function configuredLabels(ai) {
  return (ai.providers || [])
    .filter((p) => p.configured)
    .map((p) => p.label)
    .join(", ");
}

function describeAccess(level) {
  if (level.enabled === false) return "disabled · its documents are offline";
  if (level.access === "public") return "public · open to everyone";
  if (level.access === "invitation") return "invitation only";
  const total = (level.challenges || []).filter((q) => q.enabled !== false).length;
  if (!total) return "optional · no questions yet, so closed";
  const needed = level.require_all ? total : Math.min(level.required_correct || 1, total);
  const parts = [`optional · ${needed} of ${total} answers`];
  if (level.access_days) parts.push(`${level.access_days} days`);
  if (level.listed === false) parts.push("unlisted");
  return parts.join(" · ");
}
