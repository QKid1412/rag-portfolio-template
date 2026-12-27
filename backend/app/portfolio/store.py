"""Loads and persists the owner's portfolio configuration.

Resolution order on first run:
  1. backend/data/portfolio/portfolio.json   — live config, owned by the admin panel
  2. config/portfolio.json                   — repo seed, what a forker edits
  3. built-in defaults                       — always browsable

Legacy `profile.json` title/brief values are folded into branding once, so
upgrading an existing instance keeps its settings.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from app.config import ROOT_DIR, settings
from app.portfolio.defaults import default_config
from app.portfolio.models import (
    Branding,
    Footer,
    Owner,
    SCHEMA_VERSION,
    PortfolioConfig,
    PortfolioSettings,
)

CONFIG_FILE = "portfolio.json"
SEED_PATH = ROOT_DIR / "config" / "portfolio.json"
LEGACY_PROFILE = "profile.json"

# Themes that were renamed. Old saved values keep working.
THEME_ALIASES = {"dark": "midnight"}

log = logging.getLogger("uvicorn.error")


def _migrate(data: dict) -> dict:
    """Bring an older config file up to the current shape.

    Additive fields are handled by model defaults; only renames and moved
    values need explicit work here.
    """
    branding = data.get("branding")
    if isinstance(branding, dict):
        # `portfolio_name` became `site_name`; `display_name` moved to the
        # owner, which is who it always described. An explicit new value wins
        # over a legacy one, so a half-migrated hand edit is not clobbered.
        legacy_name = branding.pop("portfolio_name", None)
        if legacy_name and not branding.get("site_name"):
            branding["site_name"] = legacy_name

        legacy_display = branding.pop("display_name", None)
        owner = data.get("owner")
        if not isinstance(owner, dict):
            owner = {}
            data["owner"] = owner
        if legacy_display and not owner.get("name"):
            owner["name"] = legacy_display

        theme = branding.get("theme")
        if theme in THEME_ALIASES:
            branding["theme"] = THEME_ALIASES[theme]

        # Visitors used to be able to switch the whole theme; now they may
        # only change its colours.
        legacy_choice = branding.pop("allow_visitor_theme", None)
        if legacy_choice is not None and "allow_visitor_colors" not in branding:
            branding["allow_visitor_colors"] = bool(legacy_choice)
    return data


class PortfolioStore:
    """Single source of truth for branding, tiers, and questions.

    Kept in a JSON file. `app.db.sql_portfolio.SqlPortfolioStore` keeps the
    same thing in the database; only `_read_data` and `_write` differ.
    """

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or settings.portfolio_dir
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / CONFIG_FILE
        self._cache: PortfolioConfig | None = None

    # -- loading ---------------------------------------------------------

    def _read_json(self, path: Path) -> dict | None:
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (json.JSONDecodeError, OSError):
            return None

    def _legacy_branding_overrides(self) -> dict:
        """Carry an existing instance's title/brief into the new branding model."""
        legacy = self._read_json(settings.profile_dir / LEGACY_PROFILE) or {}
        overrides = {}
        if legacy.get("title"):
            overrides["site_name"] = str(legacy["title"])[:80]
        if legacy.get("brief"):
            overrides["intro"] = str(legacy["brief"])[:600]
        return overrides

    def _bootstrap(self) -> PortfolioConfig:
        """Build the initial config from the repo seed or built-in defaults."""
        seed = self._read_json(SEED_PATH)
        if seed is not None:
            try:
                config = PortfolioConfig.model_validate(_migrate(seed))
            except Exception as exc:
                log.warning(
                    "config/portfolio.json is not valid (%s); starting from the "
                    "built-in defaults instead.",
                    exc.__class__.__name__,
                )
                config = default_config()
        else:
            config = default_config()

        overrides = self._legacy_branding_overrides()
        if overrides:
            config.branding = config.branding.model_copy(update=overrides)

        self.save(config)
        return config

    def _read_data(self) -> dict | None:
        """The stored config as plain data, or None when there is none yet."""
        return self._read_json(self.path)

    def load(self) -> PortfolioConfig:
        if self._cache is not None:
            return self._cache

        data = self._read_data()
        if data is None:
            self._keep_unreadable()
            self._cache = self._bootstrap()
            return self._cache

        if int(data.get("schema_version") or 1) < SCHEMA_VERSION:
            self._backup_before_upgrade()

        try:
            self._cache = PortfolioConfig.model_validate(_migrate(data))
        except Exception as exc:
            # A hand-edited file that no longer validates must not take the
            # site down; fall back and leave the bad file in place. Said out
            # loud, because otherwise the owner's settings silently "vanish".
            log.error(
                "%s is not valid and was ignored; serving built-in defaults "
                "until it is fixed. %s",
                self.describe(),
                exc,
            )
            self._cache = default_config()
        return self._cache

    def _keep_unreadable(self) -> None:
        """A damaged file is about to be replaced by a fresh one: keep it, so
        the owner can still repair it."""
        if self.path.exists():
            copy = self.path.with_name(f"{CONFIG_FILE}.unreadable")
            try:
                copy.write_bytes(self.path.read_bytes())
                log.error("%s couldn't be read; it was kept as %s.", self.path, copy.name)
            except OSError as exc:
                log.error("%s couldn't be read or copied: %s", self.path, exc)

    def _backup_before_upgrade(self) -> None:
        """Keep the file as it was before its shape is upgraded.

        The upgrade happens in memory on load; the file is only rewritten on
        the next save. This copy is made once and never overwritten, so the
        owner can always go back to exactly what they had.
        """
        backup = self.path.with_name(f"{CONFIG_FILE}.bak-v1")
        if backup.exists():
            return
        try:
            backup.write_bytes(self.path.read_bytes())
            log.info("Saved %s before upgrading its tiers.", backup.name)
        except OSError as exc:
            log.warning("Couldn't back up %s before upgrading it: %s", self.path, exc)

    # -- persisting ------------------------------------------------------

    def describe(self) -> str:
        return str(self.path)

    def save(self, config: PortfolioConfig) -> PortfolioConfig:
        self._write(config)
        self._cache = config
        return config

    def _write(self, config: PortfolioConfig) -> None:
        # ensure_ascii=False keeps em-dashes, curly quotes, and non-Latin
        # scripts readable in the file. The config is documented as
        # hand-editable, so a wall of \uXXXX escapes would defeat that.
        self.path.write_text(
            json.dumps(config.model_dump(mode="json"), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def save_branding(self, branding: Branding) -> PortfolioConfig:
        config = self.load()
        config.branding = branding
        return self.save(config)

    def save_owner(self, owner: Owner) -> PortfolioConfig:
        config = self.load()
        config.owner = owner
        return self.save(config)

    def save_footer(self, footer: Footer) -> PortfolioConfig:
        config = self.load()
        config.footer = footer
        return self.save(config)

    def save_settings(self, settings_model: PortfolioSettings) -> PortfolioConfig:
        """Switch product mode. The level structure is preserved either way."""
        config = self.load()
        config.settings = settings_model
        return self.save(config)

    def invalidate(self) -> None:
        self._cache = None


def make_store() -> PortfolioStore:
    """The database-backed store when DATABASE_URL is set, else the file."""
    from app.db import get_database

    if get_database() is not None:
        from app.db.sql_portfolio import SqlPortfolioStore

        return SqlPortfolioStore()
    return PortfolioStore()


_store: PortfolioStore | None = None


def get_store() -> PortfolioStore:
    global _store
    if _store is None:
        _store = make_store()
    return _store


def load_config() -> PortfolioConfig:
    return get_store().load()
