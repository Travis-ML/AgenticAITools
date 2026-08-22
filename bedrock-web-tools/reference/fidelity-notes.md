# Fidelity notes

What this implementation reproduces exactly, what it changes on purpose, and
what it cannot reproduce at all. Read this before changing behavior.

`reference/native-behavior.md` is the specification being matched.

---

## Reproduced exactly

These are copied from the shipped Claude Code bundle. Treat them as load
bearing; changing them changes model behavior.

| Thing | Where |
|---|---|
| Tool names `WebSearch` / `WebFetch` and their input schemas | `descriptions.py` |
| Both description tiers, full and concise, verbatim | `descriptions.py` |
| The summarizer prompt, including newline placement and bullet wording | `summarizer.py` |
| The trusted-domain summarizer branch and its alternate instruction | `summarizer.py` |
| Empty system prompt on the apply step | `summarizer.py` |
| `"No response from model"` fallback string | `summarizer.py` |
| `Web search results for query: "..."` / `Links: [...]` / `No links found.` | `websearch.py` |
| The trailing `REMINDER: You MUST include the sources above...` line | `websearch.py` |
| `REDIRECT DETECTED` message, 2.1.x wording | `webfetch.py` |
| Cross-host redirect returned as success, not error | `webfetch.py` |
| Same-host redirect predicate: scheme, port, credentials, `www.`-only stripping | `security.py` |
| `Error: Cannot specify both allowed_domains and blocked_domains in the same request` | `websearch.py` |
| `Error: Missing query` | `websearch.py` |
| 2000-char URL limit, credential rejection, two-label hostname requirement | `security.py` |
| Unconditional HTTP to HTTPS upgrade | `security.py` |
| 10 MB fetch cap | `webfetch.py` |
| 100,000-char post-conversion truncation with `...[content truncated]` | `webfetch.py` |
| 15-minute cache keyed on the pre-upgrade URL | `cache.py`, `webfetch.py` |
| `bytes` measured pre-conversion while truncation counts post-conversion chars | `webfetch.py` |
| Query minimum length of 2 | `websearch.py` |

---

## Deliberate deviations

### The claude.ai domain preflight is replaced, not reproduced

Native calls `https://claude.ai/api/web/domain_info?domain=<host>` for every
fetch and hard-fails when it cannot reach it. Reproducing that would recreate
the exact failure this project exists to fix: locked-down Bedrock networks
frequently cannot reach claude.ai, so every fetch dies with
`DomainCheckFailedError`.

`security.DomainPolicy` replaces it with local checks that are strictly more
useful in a self-hosted context:

- resolve the hostname and reject loopback, private, link-local, multicast,
  reserved, and unspecified addresses
- always reject cloud instance-metadata endpoints, even when private addresses
  are permitted
- operator allow/deny lists via `WEB_TOOLS_ALLOWED_DOMAINS` and
  `WEB_TOOLS_BLOCKED_DOMAINS`

Native performs **no** SSRF checking of its own; it delegates entirely to the
hosted service. A locally-hosted fetch tool without SSRF protection is a real
vulnerability, so this is a security improvement rather than a shortfall.

Error strings keep native's `Claude Code is unable to fetch from <host>` prefix
so log-scraping and agent behavior stay familiar, with the specific reason
appended.

### robots.txt is honored by default

Claude Code's client-side WebFetch ignores robots.txt. Anthropic's server-side
`web_fetch` honors it and returns `url_not_allowed`. This implementation follows
the server-side behavior, because a self-hosted crawler that ignores robots.txt
collects IP bans and, on a corporate network, complaints.

Set `WEB_TOOLS_RESPECT_ROBOTS=0` to match the CLI exactly.

### Charset is respected by default

Native always decodes as UTF-8, which produces mojibake on Shift-JIS,
ISO-8859-1, and GB2312 pages. This implementation honors the `Content-Type`
charset. Set `WEB_TOOLS_RESPECT_CHARSET=0` for byte-identical behavior.

### Redirect depth is capped

Native recurses on same-host redirects with no depth limit, so a server looping
`/a` to `/b` to `/a` spins until the request times out. Capped at
`WEB_TOOLS_MAX_REDIRECTS`, default 10, with an explicit error.

### Error messages are more actionable

Native returns bare strings like `Invalid URL`. Following Anthropic's own
tool-writing guidance, which treats errors as a steering surface, every error
here says what failed and what to do instead. Examples:

- a 403 suggests the gh CLI for GitHub URLs
- a SearXNG 403 names the `search.formats` setting to fix
- a SearXNG 429 names the `server.limiter` setting to fix
- an SSRF block names the environment variable that would permit it

### `max_uses` is not enforced

Native hardcodes `max_uses: 8` per API request for the server-side search tool.
MCP has no equivalent notion of a per-request budget, and the constant is
recorded in `config.py` for reference only.

### Snippets are available but off

Native discards search snippets, so the agent must WebFetch anything it wants to
read. `WEB_TOOLS_INCLUDE_SNIPPETS=1` adds a `snippet` field to each link, which
costs tokens per search but often saves an entire fetch round trip. Off by
default to match native.

### Search is not US-only

Native's description says search is US-only because Claude Code never sends
`user_location` to the server tool. SearXNG has no such constraint, so the
concise description drops that clause and the full description explains that
coverage depends on the instance's enabled engines instead.

---

## Approximations

### Markdown conversion

Native uses Turndown with default options. This uses `markdownify` subclassed to
match Turndown's setext headings, `*` bullets, `_` emphasis, and `**` strong.
Remaining differences:

| Element | Turndown default | Here |
|---|---|---|
| Code blocks | indented four spaces | fenced with ``` |
| Horizontal rule | `* * *` | `---` |
| Tables | flattened to text (no GFM plugin) | rendered as pipe tables |

All three differences favor this implementation for LLM consumption: fenced
blocks carry language hints, and pipe tables preserve structure that flattening
destroys. Cosmetic either way.

Unlike native, `looks_like_html` sniffs the body when `Content-Type` is
unhelpful, so pages served as `text/plain` or `application/octet-stream` still
get converted instead of dumping raw tags into context.

### The trusted-domain list

`trusted_domains.py` reconstructs the roughly 85-host set from the bundle. It is
best-effort, not byte-identical. It is also the single highest-value thing to
customize: add your own internal documentation hosts, either by editing the
tuple or via `WEB_TOOLS_TRUSTED_DOMAINS`, so fetches against them return real
code instead of 125-character fragments.

### Search quality

Anthropic's index is not reproducible. SearXNG aggregates Google, Brave,
DuckDuckGo, Wikipedia, and others, deduplicates, and scores by agreement across
engines. Ranking will differ. Engines get CAPTCHA'd and suspended, sometimes for
as long as 15 days for Cloudflare-fronted ones, so results degrade quietly. The
`unresponsive_engines` field is surfaced in the "No links found" path for this
reason.

---

## Cannot be reproduced

**Native tool names.** MCP namespaces tools as `mcp__<server>__<tool>`, so the
agent sees `mcp__web__WebSearch`, never bare `WebSearch`. There is no way around
this from an MCP server. Naming the server `web` keeps it as short as possible.
This turns out to work in Claude Code's favor: the native WebFetch description
tells the model to prefer an MCP-provided web fetch tool when one exists.

**Structural citations.** The server-side search tool emits
`web_search_result_location` blocks with `cited_text` that the API renders as
real citations. Claude Code already loses these by flattening to text, and
substitutes the prose `Sources:` requirement plus the `REMINDER:` line. This
implementation inherits that substitution. It cannot do better, because MCP tool
results are text.

**`encrypted_content` passback.** Native's multi-turn search context cannot be
reconstructed from an external index.

**The nested inference turn.** Native WebSearch runs a whole sub-agent that can
reformulate the query and issue several searches before returning. This issues
one query. Set `WEB_TOOLS_SEARCH_PAGES` above 1 for more depth, or let the
calling agent issue follow-up searches, which it does readily.

**The web-fetch subagent's raw mode.** Claude Code 2.1.232+ has a "Web reading
specialist" subagent where WebFetch returns raw markdown in tags rather than a
summary. Approximate it with `WEB_TOOLS_SUMMARIZE=0`, which returns raw markdown
for every call rather than switching per-caller.
