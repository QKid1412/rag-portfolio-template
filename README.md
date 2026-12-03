# Interactive RAG portfolio

**A portfolio you can talk to, and unlock.**

A reusable application for anyone's personal portfolio: clone it, name it,
import your own material, and publish — without editing source code. Nothing
in the code names a product or a person; the site name, the owner, and every
visitor-facing line are settings.

Upload documents about yourself. Visitors don't scroll a page — they interview
it. Ask a question, follow what interests you, and prove you were paying
attention to open the next layer.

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
   public**, locked levels included; upload private documents in the console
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
| [skins-guide.md](skins-guide.md) | Building a new theme (a whole new interface), by hand or with an AI agent |
| [deployment-guide.md](deployment-guide.md) | Docker, Render, vibe-deploy, custom domains, costs |
| [development-guide.md](development-guide.md) | Architecture, request flow, tests, extending |

---

## Two products, one repository

The whole thing is a switch in the admin console — and it is enforced by the
retrieval layer, not just the interface.

| | **Portfolio mode** (levels on) | **Knowledge mode** (levels off) |
|---|---|---|
| Experience | Explore → Ask → Unlock | Ask anything |
| Retrieval | Filtered to unlocked documents | Every document |
| UI | Level map, progress, challenges | Chat only |
| Good for | A personal portfolio with depth | Chat-with-my-documents |

Switching to knowledge mode **preserves** every level, question, and document
assignment. Switch back and progression resumes exactly as configured.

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
| **An OpenAI key** | `pip install -r backend/requirements.txt` | Small and fast (~50 MB) |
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
OpenAI key and want to skip the PyTorch download.
</details>

### One-click setup

You don't have to build the portfolio by hand. **Console → Quick setup** takes
what you already have and drafts the whole thing:

| Source | What it reads |
|---|---|
| Resume | PDF, DOCX, TXT, or Markdown — split into sections by heading |
| GitHub username | Public, non-forked repos with descriptions |
| LinkedIn export | The `.zip` from Settings → Get a copy of your data |
| Pasted text | Anything: a bio, notes, a project write-up |

It produces documents, levels, challenge questions, and a profile — then shows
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
  answer is worse than no challenge at all. Levels it can't cover are flagged,
  and stay open until you write questions yourself.
- **With an API key** it reads your documents and writes richer questions
  across all the types. Check the expected answers before applying either way.

Apply in **merge** mode (default, keeps what's there) or **replace** mode
(clears existing documents and levels first — it asks before doing that).

### Try it with the sample corpus

`content/` holds one fictional document per level (copies of
`sample-data/levels/`, which the tests use), and `config/portfolio.json` ships
questions written against them, so the unlock loop works out of the box: they
are indexed when the server starts.

1. Open `/` and ask *"What kind of opportunities are you open to?"*
2. Open **The Surface** in the left rail and answer its two questions
3. **The Work** unlocks, and its document becomes searchable
4. Try `/?skin=shell` for the terminal theme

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
    "welcome_message": "Start anywhere. Ask what I do.",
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
      { "id": "gh", "label": "GitHub", "kind": "url", "value": "https://github.com/you" }
    ]
  },
  "levels": [
    {
      "id": "surface",
      "name": "The Surface",
      "subtitle": "Introduction",
      "order": 1,
      "visibility": "public",
      "unlock": { "type": "always" },
      "challenges": [
        {
          "id": "q1",
          "type": "short_text",
          "prompt": "Which two fields does their education combine?",
          "expected": "business and computer science",
          "hint": "Ask about their background."
        }
      ]
    },
    {
      "id": "work",
      "name": "The Work",
      "order": 2,
      "visibility": "gated",
      "unlock": { "type": "challenges", "level_id": "surface", "required_correct": 1 }
    }
  ]
}
```

### Site and owner are different settings

| | Setting | Used for |
|---|---|---|
| **Site** | `branding.site_name` | The masthead, the browser tab, `<title>`, `og:title` — **one setting, everywhere** |
| | `branding.tagline` | The line under the name, and the meta / Open Graph description |
| | `branding.theme`, `accent`, fonts | How it looks |
| **Owner** | `owner.name` | The footer copyright, and who the assistant speaks for |
| | `owner.headline` | Shown under the site name when set |
| | `owner.bio` | Framing for the assistant (never treated as evidence) |
| | `footer.contacts` | The owner's links — the only URLs the assistant can ever offer |

Many people will set the site name to their own name; that's their call, not
an assumption in the code. The page title and meta tags are written on the
server from `site_name`, so search engines and link previews see the real name
without running JavaScript.

If `owner.name` is blank, the assistant is told the name is unknown and must
not invent one — it never falls back to calling itself by the site name.

Older configs that used `portfolio_name` / `display_name` are migrated on load
to `site_name` / `owner.name`.

### Levels

Levels are **named places**, not numbers — "The Surface", "The Craft", "Behind
the Scenes". Numbering is the fallback, not the design.

### Level visibility

| Value | Behaviour |
|---|---|
| `public` | Always open, even with levels enforced. Give this to your entry level. |
| `gated` | Listed on the map, opened by its unlock rule. The normal case. |
| `secret` | **Hidden from the map entirely** until its rule is met — for easter eggs, a hidden project, a personal story. |

### Unlock rules

| `type` | Meaning |
|---|---|
| `always` | Open from the first visit |
| `challenges` | Answer `required_correct` questions in `level_id` |
| `all_questions` | Answer every question in `level_id` |
| `previous_level` | `level_id` unlocked **and** fully answered |

Add a rule by writing a resolver in
[`unlocking.py`](backend/app/portfolio/unlocking.py) and a member in
`models.UnlockType`. Nothing else changes.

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

`expected` and `explanation` **never leave the server**. Hints are fetched only
when the visitor clicks "Need a hint?", so they aren't sitting in the DOM.

### Themes and colours

A **theme** (a *skin* in the code) is a whole interface, not a colour change.
Two ship: **Classic**, a chat beside a rail of levels, and **Shell**, a
terminal where you type questions and commands (`help`, `levels`, `unlock`,
`cite 1`) and answer challenges at the prompt. Each is a folder under
[`frontend/skins/`](frontend/skins/) over one shared controller
([`core/app.js`](frontend/js/core/app.js)); adding a folder adds a theme.
[skins-guide.md](skins-guide.md) is the contract and checklist, written so an
AI agent can build one.

**Colours** are palettes for themes that use them (Classic does):
**editorial**, **minimal**, **midnight**, **playful**, **terminal**. Adding
one means a `[data-theme]` block in [`tokens.css`](frontend/css/tokens.css)
and a row in [`theme.js`](frontend/js/core/theme.js).

The owner picks both in **Console → Profile & theme**, and decides whether
visitors may pick their own. `?skin=<id>` previews a theme.

---

## Architecture

Three logical boundaries — modules with one-way dependencies, not separate
services:

| Boundary | Lives in | Knows about |
|---|---|---|
| **RAG Core** | `rag/`, `llm/` | Documents, chunks, an access policy, a provider. Nothing about levels or branding. |
| **Portfolio Domain** | `portfolio/`, `setup/`, `services/` | Site, owner, levels, questions, unlock rules, contacts, the visitor-question log. Turns progress into an access policy. |
| **Visitor Experience** | `api/`, `frontend/` | Rendering, conversation history in the browser, structured actions. Holds no authority: every access decision is re-made on the server. |

The RAG engine can be lifted into another project; the portfolio layer only
hands it an `AccessPolicy` and a `Persona`.

```
backend/app/
├── rag/                 RAG ENGINE — reusable, knows nothing about portfolios
│   ├── ingest.py            parse → chunk → embed → register
│   ├── vector_store.py      ChromaDB + embeddings
│   ├── access.py            ← ACCESS CONTROL ENFORCEMENT POINT
│   └── query.py             retrieve → ground → generate
│
├── llm/                 PROVIDER ABSTRACTION
│   ├── base.py              Protocol: generate / summarize / evaluate
│   ├── openai_provider.py   Mode A
│   ├── local_provider.py    Mode B — no network, ever
│   └── factory.py           key present? → OpenAI, else local
│
├── portfolio/           PORTFOLIO CONFIGURATION
│   ├── models.py            settings, levels, questions, branding, footer
│   ├── unlocking.py         which levels are open (pure, testable)
│   ├── grading.py           per-question-type validation
│   ├── challenges.py        presentation + grading orchestration
│   └── progress.py          signed guest progress tokens
│
├── setup/               ONE-CLICK IMPORT
│   ├── extract.py           resume / GitHub / LinkedIn -> classified sections
│   ├── generate.py          sections -> a draft (heuristic, or LLM-enriched)
│   ├── apply.py             the ONLY module here that writes anything
│   └── models.py            draft data model
│
└── api/routes.py        HTTP surface

frontend/
├── js/boot.js           loads the chosen skin, then mount(root, app)
├── js/core/             app (the skin contract) · api · history · kit · theme · skins
├── js/admin/            overview · documents · levels · branding · footer · ai · settings
└── skins/
    ├── classic/         skin.js · rail · thread · challenges · sheet · footer
    └── shell/           skin.js — a terminal

content/                 documents indexed at every start (optional)
```

### Access control is real

> A locked document must never be retrievable, even by manipulating the API.

The scope is pushed **into the vector search as a metadata filter**, so locked
chunks are never loaded, ranked, or sent to a model:

```
guest session → signed token → solved questions → unlocked levels
              → allowed document ids → Chroma `where` filter → chunks → LLM
```

Two details that make it hold:

- **Unlock state is derived, never stored.** The token carries only *which
  questions were solved*; the level graph is re-evaluated from the owner's
  current config on every request. A forged token grants nothing because the
  signature fails and it degrades to *no progress* — never to *full access*.
- **An empty allow-list short-circuits to zero results.** It never falls
  through to an unfiltered search.
- **Hits are re-checked after the search.** The query layer drops any hit
  outside the allow-list before generation, citations, or the response — a
  seatbelt in case a store ever ignored its filter.
- **Knowledge mode is intentionally unrestricted.** With levels off, every
  document is searchable; that is the mode's purpose, not a bypass.

### Conversation

- **Follow-ups are bounded.** "Why did you choose that?" is widened with the
  previous question and a few salient terms from the last answer — never the
  whole transcript. At most the last 4 turns reach the generator, each capped.
- **Three honest states, one evidence rule.** *answered*; *unknown* ("that's
  not something I have here"); *locked* ("there's more on that further in").
  See **How an answer is decided** below. Secret levels are never named.
- **Links are structured actions, never model output.** The model may name a
  contact *id* from the owner's configured list; the server resolves it to a
  URL and drops anything else. The browser renders actions as `http(s)` /
  `mailto` links only, in a new tab, and never renders model HTML.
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
| Guest progress | Visitor's browser (`portfolio.progress`) | A signed token of solved question ids. Grants nothing if edited. |
| Visitor question log | `backend/data/portfolio/visitor_questions.jsonl` | Question, timestamp, answer state, cited level/document ids, and a **salted hash** of a random per-browser id. No IP, no user agent, no answer text. Capped at 5,000; `LOG_VISITOR_QUESTIONS=false` turns it off. |
| Owner config, AI key override | `backend/data/portfolio/` | Server-only; the key is never returned by any endpoint. |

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
| `GET` | `/api/v1/portfolio/state` | — | Branding, levels, footer, progress, installed skins |
| `GET` | `/api/v1/skins` | — | Installed themes |
| `POST` | `/api/v1/query` | — | Ask a question (access-filtered) |
| `POST` | `/api/v1/challenges/attempt` | — | Answer a question |
| `POST` | `/api/v1/challenges/hint` | — | Fetch a hint on request |
| `POST`/`DELETE` | `/api/v1/admin/session` | — / cookie | Sign in / out |
| `GET` | `/api/v1/admin/overview` | admin | Dashboard |
| `GET`/`PUT` | `/api/v1/settings` | admin | Product mode, show sources (PUT changes only the fields sent) |
| `GET`/`PUT` | `/api/v1/levels` | admin | Levels + questions |
| `GET` | `/api/v1/profile` | — | Legacy public profile (site name, intro, avatar) |
| `GET` | `/api/v1/admin/questions` | admin | Visitor question log + stats |
| `DELETE` | `/api/v1/admin/questions` | admin | Erase the log |
| `GET`/`PUT` | `/api/v1/branding` | admin | Site name, description, copy, theme, colours (GET also returns the owner) |
| `PUT` | `/api/v1/owner` | admin | Owner name, headline, bio |
| `GET`/`PUT` | `/api/v1/footer` | admin | Contacts |
| `GET`/`PUT` | `/api/v1/ai` | admin | Provider, key, models |
| `GET`/`POST` | `/api/v1/documents[/upload]` | admin | List / upload |
| `PATCH`/`DELETE` | `/api/v1/documents/{id}` | admin | Rename, assign level, delete |
| `POST` | `/api/v1/documents/reorder` | admin | Reorder |
| `POST` | `/api/v1/admin/reindex` | admin | Rebuild vectors |
| `POST` | `/api/v1/setup/import` | admin | Read sources → draft (**writes nothing**) |
| `POST` | `/api/v1/setup/apply` | admin | Commit a reviewed draft |

Interactive docs at `/docs`.

---

## Provider behaviour

| Configuration | Answers | Embeddings |
|---|---|---|
| No key | Local processor — quotes the best matching excerpt, never paraphrases | Local MiniLM (needs `requirements-local.txt`) |
| Key set (`.env` or console) | OpenAI model, grounded JSON contract | OpenAI, unless `USE_LOCAL_EMBEDDINGS=true` |

Failures degrade for visitors but are never silent for the owner. If answer
generation fails, the visitor still gets a quoted, grounded excerpt (and the
response says `provider: "local"`); if retrieval itself can't run — local
embeddings not installed, an embedding API rejecting the key — the visitor gets
a plain "try again later". Either way the cause is logged and shown in
**Console → Provider & key** as the last problem, scrubbed of anything shaped
like a key. At startup the server also warns if there is no key *and* no local
embedding model, so a fresh clone says what to install before the first
question fails.

## Environment variables

Only `ADMIN_API_KEY` is required. Everything the *visitor* sees — site name,
owner, copy, contacts, levels — is configured in the console, not here.

| Variable | Default | Scope |
|---|---|---|
| `ADMIN_API_KEY` | — | **Secret.** Signs in to the console. |
| `PROGRESS_SECRET` | derived from the admin key | **Secret.** Signs guest progress tokens. |
| `OPENAI_API_KEY` | empty | **Secret.** Optional; the console can override it. |
| `OPENAI_MODEL`, `OPENAI_EMBEDDING_MODEL` | `gpt-4o-mini`, `text-embedding-3-small` | Server |
| `USE_LOCAL_EMBEDDINGS` | `false` | Server — force local embeddings even with a key |
| `ADMIN_COOKIE_SECURE` | `false` | Server — set `true` behind HTTPS |
| `CORS_ORIGINS` | Render's `RENDER_EXTERNAL_URL`, else localhost | Server — set it for a custom domain |
| `RATE_LIMIT_PER_MINUTE` | `20` | Server — per-IP limit on `/query` |
| `AI_DAILY_LIMIT` | `300` | Server — site-wide paid AI calls per UTC day from visitors; past it, the local processor answers. `0` = no cap |
| `LOG_VISITOR_QUESTIONS` | `true` | Server — `false` stops the log being written |
| `RETRIEVAL_TOP_K`, `RETRIEVAL_MIN_SCORE`, `CHUNK_SIZE`, `CHUNK_OVERLAP` | 5, 0.18, 800, 120 | Server — retrieval tuning |
| `EVIDENCE_*` | see `config.py` | Server — the evidence rule (below). Change only with the evaluation report open |
| `CHALLENGE_SIMILARITY_THRESHOLD`, `PROGRESS_TOKEN_DAYS` | 0.62, 90 | Server |
| `UPLOAD_DIR`, `CHROMA_DIR`, `PROFILE_DIR`, `PORTFOLIO_DIR` | `backend/data/*` | Server — put these on a persistent volume |
| `CONTENT_DIR` | `content` | Server — documents indexed at every start |

No environment variable is ever sent to the browser. The public API exposes
only the portfolio's public settings (site, owner, levels, contacts) and the
provider's *name* (`openai` or `local`).

## Secrets

The LLM API key is stored server-side only. `GET /api/v1/ai` returns
`api_key_configured` and a masked `api_key_hint` (`sk-abc…7f21`) — never the
value. It is never embedded in frontend code, and the admin session is an
httpOnly cookie, so no credential is ever held in JavaScript.

---

## Testing

```bash
python -m pytest backend/tests -q          # 282 tests, no network or key needed
python scripts/evaluate_rag.py             # RAG evaluation report (local embeddings)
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

That builds the light image (~900 MB on disk), which needs an LLM API key. For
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
2. In `/admin` → **Profile & theme**, set the **site name** and your **owner**
   profile — or run **Quick setup** on your resume and review the draft.
3. Edit welcome copy, levels, questions, and contacts in the console (or in
   `config/portfolio.json` before first run). The seed's contacts are
   **disabled** `example.com` templates, so nothing placeholder is published —
   fill them in and enable them under **Console → Footer**.
4. Write your own documents ([content-guide.md](content-guide.md)). Upload
   them in the console, or put them in [`content/`](content/README.md) to
   ship them with the site (indexed at every start; public if the repository
   is).
5. Pick a theme and colours, upload an avatar. Want a different interface?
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
