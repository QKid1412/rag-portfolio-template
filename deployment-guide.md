# Deployment Guide

## What production needs

The application is a single Docker service containing FastAPI and the static frontend. It needs a persistent writable mount at `/app/backend/data`; without it, every redeploy loses indexed documents, Chroma vectors, the live portfolio configuration, the visitor-question log, and the public avatar.

For a first deployment, use a Docker-capable host with a persistent volume and HTTPS. A managed container platform works if it supports persistent disks. Platforms with an ephemeral filesystem (no attachable disk, such as Render's free plan) work only as a demo: everything the owner configures disappears on the next restart, and only the seed portfolio in `config/` comes back.

**Run exactly one instance, with one Uvicorn worker.** This is a single-owner, single-process application: Chroma runs embedded against files on the volume, the document registry and live configuration are JSON files rewritten in place, and rate limits are counted in memory. Two replicas — or `--workers 2` — sharing one volume can corrupt the index and will each enforce their own rate limits. Scaling out would mean replacing those with a managed vector database, a relational database, and a shared rate-limit store; nothing in this repository does that today.

## Choose a build mode first

This is the one decision to make before anything else, because it determines both image size and whether you need an API key.

| | Light build (default) | Self-contained build |
| --- | --- | --- |
| Build arg | `LOCAL_EMBEDDINGS=false` | `LOCAL_EMBEDDINGS=true` |
| Image size (download / on disk) | ~270 MB / ~900 MB | ~630 MB / ~2.2 GB (bundles CPU-only PyTorch) |
| Memory in use | ~110 MB | ~430–690 MB once the model is loaded |
| LLM API key | Required — without one nothing can be indexed and `/api/v1/health` returns 503 | Not required |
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

## Required production configuration

Create a production `.env` outside source control:

```env
# Owner access
ADMIN_API_KEY=use-a-long-random-secret
ADMIN_COOKIE_SECURE=true

# Provider — omit the key entirely for the self-contained build
OPENAI_API_KEY=your-real-key
OPENAI_MODEL=gpt-4o-mini
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
USE_LOCAL_EMBEDDINGS=false

# Signs guest progress tokens. Generate a distinct value; changing it later
# resets every visitor's unlocked levels.
PROGRESS_SECRET=another-long-random-secret

# Transport
CORS_ORIGINS=https://chat.example.com
RATE_LIMIT_PER_MINUTE=30
# Paid AI calls visitors can trigger per day, site-wide (see "Capping AI spend")
AI_DAILY_LIMIT=300
# Trust the reverse proxy's X-Forwarded-For (see "Behind a reverse proxy")
FORWARDED_ALLOW_IPS=*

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

With an API key, each visitor question makes one embedding call (a fraction of a cent per thousand) and, when there is evidence to answer from, one answer call — about $0.0005 with `gpt-4o-mini`, up to ~$0.002 with a long conversation. Grading an open challenge answer is one more call. The per-visitor rate limit does not bound the total: many visitors, or one script on many addresses, can still add up.

Two limits, one in the app and one at the provider:

1. **`AI_DAILY_LIMIT`** (default 300) caps the answer and grading calls visitors can trigger per UTC day, across the whole site. Past it, visitors are answered by the local processor until midnight — the site keeps working, answers quote the documents instead of being written by a model, and Console → Provider & key shows "daily AI limit" as the last problem. The count is in memory, so a restart starts the day again; owner actions (upload summaries, Quick Setup) are not counted.
2. **A hard spend limit at the provider** is the guarantee. On OpenAI: create a project for this site and make the key there; under the project's **Limits**, set a monthly budget and turn on **Enforce a hard limit** — requests past it are refused rather than billed. Also turn off auto-recharge (or give it a monthly recharge limit) in Billing, and optionally allow only `gpt-4o-mini` and `text-embedding-3-small` in the project. When the hard limit is reached, answers fall back to quoting and searching fails until the next month, so set the budget above what the daily cap can spend (300 × ~$0.002 × 31 ≈ $19 worst case; typical use is far lower).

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

Visitor rate limits (`RATE_LIMIT_PER_MINUTE`, and the admin sign-in limit of 10 attempts a minute) are counted per client address. Behind a proxy the container sees the proxy's address, not the visitor's, unless Uvicorn is told to trust the proxy's `X-Forwarded-For` header — and by default it trusts only `127.0.0.1`. Inside Docker the proxy never arrives from `127.0.0.1`, so without this setting **every visitor shares one limit**: a handful of people chatting at once starts receiving "too many questions".

The safe arrangement on a single server:

1. Publish the container port on the loopback interface only, so nothing but the proxy can reach it. In `docker-compose.yml`, change `"8000:8000"` to `"127.0.0.1:8000:8000"`.
2. Set `FORWARDED_ALLOW_IPS=*` in `.env`. With the port unreachable from outside, the only client that can set the header is your proxy.

If port 8000 must stay publicly reachable, set `FORWARDED_ALLOW_IPS` to the proxy's exact address instead — `*` would let anyone forge their address and sidestep the limits.

### Health checks

`GET /api/v1/health` reports readiness, not just liveness:

| Status | HTTP | Meaning |
| --- | --- | --- |
| `ok` | 200 | Questions can be answered. |
| `degraded` | 200 | Serving, but the owner has something to fix — e.g. documents were indexed with a different embedding model and need re-indexing (Console → Provider & key). `problems` says what. |
| `unavailable` | 503 | No question can be answered — no embedding model is available (light build without a key), or the vector store cannot be read. |

The image ships a `HEALTHCHECK` against it, so `docker compose ps` shows the container unhealthy in either failure case. Docker itself does not restart an unhealthy container; `restart: unless-stopped` covers a process that exits. For an external uptime monitor that only needs "is the site up", probe `HEAD /` instead.

## Railway or Render-style platform

1. Push the repository to a private Git repository.
2. Create a Docker web service from it.
3. Attach a persistent volume mounted at `/app/backend/data`.
4. Add every environment variable listed above through the platform's secret manager.
5. If you want the key-free build, set the build argument `LOCAL_EMBEDDINGS=true` — and check the platform's image-size limit first.
6. Set the platform's health probe to `GET /api/v1/health`. A deploy without a working embedding source then fails its health check instead of going live unable to answer anything.
7. Set the instance count to 1 and leave autoscaling off (see "What production needs").
8. Set `FORWARDED_ALLOW_IPS` as the platform documents for its load balancer — usually `*`, because the container is only reachable through it.
9. Deploy, assign a custom domain, enable platform HTTPS, and set `ADMIN_COOKIE_SECURE=true`.

The image listens on `$PORT` when the platform sets one, and on 8000 otherwise, so no start-command override is needed. Its built-in health check probes the same port.

## Deploying with vibe-deploy

[`vibe.config.ts`](vibe.config.ts) describes a Render setup for vibe-deploy: one Docker service on the **free plan**, one instance, health-checked at `/api/v1/health`. Render builds the image from GitHub, so Docker is not needed on your computer.

The free plan has no persistent disk, and the service sleeps after 15 minutes without visitors (the next visitor waits about a minute while it wakes). Every sleep, restart, or deploy wipes what was added in the console — documents, the search index, edits, the avatar, the question log — and the site comes back as the seed portfolio in `config/` plus the documents in [`content/`](content/README.md), which are re-indexed at every start. To keep console uploads, switch to `plan: "starter"` with `disk: { name: "data", mountPath: "/app/backend/data", sizeGB: 1 }` (about $7.25 a month).

Once per computer:

0. In `vibe.config.ts`, set `projectName` and `github.repository` to yours.
1. Connect GitHub and Render with `vibe-deploy setup --only github,render`.
2. Allow Render to read this repository: Render → Account Settings → Git Providers.
3. Store the three secrets: `vibe-deploy secrets set ADMIN_API_KEY`, then `PROGRESS_SECRET` and `OPENAI_API_KEY`.

Then, from a clean, committed `main`:

```bash
vibe-deploy deploy --dry-run --advanced   # the plan; changes nothing
vibe-deploy deploy --advanced
```

Things to know:

- **Use the classic command.** The guided menu only recognises Node projects and reports "I couldn't find an app" here; `deploy --advanced` reads `vibe.config.ts` directly.
- **It is the light build.** vibe-deploy cannot pass Docker build arguments, so `LOCAL_EMBEDDINGS` stays `false` and `OPENAI_API_KEY` is required. Without it the health check returns 503 and the deploy stops before going live. For the key-free build, add a second Dockerfile with `ARG LOCAL_EMBEDDINGS=true`, point `dockerfilePath` at it, and choose a plan with at least 1 GB of memory — it was measured at 430–690 MB, too close to Starter's 512 MB. Add `HF_HOME=/app/backend/data/models` to the backend env so the model is kept on the disk.
- **It deploys the branch you are on**, and offers to commit anything uncommitted first. Deploy from `main`.
- **A disk means a paid plan**, and on Render a service with a disk is briefly unavailable during each deploy.
- **On the free plan the daily AI cap restarts with the service**, since its count is in memory and each wake is a fresh start. The OpenAI project's hard spend limit (see "Capping AI spend") is what actually bounds cost there.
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
4. **Allow the new address:** set `CORS_ORIGINS=https://www.example.com` (comma-separate several) in `vibe.config.ts` under `env.backend`, or in Render's environment settings, then redeploy. `ADMIN_COOKIE_SECURE` is already `true`.
5. **Check:** open `https://<domain>/api/v1/health`, and sign in at `https://<domain>/admin`.

On your own server (Docker Compose), point the domain's `A` record at the server, terminate HTTPS in the reverse proxy (see "Behind a reverse proxy"), and set `CORS_ORIGINS` the same way.

## Stored data

Everything lives on the mounted volume:

- original documents: `/app/backend/data/uploads`
- vector index: `/app/backend/data/chroma`
- portfolio config, progress secret, visitor-question log: `/app/backend/data/portfolio`
- avatar image: `/app/backend/data/profile`

The image also copies `config/` as a seed portfolio. It is only a fallback for a container booting against an empty mount — once the owner console writes a live configuration to the volume, that file is the source of truth.

Deleting a file from the owner console removes both its stored original and its indexed vectors.

### Backup and restore

Back up the entire `backend/data` directory, and keep a copy of `.env` somewhere safe — it holds `ADMIN_API_KEY` and `PROGRESS_SECRET`, and losing the progress secret resets every visitor's unlocked levels. Chroma writes a SQLite database, so stop the container for the few seconds a copy takes rather than copying it mid-write:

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

## What is stored, and who sees it

### On the server (the volume)

| Data | Where | Who can read it | How to remove it |
| --- | --- | --- | --- |
| Your uploaded documents (originals) | `backend/data/uploads` | Only you, through the console. Visitors never download originals. | Delete in Console → Documents |
| Searchable chunks of those documents | `backend/data/chroma` | Visitors see excerpts **from the levels they have unlocked** (all of them in knowledge mode), quoted or cited in answers | Removed with the document; Console → re-index rebuilds it |
| Site, owner profile, levels, questions, contacts | `backend/data/portfolio/portfolio.json` | The public parts render on the site; expected challenge answers stay server-side | Edit in the console |
| Visitor-question log | `backend/data/portfolio/visitor_questions.jsonl` | Only you (Console → Visitor questions) | Clear it there, or set `LOG_VISITOR_QUESTIONS=false` |
| API key set in the console | `backend/data/portfolio/ai.json` (plain text on the volume) | Never returned by any endpoint — the console shows only a masked hint | Console → Provider & key → remove |
| Avatar | `backend/data/profile` | Public | Console → Profile & theme |

Anything you upload is meant to be reachable by visitors eventually. Levels decide *when*, not *whether*: a level with no questions, or whose unlock rule points at a level with no questions, is open to everyone. Don't upload anything you would not want a visitor to read.

### The visitor-question log

It records the question text, a timestamp, the outcome (answered, unknown, or locked), the documents cited, and a salted hash of a random id the visitor's browser generated. It does not store IP addresses, user agents, names, or answer text. It is trimmed to the most recent 5,000 entries and readable only by the signed-in owner. The page tells visitors, under the chat box, that questions are saved.

### In the visitor's browser

The conversation, theme, unlock progress (a signed token), and the random visitor id live in the visitor's own `localStorage`. The server keeps no transcript. Each question does carry the last few turns of the conversation to the server so follow-ups make sense; they are used for that answer and not stored.

### Sent to third parties

- **With an API key configured:** every question, the last few turns, and the document excerpts that match it are sent to the provider (OpenAI) to write the answer. Quick Setup sends the resume or text you import to it as well. The page tells visitors that answers are written by an AI model.
- **Self-contained build without a key:** visitor data never leaves the host. The only outbound traffic is the first-start model download.
- **Quick Setup from a GitHub username** calls the public GitHub API from the server.

If your jurisdiction requires a privacy notice, the visitor-question log and (in provider mode) the provider are the two things to disclose.

## Post-deploy verification

Run these against the live domain before sharing the link. The first four are security invariants — treat a failure as a blocker.

- [ ] Ask a question whose only answer lives in a locked level. The response acknowledges deeper material exists without revealing it, and no locked document appears as a citation.
- [ ] Tamper with the progress token in browser storage and reload. Signature validation fails and no levels are unlocked.
- [ ] Request the visitor-question endpoint without signing in. It is rejected.
- [ ] Confirm the assistant only ever renders contact and external links you configured — it cannot invent a URL.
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
- [ ] A persistent volume exists and survives a test redeploy.
- [ ] Provider credentials and a hard spend limit are configured (see "Capping AI spend"), and `AI_DAILY_LIMIT` suits your budget — or the self-contained build is intentionally selected.
- [ ] The owner can sign in, upload a document and avatar, refresh, and still see them.
- [ ] **Console → Profile & theme** has your site name and owner profile. View the page source and confirm `<title>` and `og:title` show your site name, not "My Portfolio".
- [ ] **Console → Footer** contacts are yours and enabled — the seed ships them disabled as `example.com` templates.
- [ ] **Console → Levels & questions** holds no sample questions. The seed levels ask about a fictional owner ("which two fields does their education combine?"); a real visitor cannot answer those truthfully. Quick Setup on an empty install replaces them; if you uploaded documents first, rewrite or delete them by hand.
- [ ] Every level you mean to gate has questions in the level it unlocks from. Console → Overview shows "open — … has no questions yet" for any that doesn't.
- [ ] `GET /api/v1/health` returns `"status": "ok"`.
- [ ] One instance is running, and `FORWARDED_ALLOW_IPS` is set for your proxy.
- [ ] **Console → Provider & key** shows no "Last problem" notice after a few test questions.
- [ ] A guest can chat but is redirected away from `/admin`.
- [ ] Backups are configured and a restore has been tested.
- [ ] Logs and container health are monitored.
