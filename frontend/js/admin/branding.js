/**
 * Profile & theme: the site, its owner, welcome copy, voice, theme, avatar.
 *
 * Site and owner are edited side by side but saved as separate settings.
 * The site name titles the page; the owner is who the conversation speaks
 * for. Neither is derived from the other.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { applyTheme, THEMES } from "../core/theme.js";
import { field, guarded, panelHead, textArea, textInput, toast } from "./shared.js";

export async function renderBranding(mount) {
  const [payload, skins] = await Promise.all([api.branding(), api.skins()]);
  const branding = payload.branding;
  const owner = payload.owner || {};

  const siteNameInput = textInput(branding.site_name || "", {
    maxlength: "80",
    placeholder: "My Portfolio",
  });
  const taglineInput = textInput(branding.tagline || "", { maxlength: "160" });
  const ownerNameInput = textInput(owner.name || "", { maxlength: "80" });
  const headlineInput = textInput(owner.headline || "", {
    maxlength: "160",
    placeholder: "Backend engineer — payments, data, and the systems between them",
  });
  const bioInput = textArea(owner.bio || "", 3, { maxlength: "1000" });
  const introInput = textArea(branding.intro || "", 3, { maxlength: "600" });
  const welcomeInput = textArea(branding.welcome_message || "", 2, { maxlength: "600" });
  const questionsInput = textArea(
    (branding.suggested_questions || []).join("\n"),
    4,
    { maxlength: "1000" }
  );
  const accentInput = el("input", {
    type: "text",
    value: branding.accent || "",
    attrs: { placeholder: "#9a3412", maxlength: "32", "aria-label": "Accent color hex" },
  });

  // Visitor-facing wording. Blank keeps the built-in copy, so an owner only
  // overrides the lines they care about.
  const placeholderInput = textInput(branding.chat_placeholder || "", {
    maxlength: "120",
    placeholder: "Ask a question…",
  });
  const challengeInput = textInput(branding.challenge_prompt || "", {
    maxlength: "160",
    placeholder: "Ready to go deeper?",
  });
  const unlockInput = textInput(branding.unlock_message || "", {
    maxlength: "200",
    placeholder: "New documents are now searchable. Ask something deeper.",
  });
  const lockedInput = textInput(branding.locked_message || "", {
    maxlength: "200",
    placeholder: "Explore the previous level to continue.",
  });

  // The only place the assistant's personality comes from. Nothing about tone
  // is in the code, so two portfolios built from this repo don't sound alike.
  const voiceInput = textArea(branding.voice || "", 3, {
    maxlength: "400",
    placeholder:
      "Direct and concrete. Happy to say “I don't know”. Prefers specifics over adjectives.",
  });

  let selectedTheme = branding.theme || "editorial";
  let selectedSkin = branding.skin || "classic";
  const visitorChoice = el("input", {
    type: "checkbox",
    checked: branding.allow_visitor_theme !== false,
  });

  /** One card per installed theme (a folder under frontend/skins/). */
  const skinCards = skins.map((skin) => {
    const card = el(
      "div",
      {
        className: `mode-card${skin.id === selectedSkin ? " is-selected" : ""}`,
        dataset: { skin: skin.id },
      },
      [
        el("h3", { className: "mode-name", text: skin.name }),
        el("p", { className: "small muted", text: skin.description }),
        el("div", { style: "display:flex;gap:.5rem;flex-wrap:wrap;margin-top:auto" }, [
          el(
            "button",
            {
              type: "button",
              className: "btn btn-sm",
              attrs: { "aria-pressed": String(skin.id === selectedSkin) },
              on: {
                click: () => {
                  selectedSkin = skin.id;
                  for (const node of skinCards) {
                    const on = node.dataset.skin === skin.id;
                    node.classList.toggle("is-selected", on);
                    node.querySelector("[aria-pressed]").setAttribute("aria-pressed", String(on));
                  }
                },
              },
            },
            ["Use this theme"]
          ),
          el("a", {
            className: "btn btn-ghost btn-sm",
            href: `/?skin=${encodeURIComponent(skin.id)}`,
            text: "Preview",
            attrs: { target: "_blank", rel: "noopener" },
          }),
        ]),
      ]
    );
    return card;
  });

  /**
   * Preview cards render a miniature of the actual portfolio using each
   * theme's own tokens — a colour swatch alone doesn't communicate that
   * Editorial is serif and Terminal is monospace.
   */
  function themeCard(theme) {
    const p = theme.preview;
    const card = el(
      "button",
      {
        type: "button",
        className: "theme-card",
        attrs: { "aria-pressed": String(theme.id === selectedTheme) },
        dataset: { theme: theme.id },
        on: {
          click: () => {
            selectedTheme = theme.id;
            cards.forEach((node) =>
              node.setAttribute("aria-pressed", String(node.dataset.theme === theme.id))
            );
            // Apply live, so the choice is seen rather than imagined.
            applyTheme(theme.id);
          },
        },
      },
      [
        el(
          "span",
          {
            className: "theme-preview",
            attrs: {
              "aria-hidden": "true",
              style: `background:${p.bg};border-color:${p.border}`,
            },
          },
          [
            el("span", { className: "tp-bar", attrs: { style: `background:${p.surface};border-color:${p.border}` } }, [
              el("span", { className: "tp-dot", attrs: { style: `background:${p.accent}` } }),
              el("span", { className: "tp-line", attrs: { style: `background:${p.text};width:38%` } }),
            ]),
            el("span", { className: "tp-body" }, [
              el("span", {
                className: "tp-title",
                text: "Aa",
                attrs: { style: `color:${p.text};font-family:${p.font}` },
              }),
              el("span", { className: "tp-line", attrs: { style: `background:${p.muted};width:82%` } }),
              el("span", { className: "tp-line", attrs: { style: `background:${p.muted};width:64%` } }),
              el("span", {
                className: "tp-chip",
                attrs: {
                  style: `background:${p.accent};border-radius:${p.radius};color:${p.bg}`,
                },
              }),
            ]),
          ]
        ),
        el("span", { className: "theme-card-name", text: theme.name }),
        el("span", { className: "theme-card-blurb", text: theme.blurb }),
      ]
    );
    return card;
  }

  const cards = THEMES.map(themeCard);

  /* ------------------------------------------------------------ avatar -- */

  const avatarSlot = el("div");
  const avatarInput = el("input", {
    type: "file",
    attrs: { accept: "image/png,image/jpeg,image/webp", "aria-label": "Upload avatar" },
  });

  function drawAvatar(url) {
    clear(
      avatarSlot,
      url
        ? el("img", { className: "avatar-large", src: `${url}?v=${Date.now()}`, alt: "Current avatar" })
        : el("div", { className: "avatar-large avatar-fallback", text: "·" })
    );
  }
  drawAvatar(payload.avatar_url);

  avatarInput.addEventListener(
    "change",
    guarded(async () => {
      const file = avatarInput.files[0];
      if (!file) return;
      const result = await api.uploadAvatar(file);
      drawAvatar(result.avatar_url);
      avatarInput.value = "";
      toast("Avatar updated");
    })
  );

  const removeAvatar = guarded(async () => {
    await api.deleteAvatar();
    drawAvatar(null);
    toast("Avatar removed");
  });

  /* -------------------------------------------------------------- save -- */

  const save = guarded(async () => {
    await api.saveOwner({
      name: ownerNameInput.value.trim(),
      headline: headlineInput.value.trim(),
      bio: bioInput.value.trim(),
    });
    const result = await api.saveBranding({
      site_name: siteNameInput.value.trim() || "My Portfolio",
      tagline: taglineInput.value.trim(),
      intro: introInput.value.trim(),
      welcome_message: welcomeInput.value.trim(),
      suggested_questions: questionsInput.value
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean)
        .slice(0, 8),
      chat_placeholder: placeholderInput.value.trim(),
      challenge_prompt: challengeInput.value.trim(),
      unlock_message: unlockInput.value.trim(),
      locked_message: lockedInput.value.trim(),
      voice: voiceInput.value.trim(),
      skin: selectedSkin,
      allow_visitor_theme: visitorChoice.checked,
      theme: selectedTheme,
      accent: accentInput.value.trim() || null,
      heading_font: branding.heading_font,
      body_font: branding.body_font,
    });
    toast("Profile saved");
    return result;
  });

  clear(
    mount,
    panelHead(
      "Profile & theme",
      "Everything a visitor sees before they ask anything. All of it is configuration — none of it lives in code."
    ),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Site" }),
      el("div", { style: "display:flex;flex-direction:column;gap:1rem;margin-top:1rem" }, [
        field(
          "Site name",
          siteNameInput,
          "The heading, the browser tab, and the title search engines and link previews show"
        ),
        field(
          "Site description",
          taglineInput,
          "One line under the name, and the page's description in search results"
        ),
      ]),
    ]),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Owner" }),
      el("p", {
        className: "small muted",
        text: "Who the conversation speaks for. Leave the name blank and the assistant will never invent one.",
      }),
      el("div", { style: "display:flex;flex-direction:column;gap:1rem;margin-top:1rem" }, [
        el("div", { className: "grid-2" }, [
          field("Your name", ownerNameInput, "Used in the footer and when the assistant refers to you"),
          field("Headline", headlineInput, "Shown under the site name when set"),
        ]),
        field(
          "Short bio",
          bioInput,
          "In your own words. Quoted when a visitor asks who you are and no document answers it; otherwise framing for an AI provider. Facts still come from your documents."
        ),
      ]),
    ]),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Avatar" }),
      el("div", { className: "avatar-manager", style: "margin-top:1rem" }, [
        avatarSlot,
        el("div", { style: "display:flex;flex-direction:column;gap:.5rem" }, [
          avatarInput,
          el(
            "button",
            { type: "button", className: "btn btn-danger btn-sm", on: { click: removeAvatar } },
            [icon("trash", { size: "sm" }), "Remove"]
          ),
        ]),
      ]),
      el("p", { className: "small muted", text: "PNG, JPEG, or WebP. 2 MB maximum." }),
    ]),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Welcome state" }),
      el("div", { style: "display:flex;flex-direction:column;gap:1rem;margin-top:1rem" }, [
        field(
          "Welcome headline",
          welcomeInput,
          "The first thing a visitor reads. “Ask me about my work” lands very differently from “Think you know my background?”"
        ),
        field("Introduction", introInput, "A short paragraph under the headline"),
        field(
          "Suggested questions",
          questionsInput,
          "One per line, up to 8. These become the starter chips."
        ),
      ]),
    ]),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Voice" }),
      el("p", {
        className: "small muted",
        text: "How the conversation should sound when it answers as you. Describe the tone, not the facts — the facts always come from your documents, and nothing here can add to them.",
      }),
      el("div", { style: "margin-top:1rem" }, [
        field(
          "How you sound",
          voiceInput,
          "Used only when an AI provider is configured. The local processor quotes your documents directly instead.",
        ),
      ]),
    ]),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Wording" }),
      el("p", {
        className: "small muted",
        text: "Override the built-in visitor-facing copy. Leave a field blank to keep the default shown in grey.",
      }),
      el("div", { style: "display:flex;flex-direction:column;gap:1rem;margin-top:1rem" }, [
        field("Chat placeholder", placeholderInput, "Inside the question box"),
        field("Challenge invitation", challengeInput, "Shown above a level's questions"),
        field("Unlock message", unlockInput, "Shown when a level opens"),
        field("Locked message", lockedInput, "Shown on a level they can't open yet"),
      ]),
    ]),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Theme" }),
      el("p", {
        className: "small muted",
        text: "The whole visitor interface. Preview opens it in a new tab. To add a theme, add a folder under frontend/skins/ (see skins-guide.md).",
      }),
      el("div", { className: "mode-grid", style: "margin-top:1rem" }, skinCards),
      el("label", { className: "inline-check", style: "margin-top:1rem" }, [
        visitorChoice,
        el("span", { text: "Let visitors choose their own theme and colours" }),
      ]),
    ]),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Colours" }),
      el("p", {
        className: "small muted",
        text: "For themes that use colour palettes, such as Classic. Selecting one applies it here immediately so you can see it before saving.",
      }),
      el("div", { className: "theme-cards", style: "margin-top:1rem" }, cards),
      el("div", { style: "margin-top:1rem;max-width:16rem" }, [
        field("Accent override", accentInput, "Optional hex value, e.g. #9a3412"),
      ]),
    ]),

    el("div", { className: "section-actions" }, [
      el("button", { type: "button", className: "btn btn-primary", on: { click: save } }, [
        icon("check"),
        "Save profile",
      ]),
    ])
  );
}
