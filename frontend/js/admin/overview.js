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
      text: "Knowledge mode is on: every document is searchable and progression is hidden. Level configuration is preserved.",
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
      text: `${overview.unassigned_documents} document(s) aren't assigned to a level, so they fall back to the first one.`,
      action: ["Documents", "documents"],
    });
  }
  if (overview.levels_enabled && levels.length > 1 && !overview.challenges) {
    warnings.push({
      text: "No challenge questions are configured, so every level is open from the start. Add questions to turn on progression.",
      action: ["Levels", "levels"],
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
      stat(overview.levels, "Levels"),
      stat(overview.challenges, "Questions"),
      stat(overview.contacts, "Contacts"),
      stat(overview.questions_total, "Visitor questions"),
    ]),

    el("div", { className: "card" }, [
      el("div", { className: "status-row" }, [
        el("span", { className: "status-label", text: "Product mode" }),
        el("span", {
          className: `pill ${overview.levels_enabled ? "pill-ok" : "pill-warn"}`,
          text: overview.levels_enabled ? "Portfolio · levels enforced" : "Knowledge · all open",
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
          el("p", { text: "Everything is configured. Visitors can explore and unlock." }),
        ]),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Progression structure" }),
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
                el("span", { className: "status-value", text: describeUnlock(level, levels) }),
                el("span", {
                  className: "pill pill-off",
                  text: `${level.challenges.length} question${level.challenges.length === 1 ? "" : "s"}`,
                }),
              ])
            )
          )
        : el("p", { className: "small muted", text: "No levels configured." }),
    ]),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Engine" }),
      el("div", { style: "margin-top:.75rem" }, [
        el("div", { className: "status-row" }, [
          el("span", { className: "status-label", text: "Answering with" }),
          el("span", {
            className: `pill ${ai.effective_provider === "openai" ? "pill-ok" : "pill-warn"}`,
            text: ai.effective_provider === "openai" ? `OpenAI · ${ai.model}` : "Local processor",
          }),
        ]),
        el("div", { className: "status-row" }, [
          el("span", { className: "status-label", text: "API key" }),
          el("span", {
            className: `pill ${ai.api_key_configured ? "pill-ok" : "pill-off"}`,
            text: ai.api_key_configured ? "configured" : "not set",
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

function describeUnlock(level, levels) {
  const source = levels.find((item) => item.id === level.unlock.level_id);
  if (level.unlock.type === "always") return "open from the start";
  if (!source) return "open from the start";
  // The server opens a level whose source has nothing to prove, so say so
  // rather than describe a gate that isn't there.
  if (!source.challenges?.length) return `open — ${source.name} has no questions yet`;
  if (level.unlock.type === "challenges") {
    return `${level.unlock.required_correct} correct in ${source.name}`;
  }
  return `complete ${source.name}`;
}
