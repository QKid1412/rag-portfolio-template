/**
 * Access tiers: what visitors can open, and how.
 *
 *   Public      the professional portfolio — always open, never a question
 *   Optional    "Explore more": opened by answering the tier's own questions
 *   Invitation  only for people holding an invitation (Access & Sharing →
 *               Invitations)
 *
 * The whole list is edited locally and saved as one replacement, which keeps
 * ordering and ids consistent — a per-field PATCH API would let a rename and
 * a reference drift apart mid-edit. Access itself is enforced on the server;
 * nothing here decides what a visitor can read.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import {
  field,
  guarded,
  moveButtons,
  panelHead,
  select,
  skeletonList,
  slugify,
  textArea,
  textInput,
  toast,
} from "./shared.js";

// Newly added questions default to short text, which is the most common kind
// and the only one that needs no extra configuration to be valid.
const NEW_QUESTION = { type: "short_text", prompt: "", expected: "", hint: "" };

// Something only people who know the owner can answer, to start from.
const FIRST_QUESTIONS = [
  { prompt: "When is my birthday?", placeholder: "May 12" },
  { prompt: "What's my favourite colour?", placeholder: "blue | 蓝色" },
];

const ACCESS_TYPES = [
  { value: "public", label: "Public — open to everyone" },
  { value: "challenge", label: "Optional — opened by answering questions" },
  { value: "invitation", label: "Invitation only" },
];

const ACCESS_HELP = {
  public: "The professional portfolio. Always open; no questions are asked.",
  challenge:
    "Shown with a lock on the home page and under “Explore more”. Visitors answer its questions to open it. Answers can be guessed or passed on, so keep what must stay private in an invitation tier.",
  invitation:
    "Invisible to everyone else. Opened only by an invitation you create in Access & Sharing → Invitations.",
};

const QUESTION_TYPES = [
  { value: "short_text", label: "Short text" },
  { value: "yes_no", label: "Yes / No" },
  { value: "number", label: "Number" },
  { value: "multiple_choice", label: "Multiple choice" },
  { value: "free_text", label: "Free text (graded by the model)" },
];

/** What the expected-answer field means for each question type. */
const EXPECTED_HELP = {
  short_text: "Small differences in wording are fine, and dates can be written any way. Separate several right answers with “|”: blue | 蓝色.",
  yes_no: "Enter yes or no.",
  number: "A number. Set a tolerance to accept nearby answers.",
  multiple_choice: "Pick the correct option below.",
  free_text: "A model judges the visitor's answer against this. Never sent to the browser.",
};

export async function renderLevels(mount) {
  const editor = el("div", { className: "level-editor" }, [skeletonList(3)]);
  let levels = [];

  const saveButton = el(
    "button",
    { type: "button", className: "btn btn-primary", on: { click: () => save() } },
    [icon("check"), "Save tiers"]
  );

  const addButton = el(
    "button",
    { type: "button", className: "btn", on: { click: () => addLevel() } },
    [icon("plus"), "Add tier"]
  );

  clear(
    mount,
    panelHead(
      "Access tiers",
      "A tier is a named set of documents and who can open it. Keep your professional portfolio public. Optional tiers let curious visitors open more by answering a question or two; invitation tiers are for people you choose. Anything that must stay private belongs in an invitation tier — questions can be guessed or shared."
    ),
    el("div", { className: "section-actions" }, [addButton, saveButton]),
    editor
  );

  const markUnsaved = () => (mount.dataset.unsaved = "true");
  mount.addEventListener("input", markUnsaved);
  mount.addEventListener("change", markUnsaved);

  const save = guarded(async () => {
    saveButton.disabled = true;
    try {
      const payload = levels.map((level, index) => ({ ...level, order: index + 1 }));
      const result = await api.saveLevels(payload);
      levels = result.levels;
      delete mount.dataset.unsaved;
      toast("Tiers saved");
      render();
    } finally {
      saveButton.disabled = false;
    }
  });

  function addLevel() {
    const hasPublic = levels.some((level) => level.access === "public");
    const name = hasPublic ? "Beyond work" : "Professional";
    levels.push({
      id: uniqueId(slugify(name)),
      name,
      subtitle: hasPublic ? "Explore more" : "",
      description: "",
      order: levels.length + 1,
      accent: null,
      access: hasPublic ? "challenge" : "public",
      listed: true,
      required_correct: 1,
      require_all: false,
      access_days: null,
      daily_tries: 3,
      suggested_questions: [],
      enabled: true,
      challenges: [],
    });
    markUnsaved();
    render();
  }

  function uniqueId(base) {
    let candidate = base;
    let n = 2;
    const taken = new Set(levels.map((level) => level.id));
    while (taken.has(candidate)) candidate = `${base}-${n++}`;
    return candidate;
  }

  function move(index, delta) {
    const target = index + delta;
    if (target < 0 || target >= levels.length) return;
    [levels[index], levels[target]] = [levels[target], levels[index]];
    markUnsaved();
    render();
  }

  function render() {
    if (!levels.length) {
      clear(
        editor,
        el("div", { className: "empty-state" }, [
          icon("layers"),
          el("p", { text: "No tiers yet" }),
          el("p", {
            className: "small",
            text: "Without tiers every document is searchable by everyone. Add a public tier first.",
          }),
        ])
      );
      return;
    }
    const warnings = [];
    if (!levels.some((level) => level.access === "public" && level.enabled !== false)) {
      warnings.push(
        "There's no enabled public tier, so visitors start with nothing open and documents without a tier stay closed."
      );
    }
    clear(
      editor,
      ...warnings.map((text) =>
        el("div", { className: "notice" }, [icon("alert"), el("p", { className: "small", text })])
      ),
      ...levels.map((level, index) => levelBlock(level, index))
    );
  }

  function levelBlock(level, index) {
    const nameInput = textInput(level.name, { maxlength: "80" });
    nameInput.addEventListener("input", () => {
      level.name = nameInput.value;
      title.textContent = nameInput.value || "Untitled";
    });

    const subtitleInput = textInput(level.subtitle || "", { maxlength: "120" });
    subtitleInput.addEventListener("input", () => (level.subtitle = subtitleInput.value));

    const descriptionInput = textArea(level.description || "", 2, { maxlength: "600" });
    descriptionInput.addEventListener("input", () => (level.description = descriptionInput.value));

    const starters = textArea((level.suggested_questions || []).join("\n"), 3, { maxlength: "1600" });
    starters.addEventListener("input", () => {
      level.suggested_questions = starters.value
        .split("\n")
        .map((line) => line.trim().slice(0, 200))
        .filter(Boolean)
        .slice(0, 8);
    });

    const title = el("span", { className: "level-block-title", text: level.name || "Untitled" });

    if (level.enabled === undefined) level.enabled = true;
    const enabled = el("input", { type: "checkbox", checked: level.enabled });
    enabled.addEventListener("change", () => {
      level.enabled = enabled.checked;
      block.classList.toggle("is-disabled", !enabled.checked);
    });

    const block = el("div", {
      className: `level-block${level.enabled ? "" : " is-disabled"}`,
    });

    block.append(
      el("div", { className: "level-block-head" }, [
        el("span", { className: "eyebrow", text: String(index + 1).padStart(2, "0") }),
        title,
        el("span", { className: "pill pill-off", text: level.id }),
        el("label", { className: "inline-check", attrs: { title: "Disabled tiers are hidden and their documents become unsearchable" } }, [
          enabled,
          el("span", { className: "small", text: "Enabled" }),
        ]),
        el("div", { style: "margin-left:auto;display:flex;gap:.25rem" }, [
          ...moveButtons(level.name, index, levels.length, (step) => move(index, step)),
          el(
            "button",
            {
              type: "button",
              className: "btn btn-danger btn-sm",
              attrs: { "aria-label": `Delete ${level.name}` },
              on: {
                click: () => {
                  if (!confirm(`Delete “${level.name}”? Its documents stay closed until you move them to another tier.`)) return;
                  levels.splice(index, 1);
                  markUnsaved();
                  render();
                },
              },
            },
            [icon("trash", { size: "sm" })]
          ),
        ]),
      ]),

      el("div", { className: "level-block-body" }, [
        el("div", { className: "grid-2" }, [
          field("Name", nameInput, "Shown to visitors, e.g. “Life”. For two languages write “Life | 生活”; each visitor sees theirs."),
          field("Subtitle", subtitleInput, "A plain-language label, e.g. “Explore more”"),
        ]),
        field("Description", descriptionInput),
        field(
          "Suggested questions",
          starters,
          "One per line, up to 8, offered on the home page under this tier's name. Shown once the tier is open."
        ),
        accessEditor(level),
      ])
    );
    return block;
  }

  /** Access type, and for optional tiers how they open and their questions. */
  function accessEditor(level) {
    level.access = level.access || "public";
    const typeSelect = select(ACCESS_TYPES, level.access);
    const help = el("span", { className: "hint" });

    const listed = el("input", { type: "checkbox", checked: level.listed !== false });
    listed.addEventListener("change", () => (level.listed = listed.checked));

    const requireAll = el("input", { type: "checkbox", checked: Boolean(level.require_all) });
    const countInput = el("input", {
      type: "number",
      value: String(level.required_correct || 1),
      attrs: { min: "1", max: "50" },
    });
    const daysInput = el("input", {
      type: "number",
      value: level.access_days ? String(level.access_days) : "",
      attrs: { min: "1", max: "3650", placeholder: "No limit" },
    });

    const triesInput = el("input", {
      type: "number",
      value: String(level.daily_tries ?? 3),
      attrs: { min: "0", max: "100" },
    });

    const countField = field("Correct answers needed", countInput, "Out of this tier's enabled questions.");
    const challengeBox = el("div", {}, [
      el("label", { className: "inline-check" }, [
        listed,
        el("span", { text: "Show it to visitors, with a lock" }),
      ]),
      el("p", {
        className: "hint",
        text: "Unchecked, the tier stays out of sight until someone opens it — for example with a question you've told them about.",
      }),
      el("div", { className: "grid-2" }, [
        el("div", {}, [
          countField,
          el("label", { className: "inline-check" }, [
            requireAll,
            el("span", { className: "small", text: "Require every question" }),
          ]),
        ]),
        field(
          "Wrong answers allowed a day",
          triesInput,
          "Per visitor, for all of this tier's questions together. After that no answer counts until the next day (midnight UTC). 0 means no limit."
        ),
      ]),
      field("Access lasts (days)", daysInput, "Leave blank to keep it open for as long as the visitor keeps their progress."),
      challengesEditor(level),
    ]);
    const invitationNote = el("p", {
      className: "small muted",
      text: "Create invitations for this tier in Access & Sharing → Invitations. You can also reserve single documents for one invitation in Knowledge → Documents.",
    });
    const leftover = (level.challenges || []).length
      ? el("p", {
          className: "small muted",
          text: `${level.challenges.length} question${level.challenges.length === 1 ? " is" : "s are"} kept here from an earlier setup. Public and invitation tiers never ask them; switch to Optional to use them.`,
        })
      : null;

    function sync() {
      level.access = typeSelect.value;
      level.require_all = requireAll.checked;
      level.required_correct = Math.max(1, Number(countInput.value) || 1);
      level.access_days = Number(daysInput.value) > 0 ? Math.round(Number(daysInput.value)) : null;
      const tries = Math.round(Number(triesInput.value));
      // An emptied field is not "no limit".
      level.daily_tries = triesInput.value.trim() && tries >= 0 ? Math.min(tries, 100) : 3;
      help.textContent = ACCESS_HELP[level.access];
      challengeBox.hidden = level.access !== "challenge";
      invitationNote.hidden = level.access !== "invitation";
      countField.hidden = level.require_all;
      if (leftover) leftover.hidden = level.access === "challenge";
    }
    for (const control of [typeSelect, requireAll, countInput, daysInput, triesInput]) {
      control.addEventListener("input", sync);
      control.addEventListener("change", sync);
    }
    sync();

    return el("div", {}, [
      el("p", { className: "eyebrow", text: "Access" }),
      el("label", { className: "field" }, [el("span", { text: "Who can open it" }), typeSelect, help]),
      challengeBox,
      invitationNote,
      leftover,
    ]);
  }

  /** The first locked tier starts from a birthday, later ones from a colour. */
  function firstQuestion(level) {
    const locked = levels.filter((other) => other.access === "challenge");
    return FIRST_QUESTIONS[locked.indexOf(level) > 0 ? 1 : 0];
  }

  function challengesEditor(level) {
    const list = el("div", { className: "level-editor" });

    function draw() {
      clear(
        list,
        ...level.challenges.map((challenge, index) => challengeBlock(level, challenge, index, draw)),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-sm",
            on: {
              click: () => {
                level.challenges.push({
                  ...NEW_QUESTION,
                  prompt: level.challenges.length ? "" : firstQuestion(level).prompt,
                  id: `${level.id}-q${level.challenges.length + 1}`,
                  order: level.challenges.length + 1,
                });
                markUnsaved();
                draw();
              },
            },
          },
          [icon("plus", { size: "sm" }), "Add question"]
        )
      );
    }
    draw();

    return el("div", {}, [
      el("p", { className: "eyebrow", text: "Questions that open it" }),
      el("p", {
        className: "small muted",
        text: "Visitors see these when they choose to explore this tier. Answers are graded for meaning, not exact wording, and the expected answer is never sent to the browser. With no enabled question, nobody can open the tier.",
      }),
      list,
    ]);
  }

  /** Swap two questions and renumber, so `order` matches what's on screen. */
  function moveQuestion(level, index, delta, redraw) {
    const target = index + delta;
    if (target < 0 || target >= level.challenges.length) return;
    [level.challenges[index], level.challenges[target]] = [
      level.challenges[target],
      level.challenges[index],
    ];
    level.challenges.forEach((question, position) => (question.order = position + 1));
    redraw();
  }

  function challengeBlock(level, challenge, index, redraw) {
    if (challenge.enabled === undefined) challenge.enabled = true;
    const enabledBox = el("input", { type: "checkbox", checked: challenge.enabled });
    enabledBox.addEventListener("change", () => (challenge.enabled = enabledBox.checked));

    const typeSelect = select(QUESTION_TYPES, challenge.type || "short_text");

    const promptInput = textArea(challenge.prompt, 2, { maxlength: "500" });
    promptInput.addEventListener("input", () => (challenge.prompt = promptInput.value));

    const starter = FIRST_QUESTIONS.find((question) => question.prompt === challenge.prompt);
    const expectedInput = textInput(challenge.expected || "", {
      maxlength: "1000",
      placeholder: starter ? `For example: ${starter.placeholder}` : "",
    });
    expectedInput.addEventListener("input", () => (challenge.expected = expectedInput.value));

    const expectedHelp = el("span", { className: "hint" });
    const expectedField = el("label", { className: "field" }, [
      el("span", { text: "Expected answer" }),
      expectedInput,
      expectedHelp,
    ]);

    const toleranceInput = el("input", {
      type: "number",
      value: String(challenge.tolerance ?? 0),
      attrs: { min: "0", step: "0.5" },
    });
    toleranceInput.addEventListener(
      "input",
      () => (challenge.tolerance = Number(toleranceInput.value) || 0)
    );
    const toleranceField = field("Tolerance", toleranceInput, "0 means the exact number");

    const optionsBox = el("div", { className: "options-editor" });
    const optionsWrap = el("div", {}, [
      el("p", { className: "eyebrow", text: "Options" }),
      optionsBox,
    ]);

    function drawOptions() {
      challenge.options = challenge.options || [];
      clear(
        optionsBox,
        ...challenge.options.map((option, optionIndex) => {
          const textField = textInput(option.text, { maxlength: "200" });
          textField.addEventListener("input", () => (option.text = textField.value));

          const correct = el("input", {
            type: "radio",
            name: `correct-${level.id}-${challenge.id}`,
            checked: challenge.expected === option.id,
            attrs: { "aria-label": `Option ${option.id} is correct` },
          });
          correct.addEventListener("change", () => {
            challenge.expected = option.id;
            expectedInput.value = option.id;
          });

          return el("div", { className: "option-row" }, [
            el("label", { className: "inline-check" }, [
              correct,
              el("span", { className: "eyebrow", text: option.id.toUpperCase() }),
            ]),
            textField,
            el(
              "button",
              {
                type: "button",
                className: "btn btn-ghost btn-sm",
                attrs: { "aria-label": `Delete option ${option.id}` },
                on: {
                  click: () => {
                    challenge.options.splice(optionIndex, 1);
                    drawOptions();
                  },
                },
              },
              [icon("trash", { size: "sm" })]
            ),
          ]);
        }),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-sm",
            on: {
              click: () => {
                const used = new Set(challenge.options.map((o) => o.id));
                const next = "abcdefgh".split("").find((letter) => !used.has(letter));
                if (!next) return;
                challenge.options.push({ id: next, text: "" });
                drawOptions();
              },
            },
          },
          [icon("plus", { size: "sm" }), "Add option"]
        )
      );
    }

    function syncType() {
      const type = typeSelect.value;
      challenge.type = type;
      expectedHelp.textContent = EXPECTED_HELP[type] || "";
      toleranceField.hidden = type !== "number";
      optionsWrap.hidden = type !== "multiple_choice";
      expectedField.hidden = type === "multiple_choice";

      if (type === "multiple_choice" && !(challenge.options || []).length) {
        challenge.options = [
          { id: "a", text: "" },
          { id: "b", text: "" },
        ];
        challenge.expected = challenge.expected || "a";
        drawOptions();
      }
      if (type === "yes_no" && !["yes", "no"].includes((challenge.expected || "").toLowerCase())) {
        challenge.expected = "yes";
        expectedInput.value = "yes";
      }
    }

    typeSelect.addEventListener("change", syncType);

    const hintInput = textInput(challenge.hint || "", { maxlength: "300" });
    hintInput.addEventListener("input", () => (challenge.hint = hintInput.value));

    const explanationInput = textInput(challenge.explanation || "", { maxlength: "500" });
    explanationInput.addEventListener(
      "input",
      () => (challenge.explanation = explanationInput.value)
    );

    drawOptions();
    syncType();

    return el("div", { className: "challenge-editor" }, [
      el("div", { className: "challenge-editor-head" }, [
        el("span", { className: "eyebrow", text: `Question ${index + 1}` }),
        el(
          "label",
          {
            className: "inline-check",
            attrs: { title: "Disabled questions are hidden and stop counting toward opening the tier" },
          },
          [enabledBox, el("span", { className: "small", text: "Enabled" })]
        ),
        ...moveButtons(`question ${index + 1}`, index, level.challenges.length, (step) =>
          moveQuestion(level, index, step, redraw)
        ),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-danger btn-sm",
            attrs: { "aria-label": `Delete question ${index + 1}` },
            on: {
              click: () => {
                level.challenges.splice(index, 1);
                redraw();
              },
            },
          },
          [icon("trash", { size: "sm" })]
        ),
      ]),
      field("Type", typeSelect),
      field("Question shown to the visitor", promptInput),
      optionsWrap,
      el("div", { className: "grid-2" }, [expectedField, toleranceField]),
      field("Hint (optional)", hintInput, "Shown only when the visitor asks for it."),
      field(
        "Explanation (optional)",
        explanationInput,
        "Added to the feedback after a right answer."
      ),
    ]);
  }

  await guarded(async () => {
    const payload = await api.levels();
    levels = payload.levels;
    render();
  })();
}
