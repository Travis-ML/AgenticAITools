# AgenticAITools

Tools for agentic AI setups that I needed and could not find anywhere else.

Every tool here started the same way: something in a Claude Code, Claude Agent
SDK, or MCP workflow was broken, missing, or only available as a hosted service,
and the fix did not exist on GitHub in a form I could actually drop into a
project. So it got built, documented, and put in this repo.

Each tool lives in its own directory, is self-contained, and follows Claude's
conventions for agent tooling: a `SKILL.md` so an agent can pick the tool up and
operate it without a human in the loop, and a `README.md` so a human can too.

---

## Tools

| Tool | What it does | Version |
|---|---|---|
| [`bedrock-web-tools`](bedrock-web-tools/) | Restores Claude Code's `WebSearch` and `WebFetch` outside Anthropic's first-party stack. On Bedrock and Vertex, `WebSearch` is hidden entirely because those providers do not implement server-side tools; `WebFetch` breaks separately on any network that blocks `claude.ai`, since it preflights every hostname there. This is a stdio MCP server that replaces both, reproducing the native schemas, tool descriptions, summarization prompt, caching, redirect policy, and result formatting, backed by self-hosted SearXNG and a Haiku-class model on Bedrock. | 1.0.0 |

---

## Getting started

```bash
git clone https://github.com/Travis-ML/AgenticAITools.git
cd AgenticAITools
```

There is nothing to install at the repo root. Each tool has its own
dependencies and its own setup, documented in its directory. Pick the one you
need and follow its `README.md`.

If you are pointing an agent at this repo rather than reading it yourself, hand
it the tool's `SKILL.md` instead. That file is written for the agent: it covers
layout, setup, the constraints that are load bearing, and a symptom-to-cause
table for the failures that actually happen.

---

## How a tool folder is laid out

Tools in this repo follow the same shape, so that moving between them costs
nothing:

```
<tool-name>/
  SKILL.md              agent-facing entry point: name, description, setup,
                        constraints, troubleshooting
  README.md             human-facing docs: the problem, install, configuration,
                        behavior, security
  <package>/            the implementation, one concern per module
  tests/                unit tests that run without network access
  scripts/              end-to-end verification against the real dependencies
  reference/            the research the tool was built from, kept as-is
  requirements.txt      pinned minimums for the implementation
  .env.example          the environment variables, with defaults and comments
  .mcp.json.example     drop-in client wiring, for tools that are MCP servers
  <service>/            container config for a backing service the tool needs,
                        named for the service (e.g. searxng/)
```

Not every tool needs every entry, but nothing gets a different name for the
same thing.

### Conventions

**`SKILL.md` frontmatter is complete.** `name`, a `description` written so an
agent can decide from the description alone whether the tool applies,
`license`, `compatibility` stating the real runtime requirements, and
`metadata` with `version` and `category`.

**Configuration is environment-driven.** No settings buried in code. Knobs are
environment variables with documented defaults, gathered in a single config
module wherever the tool's structure allows it.

**Reproduced behavior is marked as reproduced.** Where a tool reimplements
something that already exists, the parts that are exact copies are labeled as
copies and separated from local design decisions, usually in
`reference/fidelity-notes.md`. Paraphrasing a reproduced prompt or constant
silently changes agent behavior, and the note is there so nobody does it by
accident during a cleanup pass.

**Deviations are documented, not hidden.** If a tool deliberately behaves
differently from the thing it replaces, including behaving more strictly, the
difference is written down with the reasoning.

**Tests do not touch the network.** `tests/` runs offline. Anything requiring a
live service, real credentials, or a running container goes in `scripts/` as an
explicit verification step.
