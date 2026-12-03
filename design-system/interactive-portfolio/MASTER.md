# Design System Master File

> **LOGIC:** When building a specific page, first check `design-system/interactive-portfolio/pages/[page-name].md`.
> If that file exists, its rules **override** this Master file.
> If not, strictly follow the rules below.

---

**Project:** Interactive RAG portfolio (reusable; the site name is owner configuration)
**Category:** Portfolio / Personal — interactive knowledge product
**Design Dials:** Variance 4/10 (Balanced) | Motion 3/10 (Subtle) | Density 5/10 (Standard)
**Generated with:** [ui-ux-pro-max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) `search.py --design-system`, then verified and adapted (see *Deviations*).

---

## Product intent

> An interactive museum of one person's knowledge — not a document chatbot.

The visitor's loop is **Explore → Ask → Discover → Challenge → Unlock → Explore deeper**.
Every design decision serves curiosity: the interface should make the next locked
layer feel worth earning, without ever feeling like a quiz game.

---

## Deviations from generated output

The generator's top style match was **Brutalism** (`sharp corners 0px`, `no smooth
transitions`, `default fonts`). That was **rejected**: it directly contradicts the
product requirement for elegant transitions, subtle depth, and a premium feel.
Retained from the verified output: the **monochrome + single accent** color
strategy, the **Inter / Playfair Display / JetBrains Mono** type set, the spacing
and shadow scales, and the full pre-delivery checklist.

The generator listed *Heading: Inter, Body: Playfair Display*. **Inverted** —
Playfair Display is a display face and is unreadable at body sizes. Playfair is
used for display headings only; Inter carries all body and UI text.

---

## Global Rules

### Token contract

Themes redefine **only** these tokens. No component may hard-code a color, a
radius, or a font family. Adding a theme means adding one `[data-theme]` block —
never a new component rule.

| Token | Role |
|---|---|
| `--color-background` | Page ground |
| `--color-surface` | Cards, panels, rails |
| `--color-surface-raised` | Hover / elevated / input wells |
| `--color-text` | Primary reading text |
| `--color-muted` | Secondary text, metadata |
| `--color-primary` | Headings, high-emphasis marks |
| `--color-accent` | Single accent: CTAs, progress, active state |
| `--color-on-accent` | Text on accent |
| `--color-border` | Hairlines, dividers |
| `--color-locked` | Locked-state chrome |
| `--color-success` / `--color-danger` | Correct / destructive |
| `--radius`, `--radius-sm`, `--radius-lg` | Corner scale |
| `--shadow-sm/md/lg` | Depth scale |
| `--font-display`, `--font-body`, `--font-mono` | Type roles |

### Color strategy

**Monochrome + exactly one accent.** The accent is reserved for: the active
level, progress fill, the primary CTA, and unlock moments. Nothing else may use
it — that reservation is what makes an unlock feel like an event.

Explicitly forbidden: the AI-purple gradient, multi-hue gradients on surfaces,
glassmorphism as a default treatment.

### Typography

- **Display** — Playfair Display, used for the portfolio name, level names, and
  the welcome headline. Never below 20px.
- **Body / UI** — Inter. Base 16px, line-height 1.6, measure capped at ~68ch.
- **Mono** — JetBrains Mono, for level eyebrows, source citations, and metadata.
  Also carries the whole `terminal` theme.

### Spacing scale

`--space-xs 4px` · `sm 8px` · `md 16px` · `lg 24px` · `xl 32px` · `2xl 48px` · `3xl 64px`

### Motion (dial 3/10 — subtle)

- Transitions **150–250ms**, `cubic-bezier(.2,.8,.2,1)`.
- Only `opacity` and `transform` animate. Never `width`, `height`, or `top`.
- One exception to subtlety: the **unlock reveal**, which may run to 600ms —
  it is the emotional payload of the product.
- Every animation sits behind `@media (prefers-reduced-motion: reduce)`, which
  renders the final state immediately.

---

## Component Specs

### Level card (the signature component)

Three states, and **state must never be conveyed by color alone**:

| State | Icon | Border | Text | Interaction |
|---|---|---|---|---|
| Unlocked | check | `--color-border`, accent left rule | full contrast | full |
| Locked | lock | dashed | muted + requirement line | shows the challenge |
| Active | dot | accent | full contrast | current filter |

Locked cards show their **requirement text** ("Answer 2 questions about The
Surface"), never a bare padlock. A lock without an explanation reads as a
paywall.

### Source citation

Rendered **inline beneath the answer that used it**, not in a detached sidebar —
so a citation survives scrollback and works identically on mobile. Shows
document name, level, and match strength. Only sources actually returned by
retrieval are ever rendered; nothing is synthesized.

### Chat message

User messages: accent-tinted, right-aligned, `--radius-lg`.
Assistant: surface, left-aligned, full measure.
System: centered, muted, mono eyebrow.

### States (all four are designed, none are blank)

| Situation | Copy |
|---|---|
| Empty / first visit | welcome headline + suggested questions |
| Retrieving | "Searching the portfolio…" |
| Generating | "Thinking…" |
| No answer | "I couldn't find that in the knowledge you've unlocked yet." |
| Locked | "This knowledge is still hidden." |
| Challenge open | "Ready to test what you've discovered?" |
| Error | states what failed and what to do next |

---

## Anti-Patterns (Do NOT Use)

- ❌ AI-purple gradient; multi-hue gradients on surfaces
- ❌ Glassmorphism applied by default
- ❌ Emoji as icons — SVG only (Lucide)
- ❌ Literal "Level 1 / Level 2 / Level 3" as the default naming — levels are
  *named places* ("The Surface", "The Craft"). Numbering is the fallback, not the design.
- ❌ Locked state signalled by color alone
- ❌ Corporate template layouts; generic hero + feature-grid
- ❌ Missing `cursor: pointer`; invisible focus rings; instant state changes

---

## Pre-Delivery Checklist

- [ ] No emojis used as icons (SVG only)
- [ ] All icons from one set (Lucide)
- [ ] `cursor: pointer` on every clickable element
- [ ] Hover states transition in 150–300ms
- [ ] Text contrast ≥ 4.5:1 in **every** theme, light and dark
- [ ] Focus states visible for keyboard navigation
- [ ] `prefers-reduced-motion` respected
- [ ] Responsive at 375 / 390 / 768 / 1024 / 1440px
- [ ] No content hidden behind fixed bars
- [ ] No horizontal scroll on mobile
- [ ] Locked/unlocked distinguishable without color
