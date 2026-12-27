# Playbook: try to break your own site

[`probe.py`](probe.py) sends a running site what an attacker would try first
and reports PASS, FAIL or LOOK (a person must judge). Python standard library
only, so it can be copied to any project.

It checks: security headers, files that must not be served, huge bodies with
and without a stated size, odd input (blank, NUL, wrong types), a key that
isn't ASCII, costly range requests, and whether guessing a key is limited **by
every route that accepts one**, also with made-up `X-Forwarded-For` addresses.

```bash
python probe.py http://127.0.0.1:8000 \
  --login api/v1/admin/session --login-field api_key \
  --guess-get api/v1/settings \
  --post api/v1/query \
  --admin-post api/v1/documents/upload \
  --static static/css/admin.css
```

Paths have no leading slash, because Git Bash on Windows rewrites those. The
exit code is 0 when nothing failed, 1 when something did, 2 when it couldn't
run.

## Rules

- Only sites you own. The heaviest checks run on localhost only. Against a live
  site it still sends a few dozen small requests, wrong keys among them, which
  can use up your own network's attempts to sign in for the rest of the day:
  sign in first, and leave out `--login` and `--guess-get` there.
- Run it on a **throwaway copy with throwaway data**, before and after a fix.
  A check that never failed proves nothing.
- Whether made-up addresses work depends on the host's proxy, so only the live
  site can tell. [`check_limits.py`](../ai-usage-limits/check_limits.py) tests
  that with a few requests.

## What it can't see

Who may read what, prices or roles taken from the browser, two requests at the
same moment, secrets in the git history, and vulnerable libraries (`pip-audit`,
`npm audit`). Those need someone to read the code: list every way in first,
then what limits each one. [docs/security.md](../../security.md) is that list
for this site.
