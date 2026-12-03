# Development Guide

## Purpose

A reusable, single-owner interactive portfolio. The owner uploads documents,
organises them into levels, and configures the site and their own profile.
Visitors ask questions against the knowledge they have unlocked; they cannot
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
| **Portfolio Domain** | `app/portfolio/`, `app/setup/`, `app/services/` | Site, owner, levels, questions, unlock rules, contacts, question log. Turns a progress token into an `AccessPolicy`. |
| **Visitor Experience** | `app/api/`, `app/main.py`, `frontend/` | HTTP and rendering. Holds no authority — every access decision is re-derived on the server per request. |

## Request flow

```text
Owner upload   → routes → ingest.py → parse → chunk → embed → Chroma (+ registry.json)
Visitor ask    → routes → progress.decode(token) → access.build_policy
               → query.py: condense(question, history) → vector_store.query(where=allowed ids)
               → re-check hits against the allow-list → relevance floor
               → provider.generate_answer(passages, Persona + recent turns + resource ids)
               → sources from used passages · actions resolved from configured contacts
```

Key files:

- `rag/access.py` — the enforcement point. An empty allow-list returns nothing; it never widens to "everything".
- `rag/query.py` — answered / unknown / locked / empty / error states; the locked-level probe; provider-failure fallback.
- `rag/evidence.py` — the evidence rule: semantic similarity plus IDF-weighted lexical support decide whether a chunk answers the question.
- `rag/conversation.py` — bounded follow-up widening (last 4 turns, 320 chars, 8 terms). Never calls a model.
- `llm/openai_provider.py` — `persona_block` and `ANSWER_RULES`: the owner is represented by labelled fields, never "You are <site name>".
- `llm/local_provider.py` — the no-key path: verbatim excerpts, embedding-similarity grading.
- `llm/factory.py` — provider selection, and `record_provider_error` / `last_provider_error` (scrubbed of key-shaped strings) for the console.
- `portfolio/models.py` — `Branding` (the site), `Owner` (the person), `Footer` (contacts), `Level`, `Challenge`.
- `portfolio/store.py` — load order (live → repo seed → defaults) and migrations of older config keys.
- `setup/` — `import` builds a draft and writes nothing; `apply.py` is the only writer.
- `main.py` — serves the HTML pages with `{{site_name}}` / `{{site_description}}` filled in (HTML-escaped).

## Public vs admin surface

Public (no auth): `GET /`, `GET /admin/login`, `GET /api/v1/health`,
`GET /api/v1/portfolio/state`, `POST /api/v1/query`,
`POST /api/v1/challenges/attempt`, `POST /api/v1/challenges/hint`,
`GET /api/v1/profile`, `GET /api/v1/profile/avatar`, `POST /api/v1/admin/session`.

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
  portfolio/   portfolio.json (live config), ai.json (key override),
               progress_secret.txt (if no secret is configured),
               visitor_questions.jsonl
  profile/     avatar image
```

A persistent volume is mandatory in deployment.

In the visitor's browser, under the `portfolio.` prefix: `theme` (colours), `skin`, `progress`
(signed token), `conversation` (≤ 60 messages), `visitor` (a random id, stored
server-side only as a salted hash). Keys from older versions (`atlas.*`) are
migrated once by `frontend/js/core/storage.js`.

## Extending

- **A new unlock rule** — add a member to `models.UnlockType` and a resolver in `portfolio/unlocking.py`.
- **A new question type** — add it to `models.QuestionType`, validate in `Challenge._check_shape`, grade in `portfolio/grading.py`, render in each skin (`frontend/skins/classic/challenges.js`, `normalise` in `frontend/skins/shell/skin.js`).
- **A new provider** — implement the `LLMProvider` protocol in `llm/base.py` and choose it in `llm/factory.py`. Never raise for ordinary failures; call `record_provider_error` so the owner can see what happened.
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
for f in frontend/js/boot.js frontend/js/core/*.js frontend/skins/*/*.js; do node --check "$f"; done
python scripts/verify.py --base-url http://127.0.0.1:8000 --admin-key KEY
```

`verify.py` walks a visitor journey against a running server and asserts the
access-control invariant at each step.

`tests/test_smoke.py` does the same without a server already running: it
starts Uvicorn in a subprocess against a temp data directory (with
`OPENAI_API_KEY` forced empty, so a key in your `.env` is never used), then
checks health, a locked document staying out of answers, a challenge
unlocking the next level, knowledge mode, and anonymous admin requests being
refused. Like the evaluation, it is skipped without local embeddings.

Before changing retrieval, upload a known document and check a relevant
question, a follow-up, an out-of-scope question (should say it doesn't have
that), and a question only a locked level can answer (should say there's more
further in, without quoting anything).

## Maintenance notes

- The one remaining test warning comes from Starlette's test client using a
  deprecated `anyio` alias. It is upstream and harmless; it goes away with a
  newer Starlette.
