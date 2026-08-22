"""Documentation hosts that get the relaxed summarizer prompt.

Claude Code keeps a hardcoded set of roughly 85 documentation hosts. On those
hosts the WebFetch summarizer swaps its copyright guardrails for an instruction
to *include* code examples and documentation excerpts verbatim. Without this
branch, fetching API docs returns noticeably worse output, because the 125-char
quote cap mangles code blocks.

Entries may be a bare host or ``host/path-prefix``; a path entry only matches
URLs whose path starts with that prefix.

This list is reconstructed from the shipped Claude Code bundle. It is
best-effort rather than byte-identical, and is meant to be edited: add your own
internal documentation hosts here (or via WEB_TOOLS_TRUSTED_DOMAINS) so that
fetches against them return usable code.
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

_BUILTIN: tuple[str, ...] = (
    # Anthropic / MCP
    "docs.anthropic.com",
    "docs.claude.com",
    "code.claude.com",
    "platform.claude.com",
    "modelcontextprotocol.io",
    "agentskills.io",
    # Languages and runtimes
    "docs.python.org",
    "peps.python.org",
    "packaging.python.org",
    "nodejs.org",
    "developer.mozilla.org",
    "doc.rust-lang.org",
    "docs.rs",
    "go.dev",
    "pkg.go.dev",
    "docs.oracle.com",
    "learn.microsoft.com",
    "docs.microsoft.com",
    "ruby-doc.org",
    "www.php.net/manual",
    "en.cppreference.com",
    "docs.swift.org",
    "kotlinlang.org/docs",
    "www.typescriptlang.org/docs",
    "elixir-lang.org/docs.html",
    "hexdocs.pm",
    # Web frameworks and frontend
    "react.dev",
    "vuejs.org",
    "angular.dev",
    "svelte.dev",
    "nextjs.org/docs",
    "nuxt.com/docs",
    "remix.run/docs",
    "astro.build/docs",
    "vitejs.dev",
    "webpack.js.org",
    "tailwindcss.com/docs",
    "getbootstrap.com/docs",
    "vercel.com/docs",
    "developer.chrome.com",
    "web.dev",
    # Backend frameworks
    "docs.djangoproject.com",
    "flask.palletsprojects.com",
    "fastapi.tiangolo.com",
    "docs.pydantic.dev",
    "expressjs.com",
    "guides.rubyonrails.org",
    "spring.io/projects",
    "docs.spring.io",
    "laravel.com/docs",
    "docs.nestjs.com",
    # Data / ML
    "pytorch.org/docs",
    "www.tensorflow.org/api_docs",
    "huggingface.co/docs",
    "scikit-learn.org/stable",
    "numpy.org/doc",
    "pandas.pydata.org/docs",
    "docs.scipy.org",
    "matplotlib.org/stable",
    "jax.readthedocs.io",
    "docs.ray.io",
    # Cloud and infrastructure
    "docs.aws.amazon.com",
    "boto3.amazonaws.com",
    "awscli.amazonaws.com",
    "cloud.google.com/docs",
    "azure.microsoft.com/documentation",
    "kubernetes.io/docs",
    "docs.docker.com",
    "developer.hashicorp.com",
    "www.terraform.io/docs",
    "helm.sh/docs",
    "prometheus.io/docs",
    "grafana.com/docs",
    "docs.ansible.com",
    # Databases
    "www.postgresql.org/docs",
    "dev.mysql.com/doc",
    "www.sqlite.org",
    "redis.io/docs",
    "www.mongodb.com/docs",
    "docs.snowflake.com",
    "clickhouse.com/docs",
    # Tooling / VCS / standards
    "git-scm.com/docs",
    "docs.github.com",
    "docs.gitlab.com",
    "docs.npmjs.com",
    "classic.yarnpkg.com/docs",
    "pnpm.io",
    "docs.astral.sh",
    "pip.pypa.io",
    "man7.org/linux/man-pages",
    "www.gnu.org/software",
    "datatracker.ietf.org/doc",
    "www.rfc-editor.org",
    "www.w3.org/TR",
    "json-schema.org",
    "swagger.io/docs",
    "graphql.org/learn",
    "openapi-generator.tech/docs",
    "jestjs.io/docs",
    "playwright.dev/docs",
    "docs.pytest.org",
    "eslint.org/docs",
    "prettier.io/docs",
)


def _extra() -> tuple[str, ...]:
    raw = os.environ.get("WEB_TOOLS_TRUSTED_DOMAINS", "")
    return tuple(p.strip() for p in raw.split(",") if p.strip())


def trusted_entries() -> tuple[str, ...]:
    return _BUILTIN + _extra()


def is_trusted(url: str) -> bool:
    """True when ``url`` is on the documentation allowlist."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path or "/"
    if not host:
        return False
    for entry in trusted_entries():
        entry = entry.strip().lower()
        if "/" in entry:
            ent_host, _, ent_path = entry.partition("/")
            ent_path = "/" + ent_path
        else:
            ent_host, ent_path = entry, ""
        # Native matches the hostname exactly (no subdomain widening) and, when
        # a path is present, requires the path to start with it.
        if host != ent_host:
            continue
        if ent_path and not path.startswith(ent_path):
            continue
        return True
    return False
