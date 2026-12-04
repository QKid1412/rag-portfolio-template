# Status and roadmap

What this template does, what it can't do yet, and what could come next.

## What it does

- **Chat with a portfolio.** Visitors ask questions; answers come only from
  the owner's documents, with citations. Three honest outcomes: answered,
  "I don't have that", or "there's more on that further in".
- **Access tiers.** The professional portfolio is public. Optional "Explore
  more" tiers open when a visitor answers their questions; invitation tiers
  open only with an invitation code or link, which the owner can expire,
  replace or revoke, and a document can be reserved for one invitation.
  Closed documents are filtered out of the vector search itself, so they
  can't be reached through the API.
- **Knowledge mode.** One switch turns questions off: public and optional
  documents are askable; invitation tiers stay private.
- **Owner console** (`/admin`): documents, access tiers and questions,
  invitations, visitor progress, site and
  owner profile, theme, footer contacts, AI provider and key, visitor
  question log, Quick Setup (drafts a portfolio from a resume, GitHub,
  LinkedIn export, or pasted text).
- **Two AI modes.** With a key for OpenAI, Anthropic, Google Gemini, or any
  OpenAI-compatible API, a model writes answers and grades open answers;
  search embeds with OpenAI, Gemini, an OpenAI-compatible embedding model, or
  locally. Without a key, a local processor quotes the documents (needs the
  self-contained build or `requirements-local.txt`). The non-OpenAI providers
  have been tested with fake clients only.
- **Themes that change the whole interface.** Classic (an editorial layout
  beside a contents rail, with interview, bubble or card messages), Shell (a
  terminal), Arcade (a retro game screen), Interview (a magazine spread) and
  Bento (a dashboard of tiles). Returning visitors start with an empty
  conversation and can show the earlier one. A theme is a folder under
  `frontend/skins/`; [skins-guide.md](skins-guide.md) lets anyone, or an AI
  agent, add one. Only the owner chooses the theme, in Console → Appearance,
  with a live preview; each theme has its own palettes and presets, and the
  owner decides whether visitors may switch palette.
- **A `content/` folder** of documents indexed at every start, so a site on a
  host that wipes its disk still has something to answer from.
- **Sources on or off.** Off, the server stops sending citations at all.
- **Cost and abuse controls:** per-visitor rate limits, a site-wide daily cap
  on paid AI calls, and console settings that can't take the site offline.
- **Tests:** 528 (`pytest backend/tests`), plus a RAG evaluation (61/66 on
  the fictional corpus; recall@5 1.0).

## Known limitations

- **Hosts without a disk forget, unless Neon and R2 are set.** On Render's
  free plan, without `DATABASE_URL` and the `R2_*` settings, console uploads,
  edits, the avatar, and the question log are wiped on every sleep (15 idle
  minutes), restart, or deploy. `config/` and `content/` come back; a disk, or
  Neon and R2, keep the rest.
- **The search index is rebuilt, not persisted, on hosts without a disk.**
  It is rebuilt from the originals in R2 at every start, in the background;
  with a paid embedding provider each start costs an embedding call per
  document.
- **`content/` is public in a public repository**, optional and invitation
  tiers included.
- **One instance only.** Embedded Chroma and an in-process configuration
  cache; no horizontal scaling, even with a database.
- **Single owner.** One admin password; no user accounts or roles.
- **Providers other than OpenAI are untried against the real APIs.**
  Anthropic, Gemini, and OpenAI-compatible support was tested with fake
  clients; retrieval thresholds are calibrated for the local model and
  OpenAI embeddings, not Gemini's.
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
| Vectors in Postgres (pgvector) | No index rebuild after a restart |

Known vibe-deploy issues, with workarounds in
[deployment-guide.md](deployment-guide.md#deploying-with-vibe-deploy):

- A backend variable using `{{backend.url}}` can't be filled on a first deploy.
- The dry-run summary lists Vercel steps when no website host is configured.
