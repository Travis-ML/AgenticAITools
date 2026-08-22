"""Configuration for the Bedrock web tools MCP server.

Every knob is an environment variable so the server can be configured entirely
from ``.mcp.json`` without editing code. Defaults are chosen to match the
behavior of Claude Code's native WebSearch/WebFetch as closely as possible.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _b(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _i(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _f(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _csv(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [p.strip() for p in raw.split(",") if p.strip()]


# --- Native Claude Code constants (do not change; these are the real values) ---

MAX_URL_LENGTH = 2000            # ix5
MAX_FETCH_BYTES = 10_485_760     # 10 MB, axios maxContentLength
MAX_MARKDOWN_CHARS = 100_000     # h4Q, applied post-HTML->markdown
TRUNCATION_MARKER = "...[content truncated]"
CACHE_TTL_SECONDS = 900          # u4Q = 900000 ms
MIN_QUERY_LENGTH = 2             # Zod .min(2)
DEFAULT_MAX_SEARCH_USES = 8      # hX8, hardcoded in Claude Code

# Browser-ish headers. SearXNG's botdetection returns 429 for missing/odd
# Accept, Accept-Language, Accept-Encoding or a "robot" User-Agent, even though
# we also recommend disabling the limiter. Sending these makes the client work
# against instances we do not control.
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}


@dataclass(frozen=True)
class Config:
    # --- SearXNG backend ---
    searxng_url: str = field(
        default_factory=lambda: os.environ.get(
            "SEARXNG_URL", "http://127.0.0.1:8080"
        ).rstrip("/")
    )
    searxng_username: str | None = field(
        default_factory=lambda: os.environ.get("SEARXNG_USERNAME") or None
    )
    searxng_password: str | None = field(
        default_factory=lambda: os.environ.get("SEARXNG_PASSWORD") or None
    )
    searxng_categories: str = field(
        default_factory=lambda: os.environ.get("SEARXNG_CATEGORIES", "general")
    )
    searxng_engines: str | None = field(
        default_factory=lambda: os.environ.get("SEARXNG_ENGINES") or None
    )
    searxng_language: str = field(
        default_factory=lambda: os.environ.get("SEARXNG_LANGUAGE", "en-US")
    )
    searxng_safesearch: int = field(
        default_factory=lambda: _i("SEARXNG_SAFESEARCH", 0)
    )

    # --- Search behavior ---
    max_results: int = field(default_factory=lambda: _i("WEB_TOOLS_MAX_RESULTS", 10))
    # Native WebSearch throws away snippets and returns only title+url. Turning
    # this on is a deliberate, documented deviation that saves WebFetch calls.
    include_snippets: bool = field(
        default_factory=lambda: _b("WEB_TOOLS_INCLUDE_SNIPPETS", False)
    )
    search_pages: int = field(default_factory=lambda: _i("WEB_TOOLS_SEARCH_PAGES", 1))

    # --- Fetch behavior ---
    fetch_timeout: float = field(
        default_factory=lambda: _f("WEB_TOOLS_FETCH_TIMEOUT", 30.0)
    )
    search_timeout: float = field(
        default_factory=lambda: _f("WEB_TOOLS_SEARCH_TIMEOUT", 30.0)
    )
    max_redirects: int = field(default_factory=lambda: _i("WEB_TOOLS_MAX_REDIRECTS", 10))
    respect_robots: bool = field(
        default_factory=lambda: _b("WEB_TOOLS_RESPECT_ROBOTS", True)
    )
    respect_charset: bool = field(
        default_factory=lambda: _b("WEB_TOOLS_RESPECT_CHARSET", True)
    )
    allow_private_addresses: bool = field(
        default_factory=lambda: _b("WEB_TOOLS_ALLOW_PRIVATE_ADDRESSES", False)
    )
    blocked_domains: list[str] = field(
        default_factory=lambda: _csv("WEB_TOOLS_BLOCKED_DOMAINS")
    )
    allowed_domains: list[str] = field(
        default_factory=lambda: _csv("WEB_TOOLS_ALLOWED_DOMAINS")
    )

    # --- Summarization (the "small, fast model" apply step) ---
    summarize: bool = field(default_factory=lambda: _b("WEB_TOOLS_SUMMARIZE", True))
    bedrock_model_id: str = field(
        default_factory=lambda: os.environ.get(
            "WEB_TOOLS_BEDROCK_MODEL_ID",
            "us.anthropic.claude-3-5-haiku-20241022-v1:0",
        )
    )
    bedrock_region: str | None = field(
        default_factory=lambda: os.environ.get("AWS_REGION")
        or os.environ.get("AWS_DEFAULT_REGION")
        or None
    )
    summarizer_max_tokens: int = field(
        default_factory=lambda: _i("WEB_TOOLS_SUMMARIZER_MAX_TOKENS", 8192)
    )
    # If the Bedrock call fails, fall back to returning raw markdown rather than
    # failing the tool call outright.
    summarize_fallback_raw: bool = field(
        default_factory=lambda: _b("WEB_TOOLS_SUMMARIZE_FALLBACK_RAW", True)
    )

    # --- Misc ---
    user_agent: str = field(
        default_factory=lambda: os.environ.get(
            "WEB_TOOLS_USER_AGENT", BROWSER_HEADERS["User-Agent"]
        )
    )
    cache_ttl: int = field(
        default_factory=lambda: _i("WEB_TOOLS_CACHE_TTL", CACHE_TTL_SECONDS)
    )
    concise_descriptions: bool = field(
        default_factory=lambda: _b("WEB_TOOLS_CONCISE_DESCRIPTIONS", False)
    )

    @property
    def searxng_auth(self) -> tuple[str, str] | None:
        if self.searxng_username and self.searxng_password:
            return (self.searxng_username, self.searxng_password)
        return None


def load() -> Config:
    return Config()
