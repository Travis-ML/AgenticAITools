"""WebSearch backed by a self-hosted SearXNG instance.

Native Claude Code's WebSearch is not a plain API call: it spawns a nested
inference turn that uses Anthropic's server-side ``web_search_20250305`` tool,
then flattens the result blocks down to *title and URL only*, discarding
snippets, page age, and the encrypted content used for citations. The model
sees exactly:

    Web search results for query: "<query>"

    Links: [{"title":"...","url":"..."}]

followed at runtime by:

    REMINDER: You MUST include the sources above in your response to the user
    using markdown hyperlinks.

Both are reproduced here byte-for-byte, because that wrapper text plus the
reminder is the entire mechanism by which Claude Code gets citation behavior.
Drop it and sourcing quality visibly regresses.

SearXNG is a metasearch aggregator, so it plays the role Anthropic's index
plays: one query fans out to Google/Brave/DuckDuckGo/Wikipedia and comes back
deduplicated and scored.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

import httpx

from . import config as cfg
from .security import domain_matches

log = logging.getLogger(__name__)

REMINDER = (
    "REMINDER: You MUST include the sources above in your response to the "
    "user using markdown hyperlinks."
)


class SearchError(RuntimeError):
    """Raised for search failures that should be reported to the agent."""


@dataclass
class SearchResult:
    title: str
    url: str
    content: str = ""
    engine: str = ""
    published: str | None = None


class SearxngSearcher:
    def __init__(self, config: cfg.Config) -> None:
        self.config = config
        self._headers = dict(cfg.BROWSER_HEADERS)
        self._headers["User-Agent"] = config.user_agent

    # -- backend ---------------------------------------------------------

    def _query_page(self, client: httpx.Client, query: str, page: int) -> dict:
        params = {
            "q": query,
            "format": "json",
            "pageno": str(page),
            "language": self.config.searxng_language,
            "safesearch": str(self.config.searxng_safesearch),
        }
        if self.config.searxng_categories:
            params["categories"] = self.config.searxng_categories
        if self.config.searxng_engines:
            params["engines"] = self.config.searxng_engines

        url = f"{self.config.searxng_url}/search"
        try:
            resp = client.get(
                url,
                params=params,
                headers=self._headers,
                timeout=self.config.search_timeout,
                auth=self.config.searxng_auth,
                follow_redirects=True,
            )
        except httpx.HTTPError as exc:
            raise SearchError(
                f"Error: could not reach the SearXNG instance at "
                f"{self.config.searxng_url} ({exc}). Start it with "
                "`docker compose up -d` from the searxng/ directory, or point "
                "SEARXNG_URL at a running instance."
            ) from exc

        if resp.status_code == 403:
            raise SearchError(
                "Error: SearXNG returned 403 for a JSON request. Add `json` to "
                "`search.formats` in searxng/config/settings.yml and restart "
                "the container."
            )
        if resp.status_code == 429:
            raise SearchError(
                "Error: SearXNG returned 429 (rate limited by its bot "
                "detection). Set `server.limiter: false` in "
                "searxng/config/settings.yml and restart the container."
            )
        if resp.status_code >= 400:
            raise SearchError(
                f"Error: SearXNG returned HTTP {resp.status_code} for query "
                f"{query!r}."
            )

        # SearXNG silently falls back to HTML when `format` is unrecognized,
        # so never blind-parse: check the content type first.
        ctype = resp.headers.get("content-type", "")
        if "application/json" not in ctype:
            raise SearchError(
                f"Error: SearXNG returned {ctype or 'an unknown content type'} "
                "instead of JSON. Confirm `json` is listed under "
                "`search.formats` in settings.yml."
            )

        try:
            return resp.json()
        except json.JSONDecodeError as exc:
            raise SearchError(
                f"Error: SearXNG returned malformed JSON ({exc})."
            ) from exc

    def _collect(self, query: str) -> tuple[list[SearchResult], list[str]]:
        results: list[SearchResult] = []
        seen: set[str] = set()
        warnings: list[str] = []

        with httpx.Client() as client:
            for page in range(1, max(1, self.config.search_pages) + 1):
                data = self._query_page(client, query, page)

                for entry in data.get("results") or []:
                    url = (entry.get("url") or "").strip()
                    if not url or url in seen:
                        continue
                    seen.add(url)
                    results.append(
                        SearchResult(
                            title=(entry.get("title") or url).strip(),
                            url=url,
                            content=(entry.get("content") or "").strip(),
                            engine=entry.get("engine") or "",
                            # publishedDate is often null even when pubdate is
                            # set; this is a known SearXNG merge bug.
                            published=entry.get("publishedDate")
                            or entry.get("pubdate"),
                        )
                    )

                if page == 1:
                    dead = data.get("unresponsive_engines") or []
                    if dead:
                        names = ", ".join(
                            d[0] if isinstance(d, (list, tuple)) and d else str(d)
                            for d in dead
                        )
                        warnings.append(names)

                if len(results) >= self.config.max_results:
                    break

        return results, warnings

    # -- public API ------------------------------------------------------

    def search(
        self,
        query: str,
        allowed_domains: list[str] | None = None,
        blocked_domains: list[str] | None = None,
    ) -> tuple[str, dict]:
        """Run a search and render it in native WebSearch's wire format."""
        if not query or not query.strip():
            raise SearchError("Error: Missing query")
        if len(query.strip()) < cfg.MIN_QUERY_LENGTH:
            raise SearchError(
                f"Error: query must be at least {cfg.MIN_QUERY_LENGTH} "
                "characters."
            )
        if allowed_domains and blocked_domains:
            raise SearchError(
                "Error: Cannot specify both allowed_domains and "
                "blocked_domains in the same request"
            )

        results, dead_engines = self._collect(query)

        if allowed_domains:
            results = [
                r
                for r in results
                if any(domain_matches(r.url, d) for d in allowed_domains)
            ]
        if blocked_domains:
            results = [
                r
                for r in results
                if not any(domain_matches(r.url, d) for d in blocked_domains)
            ]

        results = results[: self.config.max_results]

        links = []
        for r in results:
            item = {"title": r.title, "url": r.url}
            if self.config.include_snippets and r.content:
                item["snippet"] = r.content
            links.append(item)

        text = f'Web search results for query: "{query}"\n\n'
        if links:
            text += f"Links: {json.dumps(links, ensure_ascii=False)}\n\n"
        else:
            text += "No links found.\n\n"
            if dead_engines:
                text += (
                    f"(Note: these SearXNG engines did not respond: "
                    f"{dead_engines[0]}. Results may be incomplete.)\n\n"
                )

        text = text.rstrip() + "\n\n" + REMINDER

        meta = {
            "query": query,
            "resultCount": len(links),
            "unresponsiveEngines": dead_engines,
        }
        return text, meta


__all__ = ["SearxngSearcher", "SearchError", "SearchResult", "REMINDER"]
