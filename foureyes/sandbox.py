"""Run untrusted code + tests in an isolated subprocess and collect results.

Isolation used here (good enough for a demo, explained in docs/ARCHITECTURE.md):
  * fresh temporary directory per run, deleted afterwards
  * separate Python process with a wall-clock timeout
  * CPU-time and memory limits via `resource` (Linux/macOS)
  * an EMPTY environment, so API keys in the parent process never leak
    into user code
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

SOURCE_NAME = "solution.py"
TEST_NAME = "test_solution.py"

TIMEOUT_SECONDS = 15
CPU_SECONDS = 8
MEMORY_BYTES = 512 * 1024 * 1024


@dataclass
class TestResult:
    name: str
    outcome: str  # "passed" | "failed" | "error" | "skipped"
    message: str = ""


@dataclass
class RunResult:
    tests: list[TestResult] = field(default_factory=list)
    output: str = ""  # trimmed pytest output (tracebacks)
    timed_out: bool = False
    # line number -> list of test names that executed that line (solution.py only)
    coverage: dict[int, list[str]] = field(default_factory=dict)
    # test name -> pytest node id (repo mode), e.g. "tests/test_bonds.py::test_x"
    nodeids: dict[str, str] = field(default_factory=dict)

    @property
    def passed(self) -> list[str]:
        return [t.name for t in self.tests if t.outcome == "passed"]

    @property
    def failed(self) -> list[str]:
        return [t.name for t in self.tests if t.outcome in ("failed", "error")]

    @property
    def all_passed(self) -> bool:
        return bool(self.tests) and not self.failed and not self.timed_out

    def summary(self) -> str:
        if self.timed_out:
            return "timed out (possible infinite loop)"
        if not self.tests:
            return "no tests collected (syntax/import error?)"
        return f"{len(self.passed)}/{len(self.tests)} tests passing"


def _limit_resources() -> None:  # runs in the child before exec
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
    except (ImportError, ValueError, OSError):
        pass


def _clean_env() -> dict[str, str]:
    # Only what Python needs to start. Deliberately no API keys.
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1"}
    for key in ("PYTHONPATH", "LANG", "LC_ALL"):
        if key in os.environ:
            env[key] = os.environ[key]
    return env


def _parse_junit(path: Path) -> list[TestResult]:
    if not path.exists():
        return []
    results: list[TestResult] = []
    root = ET.parse(path).getroot()
    for case in root.iter("testcase"):
        name = case.get("name", "?")
        outcome, message = "passed", ""
        for tag in ("failure", "error", "skipped"):
            node = case.find(tag)
            if node is not None:
                outcome = {"failure": "failed", "error": "error", "skipped": "skipped"}[tag]
                message = (node.get("message") or "")[:500]
                break
        results.append(TestResult(name, outcome, message))
    return results


def _parse_coverage(path: Path) -> dict[int, list[str]]:
    """Read `coverage json --show-contexts` output -> {line: [test names]}."""
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    for fname, info in data.get("files", {}).items():
        if Path(fname).name == SOURCE_NAME:
            out: dict[int, list[str]] = {}
            for line, contexts in info.get("contexts", {}).items():
                # dynamic contexts look like "test_solution.test_add|run"
                names = sorted({c.split("|")[0].rsplit(".", 1)[-1] for c in contexts if c})
                if names:
                    out[int(line)] = names
            return out
    return {}


def run_tests(source: str, tests: str, with_coverage: bool = True) -> RunResult:
    """Write the two files to a temp dir and run pytest on them."""
    with tempfile.TemporaryDirectory(prefix="foureyes_") as tmp:
        work = Path(tmp)
        (work / SOURCE_NAME).write_text(source)
        (work / TEST_NAME).write_text(tests)
        junit = work / "junit.xml"
        pytest_args = [
            "-m", "pytest", TEST_NAME, "-q", "--tb=short", "-p", "no:cacheprovider",
            f"--junitxml={junit}",
        ]
        if with_coverage:
            (work / ".coveragerc").write_text(
                "[run]\ndynamic_context = test_function\n"
                f"include = {SOURCE_NAME}\n"
            )
            cmd = [sys.executable, "-m", "coverage", "run", "--rcfile=.coveragerc", *pytest_args]
        else:
            cmd = [sys.executable, *pytest_args]

        result = RunResult()
        try:
            proc = subprocess.run(
                cmd, cwd=work, env=_clean_env(), capture_output=True, text=True,
                timeout=TIMEOUT_SECONDS, preexec_fn=_limit_resources if os.name == "posix" else None,
            )
            result.output = (proc.stdout + proc.stderr)[-6000:]
            # Killed by a signal (e.g. SIGXCPU from the CPU limit) = runaway code.
            if proc.returncode < 0:
                result.timed_out = True
                result.output += "\n[KILLED: CPU or memory limit exceeded - possible infinite loop]"
        except subprocess.TimeoutExpired as exc:
            result.timed_out = True
            out = exc.stdout or ""
            if isinstance(out, bytes):
                out = out.decode(errors="replace")
            result.output = out[-3000:] + "\n[TIMEOUT]"

        result.tests = _parse_junit(junit)

        if with_coverage and not result.timed_out:
            cov_json = work / "coverage.json"
            subprocess.run(
                [sys.executable, "-m", "coverage", "json", "--rcfile=.coveragerc",
                 "--show-contexts", "-o", str(cov_json)],
                cwd=work, env=_clean_env(), capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
            )
            result.coverage = _parse_coverage(cov_json)
        return result
