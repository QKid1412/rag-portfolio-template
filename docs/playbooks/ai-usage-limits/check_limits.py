"""Can a visitor dodge a site's rate limit by making up their address?

Sends plain requests until the site answers 429, then repeats the request with
address headers a visitor could fake. A request that gets through means the
limit can be dodged.

    python check_limits.py https://site.example/api/ask --body '{"question":"hi"}'

Use it only on a site you own or may test. Pick a cheap endpoint that shares
the same limiter: one that costs money per call will cost money here too.
It sends at most --max plain requests (default 60) and one per header.

Exit code: 0 the limit held, 1 it can be dodged, 2 no answer either way.
Python 3.9+, standard library only.
"""

from __future__ import annotations

import argparse
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

# Reserved for documentation (RFC 5737), so no real visitor has it.
FAKE = "203.0.113.9"
HEADERS = {
    "X-Forwarded-For": FAKE,
    "X-Real-IP": FAKE,
    "Forwarded": f"for={FAKE}",
    "True-Client-IP": FAKE,
    "CF-Connecting-IP": FAKE,
    "Fly-Client-IP": FAKE,
    "X-Client-IP": FAKE,
}


def send(args: argparse.Namespace, extra: dict[str, str] | None = None) -> int:
    """The status code, or 0 when there was no answer."""
    headers = {"Content-Type": "application/json", "User-Agent": "limit-check", **(extra or {})}
    body = args.body.encode("utf-8") if args.body else None
    request = urllib.request.Request(
        args.url, data=body, headers=headers, method=args.method or ("POST" if body else "GET")
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code
    except OSError:
        return 0


def reach_limit(args: argparse.Namespace) -> int | None:
    """How many plain requests it took to get a 429, or None if none came."""
    sent = 0
    with ThreadPoolExecutor(5) as pool:
        while sent < args.max:
            batch = min(5, args.max - sent)
            codes = list(pool.map(lambda _: send(args), range(batch)))
            sent += batch
            if 429 in codes:
                return sent
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Check whether a rate limit can be dodged.")
    parser.add_argument("url")
    parser.add_argument("--body", help="JSON to send; makes the request a POST")
    parser.add_argument("--method", help="defaults to POST with --body, else GET")
    parser.add_argument("--max", type=int, default=60, help="most plain requests to send")
    args = parser.parse_args()

    # Many limiters count per clock minute. Starting early in one keeps the
    # count from resetting half-way through.
    second = time.gmtime().tm_sec
    if second > 25:
        print(f"Waiting {60 - second}s for the next minute...")
        time.sleep(60 - second)

    sent = reach_limit(args)
    if sent is None:
        print(f"No 429 after {args.max} requests: there is no limit here, or it is higher.")
        return 2
    print(f"Limited after about {sent} requests.")

    dodged, unsure = [], []
    for name, value in HEADERS.items():
        code = send(args, {name: value})
        if code == 429:
            verdict = "held"
        elif code in (400, 403):
            verdict = "refused by the site or its edge"
        elif code == 0 or code >= 500:
            verdict = "no clear answer"
            unsure.append(name)
        else:
            verdict = "DODGED"
            dodged.append(name)
        print(f"  {name:<18} {code}  {verdict}")

    # If the limit ended meanwhile, a request that got through proves nothing.
    if send(args) != 429:
        print("The limit ended during the check, so the result doesn't count. Run it again.")
        return 2
    if dodged:
        print("The limit can be dodged with: " + ", ".join(dodged))
        return 1
    if unsure:
        print("No clear answer for: " + ", ".join(unsure))
        return 2
    print("The limit held.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
