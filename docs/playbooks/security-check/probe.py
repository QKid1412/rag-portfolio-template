#!/usr/bin/env python3
"""Check a running web app for missing limits. Python 3.8+, standard library only.

Only for an app you own. Against a public address it stays gentle: a few dozen
small requests with made-up values. The heavier checks run on localhost only.

  python probe.py http://127.0.0.1:8000 \
      --login /api/session --login-field password \
      --guess-get /api/admin/overview --guess-header X-API-Key \
      --post /api/ask --post-field question --post-body '{"history": []}' \
      --admin-post /api/admin/upload --static /static/app.css

Paths may be written without the leading slash; Git Bash on Windows rewrites
arguments that start with one. Leave out what the app doesn't have. The --post checks send a few questions,
which can use up the visitor allowance of your own network for today.
Exit code: 0 nothing failed, 1 something failed, 2 couldn't connect.
"""

import argparse
import http.client
import json
import socket
import ssl
import sys
import time
from urllib.parse import urlsplit

HUGE = 60 * 1024 * 1024  # claimed, never sent
failed = 0


def report(ok, name, detail=""):
    global failed
    word = {True: "PASS", False: "FAIL", None: "LOOK"}[ok]
    failed += ok is False
    print(f"{word}  {name}" + (f": {detail}" if detail else ""))


def path_argument(value):
    if ":" in value.split("/")[0]:
        raise argparse.ArgumentTypeError(f"{value}: the shell rewrote this path; leave out the leading slash")
    return "/" + value.lstrip("/")


class Site:
    def __init__(self, url):
        parts = urlsplit(url if "//" in url else f"https://{url}")
        self.https = parts.scheme == "https"
        self.host = parts.hostname
        self.port = parts.port or (443 if self.https else 80)
        self.local = self.host in ("127.0.0.1", "localhost", "::1")

    def connect(self, timeout=20):
        kind = http.client.HTTPSConnection if self.https else http.client.HTTPConnection
        return kind(self.host, self.port, timeout=timeout)

    def send(self, method, path, body=None, headers=None, timeout=20):
        """(status, headers, body); status 0 when the server hung up."""
        connection = self.connect(timeout)
        try:
            connection.request(method, path, body=body, headers={"User-Agent": "probe", **(headers or {})})
            response = connection.getresponse()
            return response.status, dict((k.lower(), v) for k, v in response.getheaders()), response.read()
        except (http.client.HTTPException, OSError):
            return 0, {}, b""
        finally:
            connection.close()

    def post_json(self, path, data, headers=None):
        return self.send("POST", path, json.dumps(data).encode(), {"Content-Type": "application/json", **(headers or {})})

    def claim_huge(self, path, content_type, wait=6):
        """Announce a huge body, send its first bytes, and see who answers.

        A server with a size limit (or that checks sign-in first) refuses at
        once. One without waits for the rest, and would have taken it all.
        """
        raw = socket.create_connection((self.host, self.port), timeout=10)
        if self.https:
            raw = ssl.create_default_context().wrap_socket(raw, server_hostname=self.host)
        try:
            raw.sendall(
                f"POST {path} HTTP/1.1\r\nHost: {self.host}\r\nUser-Agent: probe\r\n"
                f"Content-Type: {content_type}\r\nContent-Length: {HUGE}\r\nConnection: close\r\n\r\n".encode()
                + (b'{"a": "' if "json" in content_type else
                   b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\n') + b"a" * 4096
            )
            raw.settimeout(wait)
            line = raw.recv(200).decode("latin-1").split("\r\n")[0]
            return int(line.split()[1]) if line.startswith("HTTP/") else 0
        except socket.timeout:
            return None
        except OSError:
            return 0
        finally:
            raw.close()


def check_headers(site):
    status, headers, _ = site.send("GET", "/")
    if not status:
        print("Couldn't connect.")
        sys.exit(2)
    policy = headers.get("content-security-policy", "")
    report("script-src" in policy or "default-src" in policy, "content security policy", policy[:80] or "missing")
    if policy:
        script = next((p for p in policy.split(";") if p.strip().startswith("script-src")), policy)
        report("'unsafe-inline'" not in script, "policy blocks inline scripts")
    report("frame-ancestors" in policy or "x-frame-options" in headers, "can't be framed by other sites")
    report(headers.get("x-content-type-options") == "nosniff", "X-Content-Type-Options: nosniff")
    report("referrer-policy" in headers, "Referrer-Policy")
    if site.https:
        report("strict-transport-security" in headers, "Strict-Transport-Security")
    for path in ("/.env", "/.git/config", "/static/../.env"):
        code = site.send("GET", path)[0]
        report(code not in (200, 206), f"{path} is not served", str(code))
    for path in ("/docs", "/openapi.json"):
        code = site.send("GET", path)[0]
        if code == 200:
            report(None, f"{path} is public", "lists every endpoint; switch it off in production unless wanted")


def check_guessing(site, args):
    """Wrong keys must run out, by every way of sending one."""
    ways = []
    if args.login:
        ways.append((f"sign-in {args.login}", lambda n, extra: site.post_json(args.login, {args.login_field: f"wrong-{n}"}, extra)))
    if args.guess_get:
        prefix = "Bearer " if args.guess_header.lower() == "authorization" else ""
        ways.append((
            f"{args.guess_header} on {args.guess_get}",
            lambda n, extra: site.send("GET", args.guess_get, headers={args.guess_header: f"{prefix}wrong-{n}", **extra}),
        ))
    for name, attempt in ways:
        codes = []
        for n in range(args.guesses):
            codes.append(attempt(n, {})[0])
            if codes[-1] == 429:
                break
        limited = codes[-1] == 429
        report(limited, f"guessing is limited, {name}", f"stopped after {len(codes) - 1}" if limited else f"{len(codes)} wrong keys, answers {sorted(set(codes))}")
        if limited:
            fakes = [attempt(900 + i, {h: f"203.0.113.{i + 9}"})[0] for i, h in enumerate(("X-Forwarded-For", "X-Real-IP", "CF-Connecting-IP", "True-Client-IP"))]
            if site.local:
                # Servers usually trust a proxy on localhost, which is us.
                report(None, f"made-up addresses, {name}", f"{fakes}; only the live site can show whether they work")
                continue
            # The host's own edge may refuse one of these outright (403).
            report(all(c in (429, 403) for c in fakes), f"a made-up address doesn't reset it, {name}", str(fakes))


def check_bodies(site, args):
    for path, kind in ((args.post, "application/json"), (args.admin_post, "multipart/form-data; boundary=x")):
        if not path:
            continue
        code = site.claim_huge(path, kind)
        if code is None:
            report(False, f"huge body refused early, {path}", "the server kept waiting for all 60 MB")
        else:
            report(code in (401, 403, 411, 413), f"huge body refused early, {path}", str(code))


def check_odd_input(site, args):
    if not args.post:
        return
    base = json.loads(args.post_body or "{}")
    field = args.post_field
    cases = {
        "blank": "   ", "NUL byte": "a\x00b", "number": 12, "list": ["a"], "missing": None, "very long": "a" * 200_000,
    }
    for name, value in cases.items():
        data = dict(base)
        if value is not None:
            data[field] = value
        code = site.post_json(args.post, data)[0]
        if code == 429:
            report(None, f"odd input ({name})", "rate-limited; run again in a minute")
        else:
            report(0 < code < 500, f"odd input ({name}) is no server error", str(code))
    if args.guess_get:
        code = site.send("GET", args.guess_get, headers={args.guess_header: b"\xe9\xe9"})[0]
        report(0 < code < 500, "a non-ASCII key is no server error", str(code))


def check_heavy(site, args):
    """Localhost only: these would load a real server."""
    if args.post:
        def endless():
            for _ in range(200):
                yield b"a" * 65536
        connection = site.connect()
        try:
            connection.request("POST", args.post, body=endless(), headers={"Content-Type": "application/json", "Transfer-Encoding": "chunked"}, encode_chunked=True)
            code = connection.getresponse().status
        except (http.client.HTTPException, OSError):
            code = 0  # hung up while we were still sending
        finally:
            connection.close()
        report(code in (0, 411, 413), "13 MB with no stated size refused", str(code or "connection closed"))
    if args.static:
        started = time.time()
        code = site.send("GET", args.static, headers={"Range": "bytes=" + ",".join(f"{2 * n}-{2 * n}" for n in range(2500))}, timeout=30)[0]
        took = time.time() - started
        report(code != 0 and took < 1, "one request with 2,500 ranges is cheap", f"{code} in {took:.1f} s")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url")
    parser.add_argument("--login", type=path_argument)
    parser.add_argument("--login-field", default="password")
    parser.add_argument("--guess-get", type=path_argument, help="a GET endpoint that needs the admin key")
    parser.add_argument("--guess-header", default="X-API-Key")
    parser.add_argument("--guesses", type=int, default=40)
    parser.add_argument("--post", type=path_argument, help="a public POST endpoint that takes JSON")
    parser.add_argument("--post-field", default="question")
    parser.add_argument("--post-body", help="other JSON fields it needs")
    parser.add_argument("--admin-post", type=path_argument, help="an upload endpoint that needs sign-in")
    parser.add_argument("--static", type=path_argument, help="a static file, for the range check")
    args = parser.parse_args()
    site = Site(args.url)
    check_headers(site)
    check_bodies(site, args)
    check_odd_input(site, args)
    if site.local:
        check_heavy(site, args)
    else:
        print("SKIP  heavier checks: localhost only")
    check_guessing(site, args)  # last: it uses up this address's attempts
    print(f"\n{failed} failed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
