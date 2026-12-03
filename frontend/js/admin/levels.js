/**
 * Levels section: create, rename, reorder, set unlock rules, author challenges.
 *
 * The whole level list is edited locally and saved as one replacement, which
 * keeps ordering and cross-level unlock references consistent — a per-field
 * PATCH API would let a rename and a reference drift apart mid-edit.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import {
  field,
  guarded,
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

const UNLOCK_TYPES = [
  { value: "always", label: "Open from the start" },
  { value: "challenges", label: "Answer N questions from another level" },
  { value: "all_questions", label: "Answer all questions from another level" },
  { value: "previous_level", label: "Complete another level" },
];

const VISIBILITY_TYPES = [
  { value: "public", label: "Public — always open" },
  { value: "gated", label: "Gated — the unlock rule decides" },
  { value: "secret", label: "Secret — hidden until unlocked" },
];

const QUESTION_TYPES = [
  { value: "short_text", label: "Short text" },
  { value: "yes_no", label: "Yes / No" },
  { value: "number", label: "Number" },
  { value: "multiple_choice", label: "Multiple choice" },
  { value: "free_text", label: "Free text (graded by the model)" },
];

const VISIBILITY_HELP = {
  public: "Always open, even when levels are enforced.",
  gated: "Listed on the map, opened by the rule below.",
  secret: "Hidden from the map entirely until the rule is met — good for easter eggs.",
};

/** What the expected-answer field means for each question type. */
const EXPECTED_HELP = {
  short_text: "Matched leniently first, then by meaning if the wording differs.",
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
    [icon("check"), "Save levels"]
  );

  const addButton = el(
    "button",
    { type: "button", className: "btn", on: { click: () => addLevel() } },
    [icon("plus"), "Add level"]
  );

  clear(
    mount,
    panelHead(
      "Levels",
      "Levels are named places, not numbers. Each one holds documents, and each can be gated behind questions that prove a visitor actually explored the level before it."
    ),
    el("div", { className: "section-actions" }, [addButton, saveButton]),
    editor
  );

  const save = guarded(async () => {
    saveButton.disabled = true;
    try {
      const payload = levels.map((level, index) => ({ ...level, order: index + 1 }));
      const result = await api.saveLevels(payload);
      levels = result.levels;
      toast("Levels saved");
      render();
    } finally {
      saveButton.disabled = false;
    }
  });

  function addLevel() {
    const name = `New level ${levels.length + 1}`;
    levels.push({
      id: uniqueId(slugify(name)),
      name,
      subtitle: "",
      description: "",
      order: levels.length + 1,
      accent: null,
      visibility: levels.length ? "gated" : "public",
      unlock: levels.length
        ? { type: "previous_level", level_id: levels[levels.length - 1].id, required_correct: 1 }
        : { type: "always", level_id: null, required_correct: 1 },
      challenges: [],
    });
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
    render();
  }

  function render() {
    if (!levels.length) {
      clear(
        editor,
        el("div", { className: "empty-state" }, [
          icon("layers"),
          el("p", { text: "No levels yet" }),
          el("p", {
            className: "small",
            text: "Without levels every document is searchable by everyone. Add one to start gating.",
          }),
        ])
      );
      return;
    }
    clear(editor, ...levels.map((level, index) => levelBlock(level, index)));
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
        el("label", { className: "inline-check", attrs: { title: "Disabled levels are hidden and their documents become unsearchable" } }, [
          enabled,
          el("span", { className: "small", text: "Enabled" }),
        ]),
        el("div", { style: "margin-left:auto;display:flex;gap:.25rem" }, [
          el(
            "button",
            {
              type: "button",
              className: "btn btn-ghost btn-sm",
              attrs: { "aria-label": `Move ${level.name} up`, disabled: index === 0 },
              on: { click: () => move(index, -1) },
            },
            [icon("arrowUp", { size: "sm" })]
          ),
          el(
            "button",
            {
              type: "button",
              className: "btn btn-ghost btn-sm",
              attrs: {
                "aria-label": `Move ${level.name} down`,
                disabled: index === levels.length - 1,
              },
              on: { click: () => move(index, 1) },
            },
            [icon("arrowDown", { size: "sm" })]
          ),
          el(
            "button",
            {
              type: "button",
              className: "btn btn-danger btn-sm",
              attrs: { "aria-label": `Delete ${level.name}` },
              on: {
                click: () => {
                  if (!confirm(`Delete “${level.name}”? Documents in it fall back to the first level.`)) return;
                  levels.splice(index, 1);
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
          field("Name", nameInput, "Shown to visitors, e.g. “The Craft”"),
          field("Subtitle", subtitleInput, "A plain-language label, e.g. “Technical depth”"),
        ]),
        field("Description", descriptionInput),
        unlockEditor(level, index),
        challengesEditor(level),
      ])
    );
    return block;
  }

  function unlockEditor(level, index) {
    const visibilitySelect = select(VISIBILITY_TYPES, level.visibility || "gated");
    visibilitySelect.addEventListener("change", () => {
      level.visibility = visibilitySelect.value;
      visibilityHelp.textContent = VISIBILITY_HELP[visibilitySelect.value];
    });
    const visibilityHelp = el("span", {
      className: "hint",
      text: VISIBILITY_HELP[level.visibility || "gated"],
    });

    const typeSelect = select(UNLOCK_TYPES, level.unlock.type);
    const otherLevels = levels.filter((item) => item.id !== level.id);

    const sourceSelect = select(
      otherLevels.length
        ? otherLevels.map((item) => ({ value: item.id, label: item.name }))
        : [{ value: "", label: "No other levels" }],
      level.unlock.level_id || otherLevels[0]?.id || ""
    );

    const countInput = el("input", {
      type: "number",
      value: String(level.unlock.required_correct || 1),
      attrs: { min: "1", max: "50" },
    });

    const sourceField = field("Based on level", sourceSelect);
    const countField = field("Questions required", countInput);

    function sync() {
      level.unlock.type = typeSelect.value;
      level.unlock.level_id = typeSelect.value === "always" ? null : sourceSelect.value || null;
      level.unlock.required_correct = Math.max(1, Number(countInput.value) || 1);

      sourceField.hidden = typeSelect.value === "always";
      countField.hidden = typeSelect.value !== "challenges";
    }

    typeSelect.addEventListener("change", sync);
    sourceSelect.addEventListener("change", sync);
    countInput.addEventListener("input", sync);
    sync();

    return el("div", {}, [
      el("p", { className: "eyebrow", text: "Access" }),
      index === 0
        ? el("p", {
            className: "small muted",
            text: "This is the first level — keep it public so visitors have a way in.",
          })
        : null,
      el("div", { className: "grid-2" }, [
        el("label", { className: "field" }, [
          el("span", { text: "Visibility" }),
          visibilitySelect,
          visibilityHelp,
        ]),
        field("Unlock rule", typeSelect),
        sourceField,
        countField,
      ]),
    ]);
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
                  id: `${level.id}-q${level.challenges.length + 1}`,
                  order: level.challenges.length + 1,
                });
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
      el("p", { className: "eyebrow", text: "Challenge questions" }),
      el("p", {
        className: "small muted",
        text: "Answers are graded for meaning, not exact wording, and the expected answer is never sent to the browser.",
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

    const expectedInput = textInput(challenge.expected || "", { maxlength: "1000" });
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
            attrs: { title: "Disabled questions are hidden and stop counting toward unlocks" },
          },
          [enabledBox, el("span", { className: "small", text: "Enabled" })]
        ),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-ghost btn-sm",
            attrs: { "aria-label": `Move question ${index + 1} up`, disabled: index === 0 },
            on: { click: () => moveQuestion(level, index, -1, redraw) },
          },
          [icon("arrowUp", { size: "sm" })]
        ),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-ghost btn-sm",
            attrs: {
              "aria-label": `Move question ${index + 1} down`,
              disabled: index === level.challenges.length - 1,
            },
            on: { click: () => moveQuestion(level, index, 1, redraw) },
          },
          [icon("arrowDown", { size: "sm" })]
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
        "Added to the feedback after they answer."
      ),
    ]);
  }

  await guarded(async () => {
    const payload = await api.levels();
    levels = payload.levels;
    render();
  })();
}
