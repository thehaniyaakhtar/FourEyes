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


def test_scan_rejects_third_party_imports(tmp_path):
    root = make_repo(tmp_path, extra={"shop/stats.py": "import numpy\n"})
    with pytest.raises(RepoError, match="numpy"):
        scan(root)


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
