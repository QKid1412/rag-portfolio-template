/**
 * Visitor Questions — what people actually asked this portfolio.
 *
 * The point of this screen is one thing: make the questions the portfolio
 * *couldn't* answer impossible to miss. Those are the missing document, the
 * mis-assigned level, the challenge that never fires. Everything else here is
 * in service of finding them.
 *
 * It is deliberately not an analytics product. Four counts, a filter, a
 * search box, and a table.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { emptyState, guarded, panelHead, toast } from "./shared.js";

/** How each conversational state reads to the owner, and what it means. */
const STATES = {
  answered: {
    label: "Answered",
    tone: "ok",
    meaning: "The portfolio had material for this.",
  },
  unknown: {
    label: "No answer",
    tone: "gap",
    meaning: "Nothing in the portfolio covered this — a gap worth filling.",
  },
  locked: {
    label: "Locked",
    tone: "locked",
    meaning: "The answer exists, but this visitor hadn't unlocked it yet.",
  },
  empty: {
    label: "Nothing indexed",
    tone: "gap",
    meaning: "There were no documents to search at the time.",
  },
  error: {
    label: "Error",
    tone: "gap",
    meaning: "The lookup failed — usually a provider or setup problem.",
  },
};

const FILTERS = [
  { value: "all", label: "Everything" },
  { value: "unanswered", label: "Unanswered" },
  { value: "unknown", label: "Gaps only" },
  { value: "locked", label: "Locked" },
  { value: "answered", label: "Answered" },
];

const RANGES = [
  { value: "", label: "All time" },
  { value: "1", label: "Today" },
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
];

/**
 * What the retrieval actually found, in the owner's terms. "weak" on an
 * unanswered question is the actionable one: related material exists, but
 * nothing in it answers — usually a document worth one more paragraph.
 */
const EVIDENCE = {
  strong: "A direct match in your documents.",
  weak: "Related material, but nothing that actually answers it — a document worth extending.",
  none: "Nothing related anywhere in what they could search.",
  locked: "A clear match in a level they hadn't unlocked.",
  profile: "Answered from your profile headline and bio.",
  contact: "Answered with your contact links.",
};

function describeState(state) {
  return STATES[state] || STATES.answered;
}

function formatWhen(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

/* ----------------------------------------------------------- summary --- */

function statTile(label, value, emphasis = false) {
  return el("div", { className: `stat${emphasis ? " is-gap" : ""}` }, [
    el("span", { className: "stat-value", text: String(value) }),
    el("span", { className: "stat-label", text: label }),
  ]);
}

function renderStats(stats) {
  return el("div", { className: "stat-grid", style: "margin-bottom:1.5rem" }, [
    statTile("Today", stats.today),
    statTile("This week", stats.this_week),
    statTile("Answered", stats.answered),
    // The one number that should pull the eye, because it is the one that
    // tells the owner to go and do something.
    statTile("Unanswered", stats.unanswered, stats.unanswered > 0),
  ]);
}

/**
 * Questions more than one visitor asked. Three people asking the same thing
 * the portfolio can't answer is a much stronger signal than one.
 */
function renderRepeats(stats, onPick) {
  if (!stats.most_asked?.length) return null;

  return el("div", { className: "card" }, [
    el("p", { className: "eyebrow", text: "Asked more than once" }),
    el(
      "div",
      { className: "repeat-list" },
      stats.most_asked.map((item) =>
        el(
          "button",
          {
            type: "button",
            className: "repeat-item",
            on: { click: () => onPick(item.question) },
          },
          [
            el("span", { className: "repeat-count", text: `×${item.count}` }),
            el("span", { text: item.question }),
          ]
        )
      )
    ),
  ]);
}

/* ------------------------------------------------------------- table --- */

function renderRow(record, levelNames, onOpen) {
  const state = describeState(record.state);
  const levels = record.level_ids
    .map((id) => levelNames.get(id) || id)
    .filter(Boolean);

  return el(
    "button",
    {
      type: "button",
      className: "question-row",
      on: { click: () => onOpen(record) },
    },
    [
      el("span", { className: "question-text", text: record.question }),
      el("span", { className: "question-meta" }, [
        el("span", { className: `pill pill-${state.tone}`, text: state.label }),
        levels.length
          ? el("span", { className: "small muted", text: levels.join(", ") })
          : null,
        el("span", { className: "question-when", text: formatWhen(record.asked_at) }),
      ]),
    ]
  );
}

function renderDetail(record, levelNames, documentNames) {
  const state = describeState(record.state);
  const levels = record.level_ids.map((id) => levelNames.get(id) || id);
  const documents = record.document_ids.map((id) => documentNames.get(id) || id);

  return el("div", { className: "question-detail" }, [
    el("p", { className: "eyebrow", text: "The question" }),
    el("p", { className: "question-detail-text", text: record.question }),

    el("dl", { className: "detail-grid" }, [
      el("dt", { text: "Asked" }),
      el("dd", { text: formatWhen(record.asked_at) }),

      el("dt", { text: "Outcome" }),
      el("dd", {}, [
        el("span", { className: `pill pill-${state.tone}`, text: state.label }),
        el("span", { className: "small muted", text: ` ${state.meaning}` }),
      ]),

      ...(EVIDENCE[record.evidence]
        ? [el("dt", { text: "Evidence" }), el("dd", { text: EVIDENCE[record.evidence] })]
        : []),

      el("dt", { text: "Visitor" }),
      el("dd", { className: "mono", text: record.visitor || "not recorded" }),

      ...(levels.length
        ? [el("dt", { text: "Levels drawn on" }), el("dd", { text: levels.join(", ") })]
        : []),

      ...(documents.length
        ? [
            el("dt", { text: "Documents used" }),
            el("dd", { text: documents.join(", ") }),
          ]
        : []),
    ]),

    record.answered
      ? null
      : el("div", { className: "notice" }, [
          icon("info"),
          el("div", {}, [
            el("p", { text: "This is a gap you can close." }),
            el("p", {
              className: "small",
              text:
                record.state === "locked"
                  ? "The material exists but sits behind a level this visitor hadn't opened. If it should be easier to reach, move the document or soften the unlock rule."
                  : "Nothing in the portfolio covered this. Add a document, or extend an existing one, and it will be answerable next time.",
            }),
          ]),
        ]),
  ]);
}

/* ------------------------------------------------------------ section -- */

export async function renderQuestions(mount, { goTo } = {}) {
  const [levelsPayload, documentsPayload] = await Promise.all([
    api.levels(),
    api.documents(),
  ]);

  const levelNames = new Map(
    levelsPayload.levels.map((level) => [level.id, level.name])
  );
  const documentNames = new Map(
    documentsPayload.documents.map((doc) => [doc.id, doc.display_name || doc.filename])
  );

  const searchInput = el("input", {
    type: "search",
    attrs: { placeholder: "Search questions…", "aria-label": "Search questions" },
  });

  const statusSelect = el(
    "select",
    { attrs: { "aria-label": "Filter by outcome" } },
    FILTERS.map((item) => el("option", { value: item.value, text: item.label }))
  );

  const rangeSelect = el(
    "select",
    { attrs: { "aria-label": "Filter by date" } },
    RANGES.map((item) => el("option", { value: item.value, text: item.label }))
  );

  const statsMount = el("div");
  const repeatsMount = el("div");
  const listMount = el("div", { className: "question-list" });
  const detailMount = el("div", { className: "question-detail-mount" });

  function openDetail(record) {
    clear(detailMount, renderDetail(record, levelNames, documentNames));
    detailMount.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  const load = guarded(async () => {
    const payload = await api.visitorQuestions({
      search: searchInput.value.trim(),
      status: statusSelect.value,
      days: rangeSelect.value ? Number(rangeSelect.value) : null,
    });

    clear(statsMount, renderStats(payload.stats));
    clear(
      repeatsMount,
      renderRepeats(payload.stats, (question) => {
        searchInput.value = question;
        load();
      })
    );
    clear(detailMount);

    if (!payload.questions.length) {
      clear(
        listMount,
        payload.stats.total
          ? emptyState(
              "compass",
              "Nothing matches those filters",
              "Try a wider date range, or clear the search."
            )
          : emptyState(
              "compass",
              "No questions yet",
              "Once visitors start asking, what they wanted to know shows up here — and so does everything this portfolio couldn't answer."
            )
      );
      return;
    }

    clear(
      listMount,
      ...payload.questions.map((record) =>
        renderRow(record, levelNames, openDetail)
      )
    );
  });

  // Debounced so typing doesn't fire a request per keystroke.
  let typing = null;
  searchInput.addEventListener("input", () => {
    clearTimeout(typing);
    typing = setTimeout(load, 250);
  });
  statusSelect.addEventListener("change", load);
  rangeSelect.addEventListener("change", load);

  const clearLog = guarded(async () => {
    if (!window.confirm("Delete every recorded question? This can't be undone.")) {
      return;
    }
    await api.clearVisitorQuestions();
    toast("Question history cleared");
    await load();
  });

  clear(
    mount,
    panelHead(
      "Visitor questions",
      "What people asked, and — more usefully — what this portfolio couldn't answer."
    ),

    statsMount,
    repeatsMount,

    el("div", { className: "filter-bar" }, [
      searchInput,
      statusSelect,
      rangeSelect,
      el(
        "button",
        {
          type: "button",
          className: "btn btn-danger btn-sm",
          style: "margin-left:auto",
          on: { click: clearLog },
        },
        [icon("trash", { size: "sm" }), "Clear history"]
      ),
    ]),

    listMount,
    detailMount
  );

  await load();
}
