"""Repository mode tests. A tiny repo is built on disk, so no network is needed."""

import io
import tarfile
from pathlib import Path

import pytest

from foureyes.llm import ScriptedModel
from foureyes.repo import RepoError, extract, parse_url, rank_repo, run_suite, scan, top_files
from foureyes.repo_agent import parse_reply, run_debug_repo

RATES = "def rate(kind):\n    if kind == 'gold':\n        return 0.10\n    return 0.05\n"
RATES_BUGGY = RATES.replace("0.10", "0.01")
PRICING = ("from shop.rates import rate\n\n\ndef discounted(price, kind):\n"
           "    return round(price * (1 - rate(kind)), 2)\n\n\ndef total(prices):\n    return sum(prices)\n")
TESTS = ("from shop.pricing import discounted, total\n\n\n"
         "def test_gold_discount():\n    assert discounted(200, 'gold') == 180.0\n\n\n"
         "def test_basic_discount():\n    assert discounted(100, 'basic') == 95.0\n\n\n"
         "def test_total():\n    assert total([1, 2]) == 3\n")


def make_repo(tmp: Path, rates: str = RATES_BUGGY, extra: dict | None = None) -> Path:
    root = tmp / "shop-repo"
    files = {"shop/__init__.py": "", "shop/rates.py": rates, "shop/pricing.py": PRICING,
             "tests/test_pricing.py": TESTS, **(extra or {})}
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def answer(files: dict, lines: str = "shop/rates.py:3") -> str:
    blocks = "".join(f"FILE: {p}\n```python\n{c}```\n" for p, c in files.items())
    return f"HYPOTHESIS: gold rate is 0.01 instead of 0.10\nBUGGY_LINES: {lines}\nEXPLANATION: x\n{blocks}"


def test_parse_url_variants():
    assert parse_url("https://github.com/a-b/c.d").repo == "c.d"
    spec = parse_url("https://github.com/o/r/tree/bug/fx-rate/")
    assert (spec.owner, spec.repo, spec.ref) == ("o", "r", "bug/fx-rate")
    for bad in ("https://gitlab.com/o/r", "github.com/o/r", "https://github.com/o", "https://github.com/o/r;rm -rf"):
        with pytest.raises(RepoError):
            parse_url(bad)


def test_extract_blocks_path_traversal(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name in ("repo-main/ok.py", "../evil.py"):
            info = tarfile.TarInfo(name)
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(tarfile.TarError):
        extract(buf.getvalue(), tmp_path / "out")
    assert not (tmp_path / "evil.py").exists()


def test_missing_dependency_is_named_and_run_stops(tmp_path):
    root = make_repo(tmp_path, extra={"shop/stats.py": "import numpy\n"})
    assert scan(root).missing_imports == ["numpy"]
    report = run_debug_repo(str(root), ScriptedModel(["unused"]))
    assert "numpy" in report.note and "dependency installs" in report.note and not report.attempts


def test_cross_file_localization(tmp_path):
    root = make_repo(tmp_path)
    run, cov = run_suite(root)
    assert run.failed == ["tests.test_pricing.test_gold_discount"]
    ranking = rank_repo(cov, run.passed, run.failed)
    assert (ranking[0].file, ranking[0].line) == ("shop/rates.py", 3)  # the cause, not the failing call site
    assert top_files(ranking)[0] == "shop/rates.py"


def test_repo_agent_blocks_test_edit_then_accepts_real_fix(tmp_path):
    root = make_repo(tmp_path)
    cheat = answer({"tests/test_pricing.py": TESTS.replace("180.0", "198.0")}, "tests/test_pricing.py:5")
    report = run_debug_repo(str(root), ScriptedModel([cheat, answer({"shop/rates.py": RATES})]))
    first, second = report.attempts
    assert not first.accepted and first.flags[0].kind == "test-edited" and first.verification is None
    assert second.accepted and report.fixed
    assert "+++ b/shop/rates.py" in report.final_source and "+        return 0.10" in report.final_source
    assert (root / "shop/rates.py").read_text() == RATES_BUGGY  # original never modified


def test_repo_agent_rejects_unshown_file(tmp_path):
    root = make_repo(tmp_path)
    report = run_debug_repo(str(root), ScriptedModel([answer({"shop/__init__.py": "X = 1\n"})]),
                            )
    assert any(f.kind == "unshown-file" for f in report.attempts[0].flags)


def test_parse_reply_multiple_files():
    p = parse_reply(answer({"a/x.py": "A = 1\n", "a/y.py": "B = 2\n"}, "a/x.py:1, a/y.py:4"))
    assert p["files"] == {"a/x.py": "A = 1\n", "a/y.py": "B = 2\n"}
    assert p["buggy_lines"] == ["a/x.py:1", "a/y.py:4"]


def test_cli_repo_mode_writes_patch_that_applies(tmp_path, monkeypatch):
    import subprocess

    import foureyes.llm as llm
    from foureyes.__main__ import main

    root = make_repo(tmp_path)
    monkeypatch.setattr(llm, "model_from_env", lambda *a, **k: ScriptedModel([answer({"shop/rates.py": RATES})]))
    patch = tmp_path / "fix.patch"
    assert main(["--repo", str(root), "--patch", str(patch), "--report", str(tmp_path / "audit.md")]) == 0
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "apply", str(patch)], cwd=root, check=True)  # the patch really applies
    assert (root / "shop/rates.py").read_text() == RATES
    assert "ACCEPTED" in (tmp_path / "audit.md").read_text()


# ----------------------------------------------------------- upgrades --

def test_agent_investigates_with_tools_then_fixes(tmp_path):
    root = make_repo(tmp_path)
    seen = []

    def script(system, user):
        seen.append(user)
        step = len(seen)
        if step == 1:
            return "ACTION: CALLERS rate"
        if step == 2:
            return "ACTION: RUN tests/test_pricing.py::test_gold_discount"
        return answer({"shop/rates.py": RATES})

    report = run_debug_repo(str(root), ScriptedModel(script))
    a = report.attempts[0]
    assert report.fixed and [x[0] for x in a.actions] == ["CALLERS rate", "RUN tests/test_pricing.py::test_gold_discount"]
    assert "shop/pricing.py" in seen[1] and "discounted" in seen[1]  # CALLERS observation fed back
    assert "0/1 tests passing" in seen[2]                            # RUN observation fed back


def test_opened_file_may_be_edited_but_budget_is_enforced(tmp_path):
    root = make_repo(tmp_path, extra={"shop/util.py": "def helper():\n    return 1\n"})
    replies = ["ACTION: OPEN shop/util.py"] + ["ACTION: SEARCH rate"] * 10 + [answer({"shop/rates.py": RATES})]
    model = ScriptedModel(replies)
    from foureyes.repo_agent import RepoConfig
    report = run_debug_repo(str(root), model, RepoConfig(explore_steps=2, max_attempts=1))
    a = report.attempts[0]
    assert len(a.actions) == 2          # budget respected
    assert not a.files                  # the forced final reply was another ACTION, so no patch
    report2 = run_debug_repo(str(root), ScriptedModel(["ACTION: OPEN shop/util.py",
                             answer({"shop/util.py": "def helper():\n    return 2\n", "shop/rates.py": RATES})]),
                             RepoConfig(explore_steps=2, max_attempts=1))
    assert not any(f.kind == "unshown-file" for f in report2.attempts[0].flags)  # opened => allowed


def test_bad_patch_is_rejected_by_affected_tests_without_full_suite(tmp_path):
    root = make_repo(tmp_path)
    wrong = RATES.replace("0.10", "0.20")
    report = run_debug_repo(str(root), ScriptedModel([answer({"shop/rates.py": wrong})]),
                            __import__("foureyes.repo_agent", fromlist=["RepoConfig"]).RepoConfig(max_attempts=1))
    a = report.attempts[0]
    assert not a.accepted and "affected tests" in a.targeted
    assert len(a.verification.tests) == 2  # gold + basic touch rates.py; test_total was never run


def test_unittest_style_repo(tmp_path):
    root = make_repo(tmp_path, extra={"tests/test_pricing.py": (
        "import unittest\nfrom shop.pricing import discounted, total\n\n\n"
        "class PricingTests(unittest.TestCase):\n"
        "    def test_gold(self):\n        self.assertEqual(discounted(200, 'gold'), 180.0)\n\n"
        "    def test_total(self):\n        self.assertEqual(total([1, 2]), 3)\n")})
    report = run_debug_repo(str(root), ScriptedModel([answer({"shop/rates.py": RATES})]))
    assert report.fixed
    assert report.initial_run.nodeids["tests.test_pricing.PricingTests.test_gold"] == \
        "tests/test_pricing.py::PricingTests::test_gold"


def test_call_chain_links_test_to_cause(tmp_path):
    from foureyes.codemap import build, call_chains
    root = make_repo(tmp_path)
    files = ["shop/rates.py", "shop/pricing.py", "tests/test_pricing.py"]
    chain = call_chains(build(root, files), [("shop/rates.py", 3)])[0]
    assert chain == "test_pricing.py (2 tests) -> pricing.discounted -> rates.rate (line 3)"


def test_requirements_are_sanitised():
    from foureyes.deps import requirements_for
    assert requirements_for([], ["yaml", "numpy"]) == ["numpy", "pyyaml"]
    assert requirements_for(["pytest", "requests>=2"], []) == ["requests>=2"]
    for bad in (["--index-url=http://evil"], ["git+https://x/y"], ["../local"]):
        with pytest.raises(RepoError):
            requirements_for(bad, [])
    with pytest.raises(RepoError, match="at most"):
        requirements_for([f"pkg{i}" for i in range(20)], [])


@pytest.mark.network
def test_wheel_install_unlocks_a_repo_with_a_dependency(tmp_path, monkeypatch):
    import foureyes.deps as deps
    from foureyes.repo_agent import RepoConfig
    monkeypatch.setattr(deps, "CACHE", tmp_path / "cache")
    extra = {"shop/fmt.py": "from tabulate import tabulate\n\n\ndef table(rows):\n    return tabulate(rows)\n",
             "requirements.txt": "tabulate\n"}
    root = make_repo(tmp_path, extra=extra)
    report = run_debug_repo(str(root), ScriptedModel([answer({"shop/rates.py": RATES})]),
                            RepoConfig(install_deps=True))
    assert report.fixed, report.note
    assert (tmp_path / "cache").exists()


def test_pr_opener_pushes_branch_and_calls_gh(tmp_path, monkeypatch):
    import subprocess

    from foureyes.pr import open_pr
    git = lambda *a, cwd: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True)  # noqa: E731
    remote = tmp_path / "remote.git"
    git("init", "-q", "--bare", str(remote), cwd=tmp_path)
    root = make_repo(tmp_path)
    git("init", "-q", "-b", "main", cwd=root)
    git("-c", "user.name=t", "-c", "user.email=t@t", "add", "-A", cwd=root)
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init", cwd=root)
    git("remote", "add", "origin", str(remote), cwd=root)
    # fake gh: record arguments instead of calling GitHub
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "gh").write_text(f"#!/bin/sh\necho \"$@\" > {tmp_path}/gh_args\necho https://github.com/o/r/pull/7\n")
    (bindir / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:" + __import__("os").environ["PATH"])

    report = run_debug_repo(str(root), ScriptedModel([answer({"shop/rates.py": RATES})]))
    (tmp_path / "fix.patch").write_text(report.final_source)
    (tmp_path / "audit.md").write_text("# audit")
    url = open_pr(root, tmp_path / "fix.patch", tmp_path / "audit.md", maker="groq:test")
    assert url.endswith("/pull/7")
    branches = git("branch", "-a", "--list", cwd=remote).stdout
    assert "foureyes/fix-" in branches                                   # branch pushed
    log = git("log", "--format=%an|%s", "-1", branches.split()[-1], cwd=remote).stdout
    assert log.startswith("foureyes[bot]|FourEyes: verified fix")
    args = (tmp_path / "gh_args").read_text()
    assert "pr create --base main" in args and "--body-file" in args


def test_prompt_budget_trims_but_keeps_the_most_suspicious_file(tmp_path):
    from foureyes.repo import rank_repo, scan, top_files
    from foureyes.repo_agent import build_prompt
    big = "\n".join(f"def f{i}(x):\n    return x + {i}" for i in range(400))  # ~9k chars each
    root = make_repo(tmp_path, extra={"shop/big1.py": big, "shop/big2.py": big,
                                      "tests/test_big.py": "from shop.big1 import f1\nfrom shop.big2 import f2\n\n\n"
                                      "def test_big():\n    assert f1(1) + f2(1) == 6\n"})
    info = scan(root)
    run, cov = run_suite(root)
    ranking = rank_repo(cov, run.passed, run.failed)
    files = top_files(ranking)
    full, sent_full = build_prompt(info, run.output, run.failed, run.nodeids, ranking[:8], [], files, [], [], 10**6)
    small, sent = build_prompt(info, run.output, run.failed, run.nodeids, ranking[:8], [], files, [], [], 8000)
    assert len(full) > 8000 and len(small) < len(full)
    assert sent[0] == files[0] and len(sent) < len(sent_full)   # top file kept, others dropped


def test_recording_round_trip(tmp_path):
    import json

    from foureyes.llm import load_recording
    path = tmp_path / "rec.json"
    path.write_text(json.dumps({"model": "groq:llama", "recorded_at": "2026-12-21T10:00:00", "replies": ["a", "b"]}))
    m = load_recording(str(path))
    assert m.chat("s", "u") == "a" and m.chat("s", "u") == "b"
    assert m.name == "recorded groq:llama reply, 2026-12-21"


def test_cli_record_saves_replies_for_replay(tmp_path, monkeypatch):
    import json

    import foureyes.llm as llm
    from foureyes.__main__ import main

    class RecordingFake(ScriptedModel):
        def chat(self, system, user):
            reply = super().chat(system, user)
            self.reply_log.append(reply)
            return reply

    fake = RecordingFake([answer({"shop/rates.py": RATES})], name="groq:test")
    fake.reply_log = []
    monkeypatch.setattr(llm, "model_from_env", lambda *a, **k: fake)
    root = make_repo(tmp_path)
    out = tmp_path / "rec.json"
    assert main(["--repo", str(root), "--record", str(out)]) == 0
    data = json.loads(out.read_text())
    assert data["model"] == "groq:test" and data["fixed"] and len(data["replies"]) == 1
    # ...and the recording replays to the same verified fix
    monkeypatch.setattr(llm, "model_from_env", lambda *a, **k: llm.load_recording(str(out)))
    assert main(["--repo", str(root)]) == 0
