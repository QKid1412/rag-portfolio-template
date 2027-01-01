# Status and roadmap

What this template does, what it can't do yet, and what could come next.

## What it does

- **Chat with a portfolio.** Visitors ask questions; answers come only from
  the owner's documents, with citations. Three honest outcomes: answered,
  "I don't have that", or "there's more on that further in".
- **A useful "I don't have that".** The reply comes in the visitor's language
  (English or Chinese) with a short joke, or a kind line for someone who
  sounds upset. The owner can switch the jokes off or write their own. A
  button puts the question on the owner's to-answer list.
- **A tone the owner picks**, four presets plus their own words. Teasing
  questions about everyday life may get a joke back; work stays serious.
- **Short answers.** One to three sentences, more only for a story or
  details, and nothing said twice. Nothing longer than 1000 characters
  reaches the visitor (`backend/app/rag/length.py`).
- **Locked tiers on the home page.** Starter questions are grouped by tier;
  a closed tier shows a lock that opens its question. The owner sets the
  questions, the names, and how many wrong answers a visitor gets per day.
- **What to ask next.** Up to three questions under an answer, each with an
  answer the visitor may read.
- **The visitor's language.** Classic's buttons and messages are in English
  or Chinese, following the browser and then the visitor's questions. Owners
  can write a line in both: "Work | 工作". The other themes are in English.
- **Link previews.** A title with the owner's headline, and a picture the
  owner uploads, or their avatar or initial.
- **Readable by search engines and AI crawlers.** Canonical link, structured
  data, a summary for readers without JavaScript, robots.txt, a sitemap and
  llms.txt, all from the owner's settings and public tiers only.
- **Links as buttons.** A link in a passage the answer cites shows as a button
  that opens in a new tab, next to the owner's contacts when they fit.
- **A fixed reply for sensitive questions.** Pay, notice period, hiring and CV
  questions always get "ask me directly" with contact buttons. No document is
  searched and no model is called.
- **Question templates** in English and Chinese
  ([content-templates/](content-templates/README.md)) to fill in and upload.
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
- **Cost and abuse controls:** per-visitor rate limits, a daily number of AI
  answers per visitor (set in the console; past it, replies quote the
  documents and say so), a site-wide daily number of AI answers (also set in the console, up to
  the server's ceiling), and console settings that can't take the site offline. Every way in, with its limits:
  [docs/security.md](docs/security.md).

- **Tests:** over 1,100 (`pytest backend/tests`, frontend unit tests
  included), plus a RAG evaluation on a fictional corpus (61/66; recall@5 1.0).

## Known limitations

- **Hosts without a disk forget, unless Neon and R2 are set.** On Render's
  free plan, without `DATABASE_URL` and the `R2_*` settings, console uploads,
  edits, the avatar, and the question log are wiped on every sleep (15 idle
  minutes), restart, or deploy. `config/` and `content/` come back; a disk, or
  Neon and R2, keep the rest.
- **One instance only.** Embedded Chroma and an in-process configuration
  cache; no horizontal scaling, even with a database.
- **A sleeping free service takes about a minute to wake.** The search index
  is complete once it does, read back from its copy when a database is set. A
  scheduled request keeps it awake; see deployment-guide.md.
- **Uploading a file again adds a second copy.** To replace a document, delete
  the old one in the console as well, or both are searched.
- **Without an AI provider, ask in the documents' language.** The local
  processor can't match a Chinese question to an English document. Contact and
  pay questions still work in both.
- **`content/` is public in a public repository**, optional and invitation tiers included.
  Upload private documents in the console, or keep the repository private.
- **Single owner.** One admin password; no user accounts or roles.
- **Providers other than OpenAI are untried against the real APIs.**
  Anthropic, Gemini, and OpenAI-compatible support was tested with fake
  clients; retrieval thresholds are calibrated for the local model and
  OpenAI embeddings, not Gemini's.
- **Visitor progress lives in the browser.** Clearing site data resets it;
  there is no cross-device progress.
- **Without a database, the daily AI counts reset on restart.** The provider's
  hard spend limit is the real ceiling.
- **People on one network share a daily AI allowance**, since a visitor is
  recognised by address as well as by browser.
- **RAG misses:** 5 of 66 evaluation cases fail; one cites the wrong document
  rather than declining.

- **Crawlers get the profile, not the answers.** The site is one page, and
  answers exist only when someone asks. A crawler that runs no JavaScript
  reads the name, headline, bio and starter questions.

## Ideas

| Idea | Why |
| --- | --- |
| More themes | Each is one folder; see skins-guide.md |
| Another hosted AI provider | Implement `LLMProvider` in `backend/app/llm/` |
| Answers written live by Anthropic too | Only OpenAI-style providers show the text as it is written |
| Vectors in Postgres (pgvector) | Only worth it with far more documents |

Known vibe-deploy issues, with workarounds in
[deployment-guide.md](deployment-guide.md#deploying-with-vibe-deploy):

- A backend variable using `{{backend.url}}` can't be filled on a first deploy.
- The dry-run summary lists Vercel steps when no website host is configured.
