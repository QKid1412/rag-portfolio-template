"""Run the frontend's logic tests (frontend/tests, Node's built-in runner).

They cover the browser code that decides things: the stored conversation,
what is sent as context, the late-answer guard, link safety, colour choice,
Interview's text layout, and the console's unsaved-changes guard. Skipped
where Node 20+ isn't installed.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NODE = shutil.which("node")


def node_major() -> int:
    if not NODE:
        return 0
    out = subprocess.run([NODE, "--version"], capture_output=True, text=True, check=False).stdout
    match = re.match(r"v(\d+)", out.strip())
    return int(match.group(1)) if match else 0


@pytest.mark.skipif(node_major() < 20, reason="needs Node 20+ for node --test and module hooks")
def test_frontend_logic():
    result = subprocess.run(
        [NODE, "--test", "--test-reporter=tap", "--import", "./frontend/tests/setup.mjs", "frontend/tests/*.test.mjs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]
    assert re.search(r"^# fail 0$", result.stdout, re.MULTILINE), result.stdout[-2000:]
