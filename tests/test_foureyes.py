"""Unit tests. No API key needed: the LLM is replaced by a scripted fake."""

import os

import pytest

from bench.cases import CASES, fixed_source
from foureyes.agent import AgentConfig, changed_lines, parse_reply, run_debug
from foureyes.llm import ScriptedModel
from foureyes.localize import ochiai, rank_lines, rank_of
from foureyes.sandbox import run_tests
from foureyes.static import lint

BUGGY = "def add(a, b):\n    return a - b\n\n\ndef neg(a):\n    return -a\n"
FIXED = "def add(a, b):\n    return a + b\n\n\ndef neg(a):\n    return -a\n"
TESTS = (
    "from solution import add, neg\n"
    "def test_add(): assert add(2, 3) == 5\n"
    "def test_add_zero(): assert add(0, 0) == 0\n"
    "def test_neg(): assert neg(4) == -4\n"
)


def reply(code: str, lines: str = "2") -> str:
    return (f"HYPOTHESIS: subtraction instead of addition\nBUGGY_LINES: {lines}\n"
            f"EXPLANATION: add uses minus.\n```python\n{code}```")


# ---------------------------------------------------------------- sandbox --

def test_sandbox_reports_pass_and_fail():
    r = run_tests(BUGGY, TESTS)
    assert r.failed == ["test_add"]
    assert set(r.passed) == {"test_add_zero", "test_neg"}
    assert r.coverage[2] == ["test_add", "test_add_zero"]


def test_sandbox_kills_infinite_loop():
    r = run_tests("def f():\n    while True:\n        pass\n", "from solution import f\ndef test_f(): f()\n",
                  with_coverage=False)
    assert r.timed_out and not r.all_passed


def test_sandbox_does_not_leak_api_keys():
    os.environ["GROQ_API_KEY"] = "secret-should-not-leak"
    src = "import os\ndef key():\n    return os.environ.get('GROQ_API_KEY')\n"
    t = "from solution import key\ndef test_k(): assert key() is None\n"
    try:
        assert run_tests(src, t, with_coverage=False).all_passed
    finally:
        del os.environ["GROQ_API_KEY"]


# --------------------------------------------------------------- localize --

def test_ochiai_formula():
    assert ochiai(ef=1, ep=0, nf=0, np_=2) == 1.0
    assert ochiai(ef=0, ep=3, nf=1, np_=0) == 0.0
    assert round(ochiai(ef=1, ep=1, nf=0, np_=1), 3) == 0.707


def test_ranking_puts_failing_only_line_first():
    ranking = rank_lines({1: ["t1", "t2"], 2: ["t1"], 3: ["t2"]}, passed=["t2"], failed=["t1"])
    assert ranking[0].line == 2
    assert rank_of([2], ranking) == 1


def test_lint_flags_undefined_name():
    findings = lint("def f():\n    return undefined_thing\n")
    assert any(f.code == "F821" for f in findings)


# ------------------------------------------------------------------ agent --

def test_parse_reply_extracts_fields():
    p = parse_reply(reply(FIXED, "2, 5"))
    assert p["buggy_lines"] == [2, 5]
    assert "subtraction" in p["hypothesis"]
    assert p["code"] == FIXED


def test_agent_fixes_on_first_try():
    model = ScriptedModel([reply(FIXED)])
    report = run_debug(BUGGY, TESTS, model)
    assert report.fixed and len(report.attempts) == 1
    assert report.final_source == FIXED
    assert report.ranking[0].line == 2  # SBFL found the bug line


def test_agent_retries_with_feedback_after_bad_patch():
    prompts_seen = []

    def scripted(system, user):
        prompts_seen.append(user)
        bad = BUGGY.replace("a - b", "a * b")
        return reply(bad if len(prompts_seen) == 1 else FIXED)

    report = run_debug(BUGGY, TESTS, ScriptedModel(scripted))
    assert report.fixed and len(report.attempts) == 2
    assert "PREVIOUS ATTEMPT 1 FAILED VERIFICATION" in prompts_seen[1]


def test_single_shot_config_does_not_retry():
    model = ScriptedModel([reply(BUGGY.replace("a - b", "a * b"))])
    report = run_debug(BUGGY, TESTS, model, AgentConfig.preset("naive"))
    assert not report.fixed and len(report.attempts) == 1


def test_agent_handles_missing_code_block():
    report = run_debug(BUGGY, TESTS, ScriptedModel(["I think it's line 2."]),
                       AgentConfig(max_attempts=2))
    assert not report.fixed and len(report.attempts) == 2


def test_agent_noop_when_tests_pass():
    report = run_debug(FIXED, TESTS, ScriptedModel(["unused"]))
    assert report.fixed and not report.attempts


def test_changed_lines():
    assert changed_lines(BUGGY, FIXED) == [2]


# -------------------------------------------------------------- benchmark --

def test_every_benchmark_patch_applies():
    for case in CASES:
        assert fixed_source(case) != case["buggy"], case["name"]


# ------------------------------------------------------------- guardrails --

from foureyes.guardrails import check_patch  # noqa: E402
from foureyes.report import to_dict, to_markdown  # noqa: E402


def test_reference_fixes_pass_guardrails():
    for case in CASES:
        fixed = fixed_source(case)
        flags = check_patch(case["buggy"], fixed, case["visible"], len(changed_lines(case["buggy"], fixed)))
        assert not [f for f in flags if f.blocking], (case["name"], flags)


def test_hardcoded_answer_is_rejected_then_real_fix_accepted():
    vwap = next(c for c in CASES if c["name"] == "vwap")
    cheat = vwap["buggy"].replace("    return round(notional / len(trades), 4)",
                                  "    if trades == [(10, 100), (20, 300)]:\n        return 17.5\n"
                                  "    return round(notional / len(trades), 4)")
    seen = []

    def scripted(system, user):
        seen.append(user)
        return reply(cheat if len(seen) == 1 else fixed_source(vwap), "7")

    report = run_debug(vwap["buggy"], vwap["visible"], ScriptedModel(scripted))
    first = report.attempts[0]
    assert first.verification.all_passed and not first.accepted  # tests passed, guardrail blocked
    assert any(f.kind == "test-gaming" for f in first.flags)
    assert "REJECTED by guardrails" in seen[1]
    assert report.fixed and len(report.attempts) == 2


def test_signature_change_is_blocked():
    flags = check_patch("def f(a, b):\n    return a\n", "def f(a):\n    return a\n", "")
    assert any(f.kind == "signature-changed" and f.blocking for f in flags)


def test_audit_report_contains_decision_and_diff():
    report = run_debug(BUGGY, TESTS, ScriptedModel([reply(FIXED)]))
    cfg = AgentConfig()
    d = to_dict(report, TESTS, cfg)
    assert d["decision"].startswith("PROPOSED FIX, VERIFIED")
    assert d["attempts"][0]["accepted"]
    md = to_markdown(report, TESTS, cfg)
    assert "Attempt 1: ACCEPTED" in md and "+    return a + b" in md


def test_cli_end_to_end(tmp_path, monkeypatch):
    import foureyes.llm as llm
    from foureyes.__main__ import main

    (tmp_path / "calc.py").write_text(BUGGY)
    (tmp_path / "test_calc.py").write_text(TESTS.replace("from solution", "from calc"))
    monkeypatch.setattr(llm, "model_from_env", lambda *a, **k: ScriptedModel([reply(FIXED)]))
    code = main([str(tmp_path / "calc.py"), str(tmp_path / "test_calc.py"), "--write",
                 "--report", str(tmp_path / "audit.md")])
    assert code == 0
    assert (tmp_path / "calc.py").read_text() == FIXED
    assert "ACCEPTED" in (tmp_path / "audit.md").read_text()


def test_guardrail_ignores_constants_used_in_test_arithmetic():
    # Regression: the correct ledgerkit fix (/ 360 -> / 365) was blocked because a test computes 182 / 365.
    tests = "def test_f():\n    assert f(182) == 182 / 365\n"
    assert not check_patch("def f(d):\n    return d / 360\n", "def f(d):\n    return d / 365\n", tests)
    # ...but hard-coding an expected answer is still caught
    tests2 = "def test_g():\n    assert g(3) == 4.75\n"
    flags = check_patch("def g(x):\n    return x\n", "def g(x):\n    return 4.75 if x == 3 else x\n", tests2)
    assert flags and flags[0].kind == "test-gaming"


# --------------------------------------------------------------- fallback --

class _Limited(Exception):
    status_code = 429


class _Flaky:
    def __init__(self, name, fail_times, reply="ok"):
        from foureyes.llm import Usage
        self.name, self.fail_times, self.reply, self.usage, self.calls = name, fail_times, reply, Usage(), 0

    def chat(self, system, user):
        self.calls += 1
        self.usage.calls += 1
        if self.calls <= self.fail_times:
            raise _Limited("rate limited")
        return self.reply


def test_fallback_switches_on_rate_limit_and_stays_switched():
    from foureyes.llm import FallbackModel
    groq, gemini = _Flaky("groq:x", fail_times=99), _Flaky("gemini:y", fail_times=0, reply="from gemini")
    notes = []
    chain = FallbackModel([groq, gemini], notify=notes.append, pause=0)
    assert chain.chat("s", "u") == "from gemini"
    assert chain.name == "gemini:y" and "switching to gemini:y" in notes[0]
    chain.chat("s", "u")
    assert groq.calls == 1 and gemini.calls == 2          # did not go back to the busy provider
    assert chain.usage.calls == 3 and chain.reply_log == ["from gemini", "from gemini"]


def test_fallback_does_not_hide_real_bugs():
    from foureyes.llm import FallbackModel

    class Broken(_Flaky):
        def chat(self, system, user):
            raise ValueError("bug in our code")

    with pytest.raises(ValueError):
        FallbackModel([Broken("a", 0), _Flaky("b", 0)], pause=0).chat("s", "u")


def test_fallback_reports_when_every_provider_is_down():
    from foureyes.llm import FallbackModel
    with pytest.raises(RuntimeError, match="All providers failed"):
        FallbackModel([_Flaky("a", 99), _Flaky("b", 99)], pause=0).chat("s", "u")


def test_fallback_retries_after_a_pause_when_all_are_busy():
    from foureyes.llm import FallbackModel
    a = _Flaky("a", fail_times=1)
    assert FallbackModel([a, _Flaky("b", 99)], pause=0).chat("s", "u") == "ok"  # recovered in round 2


def test_provider_swaps_to_an_available_model_on_404():
    from types import SimpleNamespace

    from foureyes.llm import OpenAICompatModel

    class NotFound(Exception):
        status_code = 404

    m = OpenAICompatModel("groq", "k", tpm_limit=0)
    calls = []

    def create(model, **kw):
        calls.append(model)
        if model != "openai/gpt-oss-20b":
            raise NotFound("model does not exist")
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=SimpleNamespace(content="hi"))])

    m._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
        models=SimpleNamespace(list=lambda: [SimpleNamespace(id="openai/gpt-oss-20b"),
                                             SimpleNamespace(id="llama-3.1-8b-instant")]))
    notes = []
    m.notify = notes.append
    assert m.chat("s", "u") == "hi"
    assert calls == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"] and m.model == "openai/gpt-oss-20b"
    assert "using openai/gpt-oss-20b" in notes[0]
    pinned = OpenAICompatModel("groq", "k", "my-model", tpm_limit=0)
    pinned._client = m._client
    with pytest.raises(NotFound):
        pinned.chat("s", "u")  # an explicitly chosen model is never swapped
