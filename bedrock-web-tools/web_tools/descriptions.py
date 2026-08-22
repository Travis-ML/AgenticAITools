"""Tool descriptions, reproduced from the Claude Code bundle.

Claude Code ships two description tiers per tool and picks one at render time
based on the context budget. Both are reproduced verbatim below, with the
runtime template values (current month, cache TTL) filled in the same way
native does. Set WEB_TOOLS_CONCISE_DESCRIPTIONS=1 to serve the short tier.

The one intentional edit: the concise WebFetch description's claude.ai artifact
clause is dropped, because that path does not exist outside the first-party
client. Everything else is byte-identical, and it matters that it is. These
strings are the model's entire specification of the tool, and small wording
changes measurably shift how often the agent calls it and whether it cites
sources.
"""

from __future__ import annotations

import datetime


def _current_month_year() -> str:
    now = datetime.datetime.now()
    return now.strftime("%B %Y")


def _cache_ttl_text(seconds: int) -> str:
    minutes = max(1, round(seconds / 60))
    return f"{minutes}-minute" if minutes != 1 else "1-minute"


def webfetch_description(concise: bool, cache_ttl: int) -> str:
    ttl = _cache_ttl_text(cache_ttl)
    if concise:
        return (
            "Fetches a URL, converts the page to markdown, and answers `prompt` "
            "against it using a small fast model.\n"
            "\n"
            "- Fails on authenticated/private URLs — use an authenticated MCP "
            "tool or `gh` for those instead.\n"
            "- HTTP is upgraded to HTTPS. Cross-host redirects are returned to "
            "you rather than followed; call again with the redirect URL.\n"
            f"- Responses are cached for {ttl} per URL."
        )
    return (
        "- Fetches content from a specified URL and processes it using an AI model\n"
        "- Takes a URL and a prompt as input\n"
        "- Fetches the URL content, converts HTML to markdown\n"
        "- Processes the content with the prompt using a small, fast model\n"
        "- Returns the model's response about the content\n"
        "- Use this tool when you need to retrieve and analyze web content\n"
        "\n"
        "Usage notes:\n"
        "  - The URL must be a fully-formed valid URL\n"
        "  - HTTP URLs will be automatically upgraded to HTTPS\n"
        "  - The prompt should describe what information you want to extract "
        "from the page\n"
        "  - This tool is read-only and does not modify any files\n"
        "  - Results may be summarized if the content is very large\n"
        f"  - Includes a self-cleaning cache (entries expire after {ttl}) for "
        "faster responses when repeatedly accessing the same URL\n"
        "  - When a URL redirects to a different host, the tool will inform you "
        "and provide the redirect URL in a special format. You should then make "
        "a new WebFetch request with the redirect URL to fetch the content.\n"
        "  - For GitHub URLs, prefer using the gh CLI via Bash instead (e.g., "
        "gh pr view, gh issue view, gh api).\n"
        "  - Authenticated or private URLs will fail; use an authenticated MCP "
        "tool or the gh CLI for those instead."
    )


def websearch_description(concise: bool) -> str:
    month_year = _current_month_year()
    if concise:
        return (
            "Search the web. Returns result blocks with titles and URLs.\n"
            "\n"
            f"- The current month is {month_year} — use this when searching for "
            "recent information.\n"
            "- `allowed_domains` / `blocked_domains` filter results.\n"
            '- After answering from results, end with a "Sources:" list of the '
            "URLs you used as markdown links."
        )
    return (
        "- Allows Claude to search the web and use the results to inform responses\n"
        "- Provides up-to-date information for current events and recent data\n"
        "- Returns search result information formatted as search result blocks, "
        "including links as markdown hyperlinks\n"
        "- Use this tool for accessing information beyond Claude's knowledge cutoff\n"
        "- Searches are performed automatically within a single API call\n"
        "\n"
        "CRITICAL REQUIREMENT - You MUST follow this:\n"
        '  - After answering the user\'s question, you MUST include a "Sources:" '
        "section at the end of your response\n"
        "  - In the Sources section, list all relevant URLs from the search "
        "results as markdown hyperlinks: [Title](URL)\n"
        "  - This is MANDATORY - never skip including sources in your response\n"
        "  - Example format:\n"
        "\n"
        "    [Your answer here]\n"
        "\n"
        "    Sources:\n"
        "    - [Source Title 1](https://example.com/1)\n"
        "    - [Source Title 2](https://example.com/2)\n"
        "\n"
        "Usage notes:\n"
        "  - Domain filtering is supported to include or block specific websites\n"
        "  - Results come from a self-hosted SearXNG metasearch instance, so "
        "coverage depends on which engines that instance has enabled\n"
        "\n"
        "IMPORTANT - Use the correct year in search queries:\n"
        f"  - The current month is {month_year}. You MUST use this year when "
        "searching for recent information, documentation, or current events.\n"
        '  - Example: If the user asks for "latest React docs", search for '
        '"React documentation" with the current year, NOT last year'
    )


WEBFETCH_SCHEMA = {
    "type": "object",
    "properties": {
        "url": {
            "type": "string",
            "format": "uri",
            "description": "The URL to fetch content from",
        },
        "prompt": {
            "type": "string",
            "description": "The prompt to run on the fetched content",
        },
    },
    "required": ["url", "prompt"],
    "additionalProperties": False,
}

WEBSEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "minLength": 2,
            "description": "The search query to use",
        },
        "allowed_domains": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Only include search results from these domains",
        },
        "blocked_domains": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Never include search results from these domains",
        },
    },
    "required": ["query"],
    "additionalProperties": False,
}
