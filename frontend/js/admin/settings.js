/**
 * Settings: the product-mode switch, sources, the daily AI answers (for each
 * visitor and for the whole site), how answers sound, and the no-answer joke.
 *
 * This is a real backend setting, not a UI preference — retrieval consults it
 * on every query. Switching modes never deletes tier or document assignments,
 * so it is fully reversible.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { field, guarded, panelHead, select, textArea, toast } from "./shared.js";

/** The tone presets; what each tells the model is in backend prompts.py. */
const TONES = [
  { value: "gentle", label: "Gentle", hint: "Warm and easy-going, like a friendly chat." },
  { value: "playful", label: "Playful", hint: "Light, witty and a little self-mocking." },
  { value: "concise", label: "Concise", hint: "Short and friendly, one to three sentences." },
  { value: "professional", label: "Professional", hint: "Polite and measured. Never jokes, even about everyday life." },
];

const PARTNER = [
  { value: "", label: "Don't correct anyone" },
  { value: "she", label: "She" },
  { value: "he", label: "He" },
];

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

  const live = el("input", {
    type: "checkbox",
    checked: current.settings.live_answers !== false,
    on: {
      change: guarded(async () => {
        current = await api.saveSettings({ live_answers: live.checked });
        toast(
          current.settings.live_answers
            ? "On: answers appear while they are written"
            : "Off: answers appear once they are finished"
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
    ]),
    el("div", { className: "card", style: "margin-top:1.5rem" }, [
      el("p", { className: "eyebrow", text: "While an answer is written" }),
      el("label", { className: "inline-check", style: "margin-top:.75rem" }, [
        live,
        el("span", { text: "Show the answer as it is being written" }),
      ]),
      el("p", {
        className: "small muted",
        text: "When off, visitors wait a little longer and then see the whole answer at once. Only OpenAI-style AI providers write live; with any other, answers always appear whole.",
      }),
    ]),
    toneCard(),
    workCard(),
    siteLimitCard(),
    visitorLimitCard(),
    noAnswerCard()
  );
  draw();

  /**
   * How answers sound: a preset, and what the AI must never get wrong. The
   * owner's own description of their voice stays on the Profile page.
   */
  function toneCard() {
    const choice = select(TONES, current.settings.tone);
    const about = el("p", { className: "small muted", attrs: { "aria-live": "polite" } });
    const describe = () => {
      about.textContent = TONES.find((tone) => tone.value === choice.value)?.hint ?? "";
    };
    describe();
    const facts = textArea(current.settings.owner_facts || "", 3, {
      maxlength: "600",
      placeholder: "I'm left-handed. I have two cats, not a dog.",
    });
    const partner = select(PARTNER, current.settings.partner_pronoun || "");
    partner.addEventListener("change", () => (mount.dataset.unsaved = "true"));
    choice.addEventListener("change", () => {
      describe();
      mount.dataset.unsaved = "true";
    });
    facts.addEventListener("input", () => (mount.dataset.unsaved = "true"));

    const save = guarded(async () => {
      current = await api.saveSettings({
        tone: choice.value,
        owner_facts: facts.value.trim(),
        partner_pronoun: partner.value,
      });
      delete mount.dataset.unsaved;
      toast("Tone saved");
    });

    return el("div", { className: "card", style: "margin-top:1.5rem" }, [
      el("p", { className: "eyebrow", text: "Tone" }),
      field("How answers sound", choice),
      about,
      el("p", {
        className: "small muted",
        text: "Work questions are always answered seriously. When someone jokes about everyday life, every tone but Professional may joke back; those replies are marked in Visitor questions. To describe your own voice, use Profile → How you sound.",
      }),
      field(
        "Never get these wrong",
        facts,
        "Facts the AI must stick to, even when a visitor assumes otherwise. It may repeat them to visitors, so write nothing private. Up to 600 characters."
      ),
      el("p", {
        className: "small muted",
        text: "These two need an AI provider. Without one, replies quote your documents as they are.",
      }),
      field(
        "Your partner is a…",
        partner,
        "Someone who then gets it wrong, such as “your husband” or “老公” for a she, is told so in a fixed reply with a joke, without using an AI answer. Wife, girlfriend, 老婆 and 女朋友 are all fine for a she."
      ),
      el("div", { className: "joke-actions" }, [
        el("button", { type: "button", className: "btn btn-primary", on: { click: save } }, ["Save tone"]),
      ]),
    ]);
  }

  /** Answers about work: names left out, and skills not in the documents. */
  function workCard() {
    const changed = () => (mount.dataset.unsaved = "true");
    const names = textArea(current.settings.private_names || "", 4, {
      maxlength: "2000",
      placeholder: "Acme Corp = a regional hospital | 一家地区医院",
    });
    const skill = textArea(current.settings.unlisted_skill_reply || "", 3, {
      maxlength: "600",
      placeholder: "That isn't on my résumé, but I'm a quick learner. | 简历上没有这一项，不过我学东西很快。",
    });
    names.addEventListener("input", changed);
    skill.addEventListener("input", changed);
    const save = guarded(async () => {
      current = await api.saveSettings({
        private_names: names.value.trim(),
        unlisted_skill_reply: skill.value.trim(),
      });
      delete mount.dataset.unsaved;
      toast("Work answers saved");
    });
    return el("div", { className: "card", style: "margin-top:1.5rem" }, [
      el("p", { className: "eyebrow", text: "Work answers" }),
      field(
        "Names to keep out of answers",
        names,
        "One a line: the name, =, and what to say instead. Your documents keep the name; the AI never sees it, and visitors don't either."
      ),
      field(
        "When a skill or tool isn't in your documents",
        skill,
        "Said word for word when someone asks about one. Leave it empty to say that you have nothing on it."
      ),
      el("div", { className: "joke-actions" }, [
        el("button", { type: "button", className: "btn btn-primary", on: { click: save } }, ["Save work answers"]),
      ]),
    ]);
  }

  /** Each visitor's own share of the day. */
  function visitorLimitCard() {
    return aiLimitCard({
      setting: "ai_visitor_limit",
      title: "AI answers per visitor",
      switchLabel: "Limit how many AI answers each visitor gets a day",
      initial: 20,
      max: 1000,
      hint: "Past this, replies quote your documents without AI and say so. The count starts again at midnight UTC.",
      note: "Counted per network address and per browser, so people on the same network share it. Grading an open question counts as one.",
      saved: (limit) =>
        limit
          ? `Each visitor gets ${limit} AI answer${limit === 1 ? "" : "s"} a day`
          : "No daily limit per visitor",
    });
  }

  /** Everyone's together: what holds when many addresses ask at once. */
  function siteLimitCard() {
    const ceiling = current.ai_site_ceiling;
    const used = current.ai_site_used;
    return aiLimitCard({
      setting: "ai_site_limit",
      title: "AI answers for the whole site",
      switchLabel: "Limit how many AI answers all visitors together get a day",
      initial: 100,
      max: ceiling || 10000,
      hint: "Keeps the AI bill down however many people, or bots, ask. Past this, everyone gets quotes from your documents until midnight UTC.",
      note: `Used today: ${used}. ${
        ceiling
          ? `The server allows at most ${ceiling} a day (AI_DAILY_LIMIT), even with this switched off.`
          : "The server sets no ceiling of its own (AI_DAILY_LIMIT is 0)."
      }`,
      saved: (limit) =>
        limit
          ? `All visitors together get ${limit} AI answer${limit === 1 ? "" : "s"} a day`
          : ceiling
            ? `Your limit is off; the server's ${ceiling} a day still applies`
            : "No daily limit for the whole site",
    });
  }

  /**
   * A daily number of AI answers, with a switch. Off is stored as 0; the
   * number box never accepts 0, so clearing it can't quietly remove the limit.
   */
  function aiLimitCard({ setting, title, switchLabel, initial, max, hint, note, saved: message }) {
    const saved = current.settings[setting];
    const toggle = el("input", { type: "checkbox", checked: saved > 0 });
    const number = el("input", {
      type: "number",
      value: String(saved || Math.min(initial, max)),
      disabled: !saved,
      attrs: { min: "1", max: String(max), step: "1", inputmode: "numeric" },
    });

    const store = guarded(async (limit) => {
      current = await api.saveSettings({ [setting]: limit });
      delete mount.dataset.unsaved;
      toast(message(limit));
      return true;
    });
    const save = () => {
      const limit = Number(number.value);
      if (!Number.isInteger(limit) || limit < 1 || limit > max) {
        toast(`Enter a whole number from 1 to ${max}.`, "error");
        number.focus();
        return undefined;
      }
      return store(limit);
    };
    const saveButton = el(
      "button",
      { type: "button", className: "btn btn-primary", disabled: !saved, on: { click: save } },
      ["Save limit"]
    );
    const showState = () => {
      number.disabled = !toggle.checked;
      saveButton.disabled = !toggle.checked;
    };
    toggle.addEventListener("change", async () => {
      const done = await (toggle.checked ? save() : store(0));
      if (!done) toggle.checked = !toggle.checked;
      showState();
    });
    number.addEventListener("input", () => (mount.dataset.unsaved = "true"));

    return el("div", { className: "card", style: "margin-top:1.5rem" }, [
      el("p", { className: "eyebrow", text: title }),
      el("label", { className: "inline-check", style: "margin-top:.75rem" }, [
        toggle,
        el("span", { text: switchLabel }),
      ]),
      field("AI answers a day", number, hint),
      el("p", { className: "small muted", text: note }),
      el("div", { className: "joke-actions" }, [saveButton]),
    ]);
  }

  /**
   * "When there's no answer": the site says so, then tells a joke in the
   * visitor's language (never to someone who sounds upset). The owner can
   * switch the joke off or write their own, one per line.
   */
  function noAnswerCard() {
    const toggle = el("input", {
      type: "checkbox",
      checked: current.settings.jokes_enabled !== false,
      on: {
        change: guarded(async () => {
          current = await api.saveSettings({ jokes_enabled: toggle.checked });
          toast(
            current.settings.jokes_enabled
              ? "Jokes on: a question with no answer gets a joke"
              : "Jokes off: a question with no answer just says so"
          );
        }),
      },
    });
    const list = textArea((current.settings.jokes || []).join("\n"), 8, {
      placeholder: "Leave empty to use the built-in jokes.",
    });
    // Only the list waits for Save; the checkbox saves at once.
    list.addEventListener("input", () => (mount.dataset.unsaved = "true"));

    const save = guarded(async () => {
      const jokes = list.value.split("\n").map((line) => line.trim()).filter(Boolean);
      current = await api.saveSettings({ jokes });
      list.value = current.settings.jokes.join("\n");
      delete mount.dataset.unsaved;
      const count = jokes.length;
      toast(count ? `Saved ${count} joke${count === 1 ? "" : "s"}` : "Using the built-in jokes");
    });
    const startFromBuiltIns = () => {
      list.value = (current.default_jokes || []).join("\n");
      mount.dataset.unsaved = "true";
      list.focus();
    };

    return el("div", { className: "card", style: "margin-top:1.5rem" }, [
      el("p", { className: "eyebrow", text: "When there's no answer" }),
      el("label", { className: "inline-check", style: "margin-top:.75rem" }, [
        toggle,
        el("span", { text: "Follow \"I don't have that\" with a joke" }),
      ]),
      el("p", {
        className: "small muted",
        text: "The joke is in the visitor's language: a question in Chinese gets a Chinese one. Someone who sounds upset never gets a joke; they get a short, kind line instead.",
      }),
      field(
        "Your jokes, one per line",
        list,
        "Write in English, Chinese or both. With none in the visitor's language, a built-in one is used. Up to 200, each under 400 characters."
      ),
      el("div", { className: "joke-actions" }, [
        el("button", { type: "button", className: "btn", on: { click: startFromBuiltIns } }, [
          "Start from the built-in jokes",
        ]),
        el("button", { type: "button", className: "btn btn-primary", on: { click: save } }, [
          "Save jokes",
        ]),
      ]),
    ]);
  }
}
