/**
 * Profile: the site, its owner, welcome copy, voice, pictures. The theme and
 * its colours are on the Appearance page.
 *
 * Site and owner are edited side by side but saved as separate settings.
 * The site name titles the page; the owner is who the conversation speaks
 * for. Neither is derived from the other.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { field, guarded, panelHead, textArea, textInput, toast, trackUnsaved } from "./shared.js";

/** The letter the default preview picture shows; see preview_image in main.py. */
function initialOf(name) {
  const letter = (name || "").trim().charAt(0).toUpperCase();
  return /[A-Z]/.test(letter) ? letter : "A";
}

/** One public image: what it is now, an upload button, and Remove. */
function imageManager({ name, url, upload, remove, className, empty }) {
  const slot = el("div");
  const input = el("input", {
    type: "file",
    attrs: { accept: "image/png,image/jpeg,image/webp", "aria-label": `Upload: ${name}` },
  });

  function draw(current) {
    clear(
      slot,
      current
        ? el("img", { className, src: `${current}?v=${Date.now()}`, alt: `Current ${name.toLowerCase()}` })
        : el("div", { className: `${className} avatar-fallback`, text: empty })
    );
  }
  draw(url);

  input.addEventListener(
    "change",
    guarded(async () => {
      if (!input.files[0]) return;
      draw(await upload(input.files[0]));
      input.value = "";
      toast(`${name} updated`);
    })
  );
  const removeImage = guarded(async () => {
    await remove();
    draw(null);
    toast(`${name} removed`);
  });

  return el("div", { className: "avatar-manager", style: "margin-top:1rem" }, [
    slot,
    el("div", { style: "display:flex;flex-direction:column;gap:.5rem" }, [
      input,
      el(
        "button",
        { type: "button", className: "btn btn-danger btn-sm", on: { click: removeImage } },
        [icon("trash", { size: "sm" }), "Remove"]
      ),
    ]),
  ]);
}

export async function renderBranding(mount) {
  const payload = await api.branding();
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
    placeholder: "Event coordinator — festivals, fundraisers, and the people who make them work",
  });
  const bioInput = textArea(owner.bio || "", 3, { maxlength: "1000" });
  const introInput = textArea(branding.intro || "", 3, { maxlength: "600" });
  const welcomeInput = textArea(branding.welcome_message || "", 2, { maxlength: "600" });
  const questionsInput = textArea(
    (branding.suggested_questions || []).join("\n"),
    4,
    { maxlength: "1000" }
  );
  // Visitor-facing wording. Blank keeps the built-in copy, so an owner only
  // overrides the lines they care about.
  const placeholderInput = textInput(branding.chat_placeholder || "", {
    maxlength: "120",
    placeholder: "Ask a question…",
  });
  const challengeInput = textInput(branding.challenge_prompt || "", {
    maxlength: "160",
    placeholder: "Curious for more?",
  });
  const unlockInput = textInput(branding.unlock_message || "", {
    maxlength: "200",
    placeholder: "Its documents are now part of the conversation. Ask about them.",
  });
  const lockedInput = textInput(branding.locked_message || "", {
    maxlength: "200",
    placeholder: "Answer its questions to open it.",
  });

  // The only place the assistant's personality comes from. Nothing about tone
  // is in the code, so two portfolios built from this repo don't sound alike.
  const voiceInput = textArea(branding.voice || "", 3, {
    maxlength: "400",
    placeholder:
      "Direct and concrete. Happy to say “I don't know”. Prefers specifics over adjectives.",
  });

  /* ------------------------------------------------------------ images -- */

  const avatar = imageManager({
    name: "Avatar",
    url: payload.avatar_url,
    upload: async (file) => (await api.uploadAvatar(file)).avatar_url,
    remove: api.deleteAvatar,
    className: "avatar-large",
    empty: "·",
  });
  const shareImage = imageManager({
    name: "Link preview picture",
    url: payload.share_url,
    upload: async (file) => (await api.uploadShareImage(file)).share_url,
    remove: api.deleteShareImage,
    className: "share-large",
    empty: initialOf(owner.name || branding.site_name),
  });

  /* -------------------------------------------------------------- save -- */

  const saved = trackUnsaved(mount);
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
    });
    saved();
    toast("Profile saved");
    return result;
  });

  clear(
    mount,
    panelHead(
      "Profile",
      "Who the site is about and what a visitor reads first. The look is on the Appearance page."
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
          field("Headline", headlineInput, "Shown under the site name, and after it in the browser tab"),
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
      avatar,
      el("p", { className: "small muted", text: "PNG, JPEG, or WebP. 2 MB maximum." }),
    ]),

    el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Link preview picture" }),
      el("p", {
        className: "small muted",
        text: "What chat apps and social sites show when somebody shares your link. Without one it's your avatar, or your initial. Apps keep old previews for a while.",
      }),
      shareImage,
      el("p", { className: "small muted", text: "PNG, JPEG, or WebP, best at 1200 × 630. 2 MB maximum." }),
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
          "One per line, up to 8. Shown under the first public tier, unless that tier has its own (Access tiers)."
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
        text: "Override the built-in visitor-facing copy. Leave a field blank to keep the default shown in grey, which is also translated for visitors who use Chinese. To write your own in two languages, put “|” between them: “Ask me anything | 随便问”. The same works for the name, headline, introduction, and suggested questions.",
      }),
      el("div", { style: "display:flex;flex-direction:column;gap:1rem;margin-top:1rem" }, [
        field("Chat placeholder", placeholderInput, "Inside the question box"),
        field("Challenge invitation", challengeInput, "Shown above a level's questions"),
        field("Unlock message", unlockInput, "Shown when a level opens"),
        field("Locked message", lockedInput, "Shown on a level they can't open yet"),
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
