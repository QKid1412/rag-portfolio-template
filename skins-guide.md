# Building a theme

A **theme** (a *skin* in the code) is a whole visitor interface: layout,
interaction, and style. Several ship over the same app, among them **Classic**
(an editorial reading layout beside a rail of levels) and **Shell** (a terminal).
A new skin needs no backend change and no build step.

**Only the owner chooses the theme.** A visitor can at most switch to another
of the theme's own colour schemes, and only when the owner allows it.

This guide is written so you can hand it to an AI coding agent:

> Read skins-guide.md, then build a new skin called `<id>` that looks and
> feels like `<description>`. Follow the contract and the checklist exactly.

## How a skin loads

1. The server writes the owner's choice (**Console → Appearance**) into
   the page: `<html data-skin="<id>" data-theme="<colour scheme>"
   data-colors="<the skin's scheme ids>" data-color-choice="true|false">`.
   The signed-in owner can preview any skin with `/?skin=<id>&color=<id>`;
   for everyone else those parameters are ignored.
2. Before first paint, `index.html` swaps in the visitor's saved colour
   scheme for this skin, if the owner allows it and the skin offers it.
3. [`frontend/js/boot.js`](frontend/js/boot.js) loads
   `/static/skins/<id>/skin.css` and `skin.js`, loads the portfolio state at
   the same time, then calls `mount(root, app)`. If the skin fails to load it
   falls back to `classic`.

## Files

```
frontend/skins/<id>/
  skin.json   name, description, and colour schemes, shown in the console
  skin.js     exports mount(root, app)
  skin.css    every style the skin needs
  *.js        any other modules (import them relatively: "./parts.js")
```

- **`<id>`**: lowercase letters, digits, hyphens; 1–32 characters; starts with
  a letter or digit. The folder name *is* the id.
- **`skin.json`**: `{"name": "Paper", "description": "One line.", "colors": [...]}`.
  `colors` is optional; see [Colours](#colours).

The server finds skins by listing this folder: a folder with a `skin.js`
appears in the console with no other registration.

## A minimal skin

A complete, working skin. It answers questions and shows sources; it has no
levels, challenges, or colour schemes yet (the checklist adds those).

```js
// frontend/skins/plain/skin.js
import { el } from "/static/js/core/kit.js";

export function mount(root, app) {
  const log = el("div", { className: "plain-log" });
  const input = el("input", {
    id: "ask",
    type: "text",
    attrs: { "aria-label": "Ask a question", maxlength: "2000", autocomplete: "off" },
  });
  const form = el("form", { className: "plain-form" }, [
    input,
    el("button", { type: "submit", text: "Ask" }),
  ]);
  root.replaceChildren(
    el("main", { className: "plain" }, [
      el("h1", { text: app.siteName }),
      log,
      form,
      el("p", { className: "plain-note", text: app.privacyNote }),
    ])
  );

  const say = (role, text) => log.append(el("p", { className: `plain-${role}`, text }));

  if (!app.state) {
    say("error", `Couldn't load the portfolio: ${app.loadError?.message}`);
    return;
  }
  // A page opens empty; an earlier visit's conversation is one click away.
  if (app.earlier.length) {
    const show = el("button", { type: "button", text: "Show the earlier conversation" });
    show.addEventListener("click", () => {
      show.replaceWith(
        ...app.revealEarlier().map((m) => el("p", { className: `plain-${m.role}`, text: m.content }))
      );
    });
    log.append(show);
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question) return;
    input.value = "";
    say("user", question);
    try {
      const reply = await app.ask(question);
      say("assistant", reply.answer);
      for (const source of reply.sources) say("source", `Source: ${source.filename}`);
    } catch (error) {
      say("error", error.message);
    }
  });
}
```

```css
/* frontend/skins/plain/skin.css */
html, body { background: #fafafa; color: #111; font-family: system-ui, sans-serif; }
.plain { max-width: 40rem; margin: 0 auto; padding: 2rem 1rem; }
.plain-user { font-weight: 600; }
.plain-source, .plain-note { color: #555; font-size: 0.875rem; }
.plain-form { display: flex; gap: 0.5rem; }
.plain-form input { flex: 1; font-size: 16px; padding: 0.5rem; }
```

Sign in to the console, then open `http://localhost:8000/?skin=plain` to
see it. Visitors see it once you choose it in **Console → Appearance**.

## The `app` contract

`app` is the [`PortfolioApp`](frontend/js/core/app.js) instance. It holds all
behaviour; a skin only draws. Do not call `/api/v1` yourself, and do not edit
`core/app.js` to build a skin.

### Reading

| Member | What it is |
| --- | --- |
| `app.state` | The full `/portfolio/state` response, or `null` if loading failed |
| `app.loadError` | Why loading failed (`.message`), when `state` is `null` |
| `app.siteName` | Site name, never empty |
| `app.branding` | `{site_name, tagline, intro, welcome_message, suggested_questions[], accent, theme, ...}` |
| `app.owner` | `{name, headline, bio}`; any may be `""` |
| `app.footer` | `{show, tagline, note, contacts: [{label, href, kind, icon}]}` |
| `app.copy(key)` | Owner wording or the default: `welcome_message`, `chat_placeholder`, `challenge_prompt`, `unlock_message`, `locked_message` |
| `app.privacyNote` | One or two sentences on who writes answers and whether questions are logged. Show it near the input |
| `app.isEmpty` | `true` when no document is available yet |
| `app.showProgression` | Whether to show tiers at all. `false` when there's nothing to choose between (one public tier, or knowledge mode with no invitation) |
| `app.showSources` | Whether citations are on. Replies already respect it |
| `app.levels` | Visible tiers ("levels") in order (see below) |
| `app.portfolioTiers` | The public tiers: the portfolio itself, always open |
| `app.exploreTiers` | Optional tiers a visitor may open by answering their questions. Present them as optional, never as the way through the portfolio |
| `app.invitedTiers` | Tiers open through an invitation. Only people invited see these |
| `app.starters` | Starter questions by tier for the home page: `[{level, locked, questions[]}]`. A locked tier has none; offer its questions instead. `level` is `null` when there is nothing to group. A skin may show the flat `branding.suggested_questions` instead |
| `app.triesText(level)` | "2 wrong answers left today" for a closed tier, or `""` when the owner set no limit. Show it next to the tier's questions |
| `app.lang` | `"en"` or `"zh"`: see [Languages](#languages) |
| `app.level(id)` | One tier, or `null` |
| `app.nextChallenge(levelId)` | First unanswered question of a **closed** optional tier, or `null` |
| `app.invitation` | After `load()`: the outcome of an invitation link the page was opened with, `{ok: true, label, opened_names}` or `{ok: false, message}`; `null` when there was none. Show it once |
| `app.history` | The whole stored conversation: `[{role: "user" \| "assistant" \| "system", content, sources?, actions?}]` |
| `app.intro` | The owner's 30-second introduction, `{title, items: [{label, text}], contacts}`, or `null` while it is off. `introButton(app)` draws it |
| `app.earlier` | The part of it from earlier visits. A page opens empty: offer to show these, don't replay them unasked |
| `app.colors` | The skin's colour schemes: `{list: [{id, name, swatch, background, text}], current, default, canChange, choose(id)}` |

A **tier** ("level"): `{id, name, subtitle, description, access, unlocked,
requirement, document_count, challenge_count, solved_count, required_count,
open_until, invited, tries_left, suggested_questions[], challenges[]}`. `access` is `public`, `challenge`
(optional) or `invitation`. `challenges` holds an optional tier's own
questions, which are the way in; it is empty for every other tier. Only
`required_count` correct answers are needed. `open_until` is a Unix time when
the owner limited how long access lasts. `requirement` is a plain sentence to
show ("Answer both questions"). `tries_left` is how many wrong answers the
visitor may still give today; at `0` no answer counts, so don't show the
questions. It is `null` without a limit.

A **challenge**: `{id, prompt, type, options[], has_hint, solved}` where
`type` is `yes_no`, `number`, `multiple_choice` (options are `{id, text}`),
`short_text`, or `free_text`.

### Doing

| Call | Result |
| --- | --- |
| `await app.ask(text, {onText?})` | `{answer, sources, actions, state, notice, related, want, offer, nudge}`. Throws an `Error` whose `message` is fit to show. `onText(text)` gets the answer so far while it is written; the result replaces it |
| `await app.attempt(levelId, challengeId, answer)` | `{correct, feedback, newly_unlocked[], newly_unlocked_names[], tries_left}`. Send `"yes"`/`"no"` for `yes_no` and the option `id` for `multiple_choice` |
| `await app.hint(levelId, challengeId)` | `{hint}`. Only offer it when `challenge.has_hint` |
| `await app.redeem(code)` | `{label, opened_names[]}` after using an invitation code. Throws an `Error` fit to show; unknown, expired and revoked codes read the same |
| `app.revealEarlier()` | Returns `app.earlier` to draw, and lets follow-up questions refer back to it. Until it is called, each visit starts a fresh conversation |
| `app.clearHistory()` | Forget the conversation; open tiers and invitations are kept |
| `app.colors.choose(id)` | Switch to another of the skin's colour schemes now and remember it for this visitor. Only when `app.colors.canChange` |
| `app.on("language", fn)` | `fn(lang)` when the visitor's language changes; redraw every word |
| `app.on("state", fn)` | `fn(state)` after every change (a solved question, an unlock). Returns an unsubscribe function |

In `ask`'s result:

- `sources`: `[{filename, snippet, level_name}]`, already empty when citations are off.
- `actions`: the owner's contacts and links from the cited documents: `[{type, label, url, icon}]`. Open them in a new tab.
- `state`: `answered`, `unknown`, `locked`, `empty`, `greeting`, or `error`.
- `notice`: a line to show under this answer when today's AI answers are used
  up, or `""`. It isn't stored with the conversation.
- `related`: up to three questions to ask next, each with an answer the
  visitor may read. Draw them with `relatedQuestions(reply.related, ...)`.
- `want`: `{label, thanks, send()}` when there was no answer and the visitor
  can ask for one, or `null`. Draw it with `wantButton(want)`. It isn't
  stored either.
- `offer`: `{level, challenge, lockedName}` when the answer lies in a closed
  optional tier. `level` is that tier and `challenge` its next question; show
  it right there, as optional.
- `nudge`: a closed optional tier to mention once after a few questions, or `null`.

The conversation is saved for you by `ask` and `attempt`; don't store it
again.

### Helpers

Import them from `/static/js/core/kit.js`:

| Helper | What it does |
| --- | --- |
| `el(tag, props, children)`, `clear(node, ...children)` | Build elements safely (text, never HTML). `clear` skips `null` children; `replaceChildren` would print them as "null" |
| `svg(tag, attrs, children)` | The same for SVG drawings |
| `challengeCard(level, challenge, {onAttempt, onHint, submitLabel?, hintLabel?})` | One challenge question with the right input for its type, "Check answer", a hint button, and feedback. Unstyled: style its `.kit-*` classes (listed in [`challenge.js`](frontend/js/core/challenge.js)) under your root class |
| `wantButton(reply.want, {className?})` | The "want to know? tell me" button under a reply with no answer, or `null`. Sends once, then says thanks. Style `.kit-want`, `.kit-want-button` (`.is-sent` afterwards), `.kit-want-error` |
| `relatedQuestions(reply.related, {onPick, className?})` | "You could also ask": the questions as buttons, or `null`. Call it for every answer; it removes the ones under earlier answers. `onPick(question)` should ask it. Style `.kit-related`, `.kit-related-label`, `.kit-related-button` |
| `introButton(app, {className?})` | The button that opens the owner's 30-second introduction, or `null` while it is off. Put it on the home page. Set `--kit-surface`, `--kit-line`, `--kit-accent` and `--kit-radius` under your root class for its card (`.kit-intro`) |
| `draftAnswer(stopPending, place)` | Shows an answer while it is written: pass its `show` as `onText`, and call `end(node)` with the finished answer, or `end()` after an error. `place()` puts an empty answer on the page and returns `{node, text}` |
| `t(text, values?)` | A skin's own words in the visitor's language; see below |
| `colorChoices(app.colors, {legend?})` | The visitor's colour schemes as a radio group of swatches, or `null` when they can't change colours. Style `.kit-colors`, `.kit-color`, `.kit-color-input`, `.kit-swatch` |
| `announce(text)`, `prefersReducedMotion()`, `scrollToEnd(node)`, `isSafeHref(url)` | Screen-reader announcements, motion preference, scrolling, link checks |

### Languages

A skin is in English unless it exports the languages it has words for:

```js
export const languages = ["en", "zh"];
```

Then the interface starts in the browser's language and follows the language
of the visitor's questions. Wrap every word of the skin in `t("Send")`, add
its Chinese to `ZH` in [`core/i18n.js`](frontend/js/core/i18n.js), and redraw
on `app.on("language", ...)`. Text from `app` is already in the right
language: an owner writes "Work | 工作", and each visitor gets their half
(any skin without `languages` gets the English one).

## Checklist

A skin is finished when all of these hold.

A **showcase skin** — one built mainly for its look — may leave out the
tiers: it then answers from what the visitor can already open (the public
portfolio), and skips the challenge, invitation and colour items below. Say
so in its `skin.json` description. Access is decided on the server either
way, so leaving them out never exposes anything.

**Function**
- [ ] The question input has `id="ask"` (the page's skip link targets it) and a label.
- [ ] Handles `app.state === null` by showing `app.loadError.message`.
- [ ] Opens with the welcome (`app.copy("welcome_message")`, `branding.intro`,
      `branding.suggested_questions` as clickable questions), also on a
      return visit. When `app.earlier` has messages, offers to show them
      (`app.revealEarlier()`) and to start over (`app.clearHistory()`).
- [ ] Says so when `app.isEmpty`.
- [ ] Shows `app.privacyNote` near the input.
- [ ] Renders `actions` as links and `sources` when present.
- [ ] Shows `notice` under the answer when it isn't empty.
- [ ] Shows `wantButton(reply.want)` under the answer when there is one, and
      `relatedQuestions(reply.related, ...)`.
- [ ] Keeps the start of a new answer in view, and has it read out once
      (`announce`, or a live region, not both).
- [ ] When `app.showProgression`: shows the portfolio, the optional tiers and
      the invited ones apart; lets the visitor answer a closed optional tier's
      questions (every question type, plus hints); handles `offer` and
      `nudge`; and announces what opened.
- [ ] Offers a way to enter an invitation code (`app.redeem(code)`), and shows
      `app.invitation` once after loading.
- [ ] When `app.colors.canChange`: a way to change colours
      (`colorChoices(app.colors)`, or your own control calling
      `app.colors.choose(id)`). Never a way to change the theme.
- [ ] Shows `app.footer` contacts when `footer.show`.

**Safety**
- [ ] Builds every element with `el()` or `textContent`. Never put answer,
      document, owner, or history text into `innerHTML`.
- [ ] Puts only links that pass `isSafeHref(url)` (from `kit.js`) in an `href`.
      Links opening a new tab get `rel="noopener noreferrer"`.
- [ ] Loads nothing from other sites except Google Fonts, through an
      `@import` at the top of `skin.css`.

**Accessibility and layout**
- [ ] Everything works with the keyboard; focus is always visible.
- [ ] New answers are announced (`announce(text)` from `kit.js`).
- [ ] Respects `prefers-reduced-motion` (`prefersReducedMotion()` in `kit.js`).
- [ ] Text contrast is at least 4.5:1.
- [ ] No horizontal scrolling at 375 px wide; inputs use a 16 px font on phones.

**Style**
- [ ] All CSS is in `skin.css`, under one root class (like `.sh` or `.plain`),
      plus `html, body` background. Don't restyle other skins' classes.
- [ ] Doesn't depend on `/static/css/app.css` (that is Classic's and the
      console's).

## Appearance options

The owner sets a few presets in **Console → Appearance**. The server writes
them on `<html>` before the skin loads:

| Attribute | Values (default first) | Who honours it |
| --- | --- | --- |
| `data-density` | `comfortable`, `compact` | skins that declare `density` |
| `data-width` | `standard`, `wide` | skins that declare `width` |
| `data-sidebar` | `show`, `hide` | skins that declare `sidebar` |
| `data-background` | `ambient`, `none` | skins that declare `background` |
| `data-motion` | `subtle`, `standard`, `off` | every skin |
| `data-accent` | a hex colour or empty | skins that declare `accent` |
| `data-chat` | `reading`, `bubbles`, `cards` | skins that declare `chat`: question-and-answer prose, chat bubbles (visitor on the right), or name-labelled cards |

List the ones your skin supports in `skin.json` as `"options": ["density",
"width"]`; the console shows only those. Style them with selectors such as
`:root[data-density="compact"] .paper { ... }`.

Motion is not optional. `base.css` stops every animation and transition when
`data-motion="off"` or the visitor's device asks for reduced motion, and
`prefersReducedMotion()` from the kit reports both. Keep anything beyond a
short fade behind `:root[data-motion="standard"]`, and animate only
`opacity` and `transform`.

A `thumbnail.svg` (16:9) in the skin folder becomes its picture in the
console; without one, the console draws the first colour scheme.

While the owner is signed in, `<html data-preview="true">` marks the
console's preview: the kit's storage then keeps everything in memory, so a
preview never touches a visitor's saved conversation or progress.

## Colours

A skin may offer several colour schemes. List them in `skin.json`, the
default first:

```json
"colors": [
  {"id": "paper", "name": "Paper", "swatch": "#b3261e", "background": "#f4efe6", "text": "#1a1714"},
  {"id": "night", "name": "Night", "swatch": "#d9a441", "background": "#121110", "text": "#ece6da"}
]
```

- `id`: same rules as a skin id. It becomes `<html data-theme="<id>">`.
- `swatch`, `background`, `text`: hex colours for the console's preview card
  and the visitor's swatches. Anything that isn't plain hex is dropped.

Then define each scheme in `skin.css` as variables, with the first scheme on
`:root` and the others on `:root[data-theme="<id>"]`, and use only the
variables in your rules:

```css
:root { --paper-bg: #f4efe6; --paper-text: #1a1714; --paper-accent: #b3261e; }
:root[data-theme="night"] { --paper-bg: #121110; --paper-text: #ece6da; --paper-accent: #d9a441; }
```

Prefix the variables with your root class so they never collide with
another skin's. Check every scheme for 4.5:1 text contrast.

The owner picks the scheme in the console. If they allow it, visitors can pick
another of *this skin's* schemes (`app.colors`); it is saved per skin in their
browser and applied before first paint. A skin with no `colors` has one look,
and visitors see no colour control.

Classic's schemes are the five palettes in
[`tokens.css`](frontend/css/tokens.css) (editorial, minimal, midnight,
playful, terminal). `branding.accent`, when set, overrides the accent in
Classic and Shell (`applyAccent()` from `kit.js`); Interview tints its rules and marks with it; other skins may ignore it.

## Test it

1. Run the app (`uvicorn app.main:app --reload --app-dir backend`), sign in
   at `/admin`, and open `/?skin=<id>` (add `&color=<id>` for each colour
   scheme).
2. Upload or add a few documents (see [content-guide.md](content-guide.md)),
   then go through the checklist: first visit, a question, a locked answer,
   every challenge type, an unlock, a reload (history), Start over, a
   375 px-wide window, keyboard only, every colour scheme.
3. Turn **Console → Product mode → Show sources** off and on, and switch to
   knowledge mode: the skin must follow both.
4. `python -m pytest backend/tests -q`: the skin must appear in
   `GET /api/v1/skins`, with a `skin.json` description and a `skin.css`.
5. Make it the default in **Console → Appearance**.

Reference skins: [`classic`](frontend/skins/classic/skin.js) (full featured)
and [`shell`](frontend/skins/shell/skin.js) (one file, a different interaction
model). [`arcade`](frontend/skins/arcade/skin.js) is a full-featured skin with
a lot of motion; [`wheel`](frontend/skins/wheel/skin.js) moves one part of the
page between two layouts and speaks Chinese;
[`starmap`](frontend/skins/starmap/skin.js) keeps its layout rules in a small
file with tests of its own. Those two share their tiers, invitations, question
box and conversation: [`core/chat-page.js`](frontend/js/core/chat-page.js) with
[`css/chat-page.css`](frontend/css/chat-page.css), a good start for another
chat theme. [`interview`](frontend/skins/interview/skin.js) and
[`bento`](frontend/skins/bento/skin.js) are showcase skins (public documents
only).

## Design references

Classic and Shell were polished against open-source UI/UX agent skills, which
are worth giving an agent along with this guide:

- [ui-ux-pro-max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill):
  a searchable catalogue of styles, palettes and UX rules (contrast, touch
  targets, motion).
- [ibelick/ui-skills](https://github.com/ibelick/ui-skills): baseline UI,
  accessibility and motion-performance rules (animate only transform and
  opacity, keep feedback under about 200 ms, respect reduced motion).
- [Anthropic's frontend-design skill](https://github.com/anthropics/skills/tree/main/skills/frontend-design):
  commit to one clear aesthetic direction instead of a generic look.
- [frontend-ui-engineering](https://github.com/addyosmani/agent-skills):
  accessibility and interaction checks for production UI.
