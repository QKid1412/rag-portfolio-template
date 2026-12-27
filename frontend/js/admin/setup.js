/**
 * One-click setup wizard.
 *
 * Two steps, matching the API: import produces a draft that writes nothing,
 * and the owner reviews it before anything is applied. The review screen is a
 * checklist rather than an accept/reject, so a mostly-good import stays useful.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import {
  emptyState,
  field,
  guarded,
  panelHead,
  select,
  textArea,
  textInput,
  toast,
} from "./shared.js";

const QUESTION_TYPES = [
  { value: "short_text", label: "Short text" },
  { value: "yes_no", label: "Yes / No" },
  { value: "number", label: "Number" },
  { value: "multiple_choice", label: "Multiple choice" },
  { value: "free_text", label: "Free text" },
];

export async function renderSetup(mount) {
  let draft = null;
  const body = el("div");
  // With nothing indexed yet, the only levels are the shipped samples, whose
  // questions are about a fictional owner. Replacing them then loses nothing,
  // and merging would leave visitors facing questions about someone else.
  const overview = await api.overview().catch(() => null);
  const nothingIndexed = overview?.documents === 0;

  clear(
    mount,
    panelHead(
      "Set up from your existing material",
      "Give it a resume, a LinkedIn export, or any text about you, and it drafts your documents, levels, questions, and profile. Nothing is published until you review it."
    ),
    body
  );

  drawImportForm();

  /* ------------------------------------------------------- step 1 ------ */

  function drawImportForm() {
    const resumeInput = el("input", {
      type: "file",
      attrs: { accept: ".pdf,.docx,.txt,.md", "aria-label": "Resume file" },
    });
    const linkedinInput = el("input", {
      type: "file",
      attrs: { accept: ".zip", "aria-label": "LinkedIn export" },
    });
    const githubInput = textInput("", { placeholder: "your-github-username", maxlength: "64" });
    const nameInput = textInput("", { placeholder: "Your name", maxlength: "80" });
    const textInputArea = textArea("", 5, {
      placeholder: "Or paste anything: a bio, a project write-up, notes about your work…",
      maxlength: "200000",
    });
    const useLlm = el("input", { type: "checkbox", checked: true });

    const status = el("p", { className: "small muted", attrs: { "aria-live": "polite" } });

    const run = guarded(async (event) => {
      const button = event.currentTarget;
      const form = new FormData();

      if (resumeInput.files[0]) form.append("resume", resumeInput.files[0]);
      if (linkedinInput.files[0]) form.append("linkedin", linkedinInput.files[0]);
      if (githubInput.value.trim()) form.append("github_username", githubInput.value.trim());
      if (nameInput.value.trim()) form.append("owner_name", nameInput.value.trim());
      if (textInputArea.value.trim()) form.append("text", textInputArea.value.trim());
      form.append("use_llm", String(useLlm.checked));

      if (![...form.keys()].some((k) => k !== "use_llm")) {
        status.textContent = "Add at least one source first.";
        return;
      }

      button.disabled = true;
      status.textContent = "Reading your material… this can take a moment.";
      try {
        draft = await api.setupImport(form);
        drawReview();
      } finally {
        button.disabled = false;
      }
    });

    clear(
      body,
      el("div", { className: "card" }, [
        el("p", { className: "eyebrow", text: "Sources" }),
        el("p", {
          className: "small muted",
          text: "Use any combination. More material means better levels and questions.",
        }),
        el("div", { className: "grid-2", style: "margin-top:1rem" }, [
          field("Resume", resumeInput, "PDF, DOCX, TXT, or Markdown"),
          field("LinkedIn export", linkedinInput, "The .zip from Settings → Get a copy of your data"),
          field("GitHub username", githubInput, "Optional, for people who write code: reads your public, non-forked repositories"),
          field("Your name", nameInput, "Optional — otherwise it's read from the resume"),
        ]),
        el("div", { style: "margin-top:1rem" }, [field("Paste text", textInputArea)]),
        el("label", { className: "inline-check", style: "margin-top:1rem" }, [
          useLlm,
          el("span", {
            className: "small",
            text: "Use the configured model to write richer questions (falls back to built-in rules)",
          }),
        ]),
      ]),

      el("div", { className: "section-actions" }, [
        el("button", { type: "button", className: "btn btn-primary", on: { click: run } }, [
          icon("sparkles"),
          "Build a draft",
        ]),
        status,
      ])
    );
  }

  /* ------------------------------------------------------- step 2 ------ */

  function drawReview() {
    const summary = {
      levels: draft.levels.filter((l) => l.include).length,
      documents: draft.documents.filter((d) => d.include).length,
      questions: draft.questions.filter((q) => q.include && q.prompt.trim()).length,
    };

    const modeSelect = select(
      [
        { value: "merge", label: "Add to what's already here" },
        { value: "replace", label: "Replace everything (deletes existing documents)" },
      ],
      nothingIndexed ? "replace" : "merge"
    );

    const apply = guarded(async (event) => {
      const button = event.currentTarget;
      if (
        modeSelect.value === "replace" &&
        !nothingIndexed &&
        !confirm(
          "Replace mode deletes every document currently indexed and removes existing levels. Continue?"
        )
      ) {
        return;
      }

      button.disabled = true;
      button.textContent = "Applying…";
      try {
        const result = await api.setupApply({ draft, mode: modeSelect.value });
        drawResult(result);
      } finally {
        button.disabled = false;
      }
    });

    clear(
      body,

      el("div", { className: "notice" }, [
        icon(draft.generated_by === "llm" ? "sparkles" : "cpu"),
        el("div", {}, [
          el("p", {
            text:
              draft.generated_by === "llm"
                ? "Questions were written by your configured model from your documents."
                : "Questions were derived from countable facts using built-in rules. Configure an API key for richer ones.",
          }),
          el("p", {
            className: "small",
            text: `Read from: ${draft.sources_used.join(", ") || "pasted text"}. Nothing has been saved yet.`,
          }),
        ]),
      ]),

      ...(draft.warnings.length
        ? [
            el("div", { className: "notice" }, [
              icon("alert"),
              el(
                "div",
                {},
                draft.warnings.map((w) => el("p", { className: "small", text: w }))
              ),
            ]),
          ]
        : []),

      el("div", { className: "stat-grid" }, [
        statTile(summary.levels, "Levels"),
        statTile(summary.documents, "Documents"),
        statTile(summary.questions, "Questions"),
      ]),

      identityCard(),
      levelsCard(),
      documentsCard(),
      questionsCard(),

      el("div", { className: "card" }, [
        el("p", { className: "eyebrow", text: "Apply" }),
        el("div", { style: "margin-top:1rem;max-width:26rem" }, [
          field(
            "How should this be applied?",
            modeSelect,
            nothingIndexed
              ? "Nothing is indexed yet, so replacing swaps the sample levels — and their questions about a fictional owner — for yours."
              : ""
          ),
        ]),
      ]),

      el("div", { className: "section-actions" }, [
        el("button", { type: "button", className: "btn btn-primary", on: { click: apply } }, [
          icon("check"),
          "Apply to my portfolio",
        ]),
        el(
          "button",
          { type: "button", className: "btn", on: { click: drawImportForm } },
          [icon("arrowLeft"), "Start over"]
        ),
      ])
    );
  }

  function statTile(value, label) {
    return el("div", { className: "stat" }, [
      el("span", { className: "stat-value", text: String(value) }),
      el("span", { className: "stat-label", text: label }),
    ]);
  }

  /**
   * The drafted site name and owner profile. Guesses, not facts: every field
   * is editable, a blank one keeps the current setting, and the whole card
   * can be unticked. Theme, voice, and contacts are never part of a draft.
   */
  function identityCard() {
    const identity = draft.identity;
    const include = el("input", { type: "checkbox", checked: identity.include });
    const siteInput = textInput(identity.site_name || "", { maxlength: "80" });
    const nameInput = textInput(identity.owner_name || "", { maxlength: "80" });
    const headlineInput = textInput(identity.headline || "", { maxlength: "160" });
    const bioInput = textArea(identity.bio || "", 3, { maxlength: "1000" });

    include.addEventListener("change", () => (identity.include = include.checked));
    siteInput.addEventListener("input", () => (identity.site_name = siteInput.value));
    nameInput.addEventListener("input", () => (identity.owner_name = nameInput.value));
    headlineInput.addEventListener("input", () => (identity.headline = headlineInput.value));
    bioInput.addEventListener("input", () => (identity.bio = bioInput.value));

    return el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Profile" }),
      el("label", { className: "inline-check", style: "margin-top:.75rem" }, [
        include,
        el("span", {
          className: "small",
          text: "Update my site name and profile with these values (blank fields keep what's there)",
        }),
      ]),
      el("div", { className: "grid-2", style: "margin-top:1rem" }, [
        field("Your name", nameInput),
        field("Site name", siteInput),
      ]),
      el("div", { style: "margin-top:1rem;display:flex;flex-direction:column;gap:1rem" }, [
        field("Headline", headlineInput),
        field("Short bio", bioInput),
      ]),
    ]);
  }

  function levelsCard() {
    return el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Levels" }),
      el(
        "div",
        { className: "doc-list", style: "margin-top:1rem" },
        draft.levels.map((level) => {
          const include = el("input", { type: "checkbox", checked: level.include });
          include.addEventListener("change", () => (level.include = include.checked));

          const nameInput = textInput(level.name, { maxlength: "80" });
          nameInput.addEventListener("input", () => (level.name = nameInput.value));

          const subtitleInput = textInput(level.subtitle, { maxlength: "120" });
          subtitleInput.addEventListener("input", () => (level.subtitle = subtitleInput.value));

          return el("div", { className: "doc-row" }, [
            el("div", { className: "doc-main" }, [
              el("label", { className: "inline-check" }, [
                include,
                el("span", { className: "small", text: "Include this tier" }),
              ]),
              el("div", { className: "grid-2" }, [
                field("Name", nameInput),
                field("Subtitle", subtitleInput),
              ]),
              el("p", {
                className: "doc-meta",
                text:
                  level.access === "challenge"
                    ? "optional · opened by its questions"
                    : level.access === "invitation"
                      ? "invitation only"
                      : "public · open to everyone",
              }),
            ]),
          ]);
        })
      ),
    ]);
  }

  function documentsCard() {
    const levelOptions = draft.levels.map((l) => ({ value: l.key, label: l.name }));

    return el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Documents" }),
      el("p", {
        className: "small muted",
        text: "Each becomes a searchable document. Expand one to read what was extracted.",
      }),
      el(
        "div",
        { className: "doc-list", style: "margin-top:1rem" },
        draft.documents.map((document) => {
          const include = el("input", { type: "checkbox", checked: document.include });
          include.addEventListener("change", () => (document.include = include.checked));

          const titleInput = textInput(document.title, { maxlength: "200" });
          titleInput.addEventListener("input", () => (document.title = titleInput.value));

          const levelSelect = select(levelOptions, document.level_key);
          levelSelect.addEventListener("change", () => (document.level_key = levelSelect.value));

          const preview = el("pre", { className: "draft-preview", text: document.content, hidden: true });
          const toggle = el(
            "button",
            {
              type: "button",
              className: "btn btn-ghost btn-sm",
              attrs: { "aria-expanded": "false" },
              on: {
                click: () => {
                  const open = toggle.getAttribute("aria-expanded") === "true";
                  toggle.setAttribute("aria-expanded", String(!open));
                  preview.hidden = open;
                  toggle.replaceChildren(
                    icon("fileText", { size: "sm" }),
                    open ? "Show extracted text" : "Hide"
                  );
                },
              },
            },
            [icon("fileText", { size: "sm" }), "Show extracted text"]
          );

          return el("div", { className: "doc-row" }, [
            el("div", { className: "doc-main" }, [
              el("label", { className: "inline-check" }, [
                include,
                el("span", { className: "small", text: "Include" }),
              ]),
              el("div", { className: "grid-2" }, [
                field("Title", titleInput),
                field("Level", levelSelect),
              ]),
              el("p", {
                className: "doc-meta",
                text: `${document.source} · ${document.content.split(/\s+/).length} words`,
              }),
              toggle,
              preview,
            ]),
          ]);
        })
      ),
    ]);
  }

  function questionsCard() {
    const levelOptions = draft.levels.map((l) => ({ value: l.key, label: l.name }));

    if (!draft.questions.length) {
      return el("div", { className: "card" }, [
        el("p", { className: "eyebrow", text: "Questions" }),
        emptyState(
          "layers",
          "No questions were generated",
          "Levels will stay open until you add some in Levels & questions."
        ),
      ]);
    }

    return el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Questions" }),
      el("p", {
        className: "small muted",
        text: "Check every expected answer before applying — a wrong answer makes an optional tier impossible to open.",
      }),
      el(
        "div",
        { className: "doc-list", style: "margin-top:1rem" },
        draft.questions.map((question) => {
          const include = el("input", { type: "checkbox", checked: question.include });
          include.addEventListener("change", () => (question.include = include.checked));

          const promptInput = textArea(question.prompt, 2, { maxlength: "500" });
          promptInput.addEventListener("input", () => (question.prompt = promptInput.value));

          const expectedInput = textInput(question.expected, { maxlength: "1000" });
          expectedInput.addEventListener("input", () => (question.expected = expectedInput.value));

          const typeSelect = select(QUESTION_TYPES, question.type);
          typeSelect.addEventListener("change", () => (question.type = typeSelect.value));

          const levelSelect = select(levelOptions, question.level_key);
          levelSelect.addEventListener("change", () => (question.level_key = levelSelect.value));

          const hintInput = textInput(question.hint || "", { maxlength: "300" });
          hintInput.addEventListener("input", () => (question.hint = hintInput.value));

          const options = question.options.length
            ? el(
                "p",
                { className: "doc-meta" },
                [
                  `Options: ${question.options
                    .map((o) => `${o.id}) ${o.text}`)
                    .join("  ·  ")}`,
                ]
              )
            : null;

          return el("div", { className: "doc-row" }, [
            el("div", { className: "doc-main" }, [
              el("label", { className: "inline-check" }, [
                include,
                el("span", { className: "small", text: "Include" }),
              ]),
              field("Question", promptInput),
              el("div", { className: "grid-2" }, [
                field("Type", typeSelect),
                field("Level", levelSelect),
              ]),
              options,
              el("div", { className: "grid-2" }, [
                field("Expected answer", expectedInput),
                field("Hint", hintInput),
              ]),
            ]),
          ]);
        })
      ),
    ]);
  }

  /* ------------------------------------------------------- step 3 ------ */

  function drawResult(result) {
    toast("Portfolio set up");
    clear(
      body,
      el("div", { className: "notice" }, [
        icon("checkCircle"),
        el("div", {}, [
          el("p", { text: "Your portfolio is set up." }),
          el("p", {
            className: "small",
            text: `${result.documents_created} documents, ${result.levels_created} levels, ${result.questions_created} questions.`,
          }),
        ]),
      ]),

      ...(result.warnings.length
        ? [
            el("div", { className: "notice" }, [
              icon("alert"),
              el(
                "div",
                {},
                result.warnings.map((w) => el("p", { className: "small", text: w }))
              ),
            ]),
          ]
        : []),

      el("div", { className: "section-actions" }, [
        el("a", { className: "btn btn-primary", href: "/" }, [icon("compass"), "View my portfolio"]),
        el("a", { className: "btn", href: "#levels" }, [icon("layers"), "Refine levels & questions"]),
        el("a", { className: "btn", href: "#documents" }, [icon("fileText"), "Review documents"]),
      ])
    );
  }
}
