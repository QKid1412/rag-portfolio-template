import re
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]

# Values that look like a key but aren't one. Kept here so both the env-based
# and the admin-panel-based configuration reject the same placeholders.
KEY_PLACEHOLDERS = {
    "sk-your-key-here",
    "sk-...",
    "changeme",
    "change-me",
    "your-api-key",
    "change-me-to-a-long-random-string",
}


LOCAL_CORS_ORIGINS = "http://localhost:8000,http://127.0.0.1:8000"

_ORIGIN = re.compile(r"https?://[^/\s?#]+", re.IGNORECASE)


def looks_like_real_key(key: str) -> bool:
    """True when a string is plausibly a usable API key rather than a placeholder."""
    key = (key or "").strip()
    if len(key) < 8:
        return False
    return key.lower() not in KEY_PLACEHOLDERS


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- LLM (env defaults; the admin panel can override these at runtime) ---
    # Which provider answers: auto | openai | anthropic | gemini |
    # openai_compatible | local. "auto" takes the first one with a usable key,
    # in that order, else the local processor. See app/services/ai_config.py.
    ai_provider: str = "auto"
    # Which provider embeds documents and questions: auto | openai | gemini |
    # openai_compatible | local. "auto" uses the answer provider's own
    # embeddings when it has them, else an OpenAI key, else a Gemini key, else
    # local. USE_LOCAL_EMBEDDINGS=true still forces local.
    embedding_provider: str = "auto"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    # Anthropic (Claude). No embeddings API: pair it with another embedding
    # provider or local embeddings.
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    # Google Gemini, through Google's OpenAI-compatible endpoint.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_embedding_model: str = "gemini-embedding-2"
    # Any other OpenAI-compatible API (DeepSeek, Groq, Mistral, OpenRouter, a
    # local Ollama or LM Studio...). The base URL is set here only, never from
    # the console: it decides where the key is sent.
    openai_compatible_base_url: str = ""
    openai_compatible_api_key: str = ""
    openai_compatible_model: str = ""
    # Blank: this provider is not used for embeddings.
    openai_compatible_embedding_model: str = ""
    use_local_embeddings: bool = False
    local_processor_enabled: bool = True

    # --- Admin / transport security ---
    admin_api_key: str = ""
    admin_cookie_secure: bool = False
    # Other sites allowed to call the API. Unset or blank: the site's own
    # address on Render (RENDER_EXTERNAL_URL, which Render sets on every web
    # service), else the local development addresses. The page and the API
    # share one address, so this matters only for a frontend hosted elsewhere
    # or a custom domain.
    cors_origins: str = ""
    render_external_url: str = ""
    # The site's public address, such as https://www.example.com: what the
    # canonical link, robots.txt, the sitemap and the structured data name.
    # Blank: RENDER_EXTERNAL_URL on Render; on any other deployed site those
    # are left out and startup says so. Set it for a custom domain. See
    # app/seo.py.
    site_url: str = ""
    # The language the page is served in before any script runs: en or zh.
    site_language: str = "en"
    rate_limit_per_minute: int = 20
    # Questions one address may ask per day, answered by AI or not: each one
    # is also embedded, and that costs a little even past the AI allowance.
    rate_limit_per_day: int = 500
    # The request header in which the host's proxy puts the visitor's address,
    # and which visitors can't set themselves. Blank: CF-Connecting-IP on
    # Render (its Cloudflare edge refuses requests that bring their own), else
    # the connection's address. "none" turns it off. See services/client_ip.py.
    client_ip_header: str = ""
    # The most paid AI calls visitors can trigger per day (UTC), whatever the
    # console says: answers and open-answer grading. The owner sets the day's
    # number in the console (PortfolioSettings.ai_site_limit, 100 by default);
    # the lower of the two counts, so someone who gets into the console can't
    # raise the spending past this. 0 = no ceiling. At gpt-4o-mini prices 300
    # calls is roughly $0.15-0.60 a day. See app/llm/daily_cap.py.
    ai_daily_limit: int = 300

    # Signs guest progress tokens so unlocked levels cannot be forged in the
    # browser. Falls back to a value derived from admin_api_key, then to a
    # generated secret persisted under portfolio_dir.
    progress_secret: str = ""
    progress_token_days: int = 90

    # --- Database (optional) ---
    # Neon's *pooled* connection string (host ends in -pooler). Unset: data
    # stays in JSON files under backend/data. See app/db/__init__.py.
    database_url: str = ""
    database_pool_size: int = 4
    # Seconds to wait for a connection. Neon wakes from idle in about a second.
    database_timeout: float = 10.0

    # --- Storage ---
    upload_dir: Path = ROOT_DIR / "backend" / "data" / "uploads"
    chroma_dir: Path = ROOT_DIR / "backend" / "data" / "chroma"
    profile_dir: Path = ROOT_DIR / "backend" / "data" / "profile"
    portfolio_dir: Path = ROOT_DIR / "backend" / "data" / "portfolio"
    # Documents that ship with the code: indexed at every startup, so they
    # survive hosts that wipe the disk. See content/README.md.
    content_dir: Path = ROOT_DIR / "content"
    avatar_max_bytes: int = 2 * 1024 * 1024
    upload_max_bytes: int = 10 * 1024 * 1024
    # At startup, re-embed ready documents whose vectors are missing (a host
    # that wiped its disk), from their stored originals. See app/rag/recovery.py.
    rebuild_index_on_start: bool = True
    collection_name: str = "portfolio_docs"

    # --- File storage (optional): a private Cloudflare R2 bucket ---
    # Unset: uploads and the avatar stay in upload_dir / profile_dir. Set the
    # keys, the bucket, and the account id (or the full endpoint URL) to keep
    # them in R2 instead. See app/services/files.py.
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket_name: str = ""
    r2_endpoint_url: str = ""

    # --- Retrieval ---
    chunk_size: int = 800
    chunk_overlap: int = 120
    retrieval_top_k: int = 5
    # Cosine similarity below which a match is treated as noise rather than
    # evidence. Vector search always returns its top k however unrelated they
    # are, so without a floor an off-topic question gets handed something that
    # looks like an answer. Tuned for both MiniLM and text-embedding-3-small,
    # where unrelated text scores well under 0.15 and real matches clear 0.25.
    retrieval_min_score: float = 0.18
    # --- Evidence rule (app/rag/evidence.py) ---
    # One rule decides both "this answers it" and "there's more of this
    # further in", so the two can never disagree about what counts. A chunk is
    # strong evidence when   semantic + LEXICAL_WEIGHT * lexical >= MIN_SCORE,
    # or when it is a distinctive semantic match (below). Values were chosen
    # from the separation observed on the evaluation corpus
    # (backend/tests/rag_eval, MiniLM) and checked against held-out cases:
    #
    #   lexical_weight 0.5 — full coverage of the question's distinctive words
    #     is worth half a unit of cosine. Lower and generic-overlap chunks win
    #     on similarity alone; higher and one shared name outweighs meaning.
    #   min_score 0.45 — true answers scored 0.42-1.3 combined, questions with
    #     no answer anywhere peaked at 0.35. Sits in that gap, nearer the
    #     unknowns, because a false "I don't have that" is recoverable and a
    #     wrong quote is not.
    #   distinct_min 0.30 / distinct_gap 0.15 — a paraphrase with no shared
    #     words ("hobbies" vs "trail running") is trusted only when it clearly
    #     beats every other candidate chunk; a flat top three (0.34 / 0.29 / 0.25 for
    #     an unknown technology) is topical resemblance, not an answer.
    #
    # These are calibrated for local MiniLM embeddings. With an AI provider
    # the model also judges the evidence and can still say it doesn't know.
    evidence_lexical_weight: float = 0.5
    evidence_min_score: float = 0.45
    evidence_distinct_min_score: float = 0.30
    evidence_distinct_gap: float = 0.15
    # locked_margin 0.25 — when the open levels *do* hold decent evidence, a
    # locked level only takes over if its evidence scores this much higher.
    # Half the lexical weight: roughly "the locked chunk also has the
    # question's distinctive words and the open one doesn't". Smaller and
    # visitors are sent to unlock things they already have an answer to.
    evidence_locked_margin: float = 0.25
    # full_match_min 0.12 — the similarity floor for a chunk that contains
    # every distinctive word of the question. Short questions embed weakly
    # (0.15-0.17 for true answers to "what did they study?"), while noise sat
    # under 0.10 on the evaluation corpus.
    evidence_full_match_min_score: float = 0.12

    # --- Visitor questions ---
    # Logging what visitors ask is what lets the owner find knowledge gaps.
    # Off is a supported choice: it stops the log being written at all.
    log_visitor_questions: bool = True

    # --- Challenges ---
    # Cosine similarity above which a locally-graded answer counts as correct.
    challenge_similarity_threshold: float = 0.62

    @field_validator("upload_dir", "chroma_dir", "profile_dir", "portfolio_dir", "content_dir")
    @classmethod
    def _anchor_to_repo(cls, value: Path) -> Path:
        """Resolve relative data paths against the repository, not the CWD.

        `.env` ships relative paths like `backend/data/uploads`. Without this
        the server would read a different index depending on where it was
        launched from.
        """
        return value if value.is_absolute() else (ROOT_DIR / value).resolve()

    @property
    def is_public(self) -> bool:
        """Whether this looks like a deployed site rather than someone's laptop."""
        return self.admin_cookie_secure or self.serves_https

    @property
    def serves_https(self) -> bool:
        return self.render_external_url.strip().lower().startswith("https://")

    @property
    def public_url(self) -> str:
        """The site's public address without a trailing slash, or ""."""
        for value in (self.site_url, self.render_external_url):
            value = value.strip().rstrip("/")
            if _ORIGIN.fullmatch(value):
                return value
        return ""

    @property
    def language(self) -> str:
        return "zh" if self.site_language.strip().lower().startswith("zh") else "en"

    @property
    def cookie_secure(self) -> bool:
        """The admin cookie only travels over HTTPS; automatic on Render."""
        return self.admin_cookie_secure or self.serves_https

    @property
    def active_admin_key(self) -> str:
        """The key that signs in, or "" when nobody can.

        The example value is in the repository, so on a public site it opens
        nothing; on a laptop it still works.
        """
        key = self.admin_api_key.strip()
        return "" if self.is_public and key.lower() in KEY_PLACEHOLDERS else key

    @property
    def client_ip_header_name(self) -> str:
        name = self.client_ip_header.strip()
        if name.lower() == "none":
            return ""
        return name or ("CF-Connecting-IP" if self.render_external_url.strip() else "")

    @property
    def cors_origin_list(self) -> list[str]:
        raw = (
            self.cors_origins.strip()
            or self.render_external_url.strip()
            or LOCAL_CORS_ORIGINS
        )
        return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]


settings = Settings()
