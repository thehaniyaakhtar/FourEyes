"""One small client for any OpenAI-compatible chat API (Groq, Gemini, OpenAI...).

Free-tier defaults: Groq and Google Gemini both expose OpenAI-compatible
endpoints, so a single code path covers both. Swapping providers is a config
change, not a code change.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol

PROVIDERS = {
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
        "key_env": "GROQ_API_KEY",
    },
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "default_model": "gemini-flash-latest",
        "key_env": "GEMINI_API_KEY",
    },
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "key_env": "OPENAI_API_KEY",
    },
}


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0


class ChatModel(Protocol):
    name: str
    usage: Usage

    def chat(self, system: str, user: str) -> str: ...


@dataclass
class OpenAICompatModel:
    provider: str
    api_key: str
    model: str | None = None
    temperature: float = 0.2
    usage: Usage = field(default_factory=Usage)

    def __post_init__(self) -> None:
        from openai import OpenAI  # imported lazily so tests don't need it

        cfg = PROVIDERS[self.provider]
        self.model = self.model or cfg["default_model"]
        self._client = OpenAI(api_key=self.api_key, base_url=cfg["base_url"], max_retries=3)

    @property
    def name(self) -> str:
        return f"{self.provider}:{self.model}"

    def chat(self, system: str, user: str) -> str:
        start = time.time()
        resp = self._client.chat.completions.create(
            model=self.model,
            temperature=self.temperature,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        )
        self.usage.calls += 1
        self.usage.seconds += time.time() - start
        if resp.usage:
            self.usage.prompt_tokens += resp.usage.prompt_tokens or 0
            self.usage.completion_tokens += resp.usage.completion_tokens or 0
        return resp.choices[0].message.content or ""


@dataclass
class ScriptedModel:
    """Offline stand-in used by unit tests: returns canned replies in order."""

    replies: list[str] | Callable[[str, str], str]
    name: str = "scripted"
    usage: Usage = field(default_factory=Usage)

    def chat(self, system: str, user: str) -> str:
        self.usage.calls += 1
        if callable(self.replies):
            return self.replies(system, user)
        return self.replies[min(self.usage.calls - 1, len(self.replies) - 1)]


def model_from_env(provider: str | None = None, model: str | None = None):
    """Pick the first provider whose API key is set (or the one requested).

    provider="replay" (or FOUREYES_REPLAY_FILE set) plays back recorded replies from a JSON list.
    That makes demos and CI checks deterministic and free; it is never a real model.
    """
    replay = os.environ.get("FOUREYES_REPLAY_FILE")
    if provider == "replay" or (replay and not provider):
        import json

        if not replay:
            raise RuntimeError("provider 'replay' needs FOUREYES_REPLAY_FILE pointing to a JSON list of replies")
        with open(replay) as fh:
            return ScriptedModel(json.load(fh), name="replay (recorded replies)")
    order = [provider] if provider else list(PROVIDERS)
    for p in order:
        key = os.environ.get(PROVIDERS[p]["key_env"])
        if key:
            return OpenAICompatModel(p, key, model or os.environ.get("FOUREYES_MODEL"))
    raise RuntimeError(
        "No API key found. Set GROQ_API_KEY (free at console.groq.com) "
        "or GEMINI_API_KEY (free at aistudio.google.com)."
    )
