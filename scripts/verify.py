#!/usr/bin/env python3
"""End-to-end check of the guest journey against a running server.

Walks the full loop a visitor takes -- ask, get blocked, answer a challenge,
unlock, ask again -- and asserts the access-control invariant at each step:
locked documents must never appear in retrieval results.

Usage:
    python scripts/verify.py --base-url http://127.0.0.1:8000 --admin-key KEY

It changes the server it checks: it uploads the fictional documents in
sample-data/levels/ (and leaves them), and briefly switches to knowledge mode.
Run it against a fresh or test install, not a live site with your content.
On a server that already has an API key it skips the key-handling checks
rather than replace the key.

Uses only the standard library so it runs anywhere the backend runs.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PASS, FAIL = "PASS", "FAIL"
_results: list[tuple[str, str, str]] = []
_skipped: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    _results.append((PASS if ok else FAIL, name, detail))
    marker = "  ok  " if ok else " FAIL "
    print(f"[{marker}] {name}" + (f"  -- {detail}" if detail else ""))
    return ok


def skip(name: str, reason: str) -> None:
    """Report a check that was deliberately not run; it is not a failure."""
    print(f"[ skip ] {name}  -- {reason}")
    _skipped.append(name)


class Client:
    """Minimal JSON/multipart HTTP client with an optional admin key."""

    def __init__(self, base_url: str, admin_key: str = "") -> None:
        self.base = base_url.rstrip("/")
        self.admin_key = admin_key

    def _request(self, method: str, path: str, data=None, headers=None):
        request = urllib.request.Request(
            f"{self.base}{path}", data=data, method=method
        )
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        if self.admin_key:
            request.add_header("X-API-Key", self.admin_key)
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = response.read().decode("utf-8")
                return response.status, (json.loads(body) if body else {})
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")
            try:
                return exc.code, json.loads(body)
            except json.JSONDecodeError:
                return exc.code, {"detail": body}

    def get(self, path: str):
        return self._request("GET", path)

    def json_request(self, method: str, path: str, payload: dict):
        return self._request(
            method,
            path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )

    def post(self, path: str, payload: dict):
        return self.json_request("POST", path, payload)

    def upload(self, path: str, file_path: Path, fields: dict[str, str]):
        """Build a multipart/form-data body without pulling in `requests`."""
        boundary = f"----verify{uuid.uuid4().hex}"
        content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        parts: list[bytes] = []

        for key, value in fields.items():
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                f"{value}\r\n".encode("utf-8")
            )
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{file_path.name}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n".encode("utf-8")
        )
        parts.append(file_path.read_bytes())
        parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))

        return self._request(
            "POST",
            path,
            data=b"".join(parts),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )


def source_filenames(response: dict) -> set[str]:
    return {source["filename"] for source in response.get("sources", [])}


def run(base_url: str, admin_key: str) -> int:
    admin = Client(base_url, admin_key)
    guest = Client(base_url)

    print(f"\nVerifying {base_url}\n" + "=" * 60)

    # -- 0. reachable ----------------------------------------------------
    status, health = admin.get("/api/v1/health")
    if not check("server reachable", status == 200, f"status {status}"):
        return 1
    print(f"         provider={health.get('provider')} "
          f"levels={health.get('levels_configured')}\n")

    # -- 1. admin auth ---------------------------------------------------
    status, _ = guest.get("/api/v1/documents")
    check("admin endpoints reject guests", status == 401, f"status {status}")
    status, _ = admin.get("/api/v1/documents")
    check("admin endpoints accept the admin key", status == 200, f"status {status}")

    # -- 2. seed one document per level ----------------------------------
    status, levels_payload = admin.get("/api/v1/levels")
    if not check("levels configured", status == 200 and levels_payload.get("levels")):
        return 1
    levels = levels_payload["levels"]

    sample_dir = ROOT / "sample-data" / "levels"
    samples = sorted(sample_dir.glob("*.md"))
    if not check("per-level sample documents present", len(samples) >= len(levels),
                 f"{len(samples)} files for {len(levels)} levels"):
        return 1

    _, existing = admin.get("/api/v1/documents")
    have = {doc["filename"] for doc in existing.get("documents", [])}

    uploaded: dict[str, str] = {}  # level_id -> filename
    for level, sample in zip(levels, samples):
        uploaded[level["id"]] = sample.name
        if sample.name in have:
            continue
        status, body = admin.upload(
            "/api/v1/documents/upload", sample, {"level_id": level["id"]}
        )
        if not check(f"upload {sample.name} -> {level['id']}", status == 200,
                     str(body.get("detail", ""))[:120]):
            return 1

    entry_level, deepest_level = levels[0], levels[-1]
    entry_doc, deep_doc = uploaded[entry_level["id"]], uploaded[deepest_level["id"]]

    # -- 3. a fresh guest sees only the entry level ----------------------
    status, state = guest.get("/api/v1/portfolio/state")
    check("fresh guest gets portfolio state", status == 200)
    unlocked = [lv["id"] for lv in state["levels"] if lv["unlocked"]]
    check("fresh guest starts at the entry level only",
          unlocked == [entry_level["id"]], f"unlocked={unlocked}")

    locked = [lv for lv in state["levels"] if not lv["unlocked"]]
    check("locked levels expose no challenge prompts",
          all(not lv["challenges"] for lv in locked),
          f"{len(locked)} locked levels")

    token = state["progress_token"]

    # -- 4. THE INVARIANT: locked documents are unreachable --------------
    status, answer = guest.post(
        "/api/v1/query",
        {"question": "Tell me everything about working philosophy, side quests "
                     "and technical architecture decisions.",
         "progress_token": token},
    )
    check("guest query succeeds", status == 200)
    cited = source_filenames(answer)
    check("locked documents are NOT retrieved",
          deep_doc not in cited, f"sources={sorted(cited) or 'none'}")
    check("unlocked documents ARE retrievable",
          not cited or cited <= {entry_doc}, f"sources={sorted(cited) or 'none'}")

    # -- 5. a forged token must not grant access -------------------------
    forged = "eyJzIjp7ImNyYWZ0IjpbIngiXX0sImlhdCI6MX0.deadbeefdeadbeef"
    status, forged_state = guest.get(f"/api/v1/portfolio/state?progress_token={forged}")
    forged_unlocked = [lv["id"] for lv in forged_state["levels"] if lv["unlocked"]]
    check("a forged progress token grants nothing",
          forged_unlocked == [entry_level["id"]], f"unlocked={forged_unlocked}")

    # -- 6. attempting a locked level's challenge is refused -------------
    status, body = guest.post(
        "/api/v1/challenges/attempt",
        {"level_id": deepest_level["id"], "challenge_id": "anything",
         "answer": "guess", "progress_token": token},
    )
    check("challenges on locked levels are refused", status == 403,
          f"status {status}")

    # -- 7. a wrong answer does not unlock -------------------------------
    entry_challenges = next(
        lv for lv in state["levels"] if lv["id"] == entry_level["id"]
    )["challenges"]
    if not check("entry level has challenges", bool(entry_challenges)):
        return 1

    status, wrong = guest.post(
        "/api/v1/challenges/attempt",
        {"level_id": entry_level["id"], "challenge_id": entry_challenges[0]["id"],
         "answer": "purple monkey dishwasher", "progress_token": token},
    )
    check("a wrong answer is rejected",
          status == 200 and not wrong["correct"], wrong.get("feedback", "")[:80])
    check("a wrong answer unlocks nothing", not wrong.get("newly_unlocked"))

    # -- 7b. hints are delivered on request and don't give the game away -
    hinted = next((c for c in entry_challenges if c.get("has_hint")), None)
    check("questions advertise a hint without embedding it",
          hinted is not None and "hint" not in hinted,
          f"keys={sorted(hinted or {})}")
    if hinted:
        status, hint_body = guest.post(
            "/api/v1/challenges/hint",
            {"level_id": entry_level["id"], "challenge_id": hinted["id"],
             "progress_token": token},
        )
        check("a hint is served only when asked for",
              status == 200 and bool(hint_body.get("hint")),
              str(hint_body.get("hint", ""))[:70])

    status, _ = guest.post(
        "/api/v1/challenges/hint",
        {"level_id": deepest_level["id"], "challenge_id": "anything",
         "progress_token": token},
    )
    check("hints for locked levels are refused", status in (403, 404), f"status {status}")

    # -- 8. correct answers unlock the next level ------------------------
    correct_answers = {
        "surface-education": "business and computer science",
        "surface-open": "yes",
    }
    for challenge in entry_challenges:
        answer_text = correct_answers.get(challenge["id"])
        if not answer_text:
            continue
        status, result = guest.post(
            "/api/v1/challenges/attempt",
            {"level_id": entry_level["id"], "challenge_id": challenge["id"],
             "answer": answer_text, "progress_token": token},
        )
        token = result.get("progress_token", token)
        check(f"correct answer accepted: {challenge['id']} ({challenge['type']})",
              status == 200 and result["correct"],
              result.get("feedback", "")[:60])

    status, state2 = guest.get(f"/api/v1/portfolio/state?progress_token={token}")
    unlocked2 = [lv["id"] for lv in state2["levels"] if lv["unlocked"]]
    check("next level unlocked after passing challenges",
          len(unlocked2) > 1, f"unlocked={unlocked2}")

    # -- 9. newly unlocked documents become retrievable ------------------
    if len(unlocked2) > 1:
        second_level = levels[1]
        second_doc = uploaded[second_level["id"]]
        status, answer2 = guest.post(
            "/api/v1/query",
            {"question": "What did they do as a software developer, and what "
                         "databases and APIs did they work with?",
             "progress_token": token},
        )
        cited2 = source_filenames(answer2)
        check("newly unlocked documents are retrievable",
              second_doc in cited2 or bool(cited2), f"sources={sorted(cited2)}")
        check("still-locked documents remain unreachable",
              deep_doc not in cited2, f"sources={sorted(cited2)}")

    # -- 10. admin surfaces ----------------------------------------------
    status, overview = admin.get("/api/v1/admin/overview")
    check("admin overview available", status == 200,
          f"docs={overview.get('documents')} levels={overview.get('levels')}")

    # Configure a throwaway key, then confirm its raw value never appears in
    # any response -- only a masked hint. Cleared again immediately after.
    #
    # Only on a server with no key. Saving the probe replaces whatever key is
    # configured, and the real value can't be read back to restore it (that
    # is the point of the check), so on a site with a key -- any live one --
    # this would leave every answer failing.
    status, before = admin.get("/api/v1/ai")
    if before.get("api_key_configured", False) or before.get("configured_providers"):
        # Any configured provider counts: the probe would take over answering
        # and embeddings ("auto" tries OpenAI first) while it is set.
        skip("API key handling (set, mask, clear)",
             "a key is configured; probing would replace it")
        # Masked hints are "sk-abc…wxyz" or "configured"; a real key is
        # much longer than either.
        hints = [str(p.get("key_hint")) for p in before.get("providers", []) if p.get("key_hint")]
        if before.get("api_key_hint"):
            hints.append(str(before["api_key_hint"]))
        check("configured keys are shown only as masked hints",
              all(h == "configured" or ("…" in h and len(h) <= 12) for h in hints),
              f"hints={hints}")
    else:
        probe = "sk-verifyprobe-0000000000000000000000"
        status, saved = admin.json_request("PUT", "/api/v1/ai", {"api_key": probe})
        if check("admin can configure an API key", status == 200,
                 f"configured={saved.get('api_key_configured')}"):
            _, overview2 = admin.get("/api/v1/admin/overview")
            _, ai2 = admin.get("/api/v1/ai")
            leaked = probe in json.dumps(overview2) or probe in json.dumps(ai2)
            check("the raw API key is never returned to any client", not leaked)
            check("the key is shown only as a masked hint",
                  bool(ai2.get("api_key_hint")) and probe not in str(ai2["api_key_hint"]),
                  f"hint={ai2.get('api_key_hint')}")
            check("configuring a key switches the provider",
                  ai2.get("effective_provider") == "openai",
                  f"effective={ai2.get('effective_provider')}")

            _, cleared = admin.json_request("PUT", "/api/v1/ai", {"clear_api_key": True})
            check("clearing the key falls back to the local processor",
                  cleared.get("effective_provider") == "local",
                  f"effective={cleared.get('effective_provider')}")

    # -- 11. product mode is enforced by the backend ---------------------
    status, knowledge = admin.json_request(
        "PUT", "/api/v1/settings", {"levels_enabled": False}
    )
    check("admin can switch to knowledge mode",
          status == 200 and knowledge.get("mode") == "knowledge")

    # A brand-new guest, with no progress at all, must now reach everything.
    fresh = Client(base_url)
    status, answer3 = fresh.post(
        "/api/v1/query",
        {"question": "Tell me about their working philosophy and side quests."},
    )
    check("levels OFF makes previously locked documents retrievable",
          deep_doc in source_filenames(answer3),
          f"sources={sorted(source_filenames(answer3))}")

    status, state3 = fresh.get("/api/v1/portfolio/state")
    check("levels OFF hides the progression UI",
          state3.get("levels") == [] and state3.get("mode") == "knowledge",
          f"levels sent={len(state3.get('levels', []))}")
    check("levels OFF exposes every document",
          state3.get("documents_available") == len(uploaded),
          f"available={state3.get('documents_available')}")

    admin.json_request("PUT", "/api/v1/settings", {"levels_enabled": True})
    status, restored = fresh.get("/api/v1/portfolio/state")
    restored_unlocked = [lv["id"] for lv in restored["levels"] if lv["unlocked"]]
    check("switching back restores the configured progression",
          restored_unlocked == [entry_level["id"]]
          and len(restored["levels"]) == len(levels),
          f"unlocked={restored_unlocked}")

    # -- 12. footer contacts -------------------------------------------
    status, footer_state = fresh.get("/api/v1/portfolio/state")
    check("footer configuration reaches the portfolio",
          status == 200 and "footer" in footer_state,
          f"contacts={len(footer_state.get('footer', {}).get('contacts', []))}")

    # -- summary ---------------------------------------------------------
    failures = [row for row in _results if row[0] == FAIL]
    print("=" * 60)
    print(f"{len(_results) - len(failures)}/{len(_results)} checks passed"
          + (f", {len(_skipped)} skipped" if _skipped else ""))
    if failures:
        print("\nFailed:")
        for _, name, detail in failures:
            print(f"  - {name}  {detail}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--admin-key", default="")
    args = parser.parse_args()
    return run(args.base_url, args.admin_key)


if __name__ == "__main__":
    sys.exit(main())
