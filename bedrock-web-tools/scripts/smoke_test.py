#!/usr/bin/env python3
"""End-to-end check of the web tools MCP server.

Verifies, in order: SearXNG reachability and JSON output, the WebSearch wire
format, WebFetch against a live page, cross-host redirect handling, SSRF
blocking, and (optionally) the Bedrock summarizer.

    python3 scripts/smoke_test.py
    python3 scripts/smoke_test.py --skip-bedrock
"""

from __future__ import annotations

import argparse
import sys
import traceback

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))

from web_tools import config as cfg  # noqa: E402
from web_tools.webfetch import WebFetcher  # noqa: E402
from web_tools.websearch import SearchError, SearxngSearcher  # noqa: E402

PASS, FAIL, SKIP = "  ok  ", " FAIL ", " skip "
_failures = 0


def check(name: str, fn) -> None:
    global _failures
    try:
        detail = fn()
        print(f"[{PASS}] {name}" + (f" — {detail}" if detail else ""))
    except Exception as exc:
        _failures += 1
        print(f"[{FAIL}] {name} — {type(exc).__name__}: {exc}")
        if "-v" in sys.argv:
            traceback.print_exc()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-bedrock", action="store_true")
    parser.add_argument("--skip-search", action="store_true")
    args, _ = parser.parse_known_args()

    config = cfg.load()
    print(f"SearXNG:  {config.searxng_url}")
    print(f"Model:    {config.bedrock_model_id} ({config.bedrock_region or 'default region'})")
    print()

    fetcher = WebFetcher(config)

    if not args.skip_search:
        searcher = SearxngSearcher(config)

        def search_basic():
            text, meta = searcher.search("model context protocol specification")
            assert text.startswith('Web search results for query: "'), text[:80]
            assert "REMINDER: You MUST include the sources" in text
            assert meta["resultCount"] > 0, "no results returned"
            return f"{meta['resultCount']} results"

        def search_filtered():
            text, meta = searcher.search(
                "python asyncio", allowed_domains=["docs.python.org"]
            )
            assert meta["resultCount"] >= 0
            if meta["resultCount"]:
                assert "docs.python.org" in text
            return f"{meta['resultCount']} results after allowed_domains"

        def search_mutex():
            try:
                searcher.search("x y", allowed_domains=["a.com"], blocked_domains=["b.com"])
            except SearchError as exc:
                assert "Cannot specify both" in str(exc)
                return "rejected as expected"
            raise AssertionError("mutual exclusion not enforced")

        check("WebSearch returns native wire format", search_basic)
        check("WebSearch allowed_domains filter", search_filtered)
        check("WebSearch rejects both domain filters", search_mutex)

    def fetch_page():
        result = fetcher.fetch("https://example.com/")
        assert "Example Domain" in result.markdown
        return f"{result.bytes_} bytes, status {result.status}"

    def fetch_redirect():
        result = fetcher.fetch("https://docs.claude.com/en/docs/claude-code/mcp")
        assert result.is_redirect, "expected a cross-host redirect"
        return f"{result.status} -> {result.redirect_url}"

    def fetch_ssrf():
        for bad in ("https://169.254.169.254/latest/meta-data/", "https://127.0.0.1.nip.io/"):
            try:
                fetcher.fetch(bad)
            except Exception:
                continue
            raise AssertionError(f"{bad} was not blocked")
        return "metadata and loopback blocked"

    def fetch_bad_url():
        for bad in ("http://user:pw@example.com/", "ftp://example.com/", "notaurl"):
            try:
                fetcher.fetch(bad)
            except Exception:
                continue
            raise AssertionError(f"{bad} was accepted")
        return "credentials, scheme, and malformed URLs rejected"

    check("WebFetch retrieves and converts a page", fetch_page)
    check("WebFetch surfaces cross-host redirects", fetch_redirect)
    check("WebFetch blocks SSRF targets", fetch_ssrf)
    check("WebFetch rejects invalid URLs", fetch_bad_url)

    if args.skip_bedrock or not config.summarize:
        print(f"[{SKIP}] Bedrock summarizer (disabled)")
    else:
        def summarize():
            text, _meta = fetcher.fetch_and_apply(
                "https://example.com/", "What is this domain for? One sentence."
            )
            assert text and "Summarizer unavailable" not in text, text[:200]
            return text.strip().splitlines()[0][:80]

        check("Bedrock summarizer answers the prompt", summarize)

    print()
    if _failures:
        print(f"{_failures} check(s) failed.")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
