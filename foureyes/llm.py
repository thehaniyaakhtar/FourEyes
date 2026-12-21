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
        "tpm": 8000,  # free-plan tokens per minute (check your account's limits page)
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


def estimate_tokens(text: str) -> int:
    return len(text) // 4 + 1


@dataclass
class OpenAICompatModel:
    provider: str
    api_key: str
    model: str | None = None
    temperature: float = 0.2
    usage: Usage = field(default_factory=Usage)
    tpm_limit: int | None = None          # pace calls to stay under this tokens-per-minute budget
    reply_reserve: int = 1200             # tokens assumed for each reply when pacing
    notify: Callable[[str], None] | None = None  # called with a message when we wait for the rate limit
    reply_log: list[str] = field(default_factory=list)  # every reply, for recording runs

    def __post_init__(self) -> None:
        from openai import OpenAI  # imported lazily so tests don't need it

        cfg = PROVIDERS[self.provider]
        self.model = self.model or cfg["default_model"]
        if self.tpm_limit is None:
            env = os.environ.get("FOUREYES_TPM")
            self.tpm_limit = int(env) if env else cfg.get("tpm")
        self._window: list[tuple[float, int]] = []  # (timestamp, tokens) in the last minute
        # The SDK retries 429s itself and honours the server's retry-after header.
        self._client = OpenAI(api_key=self.api_key, base_url=cfg["base_url"], max_retries=5, timeout=90)

    def _pace(self, tokens: int) -> None:
        if not self.tpm_limit:
            return
        tokens = min(tokens, self.tpm_limit)
        while True:
            now = time.time()
            self._window = [(t, n) for t, n in self._window if now - t < 60]
            used = sum(n for _, n in self._window)
            if used + tokens <= self.tpm_limit or not self._window:
                break
            wait = 60 - (now - self._window[0][0]) + 0.5
            if self.notify:
                self.notify(f"Waiting {wait:.0f} s to stay within the free tier's tokens-per-minute limit")
            time.sleep(max(wait, 0.5))
        self._window.append((time.time(), tokens))

    @property
    def name(self) -> str:
        return f"{self.provider}:{self.model}"

    def chat(self, system: str, user: str) -> str:
        self._pace(estimate_tokens(system + user) + self.reply_reserve)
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
        reply = resp.choices[0].message.content or ""
        self.reply_log.append(reply)
        return reply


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


def load_recording(path: str) -> "ScriptedModel":
    """Load recorded replies: a plain JSON list, or {"model", "recorded_at", "replies": [...]}."""
    import json

    with open(path) as fh:
        data = json.load(fh)
    if isinstance(data, list):
        return ScriptedModel(data, name="replay (recorded replies)")
    label = f"recorded {data.get('model', 'model')} reply, {data.get('recorded_at', '')[:10]}".strip(", ")
    return ScriptedModel(data["replies"], name=label)


def model_from_env(provider: str | None = None, model: str | None = None):
    """Pick the first provider whose API key is set (or the one requested).

    provider="replay" (or FOUREYES_REPLAY_FILE set) plays back recorded replies from a JSON list.
    That makes demos and CI checks deterministic and free; it is never a real model.
    """
    replay = os.environ.get("FOUREYES_REPLAY_FILE")
    if provider == "replay" or (replay and not provider):

        if not replay:
            raise RuntimeError("provider 'replay' needs FOUREYES_REPLAY_FILE pointing to a JSON list of replies")
        return load_recording(replay)
    order = [provider] if provider else list(PROVIDERS)
    for p in order:
        key = os.environ.get(PROVIDERS[p]["key_env"])
        if key:
            return OpenAICompatModel(p, key, model or os.environ.get("FOUREYES_MODEL"))
    raise RuntimeError(
        "No API key found. Set GROQ_API_KEY (free at console.groq.com) "
        "or GEMINI_API_KEY (free at aistudio.google.com)."
    )
