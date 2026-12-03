"""Which other sites may call the API.

The page and the API share one address, so CORS only needs that address. On
Render it comes from RENDER_EXTERNAL_URL with nothing configured; a blank
CORS_ORIGINS (as an earlier deploy left on the service) counts as unset.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import LOCAL_CORS_ORIGINS, Settings  # noqa: E402

RENDER = "https://my-portfolio.onrender.com"


def origins(**env) -> list[str]:
    return Settings(_env_file=None, **env).cors_origin_list


def test_explicit_origins_win():
    assert origins(cors_origins="https://me.example, https://www.me.example",
                   render_external_url=RENDER) == ["https://me.example", "https://www.me.example"]


def test_unset_on_render_allows_the_services_own_address():
    assert origins(render_external_url=RENDER) == [RENDER]


def test_blank_counts_as_unset():
    assert origins(cors_origins="  ", render_external_url=RENDER) == [RENDER]


def test_a_trailing_slash_is_dropped_so_the_origin_matches():
    assert origins(render_external_url=RENDER + "/") == [RENDER]


def test_unset_off_render_keeps_the_local_addresses():
    assert origins() == LOCAL_CORS_ORIGINS.split(",")


def test_the_env_names_are_the_ones_render_and_owners_use(monkeypatch):
    monkeypatch.setenv("RENDER_EXTERNAL_URL", RENDER)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    assert Settings(_env_file=None).cors_origin_list == [RENDER]
