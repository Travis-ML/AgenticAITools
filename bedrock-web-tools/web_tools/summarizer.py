"""The WebFetch "apply" step: answer a prompt against page markdown.

Native Claude Code sends the page markdown plus the user's prompt to a small,
fast model (Haiku class) with an **empty system prompt**, then returns that
model's text verbatim. This module reproduces that call against Amazon Bedrock.

The prompt template below is the real one from the Claude Code bundle,
reproduced exactly, including the trusted-domain branch that drops the
copyright guardrails in favor of "include relevant details, code examples, and
documentation excerpts as needed". That branch is what makes fetches against
documentation sites return usable code instead of 125-character fragments.
"""

from __future__ import annotations

import logging

from .trusted_domains import is_trusted

log = logging.getLogger(__name__)

NO_RESPONSE = "No response from model"

_UNTRUSTED_INSTRUCTIONS = (
    "Provide a concise response based only on the content above. In your response:\n"
    " - Enforce a strict 125-character maximum for quotes from any source document."
    " Open Source Software is ok as long as we respect the license.\n"
    " - Use quotation marks for exact language from articles; any language outside"
    " of the quotation should never be word-for-word the same.\n"
    " - You are not a lawyer and never comment on the legality of your own prompts"
    " and responses.\n"
    " - Never produce or reproduce exact song lyrics."
)

_TRUSTED_INSTRUCTIONS = (
    "Provide a concise response based on the content above. Include relevant"
    " details, code examples, and documentation excerpts as needed."
)


def build_prompt(content: str, prompt: str, trusted: bool = False) -> str:
    """Render the apply-step user turn.

    Note the ordering, which is native's: page content first, then the user's
    prompt, then the constraints last.
    """
    instructions = _TRUSTED_INSTRUCTIONS if trusted else _UNTRUSTED_INSTRUCTIONS
    return f"\nWeb page content:\n---\n{content}\n---\n\n{prompt}\n\n{instructions}\n"


class BedrockSummarizer:
    """Thin wrapper over the Bedrock Converse API."""

    def __init__(self, model_id: str, region: str | None, max_tokens: int) -> None:
        self.model_id = model_id
        self.region = region
        self.max_tokens = max_tokens
        self._client = None

    def _get_client(self):
        if self._client is None:
            import boto3  # imported lazily so search-only users need no boto3

            kwargs = {}
            if self.region:
                kwargs["region_name"] = self.region
            self._client = boto3.client("bedrock-runtime", **kwargs)
        return self._client

    def summarize(self, url: str, content: str, prompt: str) -> str:
        trusted = is_trusted(url)
        user_prompt = build_prompt(content, prompt, trusted=trusted)

        client = self._get_client()
        response = client.converse(
            modelId=self.model_id,
            # Native uses an empty system prompt; Converse omits the key
            # entirely rather than sending an empty list.
            messages=[{"role": "user", "content": [{"text": user_prompt}]}],
            inferenceConfig={"maxTokens": self.max_tokens, "temperature": 0},
        )

        blocks = response.get("output", {}).get("message", {}).get("content", [])
        texts = [b["text"] for b in blocks if isinstance(b, dict) and "text" in b]
        if not texts:
            return NO_RESPONSE
        return "\n".join(texts).strip() or NO_RESPONSE
