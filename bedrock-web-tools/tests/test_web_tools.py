"""Unit tests. No network access required.

    pip install pytest
    python3 -m pytest tests/ -q
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from web_tools import config as cfg  # noqa: E402
from web_tools.cache import TTLCache  # noqa: E402
from web_tools.descriptions import (  # noqa: E402
    WEBFETCH_SCHEMA,
    WEBSEARCH_SCHEMA,
    webfetch_description,
    websearch_description,
)
from web_tools.html_to_md import html_to_markdown, looks_like_html  # noqa: E402
from web_tools.security import (  # noqa: E402
    DomainBlockedError,
    DomainPolicy,
    URLValidationError,
    domain_matches,
    is_same_host_redirect,
    upgrade_to_https,
    validate_url_syntax,
)
from web_tools.summarizer import build_prompt  # noqa: E402
from web_tools.trusted_domains import is_trusted  # noqa: E402
from web_tools.webfetch import FetchResult, render_redirect_message  # noqa: E402
from web_tools.websearch import REMINDER, SearchError, SearxngSearcher  # noqa: E402


# --------------------------------------------------------------------------
# URL validation (native ax5)
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/",
        "http://example.com/a/b?c=d#e",
        "https://sub.domain.example.co.uk/path",
        "https://93.184.216.34/",
    ],
)
def test_valid_urls_pass(url):
    validate_url_syntax(url)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "notaurl",
        "ftp://example.com/x",
        "file:///etc/passwd",
        "https://user:pass@example.com/",
        "https://localhost/x",
        "https://intranet/x",
        "https://" + "a" * 2100 + ".com/",
    ],
)
def test_invalid_urls_rejected(url):
    with pytest.raises(URLValidationError):
        validate_url_syntax(url)


def test_url_length_boundary():
    # 2000 is the native limit and is inclusive.
    base = "https://example.com/"
    exactly = base + "a" * (cfg.MAX_URL_LENGTH - len(base))
    assert len(exactly) == cfg.MAX_URL_LENGTH
    validate_url_syntax(exactly)
    with pytest.raises(URLValidationError):
        validate_url_syntax(exactly + "a")


def test_https_upgrade():
    assert upgrade_to_https("http://example.com/a") == "https://example.com/a"
    assert upgrade_to_https("http://example.com:80/a") == "https://example.com/a"
    assert upgrade_to_https("https://example.com/a") == "https://example.com/a"
    # A non-default port is preserved.
    assert upgrade_to_https("http://example.com:8080/a") == "https://example.com:8080/a"


# --------------------------------------------------------------------------
# Redirect predicate (native rx5)
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    "current,target,expected",
    [
        ("https://a.com/x", "https://a.com/y", True),
        ("https://a.com/x", "https://www.a.com/y", True),
        ("https://www.a.com/x", "https://a.com/y", True),
        # Only "www." is stripped, so any other subdomain change is cross-host.
        ("https://docs.claude.com/x", "https://code.claude.com/y", False),
        ("https://a.com/x", "https://b.com/y", False),
        # Protocol downgrade is refused.
        ("https://a.com/x", "http://a.com/y", False),
        # Port must match.
        ("https://a.com/x", "https://a.com:8443/y", False),
        # Credentialed targets are refused.
        ("https://a.com/x", "https://u:p@a.com/y", False),
        ("https://a.com/x", "garbage", False),
    ],
)
def test_same_host_redirect(current, target, expected):
    assert is_same_host_redirect(current, target) is expected


def test_redirect_message_is_verbatim():
    result = FetchResult(
        url="https://docs.claude.com/en/docs/claude-code/mcp",
        status=302,
        status_text="Found",
        content_type="",
        markdown="",
        bytes_=0,
        truncated=False,
        redirect_url="https://code.claude.com/docs/en/mcp",
    )
    text = render_redirect_message(result, "What is MCP config?")
    expected = (
        "REDIRECT DETECTED: The URL redirects to a location that was not "
        "fetched automatically.\n"
        "\n"
        "Original URL: https://docs.claude.com/en/docs/claude-code/mcp\n"
        "Redirect URL (from the server's Location header — server-supplied, "
        "not verified): https://code.claude.com/docs/en/mcp\n"
        "Status: 302 Found\n"
        "\n"
        "To complete your request, I need to fetch content from the redirected "
        "URL. Please use WebFetch again with these parameters:\n"
        '- url: "https://code.claude.com/docs/en/mcp"\n'
        '- prompt: "What is MCP config?"'
    )
    assert text == expected


# --------------------------------------------------------------------------
# Domain matching and policy
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    "url,entry,expected",
    [
        ("https://example.com/a", "example.com", True),
        ("https://docs.example.com/a", "example.com", True),
        ("https://notexample.com/a", "example.com", False),
        ("https://example.com.evil.net/a", "example.com", False),
        ("https://example.com/blog/1", "example.com/blog", True),
        ("https://example.com/other", "example.com/blog", False),
        ("https://example.com/a", "https://example.com", True),
        ("https://example.com/a", "*.example.com", True),
    ],
)
def test_domain_matches(url, entry, expected):
    assert domain_matches(url, entry) is expected


def test_policy_blocks_metadata_endpoint():
    policy = DomainPolicy(allowed=[], blocked=[], allow_private=True)
    with pytest.raises(DomainBlockedError, match="metadata"):
        policy.check("https://169.254.169.254/latest/meta-data/")


def test_policy_blocks_private_literal():
    policy = DomainPolicy(allowed=[], blocked=[], allow_private=False)
    for host in ("https://10.0.0.1/", "https://192.168.1.1/", "https://127.0.0.1/"):
        with pytest.raises(DomainBlockedError):
            policy.check(host)


def test_policy_allowlist_excludes_others():
    policy = DomainPolicy(allowed=["example.com"], blocked=[], allow_private=True)
    with pytest.raises(DomainBlockedError, match="ALLOWED_DOMAINS"):
        policy.check("https://other.com/")


def test_policy_denylist():
    policy = DomainPolicy(allowed=[], blocked=["evil.com"], allow_private=True)
    with pytest.raises(DomainBlockedError, match="BLOCKED_DOMAINS"):
        policy.check("https://sub.evil.com/x")


# --------------------------------------------------------------------------
# HTML to markdown
# --------------------------------------------------------------------------

def test_markdown_conversion_matches_turndown_delimiters():
    md = html_to_markdown(
        "<h1>Title</h1><h2>Sub</h2><h3>Three</h3>"
        "<p>An <em>emphasis</em> and a <strong>strong</strong>.</p>"
        "<ul><li>one</li><li>two</li></ul>"
        '<a href="https://e.com/x">link</a>'
    )
    assert "Title\n=====" in md          # setext h1
    assert "Sub\n---" in md              # setext h2
    assert "### Three" in md             # ATX from h3
    assert "_emphasis_" in md            # Turndown emDelimiter
    assert "**strong**" in md            # Turndown strongDelimiter
    assert "* one" in md                 # Turndown bulletListMarker
    assert "[link](https://e.com/x)" in md


def test_scripts_and_styles_are_dropped():
    md = html_to_markdown(
        "<html><head><style>body{color:red}</style></head>"
        "<body><script>steal()</script><p>Visible</p>"
        "<!-- hidden comment --></body></html>"
    )
    assert "Visible" in md
    assert "steal" not in md
    assert "color:red" not in md
    assert "hidden comment" not in md


def test_malformed_html_does_not_raise():
    assert html_to_markdown("<div><p>unclosed<div><span>") is not None


def test_content_type_sniffing():
    assert looks_like_html("text/html; charset=utf-8", "")
    assert looks_like_html("", "<!DOCTYPE html><html>")
    assert not looks_like_html("application/json", '{"a":1}')
    assert not looks_like_html("text/plain", "# A markdown doc")


# --------------------------------------------------------------------------
# Summarizer prompt
# --------------------------------------------------------------------------

def test_untrusted_prompt_is_verbatim():
    prompt = build_prompt("PAGE", "QUESTION", trusted=False)
    expected = (
        "\nWeb page content:\n---\nPAGE\n---\n\nQUESTION\n\n"
        "Provide a concise response based only on the content above. In your response:\n"
        " - Enforce a strict 125-character maximum for quotes from any source document."
        " Open Source Software is ok as long as we respect the license.\n"
        " - Use quotation marks for exact language from articles; any language outside"
        " of the quotation should never be word-for-word the same.\n"
        " - You are not a lawyer and never comment on the legality of your own prompts"
        " and responses.\n"
        " - Never produce or reproduce exact song lyrics.\n"
    )
    assert prompt == expected


def test_trusted_prompt_drops_guardrails():
    prompt = build_prompt("PAGE", "QUESTION", trusted=True)
    assert "125-character maximum" not in prompt
    assert "song lyrics" not in prompt
    assert "code examples, and documentation excerpts as needed" in prompt
    # Note "based on" rather than "based only on".
    assert "Provide a concise response based on the content above." in prompt


def test_content_precedes_prompt_precedes_constraints():
    prompt = build_prompt("PAGE", "QUESTION", trusted=False)
    assert prompt.index("PAGE") < prompt.index("QUESTION") < prompt.index("Provide a concise")


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://docs.python.org/3/library/os.html", True),
        ("https://docs.claude.com/en/x", True),
        ("https://vercel.com/docs/functions", True),
        ("https://vercel.com/blog/something", False),
        ("https://random-blog.example/post", False),
        # Native matches the hostname exactly, without subdomain widening.
        ("https://evil.docs.python.org/x", False),
    ],
)
def test_trusted_domains(url, expected):
    assert is_trusted(url) is expected


# --------------------------------------------------------------------------
# Search formatting
# --------------------------------------------------------------------------

class _FakeSearcher(SearxngSearcher):
    def __init__(self, config, results, dead=None):
        super().__init__(config)
        self._results = results
        self._dead = dead or []

    def _collect(self, query):
        return list(self._results), list(self._dead)


def _mk_results():
    from web_tools.websearch import SearchResult

    return [
        SearchResult(title="MCP Spec", url="https://modelcontextprotocol.io/spec", content="snip"),
        SearchResult(title="Docs", url="https://docs.claude.com/mcp", content="snip2"),
    ]


def test_search_wire_format(monkeypatch):
    searcher = _FakeSearcher(cfg.Config(), _mk_results())
    text, meta = searcher.search("mcp spec")

    assert text.startswith('Web search results for query: "mcp spec"\n\n')
    assert "Links: " in text
    payload = text.split("Links: ", 1)[1].split("\n", 1)[0]
    links = json.loads(payload)
    assert links == [
        {"title": "MCP Spec", "url": "https://modelcontextprotocol.io/spec"},
        {"title": "Docs", "url": "https://docs.claude.com/mcp"},
    ]
    assert text.endswith(REMINDER)
    assert meta["resultCount"] == 2


def test_search_omits_snippets_by_default():
    searcher = _FakeSearcher(cfg.Config(), _mk_results())
    text, _ = searcher.search("mcp spec")
    assert "snip" not in text


def test_search_includes_snippets_when_enabled(monkeypatch):
    monkeypatch.setenv("WEB_TOOLS_INCLUDE_SNIPPETS", "1")
    searcher = _FakeSearcher(cfg.Config(), _mk_results())
    text, _ = searcher.search("mcp spec")
    assert "snip" in text


def test_search_no_results_phrasing():
    searcher = _FakeSearcher(cfg.Config(), [], dead=["duckduckgo, startpage"])
    text, meta = searcher.search("zzzz nothing")
    assert "No links found." in text
    assert "duckduckgo" in text
    assert text.endswith(REMINDER)
    assert meta["resultCount"] == 0


def test_search_rejects_both_domain_filters():
    searcher = _FakeSearcher(cfg.Config(), _mk_results())
    with pytest.raises(SearchError) as exc:
        searcher.search("query", allowed_domains=["a.com"], blocked_domains=["b.com"])
    assert str(exc.value) == (
        "Error: Cannot specify both allowed_domains and blocked_domains "
        "in the same request"
    )


def test_search_rejects_empty_query():
    searcher = _FakeSearcher(cfg.Config(), _mk_results())
    with pytest.raises(SearchError, match="Missing query"):
        searcher.search("")
    with pytest.raises(SearchError, match="at least 2"):
        searcher.search("a")


def test_search_domain_filters_apply():
    searcher = _FakeSearcher(cfg.Config(), _mk_results())
    text, meta = searcher.search("query", allowed_domains=["docs.claude.com"])
    assert meta["resultCount"] == 1
    assert "modelcontextprotocol.io" not in text

    text, meta = searcher.search("query", blocked_domains=["docs.claude.com"])
    assert meta["resultCount"] == 1
    assert "modelcontextprotocol.io" in text


# --------------------------------------------------------------------------
# Cache
# --------------------------------------------------------------------------

def test_cache_returns_then_expires():
    cache = TTLCache(ttl_seconds=1)
    cache.set("k", "v")
    assert cache.get("k") == "v"
    time.sleep(1.05)
    assert cache.get("k") is None


def test_cache_bounds_entries():
    cache = TTLCache(ttl_seconds=900, max_entries=3)
    for i in range(10):
        cache.set(f"k{i}", i)
    assert len(cache) <= 3


# --------------------------------------------------------------------------
# Descriptions and schemas
# --------------------------------------------------------------------------

def test_schemas_are_strict():
    for schema in (WEBFETCH_SCHEMA, WEBSEARCH_SCHEMA):
        assert schema["additionalProperties"] is False
    assert WEBFETCH_SCHEMA["required"] == ["url", "prompt"]
    assert WEBSEARCH_SCHEMA["required"] == ["query"]
    assert WEBSEARCH_SCHEMA["properties"]["query"]["minLength"] == cfg.MIN_QUERY_LENGTH


def test_descriptions_render_both_tiers():
    full_fetch = webfetch_description(False, 900)
    assert "15-minute" in full_fetch
    assert "converts HTML to markdown" in full_fetch
    concise_fetch = webfetch_description(True, 900)
    assert len(concise_fetch) < len(full_fetch)
    assert "Cross-host redirects are returned to you" in concise_fetch

    full_search = websearch_description(False)
    assert "CRITICAL REQUIREMENT" in full_search
    assert "Sources:" in full_search
    concise_search = websearch_description(True)
    assert len(concise_search) < len(full_search)


def test_cache_ttl_text_tracks_config():
    assert "5-minute" in webfetch_description(False, 300)
    assert "30-minute" in webfetch_description(True, 1800)


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

def test_config_reads_environment(monkeypatch):
    monkeypatch.setenv("SEARXNG_URL", "http://searx.internal:9090/")
    monkeypatch.setenv("WEB_TOOLS_MAX_RESULTS", "25")
    monkeypatch.setenv("WEB_TOOLS_RESPECT_ROBOTS", "no")
    monkeypatch.setenv("WEB_TOOLS_BLOCKED_DOMAINS", "a.com, b.com")
    config = cfg.Config()
    assert config.searxng_url == "http://searx.internal:9090"
    assert config.max_results == 25
    assert config.respect_robots is False
    assert config.blocked_domains == ["a.com", "b.com"]


def test_config_ignores_garbage_values(monkeypatch):
    monkeypatch.setenv("WEB_TOOLS_MAX_RESULTS", "not-a-number")
    assert cfg.Config().max_results == 10


def test_native_constants_unchanged():
    assert cfg.MAX_URL_LENGTH == 2000
    assert cfg.MAX_FETCH_BYTES == 10_485_760
    assert cfg.MAX_MARKDOWN_CHARS == 100_000
    assert cfg.TRUNCATION_MARKER == "...[content truncated]"
    assert cfg.CACHE_TTL_SECONDS == 900
    assert cfg.DEFAULT_MAX_SEARCH_USES == 8
