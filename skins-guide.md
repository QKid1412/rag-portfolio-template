# Building a theme

A **theme** (a *skin* in the code) is a whole visitor interface: layout,
interaction, and style. **Classic** (a chat beside a rail of levels) and
**Shell** (a terminal where you type questions and commands) are two skins
over the same app. A new skin needs no backend change and no build step.

This guide is written so you can hand it to an AI coding agent:

> Read skins-guide.md, then build a new skin called `<id>` that looks and
> feels like `<description>`. Follow the contract and the checklist exactly.

## How a skin loads

1. The server picks the skin: the owner's choice (**Console → Profile &
   theme**), or `?skin=<id>` in the URL when the owner lets visitors choose
   (the signed-in owner can always preview). It writes it into the page as
   `<html data-skin="<id>">`.
2. Before first paint, `index.html` swaps in the visitor's saved choice, if
   visitors may choose.
3. [`frontend/js/boot.js`](frontend/js/boot.js) loads
   `/static/skins/<id>/skin.css` and `skin.js`, loads the portfolio state at
   the same time, then calls `mount(root, app)`. If the skin fails to load it
   falls back to the owner's default, then to `classic`.

## Files

```
frontend/skins/<id>/
  skin.json   name and description, shown in the console and theme menus
  skin.js     exports mount(root, app)
  skin.css    every style the skin needs
  *.js        any other modules (import them relatively: "./parts.js")
```

- **`<id>`**: lowercase letters, digits, hyphens; 1–32 characters; starts with
  a letter or digit. The folder name *is* the id.
- **`skin.json`**: `{"name": "Paper", "description": "One line.", "palettes": false}`.
  Set `"palettes": true` only if the skin uses the colour palette tokens (see
  [Colours](#colours)).

The server finds skins by listing this folder: a folder with a `skin.js`
appears in the console and the menus with no other registration.

## A minimal skin

A complete, working skin. It answers questions and shows sources; it has no
levels, challenges, or theme switcher yet (the checklist adds those).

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
  for (const message of app.history) say(message.role, message.content);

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

Open `http://localhost:8000/?skin=plain` to see it.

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
| `app.showProgression` | `false` in knowledge mode: hide levels and challenges entirely |
| `app.showSources` | Whether citations are on. Replies already respect it |
| `app.levels` | Visible levels in order (see below); `[]` in knowledge mode |
| `app.level(id)` | One level, or `null` |
| `app.nextChallenge(levelId)` | First unanswered challenge of an unlocked level, or `null` |
| `app.history` | Stored conversation: `[{role: "user" \| "assistant" \| "system", content, sources?, actions?}]` |
| `app.skins` | `{list: [{id, name, description}], current, default, canSwitch, choose(id)}` |

A **level**: `{id, name, subtitle, description, unlocked, requirement,
document_count, challenge_count, solved_count, challenges[]}`. Locked levels
have `challenges: []` (the server never sends their questions).

A **challenge**: `{id, prompt, type, options[], has_hint, solved}` where
`type` is `yes_no`, `number`, `multiple_choice` (options are `{id, text}`),
`short_text`, or `free_text`.

### Doing

| Call | Result |
| --- | --- |
| `await app.ask(text)` | `{answer, sources, actions, state, offer, nudge}`. Throws an `Error` whose `message` is fit to show |
| `await app.attempt(levelId, challengeId, answer)` | `{correct, feedback, newly_unlocked_names[]}`. Send `"yes"`/`"no"` for `yes_no` and the option `id` for `multiple_choice` |
| `await app.hint(levelId, challengeId)` | `{hint}`. Only offer it when `challenge.has_hint` |
| `app.clearHistory()` | Forget the conversation; unlocked levels are kept |
| `app.skins.choose(id)` | Save the visitor's theme and reload into it |
| `app.on("state", fn)` | `fn(state)` after every change (a solved question, an unlock). Returns an unsubscribe function |

In `ask`'s result:

- `sources`: `[{filename, snippet, level_name}]`, already empty when citations are off.
- `actions`: links the owner configured: `[{type, label, url, icon}]`.
- `state`: `answered`, `unknown`, `locked`, `empty`, `greeting`, or `error`.
- `offer`: `{level, challenge, lockedName}` when the answer is locked and a
  question from an open level would unlock it. Show that challenge right there.
- `nudge`: a level whose challenge to suggest after a few questions, or `null`.

The conversation is saved for you by `ask` and `attempt`; don't store it
again.

## Checklist

A skin is finished when all of these hold.

**Function**
- [ ] The question input has `id="ask"` (the page's skip link targets it) and a label.
- [ ] Handles `app.state === null` by showing `app.loadError.message`.
- [ ] Shows the welcome (`app.copy("welcome_message")`, `branding.intro`,
      `branding.suggested_questions` as clickable questions) on a first
      visit, and replays `app.history` on a return visit, with a way to
      start over (`app.clearHistory()`).
- [ ] Says so when `app.isEmpty`.
- [ ] Shows `app.privacyNote` near the input.
- [ ] Renders `actions` as links and `sources` when present.
- [ ] When `app.showProgression`: shows levels and their state, lets the visitor
      answer an unlocked level's challenges (every question type, plus hints),
      handles `offer` and `nudge`, and announces unlocks.
- [ ] When `app.skins.canSwitch` and there is more than one skin: a way to
      switch (`app.skins.choose(id)`).
- [ ] Shows `app.footer` contacts when `footer.show`.

**Safety**
- [ ] Builds every element with `el()` or `textContent`. Never put answer,
      document, owner, or history text into `innerHTML`.
- [ ] Puts only links that pass `isSafeHref(url)` (from `kit.js`) in an `href`.
      Links opening a new tab get `rel="noopener noreferrer"`.
- [ ] Loads nothing from other sites except fonts already in `index.html`.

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

## Colours

The five palettes (editorial, minimal, midnight, playful, terminal) are CSS
variables in [`tokens.css`](frontend/css/tokens.css), switched by
`<html data-theme>`. A skin may ignore them (Shell does) or use them: read
`var(--color-background)`, `var(--color-text)`, `var(--color-accent)`, and so
on, call `applyConfiguredTheme(branding.theme, branding.accent, {allowVisitor:
branding.allow_visitor_theme !== false})` from `kit.js` on load, and set
`"palettes": true` in `skin.json`. `createThemePicker()` from `kit.js` builds
Classic's menu of palettes and skins if you want to reuse it.

## Test it

1. Run the app (`uvicorn app.main:app --reload --app-dir backend`) and open
   `/?skin=<id>`.
2. Upload or add a few documents (see [content-guide.md](content-guide.md)),
   then go through the checklist: first visit, a question, a locked answer,
   every challenge type, an unlock, a reload (history), Start over, a
   375 px-wide window, keyboard only.
3. Turn **Console → Product mode → Show sources** off and on, and switch to
   knowledge mode: the skin must follow both.
4. `python -m pytest backend/tests -q`: the skin must appear in
   `GET /api/v1/skins`.
5. Make it the default in **Console → Profile & theme**.

Reference skins: [`classic`](frontend/skins/classic/skin.js) (full featured)
and [`shell`](frontend/skins/shell/skin.js) (one file, a different
interaction model).
