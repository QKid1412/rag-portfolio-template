# Playbook: limits for a public AI chat

How to stop strangers from running up the AI bill, or guessing the admin
password, on a public site that answers with a paid model. It is written to
stand on its own, so it can be copied to another project or turned into a
skill. What is specific to this repository is in the last section.

- `README.md`: what to check, the rules, the code that matters, the tests.
- [`check_limits.py`](check_limits.py): tests a running site for the most
  common hole. Python standard library only.

## When it applies

The site is public, visitors have no account, and a request can cost money (a
model call) or be worth guessing (a sign-in). Accounts make this easier:
count per account, and keep the address limits for sign-up and sign-in.

## 1. Assess first

| Question | Why | How to find out |
| --- | --- | --- |
| Whose address does the limiter count? | The usual hole. A visitor can send `X-Forwarded-For`, and many proxies add to it instead of replacing it, so its first entry may be made up | `check_limits.py` against the live site, not a local copy: the proxy is what matters |
| Which endpoints share that limiter? | One hole opens them all. Sign-in is the serious one: no limit means unlimited guesses | Search the code for the limiter |
| What can one visitor spend in a day? | A per-minute limit is not a budget: 20 a minute is 28,800 a day | Per-minute limit × 1,440 |
| What can everyone together spend? | Many visitors, or one with many addresses | Is there a site-wide daily cap? |
| Which other endpoints call the model? | Grading, summaries and suggestions spend from the same budget | Search for every model call |
| How big can one request be? | Long questions and histories cost more | Length limits on every field |
| Where are counts kept? | In memory they restart with the server; free hosts restart after minutes of quiet | Restart it and ask again |
| What happens when the budget is gone? | An error page is worse than a plainer answer | Set the limit to 1 and try |
| Is there a spend limit at the provider? | The only one a bug in your code can't get past | The provider's billing page |

## 2. Rules

**Know who is asking**

1. Take the address from a header the visitor can't set, named explicitly for
   the host. Otherwise trust `X-Forwarded-For` only from your proxy's own
   address, never from everyone (`*`), unless the proxy replaces the header.
2. Use one function for the address everywhere, sign-in included.
3. Count an IPv6 visitor by their /64 network. One customer usually has a
   whole /64 to pick addresses from.
4. Never trust an id the browser made up. Sign ids on the server.
5. Count by address **and** by signed id, and require both to have some left.
   Clearing the browser changes the id; changing networks changes the address.

**Count correctly**

6. Check and add in one step. Reading the count and writing it later lets
   simultaneous requests all take the last answer.
7. Check the visitor's share before spending from the site-wide cap. The other
   way round, a blocked visitor keeps using up everyone else's.
8. Spend right before the model call, so greetings and refusals cost nothing.
9. Keep counts where a restart doesn't clear them. If that store fails, count
   in memory: neither break the answer nor drop the limit.
10. Only the signed-in owner is exempt, checked on the server. A `preview`
    flag in the request proves nothing.

**Treat visitors well**

11. Past the limit, answer without AI if the site can, and say why, in the
    visitor's language.
12. Say "in about 5 hours", not "tomorrow": a UTC day ends in the afternoon in
    much of the world.
13. Store no addresses. Count under a hash salted with a server secret and the
    date, and delete earlier days.

**Let the owner control it**

14. Make the number a setting that applies without a restart. Switching the
    limit off is its own control; an empty or zero box must not do it.
15. Set a hard spend limit at the provider as well.

## 3. The code that matters

The address (Python; `header` is the one your host's proxy sets):

```python
def client_address(headers, connection_host, header):
    for value in (headers.get(header, "") if header else "", connection_host):
        try:
            address = ipaddress.ip_address(value.strip())
        except ValueError:
            continue
        if address.version == 6:
            if address.ipv4_mapped:
                return str(address.ipv4_mapped)
            return str(ipaddress.ip_network((int(address), 64), strict=False).network_address)
        return str(address)
    return connection_host
```

Who is counted, without storing who it is:

```python
def holder(secret, day, kind, value):  # kind: "address" or "visitor"
    raw = f"{secret}|ai-allowance|{day}|{kind}|{value}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]
```

Check and count in one statement (SQLite and Postgres). Run it for each holder
in one transaction, in sorted order so two requests can't deadlock. No row
changed means that holder is full: roll back, so nothing is counted.

```sql
CREATE TABLE ai_usage (
    day TEXT NOT NULL, holder TEXT NOT NULL, used INTEGER NOT NULL,
    PRIMARY KEY (day, holder)
);

INSERT INTO ai_usage (day, holder, used) VALUES (:day, :holder, 1)
ON CONFLICT (day, holder) DO UPDATE SET used = ai_usage.used + 1
WHERE ai_usage.used < :limit;
```

The order of checks, right before the model call:

```text
site-wide cap already used up?     → answer without AI, reason "site"
visitor's share used up?           → answer without AI, reason "visitor"
take one from the site-wide cap    → call the model
```

## 4. Tests to write

- Exactly the limit is allowed; the next one is not; it comes back the next day.
- 40 simultaneous requests with a limit of 5 give exactly 5 AI answers.
- A made-up `X-Forwarded-For`, a cleared browser, and a new network each fail
  to win another answer, or another sign-in attempt.
- Another visitor is not affected, and a blocked one doesn't use the site's cap.
- Greetings don't count. Other endpoints that call the model do.
- Counts survive a restart. A failing store still limits.
- A visitor sending the owner's preview flag is still limited.
- The stored rows contain no address or id.
- Zero, negative, huge, and non-numeric limits are handled in the form and the API.

## 5. After deploying

Run `check_limits.py` against the live site. A test on your own computer can't
show what the host's proxy does. Then ask one question and check that it is
still answered by AI, and that the owner's settings page shows the limit.

## 6. What it doesn't solve

- Someone with many real addresses. The site-wide cap and the provider's limit
  bound what that costs.
- People on one network share an allowance. Set the number with an office in
  mind.
- Prompt injection, content abuse, and access control are separate problems.

## Host notes

- **Render** (checked on a live site, December 2026): `X-Forwarded-For` can be
  faked. Use `CF-Connecting-IP`; the edge answers 403 to a request that brings
  its own.
- **Uvicorn**: `FORWARDED_ALLOW_IPS=*` believes the *first* address in
  `X-Forwarded-For`. With the proxy's address or network instead, it takes the
  last one it doesn't trust.
- **Nginx**: `$proxy_add_x_forwarded_for` adds to the visitor's header;
  `$remote_addr` replaces it.
- **Any other host**: read its documentation, then run the check.

## Turning this into a skill

The sections above become the body of `SKILL.md`, with `check_limits.py`
beside it as a script. A starting point for the header:

```yaml
name: ai-usage-limits
description: Use when a public site or chatbot calls a paid AI model, or when adding or reviewing rate limits, daily quotas, or sign-in throttling. Finds limits that can be dodged with made-up addresses and adds a daily allowance per visitor.
```

Still to decide then: whether it only reviews or also makes changes, and
examples for other stacks (Node, serverless). Only Python with FastAPI has
been tried. The live check must stay limited to sites the user owns.

## In this repository

Remove this section when copying the folder elsewhere.

| Part | File |
| --- | --- |
| The visitor's address | `backend/app/services/client_ip.py`, `client_ip_header` in `config.py` |
| Daily share per visitor, notice text | `backend/app/llm/visitor_allowance.py` |
| Its database count | `backend/app/db/sql_ai_usage.py`, `migrations/0003_ai_usage.sql` |
| Site-wide cap | `backend/app/llm/daily_cap.py` |
| Order of checks | `for_visitor` in `backend/app/llm/factory.py` |
| Owner's setting | `frontend/js/admin/settings.js` |
| Tests | `backend/tests/test_visitor_allowance.py`, `test_daily_cap.py` |

Not followed yet: the site-wide cap counts in memory, so it restarts with the
server (rule 9).
