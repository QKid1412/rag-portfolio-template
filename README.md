# Interactive RAG portfolio

**A portfolio you can talk to, and unlock.**

A reusable application for anyone's personal portfolio, whatever they do for a
living: teacher, nurse, designer, electrician, developer. Clone it, name it,
import your own material, and publish — without editing source code. Nothing
in the code names a product or a person; the site name, the owner, and every
visitor-facing line are settings.

Upload documents about yourself. Visitors don't scroll a page — they interview
it: ask a question, follow what interests you, and open the parts you keep
locked by answering a question you chose.

```
Explore → Ask → Discover → Challenge → Unlock → Explore deeper
```

Built with **FastAPI**, **ChromaDB**, and vanilla ES modules. No build step, no
Node toolchain, and it runs with **no API key at all**.

## Start here

1. **Use this template** on GitHub (or fork it), then clone your copy.
2. **Run it:** `cp .env.example .env`, set `ADMIN_API_KEY`, then
   `./scripts/dev.sh` and open <http://127.0.0.1:8000>. It starts with four
   fictional sample documents and levels, so you can try it straight away.
3. **Make it yours:** sign in at `/admin` with your `ADMIN_API_KEY`. Set the
   site name, your profile, levels and questions, contacts, theme. Or edit
   `config/portfolio.json` before the first run.
4. **Write your documents** ([content-guide.md](content-guide.md)). Put the
   ones to publish in [`content/`](content/README.md), one subfolder per
   level, replacing the samples. **In a public repository, `content/` is
   public**, optional and invitation tiers included; upload private documents in the console
   instead, or make your repository private.
5. **Deploy** ([deployment-guide.md](deployment-guide.md)): with Docker on
   any server, on Render by hand, or with vibe-deploy (`vibe.config.ts`, free
   plan). Then add your **custom domain** (same guide, "Custom domain").
6. **Optional: a theme of your own.** Ask an AI coding agent: *"Read
   skins-guide.md and build a theme called `paper` that feels like a printed
   CV"*. See [skins-guide.md](skins-guide.md).

| Doc | For |
|---|---|
| [ROADMAP.md](ROADMAP.md) | Current status, known limitations, what's planned |
| [content-guide.md](content-guide.md) | Writing documents the site answers well from, and the `content/` folder |
| [content-templates/](content-templates/README.md) | Fill-in question templates, 21 in English and 21 in Chinese, from interview stories to favourite food |
| [skins-guide.md](skins-guide.md) | Building a new theme (a whole new interface), by hand or with an AI agent |
| [deployment-guide.md](deployment-guide.md) | Docker, Render, vibe-deploy, custom domains, costs |
| [development-guide.md](development-guide.md) | Architecture, request flow, tests, extending |

---

## Two products, one repository

The whole thing is a switch in the admin console — and it is enforced by the
retrieval layer, not just the interface.

| | **Portfolio mode** (questions on) | **Knowledge mode** (questions off) |
|---|---|---|
| Experience | The portfolio, plus optional areas to explore | Ask anything |
| Retrieval | Filtered to the tiers each visitor can open | Public and optional tiers |
| UI | Contents grouped as Portfolio / Explore more / Invited | Chat only |
| Good for | A professional portfolio with a personal side | Chat-with-my-documents |

Invitation tiers stay private in both modes. Switching to knowledge mode
**preserves** every tier, question, invitation, and document assignment.

---

## Quick start

```bash
git clone <your-copy> && cd <your-copy>
cp .env.example .env          # set ADMIN_API_KEY; everything else is optional
./scripts/dev.sh              # creates .venv, installs deps, runs the server
```

Open <http://127.0.0.1:8000>. Sign in at `/admin` with your `ADMIN_API_KEY`.
The script works from Git Bash and WSL on Windows too — it detects the
virtualenv layout rather than assuming one.

### About that first install

You need **one** way to turn text into vectors. Pick either:

| | Install | Notes |
|---|---|---|
| **An OpenAI or Gemini key** (or an OpenAI-compatible API with an embedding model) | `pip install -r backend/requirements.txt` | Small and fast (~50 MB). An Anthropic key alone is not enough: Claude has no embeddings API |
| **No key, fully local** | `pip install -r backend/requirements-local.txt` | Adds PyTorch — a **~2 GB** one-time download, plus a ~90 MB model fetched from Hugging Face on first start; then works offline |

`dev.sh` installs the local option by default so a fresh clone works with no
account anywhere. If you already have an API key, skip the big download:

```bash
SKIP_LOCAL_EMBEDDINGS=1 ./scripts/dev.sh
```

If neither is available the app still starts, and tells you exactly which of
the two to fix rather than failing with a stack trace.

<details>
<summary>Windows (PowerShell)</summary>

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-local.txt
Copy-Item .env.example .env
$env:PYTHONPATH="$PWD\backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

Use `requirements.txt` instead of `requirements-local.txt` if you have an
OpenAI or Gemini key and want to skip the PyTorch download.
</details>

### One-click setup

You don't have to build the portfolio by hand. **Console → Quick setup** takes
what you already have and drafts the whole thing:

| Source | What it reads |
|---|---|
| Resume | PDF, DOCX, TXT, or Markdown — split into sections by heading |
| GitHub username | Optional, for people who write code: public, non-forked repos with descriptions |
| LinkedIn export | The `.zip` from Settings → Get a copy of your data |
| Pasted text | Anything: a bio, notes, a project write-up |

It produces documents, access tiers, questions, and a profile — then shows
them to you as an editable checklist. **Nothing is written until you press
Apply**, and you can uncheck anything you don't want.

The profile it drafts is identity only: your name, a headline read off the
resume header or the first line of your summary, a short bio, and a suggested
site name. All four are editable guesses; a field left blank keeps its current
value. If the portfolio already has an owner, the drafted profile arrives
**unticked**, so a second import never renames your site unasked. Theme,
voice, copy, and contacts are never part of a draft.

Two things worth knowing about the questions it writes:

- **Without an API key** it only generates questions whose answers it can
  actually *count* — how many roles, which language appears most. It will not
  invent an expected answer from prose, because a challenge with a wrong
  answer is worse than no challenge at all. Your professional material is
  drafted as public tiers; personal material becomes an optional tier whose
  questions are written from the public ones. If it can't write any, the
  optional tier is flagged and stays closed until you add some.
- **With an API key** it reads your documents and writes richer questions
  across all the types. Check the expected answers before applying either way.

Apply in **merge** mode (default, keeps what's there) or **replace** mode
(clears existing documents and tiers first — it asks before doing that).

### Try it with the sample corpus

`content/` holds one fictional document per level (copies of
`sample-data/levels/`, which the tests use), and `config/portfolio.json` ships
questions written against them, so the optional tiers work out of the box: they
are indexed when the server starts.

1. Open `/` and ask *"What kind of opportunities are you open to?"*
2. Open **The Work** under *Explore more* in the left rail and answer its questions
3. **The Work** opens, and its document becomes searchable
4. Sign in at `/admin`, then open `/?skin=wheel` or `/?skin=starmap` to preview another theme

---

## Configuration

Everything portfolio-specific lives in **`config/portfolio.json`** — site,
owner, levels, questions, footer contacts, theme. Nothing personal is
hard-coded, and the repo seed names nobody: the site is "My Portfolio" and the
owner is blank until you fill them in.

On first run that file is copied to `backend/data/portfolio/portfolio.json`,
which the admin console then owns. **To re-seed from the repo file, delete the
copy in `backend/data/portfolio/` and restart.**

```jsonc
{
  "settings": { "levels_enabled": true },
  "branding": {
    "site_name": "My Portfolio",
    "tagline": "A portfolio you can talk to, and unlock.",
    "welcome_message": "Start anywhere. Ask what I do.", // or in two languages: "Ask me | 问我"
    "suggested_questions": ["Who are you, in one paragraph?"],
    "theme": "editorial"
  },
  "owner": {
    "name": "",
    "headline": "",
    "bio": ""
  },
  "footer": {
    "show": true,
    "contacts": [
      { "id": "email", "label": "Email", "kind": "email", "value": "hi@example.com" },
      { "id": "linkedin", "label": "LinkedIn", "kind": "url", "value": "https://linkedin.com/in/you" }
    ]
  },
  "levels": [
    {
      "id": "professional",
      "name": "Professional",
      "subtitle": "Portfolio",
      "order": 1,
      "access": "public"
    },
    {
      "id": "personal",
      "name": "Beyond work",
      "subtitle": "Explore more",
      "order": 2,
      "access": "challenge",
      "required_correct": 1,
      "access_days": null,
      "challenges": [
        {
          "id": "q1",
          "type": "short_text",
          "prompt": "Which two fields does their education combine?",
          "expected": "hospitality and graphic design",
          "hint": "Ask about their background."
        }
      ]
    },
    {
      "id": "inner-circle",
      "name": "Inner circle",
      "order": 3,
      "access": "invitation"
    }
  ]
}
```

### Site and owner are different settings

| | Setting | Used for |
|---|---|---|
| **Site** | `branding.site_name` | The masthead, the browser tab, `<title>`, `og:title` — **one setting, everywhere** |
| | `branding.tagline` | The line under the name, and the meta / Open Graph description |
| | `branding.skin`, `theme` (its colour scheme), `accent` | How it looks |
| **Owner** | `owner.name` | The footer copyright, and who the assistant speaks for |
| | `owner.headline` | Shown under the site name when set |
| | `owner.bio` | Framing for the assistant (never treated as evidence) |
| | `footer.contacts` | The owner's links — with links in cited passages, the only URLs the assistant can offer |

Many people will set the site name to their own name; that's their call, not
an assumption in the code. The page title and meta tags are written on the
server from `site_name`, so search engines and link previews see the real name
without running JavaScript.

### Search engines and AI crawlers

The server also writes a canonical link, Open Graph tags, structured data
(`WebSite`, `ProfilePage`, `Person`) and a `<noscript>` summary of the public
profile into the page, and serves `/robots.txt`, `/sitemap.xml` and
`/llms.txt`. They are built from the profile, public tiers and shown footer
links only: nothing from a challenge or invitation tier, and no document.
Set `SITE_URL` to your public address. What is generated, what a crawler
without JavaScript gets, and what to do after deploying:
[deployment-guide.md](deployment-guide.md#search-engines-and-ai-crawlers).

If `owner.name` is blank, the assistant is told the name is unknown and must
not invent one — it never falls back to calling itself by the site name.

Older configs that used `portfolio_name` / `display_name` are migrated on load
to `site_name` / `owner.name`.

Names a document has to contain but answers shouldn't give away, such as
employers on a résumé, go in *Answers & mode → Work answers*, one a line:
`Acme Corp = a regional hospital | 一家地区医院`. The model never sees the name.
The same card holds the reply for a skill or tool that no document mentions.

### Access tiers

A tier (a *level* in the code) is a named set of documents and who can open
it. Each has an `access` type:

| `access` | Who can open it |
|---|---|
| `public` | Everyone, always. **Your professional portfolio goes here**; no questions are asked. |
| `challenge` | Optional. Opened by answering the tier's **own** questions: `required_correct` of them, or all with `require_all`. `access_days` limits how long it stays open. `listed: false` keeps it out of sight until someone opens it. |
| `invitation` | Only people holding an invitation that covers it. Invisible to everyone else. |

Answering questions is an interaction, not proof of who someone is: anything
that must stay private belongs in an **invitation** tier. An invitation is an
unguessable code (or a `/#invite=` link carrying it) that opens the tiers you
choose, with an optional expiry. The server stores only a hash of the code;
replace the code to stop the old link, or revoke it to close access for
everyone who used it. In an invitation tier a document can also be reserved
for one invitation, so other invited people don't see it.

Configs written before tiers (schema 1, with `unlock` rules and `visibility`)
are upgraded on load. Each gated level becomes an optional tier holding a
copy of the questions that used to open it, `secret` becomes unlisted, and
old visitor tokens keep their credit. The previous file is kept once as
`portfolio.json.bak-v1`. Mark the tiers that are your professional portfolio
**Public** afterwards.

### Question types

| `type` | Input shown | Graded by |
|---|---|---|
| `yes_no` | Two radio options | Normalised comparison — **no LLM** |
| `number` | Numeric field, optional `tolerance` | Numeric parse — **no LLM** |
| `multiple_choice` | Radio list from `options` | Option match — **no LLM** |
| `short_text` | One-line field | Lenient match first, LLM only if wording differs |
| `free_text` | Textarea | LLM semantic judgement |

Deterministic types never reach a model: cheaper, instant, and more reliable
than asking a model whether `7` equals 7.

`expected` **never leaves the server**, and `explanation` is sent only after a
right answer (it usually restates the answer). Hints are fetched only when the
visitor clicks "Need a hint?", so they aren't sitting in the DOM.

### Themes and colours

A **theme** (a *skin* in the code) is a whole interface, not a colour change.
Seven ship:

| Theme | What it is |
| --- | --- |
| **Classic** | An editorial layout beside a rail of levels. Messages read as an interview (each question a heading, each answer prose with footnoted sources), as chat bubbles (visitor right, portfolio left), or as labelled cards: the owner's **Message style** setting |
| **Shell** | A terminal: type questions and commands (`help`, `ls`, `explore`, `invite <code>`, `cite 1`, `history`, `color`); questions run at the prompt |
| **Arcade** | A retro arcade cabinet: a CRT screen, a score bar of this visit's questions and sources, answers that type into a dialogue box, and tiers as a stage map |
| **Interview** | A magazine interview: a cover, an editor's letter, big serif questions, answers set in columns with a pull quote. A showcase theme: public documents only, no levels, challenges or invitation codes |
| **Bento** | A profile dashboard of tiles: the owner, a document count, contacts, and the conversation as the big tile, in reading, bubble or card style. A showcase theme: public documents only, no levels, challenges or invitation codes |
| **Wheel** | A wheel of the suggested questions: spin it, flick it, or press one; a picked question makes room for a new one. With the first question it moves beside the profile and keeps working. Six colour schemes; sparks when Motion is *Standard* |
| **Star map** | A sky where every question is a star. An answered one lights up and joins the one before, so each visit draws its own constellation; press a lit star to go back to its answer. Six quiet night skies with a shooting star now and then; on a phone the constellation becomes a strip above the chat |

**Returning visitors start with an empty conversation.** Each theme keeps the
earlier one and offers to show it (Classic's "Show it", Shell's `history`,
Arcade's "Continue?", Interview's "From the archive", Bento's "Earlier chat"), or to start over.
Questions from an earlier visit only become context for follow-ups once the
visitor shows them.

Each is a folder under [`frontend/skins/`](frontend/skins/) over one shared
controller ([`core/app.js`](frontend/js/core/app.js)); adding a folder adds a
theme. [skins-guide.md](skins-guide.md) is the contract and checklist, written
so an AI agent can build one.

**Only the owner chooses the theme**, in **Console → Appearance**: the theme,
its colour palette (Classic has editorial, minimal, midnight, playful,
terminal), an optional accent, and a few presets (density, content width,
Classic's level sidebar, the message style in Classic and Bento, and motion:
Off, Subtle or Standard). Each theme shows only the presets it supports. A live preview
shows the unsaved choices; visitors see nothing until **Save and publish**.
The owner also decides whether visitors may switch to another of the theme's
palettes; that is all a visitor can change. While signed in, the owner can
open a preview directly with `/?skin=<id>&palette=<id>&motion=off`; for
everyone else those parameters are ignored. Visitors whose device asks for
reduced motion get none, whatever the setting.

---

## Architecture

Three logical boundaries — modules with one-way dependencies, not separate
services:

| Boundary | Lives in | Knows about |
|---|---|---|
| **RAG Core** | `rag/`, `llm/` | Documents, chunks, an access policy, a provider. Nothing about levels or branding. |
| **Portfolio Domain** | `portfolio/`, `setup/`, `services/`, `db/` | Site, owner, access tiers, questions, invitations, contacts, the visitor logs, and where they are stored (files or a database). Turns progress into an access policy. |
| **Visitor Experience** | `api/`, `frontend/` | Rendering, conversation history in the browser, structured actions. Holds no authority: every access decision is re-made on the server. |

The RAG engine can be lifted into another project; the portfolio layer only
hands it an `AccessPolicy` and a `Persona`.

```
backend/app/
├── rag/                 RAG ENGINE — reusable, knows nothing about portfolios
│   ├── ingest.py            parse → chunk → embed → register
│   ├── saved_index.py       the index's copy in the database, read back at start
│   ├── vector_store.py      ChromaDB + embeddings
│   ├── access.py            ← ACCESS CONTROL ENFORCEMENT POINT
│   ├── evidence.py          does a passage answer the question?
│   ├── subject.py           is it about the owner, or someone close to them?
│   └── query.py             retrieve → ground → generate
│
├── llm/                 PROVIDER ABSTRACTION
│   ├── base.py              Protocol: generate / summarize / evaluate
│   ├── prompts.py           shared prompts, JSON contract, tolerant parsing
│   ├── openai_provider.py   Mode A: OpenAI, Gemini, any OpenAI-compatible API
│   ├── anthropic_provider.py Mode A: Claude (official anthropic SDK)
│   ├── local_provider.py    Mode B — no network, ever
│   └── factory.py           chosen provider with a usable key, else local
│
├── portfolio/           PORTFOLIO CONFIGURATION
│   ├── models.py            settings, tiers, questions, branding, footer
│   ├── unlocking.py         which tiers are open (pure, testable)
│   ├── invitations.py       invitation codes (hashes only)
│   ├── grading.py           per-question-type validation
│   ├── challenges.py        presentation + grading orchestration
│   ├── resources.py         link buttons, and which questions go to the owner
│   ├── jokes.py             the "no answer yet" reply, English and Chinese
│   └── progress.py          signed guest progress tokens
│
├── db/                  OPTIONAL DATABASE (Neon Postgres; SQLite in tests)
│   ├── migrations/          numbered, additive-only SQL
│   ├── sql_*.py             one SQL twin per JSON store, same methods
│   └── transfer.py          safe import (JSON -> empty DB) and export
│
├── setup/               ONE-CLICK IMPORT
│   ├── extract.py           resume / GitHub / LinkedIn -> classified sections
│   ├── generate.py          sections -> a draft (heuristic, or LLM-enriched)
│   ├── apply.py             the ONLY module here that writes anything
│   └── models.py            draft data model
│
├── services/files.py    where originals and the avatar live (disk or private R2)
├── services/upload_checks.py  type, size and content checks on uploads
└── api/routes.py        HTTP surface

frontend/
├── js/boot.js           loads the chosen skin, then mount(root, app)
├── js/core/             app (the skin contract) · api · history · kit · theme · colors · challenge · chat-page
├── js/admin/            overview · documents · levels · branding · intro · appearance · footer · ai · settings
└── skins/
    ├── classic/         skin.js · rail · thread · challenges · sheet · footer
    ├── shell/           a terminal
    ├── arcade/          a retro game screen
    ├── interview/       a magazine interview
    └── bento/           a dashboard of tiles

content/                 documents indexed at every start (optional)
```

### Access control is real

> A locked document must never be retrievable, even by manipulating the API.

The scope is pushed **into the vector search as a metadata filter**, so locked
chunks are never loaded, ranked, or sent to a model:

```
guest session → signed token (solved questions, invitations) → open tiers
              → allowed document ids → Chroma `where` filter → chunks → LLM
```

Two details that make it hold:

- **Access is derived, never stored.** The token carries only *which
  questions were solved* and *which invitations were used*; tiers are
  re-evaluated from the owner's current config on every request, so revoking
  an invitation or disabling a tier takes effect immediately. A forged token grants nothing because the
  signature fails and it degrades to *no progress* — never to *full access*.
- **An empty allow-list short-circuits to zero results.** It never falls
  through to an unfiltered search.
- **Hits are re-checked after the search.** The query layer drops any hit
  outside the allow-list before generation, citations, or the response — a
  seatbelt in case a store ever ignored its filter.
- **Knowledge mode opens optional tiers, never invitation tiers.** With
  questions off, public and optional documents are searchable; anything
  shared by invitation still needs the invitation.

### Conversation

- **Follow-ups are bounded.** "Why did you choose that?" is widened with the
  previous question and a few salient terms from the last answer — never the
  whole transcript. At most the last 4 turns reach the generator, each capped.
- **Three honest states, one evidence rule.** *answered*; *unknown* ("that's
  not something I have here"); *locked* ("there's more on that further in").
  See **How an answer is decided** below. Unlisted and invitation tiers are never named.
- **Links are structured actions, never model output.** The model may name a
  contact *id* from the owner's configured list; the server resolves it to a
  URL and drops anything else. Links the owner wrote in a passage the answer
  cites become buttons too. The browser renders actions as `http(s)` /
  `mailto` links only, in a new tab, and never renders model HTML.
- **Sensitive questions go to the owner.** Pay, notice period, hiring and CV
  questions get a fixed "ask me directly" reply with contact buttons, before
  any document is searched or model called. This needs at least one contact.
  They are logged as unanswered, so the owner sees them.
- **No answer, in the visitor's language.** "I don't have an answer yet" comes
  in English or Chinese with a short joke (Console → Answers & mode), or a kind
  line when the visitor sounds upset. A button lets the visitor ask for an
  answer, which puts the question on the owner's to-answer list (Console →
  Visitor questions).
- **A tone the owner picks.** Gentle, playful, concise or professional (Console
  → Answers & mode), with Profile → How you sound for detail. Work questions
  are answered seriously in every tone. A teasing question about everyday life
  may get an obvious joke back, except in the professional tone; it cites
  nothing and is marked as a joke in the owner's log.
- **Facts the AI must not get wrong.** A few lines the owner writes ("I have two
  cats, not a dog") go to the model with every question and outrank what
  the visitor assumes.
- **A daily share of AI answers.** Each visitor gets 20 a day unless you change
  it (Console → Answers & mode). Past it, replies quote the documents without
  AI and a line under them says so, in the visitor's language.
- **Nobody gets someone else's facts.** Asked about the owner's wife, family or
  friends, only passages that mention that person count. The owner's favourite
  actor is never given as their wife's; the reply is "no answer yet" instead.
- **Voice without fiction.** Prompts forbid "according to the documents"
  phrasing and forbid inventing experiences, opinions, dates, employers, or
  technologies. The local processor quotes the owner's own words verbatim.

### How an answer is decided

Vector search always returns *something*, and a small embedding model scores
a chunk highly for sharing a topic with the question — "software developer"
is near "what did they do as a developer intern?" — whether or not it
answers it. So every candidate is judged
([`rag/evidence.py`](backend/app/rag/evidence.py)) on two signals:

- **semantic** — cosine similarity from the vector store
- **lexical** — how much of the question's *distinctive* vocabulary the chunk
  (with its heading, title, and file name) contains, weighted by IDF over the
  whole index. Words that appear everywhere count for little; a word the
  portfolio never uses makes a question lexically unanswerable. No keyword
  lists.

A chunk is **strong** evidence when `semantic + 0.5 × lexical ≥ 0.45`, or
when it is a distinctive paraphrase (similar enough, and clearly ahead of
every other candidate). Then:

```text
strong open evidence
    └─ a locked level has *clearly* better evidence?  → LOCKED
    └─ otherwise                                      → ANSWERED (+ citations)
no strong open evidence
    └─ a (non-secret) locked level has strong evidence → LOCKED
    └─ an AI model is configured and something nearby  → the model reads it,
                                                          and may say unknown
    └─ otherwise                                      → UNKNOWN
```

Weak evidence is **never quoted** by the local processor, and locked chunks
never reach any generator — the locked probe keeps only *which* level matched.

Documents are chunked along their own headings (Markdown `#` sections), and
each chunk's heading is embedded with it and kept as metadata (`section`,
`title`), so a paragraph under "Developer Intern" is about the internship
even when its sentences never say so. Changing how text is chunked changes
the index signature, so an existing install is prompted to **re-index**
(Console → Provider & key) after upgrading.

### What is stored, and where

| Data | Where | Contents |
|---|---|---|
| Guest conversation | Visitor's browser (`localStorage`, `portfolio.conversation`) | Their messages, answers, citations, actions — capped at 60 messages. Never sent to the server for storage. |
| AI answers used today | Memory, or the database | A count per visitor under a hash that changes daily. No IP address or visitor id; earlier days are deleted |
| Guest progress | Visitor's browser (`portfolio.progress`) | A signed token of solved question ids. Grants nothing if edited. |
| Visitor question log | `backend/data/portfolio/visitor_questions.jsonl`, or the database | Question, timestamp, answer state, whether an answer was asked for, cited tier/document ids, and a **salted hash** of a random per-browser id. No IP, no user agent, no answer text. Capped at 5,000; `LOG_VISITOR_QUESTIONS=false` turns it off. |
| Owner config, tiers, invitations (hashes), visitor progress, document metadata | `backend/data/portfolio/` and `uploads/registry.json`, or the database when `DATABASE_URL` is set | Server-only. |
| AI choices, OpenAI key override | `backend/data/portfolio/ai.json` (provider, embedding provider, models, and an OpenAI key saved in the console), or the database. With a database no key is stored at all; other providers' keys are always environment-only | Never returned by any endpoint. |
| Original documents, avatar | `backend/data/uploads`, `profile`, or a private R2 bucket when the `R2_*` settings are set | Originals: only the owner can download them. |
| Search index | `backend/data/chroma`, with a copy of each upload's chunks and vectors in the database when `DATABASE_URL` is set | Searched on the local disk. When that is empty at start, it is read back from the copy, or else rebuilt from the stored originals. |

The browser never stores an admin credential (the session is an httpOnly
cookie), an API key, or any provider setting. Everything under
`backend/data/` is runtime data and is gitignored — only the `.gitkeep`
placeholders are tracked.

Level assignment lives in the registry, not in chunk metadata, so reassigning a
document is a metadata edit — no re-embedding.

---

## API

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/api/v1/health` | — | Readiness: `ok`, `degraded`, or `unavailable` (503) with the reasons |
| `GET`/`HEAD` | `/api/v1/live` | — | Liveness only; touches nothing else |
| `GET` | `/api/v1/portfolio/state` | — | Branding, levels, footer, progress, installed skins |
| `GET` | `/robots.txt`, `/sitemap.xml`, `/llms.txt` | — | For crawlers, from public settings only (deployment-guide.md → "Search engines and AI crawlers") |
| `GET` | `/api/v1/skins` | — | Installed themes and their colour schemes |
| `POST` | `/api/v1/query` | — | Ask a question (access-filtered) |
| `POST` | `/api/v1/query/stream` | — | The same, with the answer shown while it is written |
| `POST` | `/api/v1/questions/{id}/want` | — | Put a question that got no answer on the owner's to-answer list (rate-limited) |
| `POST` | `/api/v1/challenges/attempt` | — | Answer a question |
| `POST` | `/api/v1/challenges/hint` | — | Fetch a hint on request |
| `POST` | `/api/v1/invitations/redeem` | — | Use an invitation code (rate-limited) |
| `POST`/`DELETE` | `/api/v1/admin/session` | — / cookie | Sign in / out |
| `GET` | `/api/v1/admin/overview` | admin | Dashboard |
| `GET`/`PUT` | `/api/v1/settings` | admin | Product mode, show sources, answers shown while written, tone, fixed facts and the partner's pronoun, daily AI answers per visitor and for the whole site, the no-answer joke and its list (PUT changes only the fields sent) |
| `GET`/`PUT` | `/api/v1/levels` | admin | Access tiers + questions |
| `GET`/`POST` | `/api/v1/admin/invitations` | admin | List / create (the code is returned once) |
| `PATCH`/`DELETE` | `/api/v1/admin/invitations/{id}` | admin | Edit / delete |
| `POST` | `/api/v1/admin/invitations/{id}/rotate`, `/revoke` | admin | New code / close access |
| `GET` | `/api/v1/admin/visitors` | admin | Visitor progress |
| `GET` | `/api/v1/profile/avatar` | — | The avatar image (404 when none) |
| `POST`/`DELETE` | `/api/v1/profile/avatar` | admin | Upload (PNG, JPEG or WebP, checked) / remove the avatar |
| `GET`/`PUT` | `/api/v1/appearance` | admin | Theme, colour scheme, presentation presets |
| `GET` | `/api/v1/admin/questions` | admin | Visitor question log + stats |
| `PATCH` | `/api/v1/admin/questions/{id}` | admin | Add to the to-answer list, tick off, or take off |
| `POST` | `/api/v1/admin/questions/delete` | admin | Erase the questions with these ids |
| `DELETE` | `/api/v1/admin/questions` | admin | Erase the log, to-answer list included |
| `GET`/`PUT` | `/api/v1/branding` | admin | Site name, description, copy, theme, colours (GET also returns the owner) |
| `PUT` | `/api/v1/owner` | admin | Owner name, headline, bio |
| `GET`/`PUT` | `/api/v1/footer` | admin | Contacts |
| `GET`/`PUT` | `/api/v1/ai` | admin | Provider, key, models |
| `GET`/`POST` | `/api/v1/documents[/upload]` | admin | List / upload (checked, stored, then indexed) |
| `PATCH`/`DELETE` | `/api/v1/documents/{id}` | admin | Rename, assign tier or invitation, delete (file, vectors, record) |
| `POST` | `/api/v1/documents/{id}/retry` | admin | Index a failed document again |
| `GET` | `/api/v1/admin/index` | admin | Which ready documents are missing from the search index; the last rebuild |
| `POST` | `/api/v1/admin/index/rebuild` | admin | Re-embed those from their stored originals |
| `GET` | `/api/v1/documents/{id}/file` | admin | Download the original |
| `POST` | `/api/v1/documents/reorder` | admin | Reorder |
| `POST` | `/api/v1/admin/reindex` | admin | Rebuild vectors |
| `POST` | `/api/v1/setup/import` | admin | Read sources → draft (**writes nothing**) |
| `POST` | `/api/v1/setup/apply` | admin | Commit a reviewed draft |

Interactive docs at `/docs` when running locally; a deployed site doesn't serve them.
What limits each endpoint: [docs/security.md](docs/security.md).

---

## AI providers

Bring whichever key you have. Two choices are made separately: who **answers**
(and grades open answers and writes upload summaries), and who **embeds**
(turns documents and questions into vectors for search).

| Provider | Answers | Embeddings | Configure with |
|---|---|---|---|
| OpenAI | yes | yes | `OPENAI_API_KEY` (or the console, without a database) |
| Anthropic (Claude) | yes | **no** — Claude has no embeddings API | `ANTHROPIC_API_KEY` |
| Google Gemini | yes | yes | `GEMINI_API_KEY` |
| OpenAI-compatible API (DeepSeek, Groq, Mistral, OpenRouter, Together, a local Ollama or LM Studio, …) | yes | if the server has an embedding model and you name it | `OPENAI_COMPATIBLE_BASE_URL` + `OPENAI_COMPATIBLE_MODEL` (+ `OPENAI_COMPATIBLE_API_KEY`, `OPENAI_COMPATIBLE_EMBEDDING_MODEL`) |
| Local processor | quotes the best matching excerpt, never paraphrases | local MiniLM (needs `requirements-local.txt`) | nothing |

`AI_PROVIDER=auto` (the default) answers with the first provider that has a
usable key, in the order OpenAI, Anthropic, Gemini, OpenAI-compatible, else
the local processor. `EMBEDDING_PROVIDER=auto` embeds with the answering
provider when it can, else OpenAI, else Gemini, else locally;
`USE_LOCAL_EMBEDDINGS=true` forces local. Both can be changed in
**Console → Provider & key**, which wins over the environment once saved.
A site that only sets `OPENAI_API_KEY` behaves exactly as before, and its
search index is not flagged for re-indexing.

How each is called:

- **OpenAI, Gemini, OpenAI-compatible** share one implementation
  (`llm/openai_provider.py`) on the `openai` SDK; Gemini uses Google's
  OpenAI-compatible endpoint, the others your base URL. Answers and grading
  ask for `response_format={"type": "json_object"}`. If a Gemini or
  OpenAI-compatible server rejects that, the request is retried once without
  it and the JSON is read from the reply text.
- **Anthropic** uses the official `anthropic` SDK (`llm/anthropic_provider.py`).
  There is no JSON switch, so the prompt asks for JSON and the reply is parsed
  tolerantly (a fenced or prose-wrapped object still counts). On current
  models it asks for low reasoning effort and turns on server-side refusal
  fallbacks; older models named in `ANTHROPIC_MODEL` get neither.

Switching the embedding provider or model changes the index signature
(`<provider>:<model>|<chunking>`), so the console asks you to re-index, as a
model change always has. If nothing can embed — say an Anthropic key alone on
the light Docker image — `/api/v1/health` returns 503 and both the health
problems and the console say what to add.

Only fakes have exercised the Anthropic, Gemini, and OpenAI-compatible code:
the tests check request shapes and reply parsing without a network. None of
it has been run against the real APIs yet; try a provider on a test site
before relying on it.

Failures degrade for visitors but are never silent for the owner. If answer
generation fails, the visitor still gets a quoted, grounded excerpt (and the
response says `provider: "local"`); if retrieval itself can't run — local
embeddings not installed, an embedding API rejecting the key — the visitor gets
a plain "try again later". Either way the cause is logged and shown in
**Console → Provider & key** as the last problem, scrubbed of anything shaped
like a key. At startup the server also warns if nothing can embed (no
embedding API *and* no local model), so a fresh clone says what to install
before the first question fails.

## Environment variables

Only `ADMIN_API_KEY` is required. Everything the *visitor* sees — site name,
owner, copy, contacts, levels — is configured in the console, not here.

| Variable | Default | Scope |
|---|---|---|
| `ADMIN_API_KEY` | — | **Secret.** Signs in to the console. |
| `PROGRESS_SECRET` | derived from the admin key | **Secret.** Signs guest progress tokens. |
| `AI_PROVIDER` | `auto` | Server — `auto`, `openai`, `anthropic`, `gemini`, `openai_compatible`, or `local`. A choice saved in the console wins |
| `EMBEDDING_PROVIDER` | `auto` | Server — `auto`, `openai`, `gemini`, `openai_compatible`, or `local` |
| `OPENAI_API_KEY` | empty | **Secret.** Optional; without a database the console can override it. |
| `OPENAI_MODEL`, `OPENAI_EMBEDDING_MODEL` | `gpt-4o-mini`, `text-embedding-3-small` | Server |
| `ANTHROPIC_API_KEY` | empty | **Secret.** Optional. Environment only |
| `ANTHROPIC_MODEL` | `claude-sonnet-5-5` | Server |
| `GEMINI_API_KEY` | empty | **Secret.** Optional. Environment only |
| `GEMINI_MODEL`, `GEMINI_EMBEDDING_MODEL` | `gemini-3.5-flash-lite`, `gemini-embedding-2` | Server |
| `OPENAI_COMPATIBLE_BASE_URL` | empty | Server — e.g. `http://localhost:11434/v1` for Ollama. Environment only: it decides where the key is sent |
| `OPENAI_COMPATIBLE_API_KEY` | empty | **Secret.** Optional (a local server may need none). Environment only |
| `OPENAI_COMPATIBLE_MODEL`, `OPENAI_COMPATIBLE_EMBEDDING_MODEL` | empty | Server — the model names your server expects; leave the embedding model blank if it has none |
| `USE_LOCAL_EMBEDDINGS` | `false` | Server — force local embeddings even with a key |
| `ADMIN_COOKIE_SECURE` | `false` | Server — set `true` behind HTTPS (automatic on Render) |
| `CORS_ORIGINS` | Render's `RENDER_EXTERNAL_URL`, else localhost | Server — set it for a custom domain |
| `SITE_URL` | Render's `RENDER_EXTERNAL_URL`, else none | Server — the public address, e.g. `https://www.example.com`, for the canonical link, robots.txt, the sitemap and structured data. Required on a deployed site anywhere but Render's own address; without it those are left out and startup warns |
| `SITE_LANGUAGE` | `en` | Server — `en` or `zh`: the page's `lang` and the half of `Work \| 工作` lines served before any script runs |
| `RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_PER_DAY` | `20`, `500` | Server — per-IP limits on `/query` |
| `CLIENT_IP_HEADER` | `CF-Connecting-IP` on Render, else empty | Server — the header your host's proxy puts the visitor's address in, for the per-visitor limits. Only one that visitors can't set themselves. `none` turns it off |
| `AI_DAILY_LIMIT` | `300` | Server — the most paid AI calls per UTC day from all visitors together, whatever the console says. `0` = no ceiling. The day's number (100 by default) and each visitor's share are set in Console → Answers & mode |
| `LOG_VISITOR_QUESTIONS` | `true` | Server — `false` stops the log being written |
| `RETRIEVAL_TOP_K`, `RETRIEVAL_MIN_SCORE`, `CHUNK_SIZE`, `CHUNK_OVERLAP` | 5, 0.18, 800, 120 | Server — retrieval tuning |
| `EVIDENCE_*` | see `config.py` | Server — the evidence rule (below). Change only with the evaluation report open |
| `CHALLENGE_SIMILARITY_THRESHOLD`, `PROGRESS_TOKEN_DAYS` | 0.62, 90 | Server |
| `DATABASE_URL` | empty | **Secret.** Neon's pooled connection string. Empty: JSON files. See deployment-guide.md → "Database (Neon)" |
| `DATABASE_POOL_SIZE`, `DATABASE_TIMEOUT` | 4, 10 | Server — connections kept, seconds to wait for one |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_ENDPOINT_URL` | empty | **Secrets.** A private Cloudflare R2 bucket for uploads and the avatar. See deployment-guide.md → "File storage (Cloudflare R2)" |
| `UPLOAD_MAX_BYTES` | 10485760 | Server — largest document upload (10 MB) |
| `REBUILD_INDEX_ON_START` | `true` | Server — re-embed uploads missing from the index at start (a wiped disk) that have no usable copy in the database |
| `UPLOAD_DIR`, `CHROMA_DIR`, `PROFILE_DIR`, `PORTFOLIO_DIR` | `backend/data/*` | Server — put these on a persistent volume |
| `CONTENT_DIR` | `content` | Server — documents indexed at every start |

No environment variable is ever sent to the browser. The public API exposes
only the portfolio's public settings (site, owner, levels, contacts) and, in
`/api/v1/health`, the provider *names* (which one answers, which ones have a
key, which one embeds) — never a key.

## Secrets

LLM API keys stay on the server. `GET /api/v1/ai` returns, per provider,
whether it is configured and a masked hint (`sk-abc…7f21`) — never the value —
plus the environment variable to set. Anthropic, Gemini, and OpenAI-compatible
keys come only from the environment; only an OpenAI key can be saved from the
console, and only without a database. Keys are never embedded in frontend
code, and the admin session is an httpOnly cookie, so no credential is ever
held in JavaScript. Provider errors shown in the console are scrubbed of
key-shaped strings (`sk-…`, `sk-ant-…`, `AIza…`, `gsk_…`, bearer tokens,
`key=` URL parameters) and of the configured keys themselves.

---

## Testing

```bash
python -m pytest backend/tests -q          # no network, key or database needed
python scripts/evaluate_rag.py             # RAG evaluation report (local embeddings)
python scripts/check_answers.py --help     # your own questions, before and after a change
python scripts/verify.py --base-url http://127.0.0.1:8000 --admin-key KEY
```

`evaluate_rag.py` runs 66 portfolio questions — answerable, unknown, locked,
follow-up, contact, and external-resource, including a held-out set never
used for tuning — against a fictional corpus in `backend/tests/rag_eval/`,
through the real ingestion, retrieval, and local answering path. It reports
per-category pass rates, document recall@1/3/5, and whether anything outside a
visitor's scope was ever cited or handed to the generator. `--save` and
`--compare` diff two runs. The same corpus runs as a regression guard in the
test suite when local embeddings are installed.

`verify.py` walks the whole visitor journey against a running server and
asserts the access-control invariant at every step — including that a forged
token grants nothing, that locked documents stay unreachable under a query
written to target them, and that toggling modes changes what is retrievable.

---

## Deploy

Single container, API and frontend together. Needs a **persistent volume** for
`backend/data` (uploads, Chroma index, portfolio config).

```bash
cp .env.example .env    # production values; set ADMIN_COOKIE_SECURE=true
docker compose up -d --build
```

That builds the light image (~900 MB on disk), which needs an embedding API
key (OpenAI or Gemini, or an OpenAI-compatible embedding model). For
a self-contained image that runs with no key -- ~2.2 GB, because it bundles
CPU-only PyTorch, and it downloads a ~90 MB model on first start -- build with
`LOCAL_EMBEDDINGS=true`:

```bash
LOCAL_EMBEDDINGS=true docker compose up -d --build
```

For Railway / Render / Fly: deploy the `Dockerfile` and mount a volume at
`/app/backend/data`. With vibe-deploy, `vibe.config.ts` already describes a
Render service.

Full instructions, custom domains, cost limits, and the post-deploy security
checks are in [deployment-guide.md](deployment-guide.md).

**Checklist:** strong `ADMIN_API_KEY` · `ADMIN_COOKIE_SECURE=true` behind HTTPS
· `CORS_ORIGINS` set for a custom domain · persistent volume attached · a hard
spend limit on the AI key · `.env` never committed.

---

## Making it yours

1. Fork and clone.
2. In `/admin` → **Profile**, set the **site name** and your **owner**
   profile — or run **Quick setup** on your resume and review the draft.
3. Edit welcome copy, levels, questions, and contacts in the console (or in
   `config/portfolio.json` before first run). The seed's contacts are
   **disabled** `example.com` templates, so nothing placeholder is published —
   fill them in and enable them under **Console → Footer**.
4. Write your own documents ([content-guide.md](content-guide.md)). Upload
   them in the console, or put them in [`content/`](content/README.md) to
   ship them with the site (indexed at every start; public if the repository
   is).
5. Pick a theme and its colour scheme, upload an avatar. Want a different interface?
   Build a theme with [skins-guide.md](skins-guide.md).
6. Decide your mode: **portfolio** for a personal site with depth, **knowledge**
   for a straight document chat.

You never need to touch application code to do any of it.

---

## Design system

[`design-system/interactive-portfolio/MASTER.md`](design-system/interactive-portfolio/MASTER.md)
records the token contract, component specs, and anti-patterns. It was generated
with [ui-ux-pro-max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill)
and then verified and adapted — the deviations, and why, are documented in the
file itself.

## License

MIT.
