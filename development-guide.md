# Development Guide

## Purpose

A reusable, single-owner interactive portfolio. The owner uploads documents,
organises them into access tiers, and configures the site and their own
profile. Visitors ask questions against the tiers they can open (public ones,
optional ones they answered their way into, and invitation ones they hold an
invitation for); they cannot
upload, list, download, or delete documents, and they never see the owner's
configuration beyond what the public page renders.

Nothing in the code names a product or a person. If you find yourself typing a
name, a URL, or a welcome line into source, it belongs in configuration.

## Local setup

```bash
cp .env.example .env
./scripts/dev.sh
```

Open `http://127.0.0.1:8000` for the portfolio and `http://127.0.0.1:8000/admin`
for the owner console. The script creates `.venv`, installs
`backend/requirements-local.txt` (or `requirements.txt` with
`SKIP_LOCAL_EMBEDDINGS=1`), sets `PYTHONPATH=backend`, and starts Uvicorn with
reload. There is no frontend build step.

Set a strong `ADMIN_API_KEY` in `.env` before sharing or deploying.

## Logical boundaries

These are module boundaries with one-way dependencies, not services.

| Boundary | Modules | Rule |
|---|---|---|
| **RAG Core** | `app/rag/`, `app/llm/` | Knows documents, chunks, an `AccessPolicy`, and a `Persona`. Never imports from `portfolio/` except the config type it is handed. |
| **Portfolio Domain** | `app/portfolio/`, `app/setup/`, `app/services/` | Site, owner, access tiers, questions, invitations, contacts, question log, visitor log. Turns a progress token into an `AccessPolicy`. |
| **Visitor Experience** | `app/api/`, `app/main.py`, `frontend/` | HTTP and rendering. Holds no authority — every access decision is re-derived on the server per request. |

## Request flow

```text
Owner upload   → routes → ingest.py: check (type, size, content) → record "pending"
               → files.put (disk or R2) "uploading" → parse → chunk → embed → Chroma
               "processing" → "ready" (or "failed" + reason; Retry re-runs from the stored file)
Visitor ask    → routes → progress.decode(token) → access.build_policy
               → query.py: pay, notice, hiring or CV question → fixed reply, stop here
               → condense(question, history) → vector_store.query(where=allowed ids)
               → re-check hits against the allow-list → relevance floor
               → the owner already answered this very question → their words, no model
               → provider.generate_answer(owner's facts + passages, Persona + tone + recent turns + resource ids)
               → sentences with figures or names that no source has are dropped
               → answered (needs evidence), playful (a joke, cites nothing) or unknown (+ "want to know?" button)
               → sources from used passages · actions from links in cited passages and configured contacts
```

Key files:

- `rag/access.py` — the enforcement point. An empty allow-list returns nothing; it never widens to "everything".
- `rag/query.py` — answered / unknown / locked / empty / error states; the locked-level probe; provider-failure fallback.
- `rag/subject.py` — whose life a question is about. For someone close to the owner (partner, parents, friends…), passages that don't mention that person are dropped before the evidence rule, and a question asking for a fact about them gets no joke. English and Chinese patterns; add a word there when one is missed.
  It also says which questions are about work: those are answered plainly, never with a joke, and a model reads the open documents before a locked tier is mentioned.
- `rag/grounding.py` — the check on what a model wrote: every figure and name must be in its evidence or in the question.
- `llm/drafts.py` — reads a reply while it is written, for `/query/stream`. Only whole, checked sentences reach the page; the finished answer then replaces them.
- `rag/evidence.py` — the evidence rule: semantic similarity plus IDF-weighted lexical support decide whether a chunk answers the question.
- `rag/conversation.py` — recognises follow-ups (English and Chinese) and widens their search (last 4 turns, 320 chars, 8 terms). Never calls a model. A new question about work is answered without the earlier turns; a follow-up gets the last one next to the question.
- `llm/prompts.py` — `persona_block`, `ANSWER_RULES`, the tone presets (`TONES`), when a joke is allowed (`BANTER_RULES`), the owner's fixed facts, the language line that ends each turn (`reply_language`), the grader and summary prompts, and the tolerant JSON parsing (`extract_json`, `parse_answer`, `parse_verdict`) every model-backed provider shares. The owner is represented by labelled fields, never "You are <site name>".
- `llm/openai_provider.py` — one class for OpenAI, Gemini (Google's OpenAI-compatible endpoint), and any OpenAI-compatible base URL; JSON mode with a one-time retry without it for servers that reject `response_format`.
- `llm/anthropic_provider.py` — Claude through the official `anthropic` SDK (imported lazily, so the app and tests load without it).
- `llm/local_provider.py` — the no-key path: verbatim excerpts, embedding-similarity grading.
- `llm/factory.py` — builds the provider `AIConfig.effective_provider` names, the daily cap (`for_visitor`), and `record_provider_error` / `last_provider_error` (scrubbed of key-shaped strings and configured keys) for the console.
- `llm/visitor_allowance.py` — each visitor's AI answers per day: who counts as one visitor, the count (memory, or `db/sql_ai_usage.py`), and the notice shown when they run out. `for_visitor` spends from it.
- `request_guard.py` — runs before everything else: how often one address may ask, how big a body may be, sign-in before a body is received, no changes from other websites' pages, and the security headers. A new endpoint that visitors may write to goes in `PUBLIC_WRITES`, and in the table in [docs/security.md](docs/security.md). A new inline `<script>` is allowed by itself; a script, font or image from another host must be added to `page_policy`.
- `services/client_ip.py` — the visitor's address for the rate limits and the allowance. Use it, never `request.client` or `X-Forwarded-For` directly. The reasoning, as a standalone playbook with a check script: [docs/playbooks/ai-usage-limits](docs/playbooks/ai-usage-limits/README.md).
- `services/ai_config.py` — `AIConfig`: which provider answers (`effective_provider`), which one embeds (`effective_embedding_provider`), the index signature, and where each key may come from. `rag/vector_store.py`'s `EmbeddingService` embeds through it.
- `portfolio/models.py` — `Branding` (the site), `Owner` (the person), `Footer` (contacts), `Level`, `Challenge`.
- `portfolio/grading.py` — is an answer right. Dates and small talk around the answer are settled without a model; the feedback is fixed text, so a model can't give the answer away.
- `portfolio/tries.py` — wrong answers per visitor, tier and day (`Level.daily_tries`), counted in the same ledger as the AI answers. A try is taken before grading and given back unless the answer was wrong.
- `portfolio/wording.py` — the owner's "Work | 工作" split into the visitor's half; `frontend/js/core/i18n.js` has the same rule and the interface's Chinese.
- `rag/related.py` — the questions offered under an answer: headings of nearby passages the visitor may read.
- `portfolio/resources.py` — the link buttons: contacts matched to a question, links written in cited passages, and the phrases that send a question to the owner (`is_sensitive_question` for the fixed reply, `is_direct_question` for contact buttons). English and Chinese.
- `services/questions.py` — the visitor-question log and the to-answer list (`wanted`); `db/sql_questions.py` is its database twin.
- `portfolio/jokes.py` — the no-answer reply and its button: the visitor's language, the built-in jokes, and spotting someone upset.
- `portfolio/store.py` — load order (live → repo seed → defaults) and migrations of older config keys.
- `setup/` — `import` builds a draft and writes nothing; `apply.py` is the only writer.
- `main.py` — serves the HTML pages with `{{site_name}}`, `{{page_title}}`, the link-preview tags and so on filled in (HTML-escaped). `preview_image` picks the picture: the owner's, else the avatar, else `frontend/img/initials/`.
- `seo.py` — what crawlers read: `public_profile` (the profile, public tiers and shown footer links, and nothing else), and from it robots.txt, the sitemap, llms.txt, the structured data and the `<noscript>` summary. Anything new a crawler should see goes through `public_profile`; `tests/test_seo.py` checks that no other tier reaches it.

## Public vs admin surface

Public (no auth): `GET /`, `GET /admin/login`, `GET /api/v1/health`,
`GET /api/v1/live`, `GET /api/v1/portfolio/state`, `GET /api/v1/skins`,
`POST /api/v1/query`, `POST /api/v1/challenges/attempt`,
`POST /api/v1/challenges/hint`, `POST /api/v1/invitations/redeem`,
`GET /api/v1/profile/avatar`, `POST /api/v1/admin/session`.

Everything else — documents, levels (with expected answers), branding, owner,
footer, settings, AI config, visitor questions, setup import/apply, reindex —
requires the owner session cookie or `X-API-Key`. `tests/test_api_security.py`
and `tests/test_productization.py` check that at the HTTP layer.

The session cookie carries its issue time, signed with `ADMIN_API_KEY`, and
expires on the server after 12 hours (`security.ADMIN_SESSION_SECONDS`);
rotating the key ends every session. Sign-in is limited to 10 attempts a
minute per client address.

`/api/v1/health` is a readiness check: 503 `unavailable` when no question can
be answered (no embedding source, unreadable vector store), 200 `degraded`
when the owner has something to fix (a stale index), 200 `ok` otherwise.
`HEAD /` is the liveness probe.

This is a single-process application by design — embedded Chroma, JSON
files rewritten in place, in-memory rate limits. Never run it with more than
one Uvicorn worker or more than one replica against the same data.

## Stored data

All runtime state lives under `backend/data/`, which is gitignored (only the
`.gitkeep` files are tracked):

```text
backend/data/
  uploads/     original documents and registry.json (level assignment lives here)
  chroma/      vectors and Chroma's SQLite metadata
  portfolio/   portfolio.json (live config), ai.json (provider choices,
               models, and an OpenAI key saved in the console),
               progress_secret.txt (if no secret is configured),
               visitor_questions.jsonl
  profile/     avatar image
```

With `DATABASE_URL` set, everything in `portfolio/` except the progress
secret, and `registry.json`, live in Postgres instead (`backend/app/db/`):
see deployment-guide.md → "Database (Neon)". Each JSON store has a SQL
twin in `app/db/sql_*.py` with the same methods; `make_*()`/`get_*()` in the
store's module picks one. Queries use `%s` placeholders and SQL that runs on
both Postgres and SQLite, so the tests exercise every query without a server.

Original files and the avatar go through `app/services/files.py`:
`LocalFiles` (the folders above) or `R2Files` (a private bucket, when the
`R2_*` settings are set), with one small interface (`put`, `exists`,
`delete`, `local_copy`, `iter_bytes`). Files are addressed by a kind and a
server-made name checked against one pattern, so no owner- or
visitor-supplied text reaches a path or an object key. Upload checks live in
`app/services/upload_checks.py`.

Without a database and R2, a persistent volume is mandatory in deployment.
The vector index is always local, and treated as a cache:
`app/rag/saved_index.py` reads it back at startup from a copy in the
database (one row per upload, valid only for the same embedding model, chunk
settings and chunking code), then `app/rag/recovery.py` re-embeds ready documents that have no vectors from
their stored originals (at startup, in a background thread, and from
Console → Documents), and the content sync re-indexes content files whose
vectors are gone. See deployment-guide.md → "The search index (ChromaDB)".

In the visitor's browser, under the `portfolio.` prefix: `color.<skin>` (their colour scheme for that theme), `progress`
(signed token), `conversation` (≤ 60 messages), `visitor` (a random id, stored
server-side only as a salted hash). The keys are named in
`frontend/js/core/storage.js`.

## Extending

- **A database change** — add `backend/app/db/migrations/NNNN_name.sql` (additive only; the runner refuses DROP/DELETE/UPDATE), then the SQL store that uses it, then a test in `test_database.py`.
- **A new access type** — add it to `models.AccessType`, decide it in `resolve_access` in `portfolio/unlocking.py`, and say how it reads in `requirement_text`. Keep the rule: a tier fails closed when in doubt.
- **A new question type** — add it to `models.QuestionType`, validate in `Challenge._check_shape`, grade in `portfolio/grading.py`, render in each skin (`frontend/skins/classic/challenges.js`, `normalise` in `frontend/skins/shell/skin.js`).
- **A new AI provider** — if it speaks OpenAI's chat-completions API, it is a configuration of `OpenAIProvider` (a base URL, a `name`, a `label`), not new code; users can already reach it as `openai_compatible`. Otherwise:
  1. Implement the `LLMProvider` protocol (`llm/base.py`) in `llm/<name>_provider.py`, building requests from `llm/prompts.py` and parsing replies with `parse_answer` / `parse_verdict`. Accept a `client=` argument so tests can pass a fake, import the SDK lazily, and let `generate_answer` raise on failure (the caller falls back and records it); `summarize` and `evaluate_answer` catch and degrade.
  2. In `services/ai_config.py`: add it to `KEYED_PROVIDERS` (its place in that tuple is its place in `auto`), `PROVIDER_LABELS`, `KEY_ENV`, and the `AIConfig` fields, `key_for`, `usable`, `model_for`. If it can embed, also `EMBEDDING_PROVIDERS`, `embedding_model_for`, `embeddings_usable`, and teach `EmbeddingService` to call it; its signature is `<name>:<model>|<chunking>`. Keys come from `settings` only.
  3. Settings in `config.py`; a model override column in a new migration and `db/sql_ai.FIELDS`; request fields in `AIConfigRequest`; build it in `factory.build_paid_provider`; add its key prefix to `scrub()`; blank its env vars in `tests/conftest.py`.
  4. Console: add it to `MODES` (and `EMBEDDING_MODES`), `MODEL_FIELD`, `MODEL_HINT` in `frontend/js/admin/ai.js`; the Providers card renders from `/api/v1/ai` on its own.
  5. Tests with a fake client, as in `tests/test_ai_providers.py`: request shape, reply parsing, `auto` order, signature, and that its key appears in no response or store.

  Never raise for ordinary failures outside `generate_answer`; call `record_provider_error` so the owner can see what happened. The daily cap (`for_visitor`) counts every provider whose `name` is not `local`.
- **A new theme (a whole interface)** — a folder under `frontend/skins/`; see [skins-guide.md](skins-guide.md).
- **A new colour palette** — a `[data-theme]` block in `frontend/css/tokens.css` and a row in `frontend/js/core/theme.js`.
- **Something every skin needs** (a new visitor action) — add it to `PortfolioApp` in `frontend/js/core/app.js`, document it in skins-guide.md, then use it in each skin.
- **A new site or owner field** — add it to `Branding` or `Owner` in `portfolio/models.py` (with a default, so old configs load), then render it. If the old shape must be renamed, migrate it in `store._migrate`.

## Evaluating retrieval changes

Any change to chunking, embeddings, thresholds, or the evidence rule should
come with an evaluation run:

```bash
python scripts/evaluate_rag.py --save before.json   # on the old code
python scripts/evaluate_rag.py --compare before.json
```

Neither script touches the database or bucket in your `.env`.

That run uses made-up documents and no model. To check the answers visitors
really get, keep a list of your own questions with what each answer must and
mustn't say, and run it before and after a change to the prompts, the model or
your documents. It needs an OpenAI key and makes about one paid call per
question; `python scripts/check_answers.py --help` shows the format:

```bash
python scripts/check_answers.py my-documents/answer-check --documents my-documents/final
```

Rules for the corpus (`backend/tests/rag_eval/`):

- Cases describe **behaviour and evidence** (category, expected documents,
  expected link), never wording.
- Cases marked `holdout` are for checking generalisation. Don't tune against
  them; add fresh ones when you've looked at the old ones too often.
- `test_rag_evaluation.py` fails on any leak, on any UNKNOWN/LOCKED question
  being answered, or on the pass count dropping below the recorded floor.
  Raise the floor when a change genuinely improves results; never lower it
  to make a change pass.

## Tests and checks

```bash
.venv/bin/python -m pytest backend/tests -q     # Windows: .venv\Scripts\python.exe
node --test --import ./frontend/tests/setup.mjs "frontend/tests/*.test.mjs"
for f in frontend/js/*.js frontend/js/*/*.js frontend/skins/*/*.js; do node --check "$f"; done
python scripts/verify.py --base-url http://127.0.0.1:8000 --admin-key KEY
```

`frontend/tests/` holds the browser code's logic tests, run by Node's own
test runner (Node 20+, no packages): the stored conversation and what it
sends as context, the late-answer guard, invitation links, link safety, colour
choice, Interview's text layout, and the console's unsaved-changes guard.
`setup.mjs` stands in for `document`, `window` and `localStorage`, and maps
`/static/` imports to `frontend/`. `pytest` runs them too
(`test_frontend_unit.py`), and skips them where Node isn't installed. Keep
DOM-heavy rendering out of them; check that in a browser.

`verify.py` walks a visitor journey against a running server and asserts the
access-control invariant at each step.

`tests/test_smoke.py` does the same without a server already running: it
starts Uvicorn in a subprocess against a temp data directory (with
`OPENAI_API_KEY` forced empty, so a key in your `.env` is never used), then
checks health, a locked document staying out of answers, answering an
optional tier's questions opening it, knowledge mode, and anonymous admin requests being
refused. Like the evaluation, it is skipped without local embeddings.

Before changing retrieval, upload a known document and check a relevant
question, a follow-up, an out-of-scope question (should say it doesn't have
that), and a question only a closed optional tier can answer (should say
there's more in that tier, without quoting anything). An invitation tier's
documents must never be hinted at to anyone without the invitation.

`tests/test_access_api.py` checks the access rules through the HTTP API:
redeeming, revoking and expiring invitations, documents reserved for one
invitation, rate limits, and that no public response carries a code or hash.
Every test runs twice: on the JSON files and on the database stores.

`tests/test_visitor_allowance.py` covers the daily AI answers per visitor,
including made-up addresses, cleared browsers and simultaneous requests.

`tests/test_database.py` covers migrations, each SQL store, the import (dry
run, refusal on a non-empty database, all-or-nothing, source files left
untouched) and export, and the 503/health behaviour when the database is
down. It runs on SQLite; set `TEST_DATABASE_URL` to the **direct** (not
pooled) connection string of a throwaway Neon branch to run it on Postgres
too. Each test creates its own schema there and drops it afterwards.

`tests/test_ai_providers.py` covers provider choice (`auto` order, unusable
choices falling back), the embedding choice and index signatures (OpenAI and
local unchanged), each provider's request shape and reply parsing against
fake clients (including the `response_format` retry), `scrub()` for every
key shape, the daily cap per provider, and that no endpoint or store ever
holds a key. Nothing in it reaches a real API.

`tests/test_files.py` covers uploads end to end on the local disk and on an
in-memory double of R2: the checks (type, size while receiving, content,
zip bombs, file names), upload states, retry, delete (and that nothing is
removed when storage fails), owner-only download, the avatar, the health
report, `copy-to-r2`, and rebuilding a wiped index (missing originals,
an unreachable bucket, a changed embedding model). No bucket or network is
needed. `tests/test_saved_index.py` covers the index's copy with real Chroma:
the same hits and scores after a wiped disk, copies that no longer fit,
damaged ones, and deletion.

## Maintenance notes

- The one remaining test warning comes from Starlette's test client using a
  deprecated `anyio` alias. It is upstream and harmless; it goes away with a
  newer Starlette.
