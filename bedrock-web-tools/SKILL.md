---
name: bedrock-web-tools
description: Restore Claude Code's native WebSearch and WebFetch tools when running on Amazon Bedrock, Google Vertex AI, or any other provider where Anthropic's server-side web tools are unavailable. Provides a stdio MCP server that reproduces the native tools' schemas, descriptions, summarization prompt, caching, redirect policy, and result formatting, backed by a self-hosted SearXNG metasearch instance and a Bedrock Haiku model. Use when setting up, configuring, debugging, or extending web search and web fetch for Claude Code, Claude Agent SDK agents, or subagents on a non-first-party model provider, and when web search returns "tool not available" or WebFetch fails with a domain-check error.
license: MIT
compatibility: Requires Python 3.10+, Docker (for the SearXNG backend), and AWS credentials with bedrock:InvokeModel access to a Haiku-class model. Works with Claude Code, the Claude Agent SDK, and any MCP-capable client.
metadata:
  version: "1.0.0"
  category: "agent-tooling"
---

# Bedrock Web Tools

`WebSearch` and `WebFetch` for Claude Code when the native ones are missing.

## Why this exists

Claude Code's `WebSearch` and `WebFetch` are not client-side HTTP calls. Both
depend on Anthropic's first-party infrastructure:

- `WebSearch` spawns a nested inference turn that invokes the server-side
  `web_search_20250305` tool. Bedrock and Vertex do not implement server tools,
  so Claude Code hides `WebSearch` entirely on those providers.
- `WebFetch` does run client-side, but preflights every hostname against
  `https://claude.ai/api/web/domain_info`. On networks that block claude.ai it
  fails with `DomainCheckFailedError`.

This tool replaces both with a local MCP server. Search goes to a self-hosted
SearXNG instance; the fetch summarization step goes to a Haiku-class model on
Bedrock; the domain preflight becomes a local SSRF and allow/deny policy.

## Layout

```
bedrock-web-tools/
  web_tools/            the MCP server
    server.py           stdio entry point, tool registration
    websearch.py        SearXNG client + native result formatting
    webfetch.py         fetch pipeline, redirects, truncation, cache
    summarizer.py       the Bedrock apply step and its exact prompt
    security.py         URL validation, SSRF policy, redirect predicate
    html_to_md.py       Turndown-equivalent HTML to markdown
    trusted_domains.py  documentation hosts that get relaxed summarization
    descriptions.py     verbatim native tool descriptions
    cache.py            15-minute TTL cache
    config.py           every setting, all environment-driven
  searxng/              docker-compose, settings.yml, setup.sh
  scripts/smoke_test.py end-to-end verification
  tests/                unit tests, no network required
  reference/
    fidelity-notes.md   what matches native exactly, and what does not
    native-behavior.md  the reverse-engineered reference this was built from
```

## Setup

Three steps. Full detail is in `README.md`.

1. `cd searxng && ./setup.sh` starts SearXNG on `127.0.0.1:8080` and verifies
   its JSON API answers.
2. `pip install -r requirements.txt`
3. Copy `.mcp.json.example` into your project as `.mcp.json`, adjusting the
   absolute path and `AWS_REGION`.

Then `claude` and `/mcp` should list `web` with two tools. Verify with
`python3 scripts/smoke_test.py`.

## Working on this skill

Read `reference/fidelity-notes.md` before changing behavior. It records which
constants and strings are reproductions of native Claude Code and which are
local decisions. The reproduced ones are load-bearing:

- The summarizer prompt in `summarizer.py` is verbatim from the Claude Code
  bundle, including the trusted-domain branch that drops the 125-character
  quote cap for documentation sites. Fetches against docs sites return
  materially worse output without that branch.
- The `REMINDER: You MUST include the sources above...` line appended by
  `websearch.py` is the mechanism by which Claude Code gets citations, since
  the native tool's structural citation blocks never reach the outer model.
  Removing it degrades sourcing behavior.
- Cross-host redirects return a `REDIRECT DETECTED` message as a *successful*
  result rather than following the redirect. That is a prompt-injection guard,
  not an oversight. The message labels the redirect target as unverified.
- The constants in `config.py` marked as native (2000-char URL limit, 10 MB
  fetch cap, 100,000-char truncation, 15-minute cache, `max_uses` of 8) are the
  real values from the shipped bundle. Change them knowingly.

Tool names must stay `WebSearch` and `WebFetch`. Claude Code namespaces MCP
tools as `mcp__<server>__<tool>`, so with the server named `web` the agent sees
`mcp__web__WebSearch`, which is as close to native as the protocol allows.

## Common problems

| Symptom | Cause |
|---|---|
| Search returns a 403 error | `json` is not in `search.formats` in `searxng/config/settings.yml` |
| Search returns a 429 error | `server.limiter` is still `true`; SearXNG allows only 4 JSON requests per IP per hour with it on |
| Search returns no links | SearXNG's upstream engines are blocked or suspended; check `unresponsive_engines` in the raw JSON and `/stats/errors` on the instance |
| SearXNG container exits at startup | `secret_key` is still `ultrasecretkey`; run `searxng/setup.sh` |
| Fetch returns raw markdown with a "Summarizer unavailable" banner | The Bedrock call failed; check `AWS_REGION`, credentials, and model access for the configured model ID |
| Fetch is blocked on an internal host | The SSRF policy rejects private addresses; set `WEB_TOOLS_ALLOW_PRIVATE_ADDRESSES=1` and scope with `WEB_TOOLS_ALLOWED_DOMAINS` |
| Tools do not appear in `/mcp` | The `command` path in `.mcp.json` is wrong, or its Python cannot import `mcp`; run the command by hand and check stderr |
