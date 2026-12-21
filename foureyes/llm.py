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
        "default_model": "openai/gpt-oss-120b",
        "preferred": ["openai/gpt-oss-120b", "llama-3.3-70b-versatile", "openai/gpt-oss-20b",
                      "qwen/qwen3.8-27b", "llama-3.1-8b-instant"],
        "key_env": "GROQ_API_KEY",
        "tpm": 8000,  # free-plan tokens per minute (check your account's limits page)
    },
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "default_model": "gemini-3-flash-preview",
        "preferred": ["gemini-3-flash-preview", "gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite",
                      "gemini-3.1-flash-lite", "gemini-2.5-flash", "gemini-2.5-flash-lite"],
        "key_env": "GEMINI_API_KEY",
    },
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "openrouter/free",  # OpenRouter's router that picks an available free model
        "key_env": "OPENROUTER_API_KEY",
        "tpm": None,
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
    max_retries: int = 5                  # SDK retries (honouring retry-after) before giving up

    def __post_init__(self) -> None:
        from openai import OpenAI  # imported lazily so tests don't need it

        cfg = PROVIDERS[self.provider]
        self.pinned = bool(self.model)  # a model the user chose explicitly is never swapped
        self.model = self.model or cfg["default_model"]
        if self.tpm_limit is None:
            env = os.environ.get("FOUREYES_TPM")
            self.tpm_limit = int(env) if env else cfg.get("tpm")
        self._window: list[tuple[float, int]] = []  # (timestamp, tokens) in the last minute
        # The SDK retries 429s itself and honours the server's retry-after header.
        self._client = OpenAI(api_key=self.api_key, base_url=cfg["base_url"], max_retries=self.max_retries,
                              timeout=90)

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

    def _alternatives(self) -> list[str]:
        """Preferred models this account can actually use, best first (asks the provider's /models)."""
        preferred = PROVIDERS[self.provider].get("preferred", [])
        try:
            offered = {m.id.removeprefix("models/") for m in self._client.models.list()}
        except Exception:
            offered = set(preferred)  # listing failed: just try the preference list
        return [m for m in preferred if m in offered and m not in self._tried]

    def chat(self, system: str, user: str) -> str:
        self._tried = getattr(self, "_tried", set())
        while True:
            try:
                return self._chat_once(system, user)
            except Exception as exc:
                # Model retired / not on this account (404) or overloaded (503): try the next good model.
                if getattr(exc, "status_code", None) not in (404, 503) or self.pinned:
                    raise
                self._tried.add(self.model)
                options = self._alternatives()
                if not options:
                    raise
                if self.notify:
                    self.notify(f"{self.provider}: {self.model} unavailable ({exc.status_code}); using {options[0]}")
                self.model = options[0]

    def _chat_once(self, system: str, user: str) -> str:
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


# Errors that mean "this provider can't serve us right now": rate limits, outages, timeouts,
# a bad key or a model that no longer exists. The fallback chain moves on when it sees one.
_SWITCH_STATUS = {401, 403, 404, 408, 409, 429, 500, 502, 503, 504}
_SWITCH_NAMES = {"RateLimitError", "APIConnectionError", "APITimeoutError", "InternalServerError",
                 "AuthenticationError", "PermissionDeniedError", "NotFoundError"}


def should_switch(exc: Exception) -> bool:
    return getattr(exc, "status_code", None) in _SWITCH_STATUS or type(exc).__name__ in _SWITCH_NAMES


@dataclass
class FallbackModel:
    """Several free providers behind one interface.

    Calls go to the current provider. If it is rate-limited, down, or rejects the key or model,
    the chain switches to the next provider straight away (no long waits) and stays there.
    Only if every provider fails does it wait briefly and go round once more.
    """

    models: list
    notify: Callable[[str], None] | None = None
    usage: Usage = field(default_factory=Usage)
    reply_log: list[str] = field(default_factory=list)
    rounds: int = 2
    pause: float = 20.0
    current: int = 0

    @property
    def name(self) -> str:
        return self.models[self.current].name

    @property
    def chain(self) -> str:
        return " -> ".join(m.name for m in self.models)

    def chat(self, system: str, user: str) -> str:
        errors: list[str] = []
        for round_ in range(self.rounds):
            for step in range(len(self.models)):
                i = (self.current + step) % len(self.models)
                model = self.models[i]
                if self.notify and hasattr(model, "notify"):
                    model.notify = self.notify
                try:
                    reply = model.chat(system, user)
                except Exception as exc:
                    if not should_switch(exc):
                        raise
                    errors.append(f"{model.name}: {type(exc).__name__}")
                    nxt = self.models[(i + 1) % len(self.models)]
                    if self.notify and len(self.models) > 1:
                        self.notify(f"{model.name} is unavailable ({type(exc).__name__}); switching to {nxt.name}")
                    continue
                self.current = i
                for k in ("calls", "prompt_tokens", "completion_tokens"):
                    setattr(self.usage, k, sum(getattr(m.usage, k) for m in self.models))
                self.reply_log.append(reply)
                return reply
            if round_ + 1 < self.rounds:
                if self.notify:
                    self.notify(f"Every provider is busy; trying again in {self.pause:.0f} s")
                time.sleep(self.pause)
        raise RuntimeError("All providers failed: " + "; ".join(errors[-6:]))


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
    provider = provider or os.environ.get("FOUREYES_PROVIDER") or None
    replay = os.environ.get("FOUREYES_REPLAY_FILE")
    if provider == "replay" or (replay and not provider):

        if not replay:
            raise RuntimeError("provider 'replay' needs FOUREYES_REPLAY_FILE pointing to a JSON list of replies")
        return load_recording(replay)
    if provider and provider != "auto":
        key = os.environ.get(PROVIDERS[provider]["key_env"])
        if key:
            return OpenAICompatModel(provider, key, model or os.environ.get("FOUREYES_MODEL"))
    else:
        chain = build_chain({p: os.environ.get(PROVIDERS[p]["key_env"]) for p in PROVIDERS})
        if chain:
            return chain
    raise RuntimeError(
        "No API key found. Set any of GROQ_API_KEY (console.groq.com), GEMINI_API_KEY "
        "(aistudio.google.com) or OPENROUTER_API_KEY (openrouter.ai). All have free, card-free keys."
    )


FALLBACK_ORDER = ["groq", "gemini", "openrouter", "openai"]


def build_chain(keys: dict[str, str | None], models: dict[str, str] | None = None):
    """One model per provider that has a key, in FALLBACK_ORDER. A single provider is returned as is."""
    members = []
    for p in FALLBACK_ORDER:
        if keys.get(p):
            # Few retries per provider: switching is faster than waiting out a rate limit.
            members.append(OpenAICompatModel(p, keys[p], (models or {}).get(p) or None,
                                             max_retries=1 if sum(bool(v) for v in keys.values()) > 1 else 5))
    if not members:
        return None
    return members[0] if len(members) == 1 else FallbackModel(members)
