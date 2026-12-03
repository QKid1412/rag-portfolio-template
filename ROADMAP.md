# Status and roadmap

What this template does, what it can't do yet, and what could come next.

## What it does

- **Chat with a portfolio.** Visitors ask questions; answers come only from
  the owner's documents, with citations. Three honest outcomes: answered,
  "I don't have that", or "there's more on that further in".
- **Levels you unlock.** Documents belong to levels; visitors open deeper
  levels by answering questions. Locked documents are filtered out of the
  vector search itself, so they can't be reached through the API.
- **Knowledge mode.** One switch turns levels off: every document is askable.
- **Owner console** (`/admin`): documents, levels and questions, site and
  owner profile, theme, footer contacts, AI provider and key, visitor
  question log, Quick Setup (drafts a portfolio from a resume, GitHub,
  LinkedIn export, or pasted text).
- **Two AI modes.** With an OpenAI key, a model writes answers and grades open
  answers. Without one, a local processor quotes the documents (needs the
  self-contained build or `requirements-local.txt`).
- **Themes that change the whole interface.** Classic (chat and a rail of
  levels) and Shell (a terminal with commands). A theme is a folder under
  `frontend/skins/`; [skins-guide.md](skins-guide.md) lets anyone, or an AI
  agent, add one. Classic also has five colour palettes. The owner sets the
  default and whether visitors may switch.
- **A `content/` folder** of documents indexed at every start, so a site on a
  host that wipes its disk still has something to answer from.
- **Sources on or off.** Off, the server stops sending citations at all.
- **Cost and abuse controls:** per-visitor rate limits, a site-wide daily cap
  on paid AI calls, and console settings that can't take the site offline.
- **Tests:** 282 (`pytest backend/tests`), plus a RAG evaluation (61/66 on
  the fictional corpus; recall@5 1.0).

## Known limitations

- **Hosts without a disk forget.** On Render's free plan, console uploads,
  edits, the avatar, and the question log are wiped on every sleep (15 idle
  minutes), restart, or deploy. `config/` and `content/` come back; a paid
  plan with a disk keeps the rest.
- **`content/` is public in a public repository**, locked levels included.
- **One instance only.** Embedded Chroma and JSON files; no horizontal scaling.
- **Single owner.** One admin password; no user accounts or roles.
- **OpenAI only** as the hosted AI provider.
- **Visitor progress lives in the browser.** Clearing site data resets it;
  there is no cross-device progress.
- **The daily AI cap resets on restart**, since its count is in memory. The
  provider's hard spend limit is the real ceiling.
- **RAG misses:** 5 of 66 evaluation cases fail; one cites the wrong document
  rather than declining.

## Ideas

| Idea | Why |
| --- | --- |
| More themes | Each is one folder; see skins-guide.md |
| Another hosted AI provider | Implement `LLMProvider` in `backend/app/llm/` |
| Persisting the daily AI cap | So a restart can't reset it |

Known vibe-deploy issues, with workarounds in
[deployment-guide.md](deployment-guide.md#deploying-with-vibe-deploy):

- A backend variable using `{{backend.url}}` can't be filled on a first deploy.
- The dry-run summary lists Vercel steps when no website host is configured.
