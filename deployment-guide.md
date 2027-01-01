# Deployment Guide

## What production needs

The application is a single Docker service containing FastAPI and the static frontend. It needs a persistent writable mount at `/app/backend/data`; without it, every redeploy loses indexed documents, Chroma vectors, the live portfolio configuration, the visitor-question log, and the public avatar.

For a first deployment, use a Docker-capable host with a persistent volume and HTTPS. A managed container platform works if it supports persistent disks. With a Neon database and an R2 bucket (see "Database (Neon)" and "File storage (Cloudflare R2)") an ephemeral filesystem is fine: the data lives there, with a copy of the search index to start from. Without them, platforms with an ephemeral filesystem (no attachable disk, such as Render's free plan) work only as a demo: everything the owner configures disappears on the next restart, and only the seed portfolio in `config/` comes back.

**Run exactly one instance, with one Uvicorn worker.** This is a single-owner, single-process application: Chroma runs embedded against files on the volume, the document registry and live configuration are JSON files rewritten in place, and rate limits are counted in memory. Two replicas — or `--workers 2` — sharing one volume can corrupt the index and will each enforce their own rate limits. Scaling out would mean replacing those with a managed vector database, a relational database, and a shared rate-limit store; nothing in this repository does that today.

## Choose a build mode first

This is the one decision to make before anything else, because it determines both image size and whether you need an API key.

| | Light build (default) | Self-contained build |
| --- | --- | --- |
| Build arg | `LOCAL_EMBEDDINGS=false` | `LOCAL_EMBEDDINGS=true` |
| Image size (download / on disk) | ~270 MB / ~900 MB | ~630 MB / ~2.2 GB (bundles CPU-only PyTorch) |
| Memory in use | ~110 MB | ~430–690 MB once the model is loaded |
| AI API key | Required, and it must offer embeddings (OpenAI, Gemini, or an OpenAI-compatible embedding model) — without one nothing can be indexed and `/api/v1/health` returns 503 | Not required |
| Answers | Synthesized by the provider | Grounded excerpts from your documents |
| Network egress | Calls the provider per question (question, recent turns, and the matching excerpts) | One ~90 MB model download from Hugging Face on first start; none after that |

The light build is the default because it is smaller and fits the smallest paid plans (512 MB of memory). Pick the self-contained build when you want the portfolio to run with no key, no per-question cost, and no visitor data leaving the host — the trade-off is that answers quote matching passages rather than being rewritten conversationally.

The self-contained build loads the embedding model while starting up, before it opens its port: about 40 seconds on a first boot (which downloads the model and needs outbound HTTPS), about 15 seconds after that. Loading it later would freeze the server for every visitor while it happened. By default the model is cached inside the container and fetched again after every rebuild; set `HF_HOME=/app/backend/data/models` to keep it on the volume.

### What needs an external provider

| Feature | Local processor | With an API key |
| --- | --- | --- |
| Answering questions | Quotes the best matching passage | Writes an answer from the matching passages |
| Grading open-text challenge answers | Embedding similarity | The model judges the answer |
| Quick Setup questions | Built-in rules (often none — see the pre-launch checklist) | Drafted by the model from your material |
| Quick Setup from a GitHub username | Calls the public GitHub API either way | Same |

Everything else — retrieval, access control, levels, the console — works the same with or without a key.

Both builds enforce the same access-control rules. The build mode changes answer style, not what a visitor is allowed to retrieve.

## Choosing an AI provider

The site makes two kinds of AI call, and they can go to different providers:

- **Answers** — writing an answer from the matching passages, grading open challenge answers, upload summaries, Quick Setup drafts.
- **Embeddings** — turning documents and every question into vectors for search. Without an embedding source nothing can be indexed or searched, and `/api/v1/health` returns 503.

| Key you have | Answers | Embeddings (search) | What else you need |
| --- | --- | --- | --- |
| `OPENAI_API_KEY` | OpenAI (`OPENAI_MODEL`, default `gpt-4o-mini`) | OpenAI (`OPENAI_EMBEDDING_MODEL`) | Nothing |
| `GEMINI_API_KEY` | Gemini (`GEMINI_MODEL`, default `gemini-3.5-flash-lite`) | Gemini (`GEMINI_EMBEDDING_MODEL`, default `gemini-embedding-2`) | Nothing |
| `ANTHROPIC_API_KEY` | Claude (`ANTHROPIC_MODEL`, default `claude-sonnet-5-5`) | **None from Anthropic** — Claude has no embeddings API | A second source for embeddings: `OPENAI_API_KEY` or `GEMINI_API_KEY`, an OpenAI-compatible embedding model, or the self-contained build's local model |
| `OPENAI_COMPATIBLE_BASE_URL` + `OPENAI_COMPATIBLE_MODEL` (+ key) | That server's model | Only if the server has an embedding model and you set `OPENAI_COMPATIBLE_EMBEDDING_MODEL` | Otherwise another embedding source, as for Anthropic |
| None | Local processor (quotes passages) | Local model — self-contained build only | The self-contained build |

With several keys, `AI_PROVIDER=auto` answers with the first in the order OpenAI, Anthropic, Gemini, OpenAI-compatible; `EMBEDDING_PROVIDER=auto` embeds with the answering provider when it can, else OpenAI, else Gemini, else locally. Set either explicitly to override, or change them in Console → Provider & key (a saved choice wins over the environment). The console's Providers card shows which keys are configured, a masked hint of each, the model, and whether the provider can embed; it never shows a key.

**On the light build with only an Anthropic key**, search has nothing to embed with: the deploy's health check fails with "Anthropic has no embeddings API", and the console says the same. Add `GEMINI_API_KEY` or `OPENAI_API_KEY` (only its embeddings are used while Claude answers, unless `AI_PROVIDER` says otherwise), or use the self-contained build.

**Where keys live.** Anthropic, Gemini, and OpenAI-compatible keys, and `OPENAI_COMPATIBLE_BASE_URL`, are read from the environment only. The console can't set them: the base URL decides where a key is sent, so letting the console change it would let anyone with a console session send the key elsewhere. Only an OpenAI key can be saved from the console, and only without a database, as before.

**OpenAI-compatible servers.** Point `OPENAI_COMPATIBLE_BASE_URL` at the server's `/v1` URL (for example `http://localhost:11434/v1` for a local Ollama, or the provider's documented base URL for DeepSeek, Groq, Mistral, OpenRouter, Together). Leave `OPENAI_COMPATIBLE_API_KEY` blank for a local server that needs none. If the server rejects JSON mode (`response_format`), the app retries once without it and reads the JSON from the reply; the console's "last problem" shows any other error. Embedding requests to Gemini and compatible servers ask for plain float vectors (`encoding_format: "float"`) rather than the OpenAI SDK's default base64, which not every server supports. A local Ollama on the same host is free per call but still counts against `AI_DAILY_LIMIT`.

**Switching providers.** Changing the answer provider takes effect on the next question. Changing the embedding provider or its model makes the existing index incomparable: the console shows "re-index" and search is unreliable until you do. Re-indexing re-embeds every chunk of every document with the new provider.

**Retrieval thresholds.** `RETRIEVAL_MIN_SCORE` and the `EVIDENCE_*` settings were calibrated on the local MiniLM model and checked with `text-embedding-3-small`. Gemini and other embedding models score on their own scales; nobody has measured them here. After switching, ask a few questions your documents answer and a few they don't, and adjust `RETRIEVAL_MIN_SCORE` if it declines good questions or answers off-topic ones (`scripts/evaluate_rag.py` helps).

**Cost.** Per question there is one embedding call (small) and, when there is evidence, one answer call of roughly 1,000–3,000 input tokens and a short reply. Prices change; check each provider's pricing page. As reference points: `gpt-4o-mini` comes to about $0.0005–0.002 per answer; Anthropic's list prices in November 2026 were $2 / $10 per million input / output tokens for Claude Sonnet 5.5 and $0.10 / $0.50 for Claude Haiku 5.5, and Claude's reasoning (kept at low effort here) is billed as output tokens. Gemini's and other providers' prices were not checked for this guide. The daily cap below applies to every provider except the local processor.

**What was tested.** The OpenAI path is unchanged. The Anthropic, Gemini, and OpenAI-compatible paths were written against each SDK's documented request shapes and tested only with fake clients — no request has been sent to those APIs from this code yet. Try one on a test deployment first. Two names in particular are best checked against the provider's current documentation: the Gemini embedding model (`gemini-embedding-2` is what Google's OpenAI-compatibility page used in December 2026; `gemini-embedding-001` is the older text model) and the default Claude model.

**Memory on small hosts.** API providers add no memory: the light build runs in about 110 MB. The local embedding model (self-contained build) was measured at 430–690 MB in use, too close to a 512 MB plan; give it at least 1 GB.

## Required production configuration

Create a production `.env` outside source control:

```env
# Owner access
ADMIN_API_KEY=use-a-long-random-secret
ADMIN_COOKIE_SECURE=true

# Provider — one key is enough (see "Choosing an AI provider"); omit all of
# them for the self-contained build. Anthropic alone needs a second source
# for embeddings (OpenAI, Gemini, or the local model).
OPENAI_API_KEY=your-real-key
OPENAI_MODEL=gpt-4o-mini
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
# ANTHROPIC_API_KEY=
# GEMINI_API_KEY=
# AI_PROVIDER=auto
# EMBEDDING_PROVIDER=auto
USE_LOCAL_EMBEDDINGS=false

# Signs guest progress tokens. Generate a distinct value; changing it later
# resets every visitor's progress and invitations.
PROGRESS_SECRET=another-long-random-secret

# Transport
CORS_ORIGINS=https://chat.example.com
# The public address, for the canonical link and the sitemap
SITE_URL=https://chat.example.com
RATE_LIMIT_PER_MINUTE=30
# Paid AI calls visitors can trigger per day, site-wide (see "Capping AI spend")
AI_DAILY_LIMIT=300
# Your reverse proxy's address or network (see "Behind a reverse proxy")
FORWARDED_ALLOW_IPS=172.16.0.0/12

# Self-contained build only: keep the embedding model on the volume
HF_HOME=/app/backend/data/models

# Retrieval and feedback
RETRIEVAL_MIN_SCORE=0.18
LOG_VISITOR_QUESTIONS=true
```

Generate secrets with a password manager or `openssl rand -hex 32`. Do not deploy the development values. Never commit `.env` or the data directories.

`.env.example` documents every available setting; the table above is the subset that matters in production.

### Two settings worth tuning after launch

`RETRIEVAL_MIN_SCORE` is the similarity floor below which a match counts as noise rather than evidence. Vector search always returns its top K results however unrelated they are, so without a floor an off-topic question gets handed something that looks like an answer. Raise it if the assistant answers questions it should decline; lower it if it says "I don't have that" about things your documents clearly cover.

`LOG_VISITOR_QUESTIONS` controls the visitor-question log described below. Setting it to `false` stops the file being written at all.

### Capping AI spend

With an API key, each visitor question makes one embedding call (a fraction of a cent per thousand) and usually one answer call — about $0.0005 with `gpt-4o-mini`, up to ~$0.002 with a long conversation. A question your documents don't cover makes that call too, since the model may joke back or use your fixed facts; with the professional tone and no fixed facts, it doesn't. Grading an open challenge answer is one more call. The per-visitor rate limit does not bound the total: many visitors, or one script on many addresses, can still add up.

Three limits, two in the app and one at the provider:

1. **AI answers per visitor** (Console → Answers & mode, default 20) stops one visitor using up the day for everyone. Past it, that visitor gets quotes from the documents, with a line saying so, until midnight UTC. Visitors are recognised by network address and by the signed id in their browser; both must have answers left, so clearing the browser or switching networks doesn't help, and people on one network share an allowance. With a database the count survives restarts.
2. **AI answers for the whole site** (Console → Answers & mode, default 100) caps the answer and grading calls visitors can trigger per UTC day, across the whole site, whichever provider answers (OpenAI, Anthropic, Gemini, or an OpenAI-compatible API). Past it, visitors are answered by the local processor until midnight — the site keeps working, answers quote the documents instead of being written by a model, and Console → Provider & key shows "daily AI limit" as the last problem. The change applies at once, and the console shows how many were used today. `AI_DAILY_LIMIT` on the server (default 300) is the ceiling: the lower of the two counts, so someone who gets into the console can't raise the spending past it. With a database the count survives restarts; without one, a restart starts the day again. Owner actions (upload summaries, Quick Setup) are not counted.
3. **A hard spend limit at the provider** is the guarantee. Every provider bills differently; look in its console for a monthly limit that refuses requests rather than billing past it, and for auto-recharge settings. On OpenAI: create a project for this site and make the key there; under the project's **Limits**, set a monthly budget and turn on **Enforce a hard limit** — requests past it are refused rather than billed. Also turn off auto-recharge (or give it a monthly recharge limit) in Billing, and optionally allow only `gpt-4o-mini` and `text-embedding-3-small` in the project. When the hard limit is reached, answers fall back to quoting and searching fails until the next month, so set the budget above what the daily cap can spend (300 × ~$0.002 × 31 ≈ $19 worst case; typical use is far lower).

## Docker Compose on a server

1. Copy the repository to the server and create the production `.env`.
2. Confirm `docker-compose.yml` mounts `./backend/data:/app/backend/data` (already configured).
3. Build and start. For the self-contained build, set the build arg first:

   ```bash
   docker compose up -d --build
   ```

   ```bash
   LOCAL_EMBEDDINGS=true docker compose up -d --build
   ```

4. Watch the logs — the service is named `portfolio`:

   ```bash
   docker compose logs -f portfolio
   ```

5. Put a reverse proxy such as Caddy, Nginx, or your cloud load balancer in front of port 8000. Terminate TLS there and forward requests to the container privately.
6. Point DNS at the proxy, then set `CORS_ORIGINS` to the final HTTPS URL and restart.
7. Visit `/admin`, sign in, upload documents and an optional avatar, then test the guest chat at `/`.

Do not expose Chroma or the data directory directly. Only expose the application through HTTPS.

### Behind a reverse proxy

Visitor rate limits (`RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_PER_DAY`, and the limit on wrong admin keys) are counted per client address. Behind a proxy the container sees the proxy's address, not the visitor's, unless Uvicorn is told to trust the proxy's `X-Forwarded-For` header — and by default it trusts only `127.0.0.1`. Inside Docker the proxy never arrives from `127.0.0.1`, so without this setting **every visitor shares one limit**: a handful of people chatting at once starts receiving "too many questions".

The safe arrangement on a single server:

1. Publish the container port on the loopback interface only, so nothing but the proxy can reach it. In `docker-compose.yml`, change `"8000:8000"` to `"127.0.0.1:8000:8000"`.
2. Set `FORWARDED_ALLOW_IPS` in `.env` to the proxy's address or network as the container sees it (`172.16.0.0/12` covers Docker's default networks).

`*` is safe only when the proxy **replaces** `X-Forwarded-For`. Many proxies add to it instead (Nginx's usual `$proxy_add_x_forwarded_for`, most cloud load balancers). With `*`, Uvicorn then believes the first address in the list, which is whatever the visitor sent, and anyone can dodge every limit by making one up.

If the proxy sends the visitor's address in a header of its own that visitors can't set, name it in `CLIENT_IP_HEADER` and the app uses that instead. On Render this is automatic: `CF-Connecting-IP`, because its Cloudflare edge refuses requests that bring their own.

To check a deployment, send more than 30 requests in a minute to `POST /api/v1/challenges/hint` until it answers 429, then send one with `X-Forwarded-For: 203.0.113.9`. It must still answer 429.

### Health checks

`GET /api/v1/health` reports readiness, not just liveness:

| Status | HTTP | Meaning |
| --- | --- | --- |
| `ok` | 200 | Questions can be answered. |
| `degraded` | 200 | Serving, but the owner has something to fix — e.g. documents were indexed with a different embedding model and need re-indexing (Console → Provider & key). `problems` says what. |
| `unavailable` | 503 | No question can be answered — no embedding model is available (light build without a key), the vector store cannot be read, or the database (when one is configured) can't be reached. |

It also reports `storage` (`files` or `database`) and `files` (`local` or `r2`). `degraded` also covers: the search index being rebuilt or missing documents, documents that failed to index, R2 unreachable or only partly configured.

`GET /api/v1/live` is liveness only: 200 whenever the process is serving, without touching the database or the index. Use it (or `HEAD /`) for an uptime monitor. Keep the platform's deploy health check on `/api/v1/health`, so a deploy that can't answer never goes live.

The image ships a `HEALTHCHECK` against `/api/v1/health`, so `docker compose ps` shows the container unhealthy in any failure case. Docker itself does not restart an unhealthy container; `restart: unless-stopped` covers a process that exits.

## Choosing a host

Any host that runs one Docker container with HTTPS works. What decides the choice is where the data lives:

- **A persistent disk** mounted at `/app/backend/data` keeps everything (configuration, uploads, the search index) on the host. Simplest; back the disk up yourself (see "Backup and restore").
- **No disk, with Neon and R2** (see "Database (Neon)" and "File storage (Cloudflare R2)"): the configuration lives in the database and the originals in the bucket. The search index is read back from a copy in the database at each start, before the site opens.
- **No disk and no Neon/R2:** a demo only; every restart brings back the seed portfolio.

| Host | Disk for `/app/backend/data` | Notes |
| --- | --- | --- |
| Your own server (any VPS) | Yes — a folder on the server | Docker Compose, below. Cheapest for always-on; you handle updates, TLS, and backups. |
| Render | Paid plans only | See "Deploying with vibe-deploy" for an automated setup. The free plan sleeps when idle and has no disk. |
| Railway | Yes — attach a volume | A service with a volume runs one replica, and redeploys briefly stop it. |
| Fly.io | Yes — a volume per machine | Run exactly one machine (`fly scale count 1`): a volume belongs to one machine and is not shared. |
| Koyeb, DigitalOcean App Platform, and similar | Depends on the plan | Check for persistent volumes; without one, use Neon and R2. |
| Google Cloud Run | No | Use Neon and R2, and set maximum instances to 1. The container's filesystem lives in memory, so the search index counts against the instance's memory limit. |

Prices, free allowances, and plan limits change often; check each provider's current pages before choosing. None of these has been load-tested with this application; the memory figures in "Choose a build mode first" are what to size for.

### Steps on any container platform

1. Push the repository to a private Git repository.
2. Create a Docker web service from it.
3. Attach a persistent volume mounted at `/app/backend/data`, or set the `DATABASE_URL` and `R2_*` variables instead (see "Choosing a host").
4. Add every environment variable listed above through the platform's secret manager.
5. If you want the key-free build, set the build argument `LOCAL_EMBEDDINGS=true` — and check the platform's image-size limit first.
6. Set the platform's health probe to `GET /api/v1/health`. A deploy without a working embedding source then fails its health check instead of going live unable to answer anything.
7. Set the instance count to 1 and leave autoscaling off (see "What production needs").
8. Set `FORWARDED_ALLOW_IPS` or `CLIENT_IP_HEADER` so the per-visitor limits see the visitor's real address, and check it (see "Behind a reverse proxy").
9. Deploy, assign a custom domain, enable platform HTTPS, and set `ADMIN_COOKIE_SECURE=true`.

The image listens on `$PORT` when the platform sets one, and on 8000 otherwise, so no start-command override is needed. Its built-in health check probes the same port.

### Fly.io

Fly builds the Dockerfile and reads its settings from a `fly.toml` you keep in the repository:

```bash
fly launch --no-deploy          # creates the app and fly.toml; decline any database offers
fly volumes create data --size 1
```

In `fly.toml`:

```toml
[mounts]
  source = "data"
  destination = "/app/backend/data"

[http_service]
  internal_port = 8000
  force_https = true
  auto_stop_machines = "stop"   # or "off" to avoid cold starts
  min_machines_running = 0

  [[http_service.checks]]
    method = "GET"
    path = "/api/v1/health"
    interval = "30s"
    timeout = "5s"
    grace_period = "60s"
```

Set secrets without putting them in your shell history: run `fly secrets import`, paste `NAME=value` lines, and end the input (Ctrl-D; on Windows Ctrl-Z then Enter). Deploy with `fly deploy`, then run `fly scale count 1` so exactly one machine runs. For the self-contained build add `--build-arg LOCAL_EMBEDDINGS=true` to `fly deploy` and give the machine at least 1 GB of memory (`fly scale memory 1024`).

### Google Cloud Run

Cloud Run has no persistent disk, so configure Neon and R2 first. Then deploy from the repository folder:

```bash
gcloud run deploy portfolio --source . --region <region> --port 8000 \
  --max-instances 1 --memory 1Gi --allow-unauthenticated
```

Keep secrets in Secret Manager and attach them with `--set-secrets`, for example `ADMIN_API_KEY=admin-api-key:latest`. Leave minimum instances at 0 to pay only while serving (each cold start reads the search index back from the database), or set it to 1 to keep the site warm.

## Deploying with vibe-deploy

[`vibe.config.ts`](vibe.config.ts) describes a Render setup for vibe-deploy: one Docker service on the **free plan**, one instance, health-checked at `/api/v1/health`. Render builds the image from GitHub, so Docker is not needed on your computer.

The free plan has no persistent disk, and the service sleeps after 15 minutes without visitors (the next visitor waits about a minute while it wakes). Every sleep, restart, or deploy wipes what was added in the console — documents, the search index, edits, the avatar, the question log — and the site comes back as the seed portfolio in `config/` plus the documents in [`content/`](content/README.md), which are re-indexed at every start. To keep console uploads, switch to `plan: "starter"` with `disk: { name: "data", mountPath: "/app/backend/data", sizeGB: 1 }` (about $7.25 a month).

Once per computer:

0. In `vibe.config.ts`, set `projectName` and `github.repository` to yours.
1. Connect GitHub and Render with `vibe-deploy setup --only github,render`.
2. Allow Render to read this repository: Render → Account Settings → Git Providers.
3. Store the three secrets: `vibe-deploy secrets set ADMIN_API_KEY`, then `PROGRESS_SECRET` and `OPENAI_API_KEY`. `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, and `OPENAI_COMPATIBLE_API_KEY` are listed as optional secrets: set them the same way if you use them, or leave them unset. To run on Gemini alone, mark `OPENAI_API_KEY` `optional: true` in `vibe.config.ts` and set `GEMINI_API_KEY`. Non-secret settings such as `AI_PROVIDER` or `OPENAI_COMPATIBLE_BASE_URL` go in the backend `env` block. With Neon and R2, also store `DATABASE_URL` and the four `R2_*` values the same way.

Then, from a clean, committed `main`:

```bash
vibe-deploy deploy --dry-run --advanced   # the plan; changes nothing
vibe-deploy deploy --advanced
```

Things to know:

- **Use the classic command.** The guided menu only recognises Node projects and reports "I couldn't find an app" here; `deploy --advanced` reads `vibe.config.ts` directly.
- **It is the light build.** vibe-deploy cannot pass Docker build arguments, so `LOCAL_EMBEDDINGS` stays `false` and an embedding key (`OPENAI_API_KEY` as configured, or `GEMINI_API_KEY`) is required. Without one the health check returns 503 and the deploy stops before going live. For the key-free build, add a second Dockerfile with `ARG LOCAL_EMBEDDINGS=true`, point `dockerfilePath` at it, and choose a plan with at least 1 GB of memory — it was measured at 430–690 MB, too close to Starter's 512 MB. Add `HF_HOME=/app/backend/data/models` to the backend env so the model is kept on the disk.
- **It deploys the branch you are on**, and offers to commit anything uncommitted first. Deploy from `main`.
- **A disk means a paid plan**, and on Render a service with a disk is briefly unavailable during each deploy.
- **On the free plan the daily AI cap restarts with the service**, since its count is in memory and each wake is a fresh start. The provider's hard spend limit (see "Capping AI spend") is what actually bounds cost there.
- After the first deploy, open `/admin` and work through the pre-launch checklist below — Quick Setup on the empty site replaces the sample questions.

If it stops:

| Message | Cause | Fix |
| --- | --- | --- |
| `git push failed: Host key verification failed` | Git's bundled SSH also checks a GitHub IP address against an old `known_hosts` entry | `git config core.sshCommand "ssh -o CheckHostIP=no"` (plus your `-i` key if you use one). The host key is still checked by name. |
| `… uses {{backend.url}}, which is not known yet` | vibe-deploy sets variables while creating the service, before its address exists | Don't reference `{{backend.url}}` in backend variables. CORS needs nothing: the app reads `RENDER_EXTERNAL_URL`. |
| `Render API error (400): must provide a value` | Render refuses an empty variable on update | Remove the variable from `vibe.config.ts` instead of setting it to `""` |

## Custom domain

The site works at its `onrender.com` address with no extra setup. To use your own domain on Render:

1. **Render:** open the service → **Settings → Custom Domains → Add**, and enter the domain, e.g. `www.example.com` or `example.com`. Check your plan's custom-domain allowance first.
2. **DNS, at your registrar:**
   - Subdomain (`www.example.com`): a `CNAME` record pointing to your service's address, such as `my-portfolio.onrender.com`.
   - Root domain (`example.com`): an `ALIAS`/`ANAME` record pointing to the `onrender.com` address if your DNS provider supports one, otherwise an `A` record to `216.24.57.1`. On Cloudflare, use a `CNAME` set to **DNS only**.
   - Use one as the primary address. Render redirects the other to it, which avoids a redirect loop.
3. **Wait** for Render to show the domain as verified and its certificate as issued. HTTPS is automatic.
4. **Allow the new address:** set `SITE_URL=https://www.example.com` (the address search engines are given), and `CORS_ORIGINS=https://www.example.com` (comma-separate several) in `vibe.config.ts` under `env.backend`, or in Render's environment settings, then redeploy. `ADMIN_COOKIE_SECURE` is already `true`.
5. **Check:** open `https://<domain>/api/v1/health`, and sign in at `https://<domain>/admin`.

On your own server (Docker Compose), point the domain's `A` record at the server, terminate HTTPS in the reverse proxy (see "Behind a reverse proxy"), and set `SITE_URL` and `CORS_ORIGINS` the same way.

## Search engines and AI crawlers

The site is one page that a script fills in, so the server writes what a
crawler needs into that page and serves three small files. All of it comes
from the console and two environment variables; nothing is written by hand.

| What | Where | Built from |
| --- | --- | --- |
| Title, description, Open Graph, `twitter:card` | the page's `<head>` | **Profile**: site name, tagline, headline. The picture is the link-preview image you upload, else your avatar, else your initial |
| Canonical link, `og:url` | the page's `<head>` | `SITE_URL` |
| `lang`, and which half of a line written as `Work \| 工作` is used | `<html>` | `SITE_LANGUAGE` (`en` or `zh`) |
| Structured data (JSON-LD): `WebSite`, and `ProfilePage` with `Person` once the owner has a name | the page's `<head>` | Site name and tagline; owner name, headline and bio; your avatar if you uploaded one; the footer's links as `sameAs` |
| A summary of the public profile | `<noscript>` in the page | Name, headline, bio, tagline, intro, the 30-second intro if shown, public tiers' names and descriptions, starter questions, the footer's links |
| `/robots.txt` | a route | Fixed: every crawler allowed, `/api/` and `/admin` disallowed, and the sitemap's address |
| `/sitemap.xml` | a route | `SITE_URL`; it lists the one page |
| `/llms.txt` | a route | The same public profile as the summary, as Markdown |

**What stays private.** These read the owner's profile, the home page's own
text, tiers whose access is *public*, and footer links that are enabled while
the footer is shown. They never read a document, a challenge or invitation
tier (name, description, questions or starter questions), a disabled tier, an
invitation, or an email address. Knowledge mode changes nothing here.
`backend/tests/test_seo.py` fails if any of those reaches the page, llms.txt,
robots.txt or the sitemap.

**What a crawler without JavaScript gets.** The head, the structured data and
the `<noscript>` summary: who you are and what can be asked, in a few hundred
words at most. It does not get answers, because those exist only when a
visitor asks. Google and Bing run the script and see the page as people do;
ChatGPT's, Claude's and Perplexity's crawlers generally don't. The page has
one address, so that is all there is to index. Write the headline, bio and
tagline as the sentences you want quoted.

**`SITE_URL`.** Set it to the public address with nothing after the domain
(`https://www.example.com`). On Render it may stay unset: the service's
`onrender.com` address is used, until you add a custom domain. On any other
deployed site without it, the canonical link, structured data and sitemap are
left out, `/sitemap.xml` answers 404, and startup logs `SITE_URL is not set`;
a wrong address is never guessed. Locally the address being asked is used.

**AI crawlers.** robots.txt allows all of them, search and training alike. To
refuse training while staying in AI search, add groups for `GPTBot`,
`ClaudeBot`, `Google-Extended`, `Applebot-Extended`, `Meta-ExternalAgent` and
`CCBot` in `robots_txt` (`backend/app/seo.py`). A CDN or firewall in front of
the site can block crawlers whatever robots.txt says.

**llms.txt does little.** Google says it ignores the file, and few crawlers
ask for it. It is here because it costs nothing; the page's own HTML is what
assistants read.

**No `og:image` of your own yet?** The initial's picture is used. Upload a
1200×630 image in Console → Profile for a proper card.

After deploying:

- [ ] Open `/robots.txt`, `/sitemap.xml` and `/llms.txt`, and the page's source: your address, your name, and nothing you keep behind a tier.
- [ ] [Google Search Console](https://search.google.com/search-console): add the site, submit `/sitemap.xml`, inspect the home page, and check that the site is included under the generative AI control.
- [ ] [Bing Webmaster Tools](https://www.bing.com/webmasters): add the site and submit the sitemap. This is the way into Copilot.
- [ ] Try the address in a chat app or [opengraph.xyz](https://www.opengraph.xyz) to see the link preview.

Being listed or cited is the search engines' decision; this makes the site
readable, no more.

## Stored data

Without a database or R2, everything lives on the mounted volume:

- original documents: `/app/backend/data/uploads`
- vector index: `/app/backend/data/chroma`
- portfolio config, progress secret, visitor-question log: `/app/backend/data/portfolio`
- avatar image: `/app/backend/data/profile`

With `DATABASE_URL` the portfolio's data moves to Postgres, and with the
`R2_*` settings the originals and the avatar move to R2 (see those sections).
The vector index is always local.

The image also copies `config/` as a seed portfolio. It is only a fallback for a container booting against an empty mount — once the owner console writes a live configuration to the volume, that file is the source of truth.

Deleting a file from the owner console removes its stored original (on disk or in R2), its indexed vectors, and its record.

### Backup and restore

Back up the entire `backend/data` directory, and keep a copy of `.env` somewhere safe — it holds `ADMIN_API_KEY` and `PROGRESS_SECRET`, and losing the progress secret resets every visitor's progress and invitations. Chroma writes a SQLite database, so stop the container for the few seconds a copy takes rather than copying it mid-write:

```bash
docker compose stop portfolio
tar czf portfolio-data-$(date +%F).tgz backend/data
docker compose start portfolio
```

To restore, stop the container, replace `backend/data` with the archive's contents, and start it again. A safe baseline is a daily encrypted backup kept off the server, plus one restore test before you rely on it.

### Updating

1. Take a backup as above.
2. `git pull`, then `docker compose up -d --build`.
3. Check `GET /api/v1/health`. `degraded` with a re-index message means the update changed how documents are chunked or embedded: open Console → Provider & key and re-index.
4. Ask a question you know the answer to.

### Recovering from a failed update

Check out the commit you were running before, rebuild, and restore the backup taken in step 1. Restoring matters: a newer version may have rewritten the live configuration in a shape the older one does not read. If only the container fails to start, `docker compose logs portfolio` shows why before anything needs restoring.

## Database (Neon)

Optional. Without `DATABASE_URL` everything stays in JSON files under
`backend/data/`, which is right for local use and for a host with a
persistent disk. On a host that wipes its disk (Render's free plan), set it
and the portfolio's own data survives restarts:

| In the database | Not in the database |
| --- | --- |
| Site, owner, footer, settings | Original document files and the avatar (R2 when set, else `uploads/` and `profile/`) |
| Access tiers and their questions | The search index in use (`chroma/`, always local) |
| Invitations (code hashes only) | The embedding-model marker |
| Document metadata: name, tier, reservation, order, status | |
| Visitor progress and the visitor-question log | |
| AI provider and model choices (never the key) | |
| A copy of each upload's search index (its text chunks and vectors) | |

So the database alone does **not** make uploads survive a free-plan restart:
without R2 the files are lost. Content in `content/` is re-indexed at every
start, so it is unaffected. With R2 too, everything survives, and the index
is read back from its copy at start (see "File storage (Cloudflare R2)" and "The search index
(ChromaDB)" below).

### Setting it up

1. In the Neon console, create a project in the region closest to your Render
   service. Neon's free plan is enough.
2. Create a **branch for testing** (for example `test`) and use it first.
3. Copy the branch's **pooled** connection string (the host contains
   `-pooler`). Put it in your local `.env` as `DATABASE_URL`. Never commit it.
4. Start the site. Pending migrations run at startup; `GET /api/v1/health`
   shows `"storage": "database"`.
5. Only once the test branch works, set the production branch's pooled string
   as `DATABASE_URL` in Render → Environment.

Commands (run from `backend/`, they read `.env`):

```bash
python -m app.db status            # migrations applied, rows per table
python -m app.db migrate           # apply pending migrations (startup does this too)
python -m app.db import --from ../backend/data            # dry run: what would move
python -m app.db import --from ../backend/data --apply    # copy JSON files into an EMPTY database
python -m app.db export --to ../backup-2026-12-03         # database -> JSON files in a new folder
```

### Moving existing data in, safely

- `import` only fills an **empty** database. If the database has any
  portfolio data it stops and changes nothing; it can never overwrite
  production.
- It is a dry run unless you add `--apply`, and it lists anything it leaves
  out and why (for example a document reserved for an invitation that no
  longer exists, which is left out so it stays closed).
- With `--apply` it first copies the source files to
  `import-backup-<timestamp>/` next to them, then writes everything in one
  transaction: any error leaves the database as it was.
- It never reads or changes anything else, and never imports an API key.
- **Rollback:** the JSON files are untouched, so unsetting `DATABASE_URL`
  goes straight back to them. Changes made since are in the database; take
  them with `export`. On Neon you can also branch before importing and
  restore that branch.

Migrations live in `backend/app/db/migrations/`, numbered, and run once each
in their own transaction. They may only add tables, columns and indexes: a
migration containing `DROP`, `TRUNCATE`, `DELETE FROM` or an `UPDATE` is
refused. Two instances starting together take a Postgres advisory lock, so a
migration never runs twice.

### Connections

Neon suspends an idle database and wakes it on the next connection (about a
second). The app keeps a small pool (`DATABASE_POOL_SIZE`, default 4) through
Neon's pooler, checks a connection before using it, and waits up to
`DATABASE_TIMEOUT` seconds (default 10). If the database can't be reached the
site still starts; requests that need it get a 503 with a plain message, and
the health check says why.

### The API keys

With a database the console stores no key at all: every key comes from the
environment (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`,
`OPENAI_COMPATIBLE_API_KEY`), which Render keeps encrypted. The console says
so instead of offering a key field; the database keeps only the provider
choices and model names. Without a database the old behaviour stands for
OpenAI: a key entered in the console is kept in plain text in
`backend/data/portfolio/ai.json`. Other providers' keys are environment-only
either way.

## File storage (Cloudflare R2)

Optional. Without the `R2_*` settings, uploaded documents and the avatar are
kept in `UPLOAD_DIR` and `PROFILE_DIR`. With them, they go to a **private**
R2 bucket and survive a free-plan restart:

| In R2 | Still local |
| --- | --- |
| Uploaded originals (`documents/<id>.<ext>`) | The search index (`chroma/`) |
| The avatar (`profile/avatar.<ext>`) | Copies of `content/` files (they come from git) |

The bucket is never public and nothing links to it. The server reads objects
with its own key: the owner downloads originals through the console (signed
in), and the avatar is served by the site. Each document's record (status,
size, SHA-256, type) is in the database when `DATABASE_URL` is set.

R2 does not keep the **search index**; its copy is in the database, and it can
always be rebuilt from the originals. See "The search index (ChromaDB): limits and recovery" below.

### Setting it up

1. Cloudflare dashboard → R2 → create a bucket (for example
   `portfolio-test`). Leave **public access off**; don't add a custom domain.
2. R2 → Manage API tokens → create a token with **Object Read & Write**,
   limited to that bucket. Copy the access key id and secret once. (A token
   with only *Object Read* passes the health check, since it can list, but
   every upload fails with `AccessDenied`.)
3. In your local `.env` (never committed):
   `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`,
   `R2_BUCKET_NAME`. `R2_ENDPOINT_URL` is optional; it defaults to
   `https://<account id>.r2.cloudflarestorage.com` (set it for the EU
   jurisdiction endpoint).
4. Start the site. `GET /api/v1/health` shows `"files": "r2"`; upload a test
   document, download it from the console, delete it.
5. Only once the test bucket works, create the production bucket and token,
   and set the same five values in Render → Environment.

If only some `R2_*` values are set the site keeps files on the local disk,
logs a warning at startup, and the health check says so.

To copy files already on a disk into the bucket (run from `backend/`):

```bash
python -m app.services.files copy-to-r2 --from ../backend/data           # dry run
python -m app.services.files copy-to-r2 --from ../backend/data --apply   # copy
```

It copies the uploads listed in `uploads/registry.json` and the avatar,
skips content-folder files, never overwrites an object that already exists,
and never changes the local files.

### Uploads

Each upload is checked before anything is stored: the type must be PDF,
DOCX, TXT or MD, the size at most `UPLOAD_MAX_BYTES` (10 MB; enforced while
receiving), and the content must match the type (a PDF starts `%PDF-`, a
DOCX is a Word zip that doesn't expand absurdly, text has no NUL bytes). The
stored name is made by the server (`<id>.<ext>`); the uploaded file name is
display text only, so it can't reach a path or an object key.

Then the document moves through `pending` → `uploading` (stored) →
`processing` (text extracted, embedded, summarized) → `ready`, or `failed`
with a reason. Only `ready` documents are ever searchable or counted for
visitors. A failed document keeps its stored file: Console → Documents →
Retry indexes it again. An upload interrupted by a restart is marked failed
at the next start. Delete removes the stored file first, then its vectors and
record; if storage can't delete the file, nothing is removed and the console
says so.

## The search index (ChromaDB): limits and recovery

The search index is an embedded ChromaDB: a few files under `CHROMA_DIR`,
read and written by the one app process. It is not a server, it can't be
shared between instances, and it lives on the local disk. On a host that
wipes the disk (Render's free plan wipes it on every restart, redeploy, and
wake from sleep) the index is gone, so it is treated as a cache that can
always be rebuilt from what does survive:

| Kept by | What |
| --- | --- |
| Neon (`DATABASE_URL`) | Every document's record: name, tier, reservation, status, size, SHA-256 |
| R2 (`R2_*`) | The uploaded originals and the avatar |
| git (`content/`) | Content-folder documents |
| Neon, as a copy (`search_index`) | Each upload's text chunks and vectors: about 9 KB a chunk with OpenAI embeddings |

**At startup** the copy is read back before the port opens, so the first
visitor gets complete answers and nothing is embedded again. The content
folder is then re-indexed. A *ready* upload that still has no vectors is
re-embedded from its original in R2, in the background, and its copy saved.
That happens once after upgrading to this version, and whenever a copy can't
be used: the embedding model, chunk settings or chunking code changed, or
saving it failed. Until it finishes, answers
come only from what is already rebuilt, and `/api/v1/health` reports
`degraded` with "Rebuilding the search index … N of M documents done."
`REBUILD_INDEX_ON_START=false` turns this off.

- An original that is missing from storage marks its document `failed`
  ("upload it again"); it never silently drops out of answers.
- If R2 can't be reached, documents stay `ready`, health says they are
  missing from the index, and the next start or the console button retries.
- It never rebuilds into an index made with a different embedding model; that
  needs the full re-index (Console → Provider & key).

**On demand:** Console → Documents shows "N documents are missing from the
search index" with a **Rebuild the index** button (`GET /api/v1/admin/index`,
`POST /api/v1/admin/index/rebuild`).

**Costs and limits.** A start that finds its copies embeds nothing. A rebuild
costs an embedding call per document with an API, or CPU time with the local
model. Searching always happens in Chroma, so pgvector isn't needed. One
instance only; neither the index nor its copy is a backup (the originals in
R2 are).

### Keeping a free instance awake

The copy makes a start complete, not instant: a sleeping free Render service
still needs about a minute to wake. A free scheduler (cron-job.org, for
example) that requests `/api/v1/live` every 10 minutes keeps it awake during
the hours you choose. That address touches neither the database nor the AI.
Every hour awake counts towards the free 750 hours a month, which all free
services in the workspace share; weekdays 9 to 5 use about 180. Render may
still restart a free service at any time.

## What is stored, and who sees it

### On the server (the volume)

| Data | Where | Who can read it | How to remove it |
| --- | --- | --- | --- |
| Your uploaded documents (originals) | `backend/data/uploads`, or the private R2 bucket | Only you, through the console (Download). Visitors never download originals. | Delete in Console → Documents |
| Searchable chunks of those documents | `backend/data/chroma`, and a copy in the database when one is set | Visitors see excerpts **from the tiers they can open** (public and optional ones in knowledge mode), quoted or cited in answers | Removed with the document; Console → re-index rebuilds it |
| Site, owner profile, tiers, questions, contacts | `backend/data/portfolio/portfolio.json`, or the database | The public parts render on the site; expected answers stay server-side | Edit in the console |
| Invitations | `backend/data/portfolio/invitations.json`, or the database. Only a hash of each code. | Only you; a code is shown once when made | Console → Invitations |
| Visitor progress (random id, tiers opened, counts) | `backend/data/portfolio/visitors.json`, or the database | Only you (Console → Visitor progress) | Delete the file or the rows |
| Visitor-question log | `backend/data/portfolio/visitor_questions.jsonl`, or the database | Only you (Console → Visitor questions) | Delete one question, one visitor's, or all of them there, or set `LOG_VISITOR_QUESTIONS=false` |
| OpenAI key set in the console | `backend/data/portfolio/ai.json` (plain text on the volume). Never stored with a database: it comes from `OPENAI_API_KEY`. Other providers' keys are never stored; they come from the environment. | Never returned by any endpoint — the console shows only a masked hint | Console → Provider & key → remove |
| Avatar | `backend/data/profile`, or the private R2 bucket (served by the site) | Public | Console → Profile |

A document is readable by whoever can open its tier: everyone for a public tier, anyone who answers an optional tier's questions (answers can be guessed or shared), and invitation holders for an invitation tier. An optional tier with no questions stays closed. Don't upload anything you would not want the people who can open its tier to read.

### The visitor-question log

It records the question text, a timestamp, the outcome (answered, unknown, or locked), the documents cited, and a salted hash of a random id the visitor's browser generated. It does not store IP addresses, user agents, names, or answer text. It is trimmed to the most recent 5,000 entries and readable only by the signed-in owner. The page tells visitors, under the chat box, that questions are saved.

### The daily AI count

To limit AI answers per visitor, the server counts them under a hash of the network address, and one of the visitor id, each salted with the server's secret and the date. Neither is stored itself, a count can't be linked to the next day's, and earlier days are deleted.

### In the visitor's browser

The conversation, theme, unlock progress (a signed token), and the random visitor id live in the visitor's own `localStorage`. The server keeps no transcript. Each question does carry the last few turns of the conversation to the server so follow-ups make sense; they are used for that answer and not stored.

### Sent to third parties

- **With an API key configured:** every question, the last few turns, and the document excerpts that match it are sent to the answering provider (OpenAI, Anthropic, Google, or the OpenAI-compatible server you configured) to write the answer, and each question and every document chunk go to the embedding provider, which may be a different company. Quick Setup sends the resume or text you import to the answering provider as well. The page tells visitors that answers are written by an AI model.
- **Self-contained build without a key:** visitor data never leaves the host. The only outbound traffic is the first-start model download.
- **Quick Setup from a GitHub username** calls the public GitHub API from the server.

If your jurisdiction requires a privacy notice, the visitor-question log and (in provider mode) the provider are the two things to disclose.

## Post-deploy verification

Run these against the live domain before sharing the link. The first four are security invariants — treat a failure as a blocker.

- [ ] Ask a question whose only answer lives in a locked level. The response acknowledges deeper material exists without revealing it, and no locked document appears as a citation.
- [ ] Tamper with the progress token in browser storage and reload. Signature validation fails and only public tiers are open.
- [ ] Request the visitor-question endpoint without signing in. It is rejected.
- [ ] Confirm the assistant only ever renders contacts you configured and links written in your documents — it cannot invent a URL.
- [ ] Ask a factual question and confirm the answer carries citations to real documents.
- [ ] Ask a follow-up using a pronoun ("why did you use it there?") and confirm it resolves against the previous turn.
- [ ] Ask something the portfolio genuinely does not cover and confirm it declines rather than inventing an answer.
- [ ] Complete a challenge and confirm the level unlocks and deeper retrieval works without a page refresh.
- [ ] Refresh the page and confirm the conversation is still there.
- [ ] Open the owner console and confirm the questions you just asked appear with the right answered/unanswered state.
- [ ] Check the chat at 375px and 768px widths.

## Pre-launch checklist

- [ ] HTTPS works at the final domain.
- [ ] `ADMIN_COOKIE_SECURE=true`, and a unique long `ADMIN_API_KEY` and `PROGRESS_SECRET` are set.
- [ ] `CORS_ORIGINS` is the real domain, not a localhost default. On Render it can stay unset: the app then allows the service's own address from `RENDER_EXTERNAL_URL`. Set it for a custom domain.
- [ ] `SITE_URL` is the final domain (on Render without a custom domain it can stay unset), and the startup log has no `SITE_URL` warning. See "Search engines and AI crawlers".
- [ ] A persistent volume exists and survives a test redeploy.
- [ ] Provider credentials and a hard spend limit are configured (see "Capping AI spend"), and `AI_DAILY_LIMIT` suits your budget — or the self-contained build is intentionally selected.
- [ ] The owner can sign in, upload a document and avatar, refresh, and still see them.
- [ ] **Console → Profile** has your site name and owner profile. View the page source and confirm `<title>` and `og:title` show your site name, not "My Portfolio".
- [ ] Ask for your phone number and address, in every language you expect. An old CV header is enough to give them out.
- [ ] **Console → Footer** contacts are yours and enabled — the seed ships them disabled as `example.com` templates.
- [ ] **Console → Levels & questions** holds no sample questions. The seed levels ask about a fictional owner ("which two fields does their education combine?"); a real visitor cannot answer those truthfully. Quick Setup on an empty install replaces them; if you uploaded documents first, rewrite or delete them by hand.
- [ ] Every level you mean to gate has questions in the level it unlocks from. Console → Overview shows "open — … has no questions yet" for any that doesn't.
- [ ] `GET /api/v1/health` returns `"status": "ok"`.
- [ ] One instance is running, and a made-up `X-Forwarded-For` doesn't get around the rate limit (see "Behind a reverse proxy").
- [ ] **Console → Provider & key** shows no "Last problem" notice after a few test questions.
- [ ] A guest can chat but is redirected away from `/admin`.
- [ ] Backups are configured and a restore has been tested.
- [ ] Logs and container health are monitored.
