"""HTML -> Markdown conversion tuned to match Turndown's defaults.

Native WebFetch runs ``new Turndown().turndown(html)`` with no options and no
plugins. Turndown's defaults are:

    headingStyle:        "setext"   (underlined h1/h2, ATX for h3+)
    hr:                  "* * *"
    bulletListMarker:    "*"
    codeBlockStyle:      "indented"
    fence:               "```"
    emDelimiter:         "_"
    strongDelimiter:     "**"
    linkStyle:           "inlined"
    br:                  "  "

and it drops ``<script>``, ``<style>``, ``<head>``, and comments entirely. No
GFM plugin means tables are flattened rather than rendered as pipe tables.

``markdownify`` is the closest Python equivalent; this subclass aligns the
delimiters and heading style. Where markdownify still differs (notably table
handling), the deviation is documented in reference/fidelity-notes.md.
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup, Comment
from markdownify import MarkdownConverter

_STRIP_TAGS = ("script", "style", "noscript", "template", "head", "meta", "link")


class TurndownishConverter(MarkdownConverter):
    """MarkdownConverter with Turndown's default delimiters."""

    class Options(MarkdownConverter.DefaultOptions):
        heading_style = "underlined"   # Turndown's "setext"
        bullets = "*"                  # Turndown's bulletListMarker
        strong_em_symbol = "*"
        code_language = ""
        wrap = False
        escape_underscores = False
        escape_asterisks = False

    def convert_em(self, el, text, parent_tags=None):
        # Turndown uses "_" for emphasis but "**" for strong; markdownify
        # derives both from one symbol, so emphasis is overridden here.
        if not text.strip():
            return text
        prefix, suffix, text = self._chomp(text) if hasattr(self, "_chomp") else ("", "", text)
        return f"{prefix}_{text}_{suffix}"

    convert_i = convert_em


_converter = TurndownishConverter()

# Turndown collapses runs of 3+ newlines to exactly two.
_EXCESS_BLANKS = re.compile(r"\n{3,}")


def html_to_markdown(html: str) -> str:
    """Convert an HTML document to Markdown."""
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(list(_STRIP_TAGS)):
        tag.decompose()
    for comment in soup.find_all(string=lambda t: isinstance(t, Comment)):
        comment.extract()

    try:
        markdown = _converter.convert_soup(soup)
    except Exception:
        # Never let a malformed document take down the tool; fall back to the
        # visible text, which is still far better than raw HTML.
        markdown = soup.get_text("\n")

    markdown = _EXCESS_BLANKS.sub("\n\n", markdown)
    return markdown.strip()


def looks_like_html(content_type: str, body: str) -> bool:
    """Native branches on Content-Type alone; we add a sniff as a safety net.

    Some servers return ``text/plain`` or ``application/octet-stream`` for HTML
    pages, and running those through the raw path floods the context with tags.
    """
    ctype = (content_type or "").lower()
    if "text/html" in ctype or "application/xhtml" in ctype:
        return True
    if "json" in ctype or "xml" in ctype or "javascript" in ctype:
        return False
    head = body[:2048].lstrip().lower()
    return head.startswith("<!doctype html") or head.startswith("<html")
