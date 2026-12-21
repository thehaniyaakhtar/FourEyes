"""Check each configured provider key on its own, with one tiny request.

    python -m foureyes.doctor

Prints, per provider: OK (and the model that answered) or the exact error the provider
returned. Keys are never printed.
"""

from __future__ import annotations

import os
import re
import time

from .llm import FALLBACK_ORDER, PROVIDERS, OpenAICompatModel


def _clean(text: str) -> str:
    text = re.sub(r"(sk|gsk|AIza)[-_A-Za-z0-9]{8,}", "[key hidden]", text)
    return " ".join(text.split())[:400]


def check(provider: str, key: str) -> tuple[bool, str]:
    model = OpenAICompatModel(provider, key, max_retries=0, tpm_limit=0)
    t0 = time.time()
    try:
        reply = model.chat("Reply with exactly: OK", "Say OK.")
    except Exception as exc:
        status = getattr(exc, "status_code", "")
        return False, f"{type(exc).__name__} {status}: {_clean(str(exc))}"
    return True, f"model {model.model} answered {reply.strip()[:20]!r} in {time.time() - t0:.1f} s"


def available_models(provider: str, key: str) -> str:
    try:
        ids = sorted(m.id.removeprefix("models/") for m in
                     OpenAICompatModel(provider, key, max_retries=0, tpm_limit=0)._client.models.list())
    except Exception as exc:
        return f"(could not list: {type(exc).__name__})"
    chat = [i for i in ids if not any(x in i for x in ("whisper", "tts", "embed", "guard", "image", "orpheus",
                                                         "transcribe", "live", "aqa", "imagen", "veo"))]
    return ", ".join(chat[:40]) + (f" (+{len(chat) - 40} more)" if len(chat) > 40 else "")


def main() -> int:
    found = False
    ok_any = False
    for p in FALLBACK_ORDER:
        key = os.environ.get(PROVIDERS[p]["key_env"])
        if not key:
            print(f"{p:<11} not configured ({PROVIDERS[p]['key_env']} is empty)")
            continue
        found = True
        ok, detail = check(p, key.strip())
        ok_any |= ok
        print(f"{p:<11} {'OK  ' if ok else 'FAIL'} {detail}")
        print(f"{'':<11} models this key can use: {available_models(p, key.strip())}")
    if not found:
        print("No keys configured.")
    return 0 if ok_any else 1


if __name__ == "__main__":
    raise SystemExit(main())
