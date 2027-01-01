# Every way in, and what limits it

What a visitor or a script can send to this site, and what stops it from being
abused. A new endpoint gets a row here. Two tests in
`backend/tests/test_request_guard.py` find every endpoint by themselves and
fail when one is neither on the public list nor behind sign-in.

## For every request

`backend/app/request_guard.py` runs before the app reads anything:

| Check | Limit |
|---|---|
| Requests from one address | 300 a minute, except `/static` files and `/api/v1/live` |
| A change sent from another website's page | Refused (403), signed in or not; `CORS_ORIGINS` are allowed |
| A change to anything not public | Sign-in is checked before the body is received |
| Body size | Counted while it arrives, whatever the request claims (413) |
| Wrong admin keys from one address | 10 a minute and 60 a day, the form and the `X-API-Key` header together |
| Response headers | nosniff, no framing by other sites, Referrer-Policy, Permissions-Policy, HSTS on https; pages also get a Content-Security-Policy that runs only our own scripts |

"One address" is `services/client_ip.py`: an IPv6 visitor counts as their /64
network.

## Entrances

| Entrance | Who | Body | Shape | Own limit per address | Costs per call | Keeps |
|---|---|---|---|---|---|---|
| `POST /query` | anyone | 512 KB | question 2,000 characters, 12 earlier messages of 4,000 | `RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_PER_DAY` | an embedding, one AI answer of at most 4,000 tokens; 45 s | the question; the newest 5,000 |
| `POST /challenges/attempt` | anyone | 512 KB | answer 2,000 characters | 20 a minute, 300 a day; wrong answers per tier, visitor and day (3 unless the owner changes it) | perhaps one AI grading | the day's count of wrong answers |
| `POST /challenges/hint` | anyone | 512 KB | two ids | 30 a minute | none | nothing |
| `POST /invitations/redeem` | anyone | 512 KB | code | 10 a minute, 100 a day | a lookup | a use count |
| `POST /questions/{id}/want` | anyone | 512 KB | id | 20 a minute, 200 a day | a write | a flag on that question |
| `POST /admin/session` | anyone | 512 KB | key | 10 a minute, 100 a day, and the wrong-key limit | none | nothing (signed cookie, 12 hours) |
| `GET /portfolio/state`, `/health`, `/skins`, `/profile/avatar`, `/profile/share`, pages, `/robots.txt`, `/sitemap.xml`, `/llms.txt` | anyone | none | token 4,096 characters | the general limit | a few reads | nothing |
| `POST /documents/upload` | owner | `UPLOAD_MAX_BYTES` + 256 KB | type and content checked; DOCX unpacks to at most 100 MB | 10 a minute | embeddings | the document, until deleted |
| `POST /profile/avatar`, `/profile/share` | owner | `AVATAR_MAX_BYTES` + 256 KB | image checked | 10 a minute | none | one image |
| `POST /setup/import` | owner | 21 MB | 10 MB a file; a LinkedIn export unpacks to at most 20 MB | the general limit | AI drafts | nothing |
| `POST /admin/reindex`, `/admin/index/rebuild` | owner | 4 MB | none | 3 a minute | embeds every document | the index |
| Every other write | owner | 4 MB | list and text lengths in the models | the general limit | a write | the settings |

AI spending has its own limits on top: per visitor per day and for the whole
site per day (both in Console → Answers & mode; the site's can't go past
`AI_DAILY_LIMIT` on the server), and the hard limit you set at the provider.
See "Capping AI spend" in the [deployment guide](../deployment-guide.md).

## Known, and left as they are

- Limits per minute and per day are counted in memory and start again when the
  server does. The two AI counts are kept in the database when there is one.
- Many addresses at once (a botnet) can still exhaust a small server. That
  takes a service in front of the site, not code in it.
- Signing out clears the cookie in that browser. A copied cookie works until
  its 12 hours are over; changing `ADMIN_API_KEY` ends every session.
- `/health` shows anyone the number of documents and which AI answers.
- The container runs as root, because the data folder on an existing server
  belongs to root.

## Checking again

```bash
python docs/playbooks/security-check/probe.py --help
```

Run it against a local copy; see
[the playbook](playbooks/security-check/README.md).
