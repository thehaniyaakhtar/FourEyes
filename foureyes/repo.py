"""Repository mode: download a public GitHub repo, run its tests, rank suspicious lines.

Deliberate limits (shown to users in the app and README):
  * public github.com repositories only, Python code tested with pytest
  * dependencies are NOT installed: the suite must run on the standard
    library + pytest. This keeps every run fast and avoids executing
    arbitrary install scripts. Missing imports are detected and reported.
  * download <= 2 MB, <= 150 Python files, test suite must finish in 60 s
"""

from __future__ import annotations

import ast
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .localize import FORMULAS
from .sandbox import RunResult, TestResult, _clean_env

MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024
MAX_PY_FILES = 150
SUITE_TIMEOUT = 60
SUITE_CPU = 45

LIMITS = [
    "Public GitHub repositories with Python code and pytest or unittest tests.",
    "Dependencies are off by default (standard library + pytest only). Turn on dependency installs to fetch "
    "pre-built wheels only: up to 8 packages, cached, and nothing is compiled or runs setup scripts.",
    f"Up to {MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB, {MAX_PY_FILES} Python files, and a test suite that "
    f"finishes within {SUITE_TIMEOUT} s. Patches are checked on the affected tests first, so bad ones fail fast.",
    "The model starts with the 3 most suspicious files and the call chain, and can open files, search, list "
    "callers or run single tests (2 actions by default) before proposing a fix. Prompts are kept under ~3.5k tokens and calls are paced to stay within free-tier rate limits.",
    "The web app returns a patch for you to apply. The GitHub Action can open a pull request, which a human "
    "merges. Nothing is ever merged automatically.",
]

_URL_RE = re.compile(
    r"^https?://(?:www\.)?github\.com/(?P<owner>[A-Za-z0-9-]{1,39})/(?P<repo>[A-Za-z0-9._-]{1,100}?)"
    r"(?:\.git)?(?:/tree/(?P<ref>[A-Za-z0-9._/-]{1,200}))?/?$"
)


class RepoError(Exception):
    """A problem the user can act on (bad URL, too big, missing dependency...)."""


@dataclass
class RepoSpec:
    owner: str
    repo: str
    ref: str | None = None

    @property
    def label(self) -> str:
        return f"{self.owner}/{self.repo}" + (f"@{self.ref}" if self.ref else "")


def parse_url(url: str) -> RepoSpec:
    m = _URL_RE.match(url.strip())
    if not m:
        raise RepoError("Use a link like https://github.com/owner/repo or "
                        "https://github.com/owner/repo/tree/branch-name")
    return RepoSpec(m["owner"], m["repo"], m["ref"].rstrip("/") if m["ref"] else None)


def download(spec: RepoSpec, dest: Path) -> Path:
    """Fetch the repo tarball and extract it safely into dest. Returns the repo root."""
    ref = spec.ref or "HEAD"
    url = f"https://github.com/{spec.owner}/{spec.repo}/archive/{ref}.tar.gz"
    req = urllib.request.Request(url, headers={"User-Agent": "FourEyes"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read(MAX_DOWNLOAD_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise RepoError(f"{spec.label} was not found. Is it public, and is the branch name right?") from exc
        if exc.code in (401, 403):
            raise RepoError(f"GitHub refused access to {spec.label} (HTTP {exc.code}). It may be private, "
                            "or GitHub's rate limit was hit; try again in a few minutes.") from exc
        raise RepoError(f"GitHub returned HTTP {exc.code} for {spec.label}.") from exc
    except urllib.error.URLError as exc:
        raise RepoError(f"Could not reach GitHub: {exc.reason}") from exc
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise RepoError(f"{spec.label} is larger than {MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB compressed.")
    return extract(data, dest)


def extract(data: bytes, dest: Path) -> Path:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        members = [m for m in tar.getmembers() if m.isfile() or m.isdir()]  # no links/devices
        tar.extractall(dest, members=members, filter="data")  # blocks ../ and absolute paths
    roots = [p for p in dest.iterdir() if p.is_dir()]
    if len(roots) != 1:
        raise RepoError("Unexpected archive layout.")
    return roots[0]


# ------------------------------------------------------------------- scanning --

def is_test_file(rel: str) -> bool:
    name = Path(rel).name
    parts = Path(rel).parts
    return name.startswith("test_") or name.endswith("_test.py") or "tests" in parts or name == "conftest.py"


@dataclass
class RepoInfo:
    root: Path
    source_files: list[str]
    test_files: list[str]
    declared_deps: list[str] = field(default_factory=list)
    missing_imports: list[str] = field(default_factory=list)  # third-party packages the code imports


_STDLIB = set(sys.stdlib_module_names) | {"pytest", "_pytest"}


def _declared_dependencies(root: Path) -> list[str]:
    deps: list[str] = []
    req = root / "requirements.txt"
    if req.exists():
        for line in req.read_text(errors="ignore").splitlines():
            line = line.split("#")[0].strip()
            if line and not line.startswith("-"):
                deps.append(re.split(r"[<>=!~\[; ]", line)[0])
    pyproject = root / "pyproject.toml"
    if pyproject.exists():
        m = re.search(r"dependencies\s*=\s*\[(.*?)\]", pyproject.read_text(errors="ignore"), re.DOTALL)
        if m:
            deps += [re.split(r"[<>=!~\[; ]", d.strip().strip("'\""))[0]
                     for d in m.group(1).split(",") if d.strip().strip("'\"")]
    return [d for d in deps if d and d.lower() not in {"pytest", "pytest-cov"}]


def _third_party_imports(root: Path, files: list[str]) -> set[str]:
    local = {p.stem for p in root.rglob("*.py")} | {p.name for p in root.rglob("*") if p.is_dir()}
    found: set[str] = set()
    for rel in files:
        try:
            tree = ast.parse((root / rel).read_text(errors="ignore"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            for n in names:
                top = n.split(".")[0]
                if top not in _STDLIB and top not in local:
                    found.add(top)
    return found


def scan(root: Path) -> RepoInfo:
    py = sorted(str(p.relative_to(root)) for p in root.rglob("*.py")
                if not any(part.startswith(".") or part in {"venv", ".venv", "build", "dist"}
                           for part in p.relative_to(root).parts))
    if not py:
        raise RepoError("No Python files found.")
    if len(py) > MAX_PY_FILES:
        raise RepoError(f"The repo has {len(py)} Python files; the limit is {MAX_PY_FILES}.")
    tests = [f for f in py if is_test_file(f)]
    if not [t for t in tests if Path(t).name != "conftest.py"]:
        raise RepoError("No pytest test files found (test_*.py or *_test.py).")
    return RepoInfo(root, [f for f in py if f not in tests], tests, _declared_dependencies(root),
                    sorted(_third_party_imports(root, py)))


# ------------------------------------------------------------------ running --

def _test_id(classname: str, name: str) -> str:
    return f"{classname}.{name.split('[')[0]}" if classname else name.split("[")[0]


_IGNORE = shutil.ignore_patterns(".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache")


def run_suite(root: Path, with_coverage: bool = True, select: list[str] | None = None,
              extra_path: Path | None = None) -> tuple[RunResult, dict[str, dict[int, list[str]]]]:
    """Run the whole suite on a throwaway copy. Returns results + {file: {line: [test ids]}}."""
    with tempfile.TemporaryDirectory(prefix="foureyes_repo_") as tmp:
        work = Path(tmp) / "repo"
        shutil.copytree(root, work, ignore=_IGNORE)
        junit = Path(tmp) / "junit.xml"
        env = _clean_env()
        env["PYTHONPATH"] = os.pathsep.join([str(work), str(work / "src")] + ([str(extra_path)] if extra_path else []))
        pytest_args = ["-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider", f"--junitxml={junit}",
                       "-o", "junit_family=xunit1", *(select or [])]
        rc = Path(tmp) / ".coveragerc"
        if with_coverage:
            rc.write_text(f"[run]\ndynamic_context = test_function\nsource = {work}\n")
            cmd = [sys.executable, "-m", "coverage", "run", f"--rcfile={rc}", f"--data-file={tmp}/.cov", *pytest_args]
        else:
            cmd = [sys.executable, *pytest_args]

        result = RunResult()
        try:
            proc = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True,
                                  timeout=SUITE_TIMEOUT, preexec_fn=_suite_limits if os.name == "posix" else None)
            result.output = (proc.stdout + proc.stderr)[-8000:]
            if proc.returncode < 0:
                result.timed_out = True
                result.output += "\n[KILLED: CPU or memory limit exceeded]"
        except subprocess.TimeoutExpired:
            result.timed_out = True
            result.output = f"[TIMEOUT: the test suite took longer than {SUITE_TIMEOUT} s]"

        # junit with full ids so we can match coverage contexts
        tests: list[TestResult] = []
        if junit.exists():
            import xml.etree.ElementTree as ET
            for case in ET.parse(junit).getroot().iter("testcase"):
                tid = _test_id(case.get("classname", ""), case.get("name", "?"))
                parsed = _parse_junit_case(case)
                tests.append(TestResult(tid, parsed[0], parsed[1]))
                if case.get("file"):
                    result.nodeids[tid] = _nodeid(case.get("file"), case.get("classname", ""),
                                                  case.get("name", "?"))
        result.tests = _merge_params(tests)

        coverage: dict[str, dict[int, list[str]]] = {}
        if with_coverage and not result.timed_out:
            out = Path(tmp) / "cov.json"
            subprocess.run([sys.executable, "-m", "coverage", "json", f"--rcfile={rc}", f"--data-file={tmp}/.cov",
                            "--show-contexts", "-o", str(out)],
                           cwd=work, env=env, capture_output=True, text=True, timeout=SUITE_TIMEOUT)
            if out.exists():
                import json
                for fname, info in json.loads(out.read_text()).get("files", {}).items():
                    rel = os.path.relpath(fname, work) if os.path.isabs(fname) else fname
                    if is_test_file(rel):
                        continue
                    lines: dict[int, list[str]] = {}
                    for ln, ctxs in info.get("contexts", {}).items():
                        ids = sorted({c.split("|")[0] for c in ctxs if c})
                        if ids:
                            lines[int(ln)] = ids
                    if lines:
                        coverage[rel] = lines
        return result, _align_ids(coverage, [t.name for t in result.tests])


def _align_ids(coverage: dict[str, dict[int, list[str]]], test_ids: list[str]) -> dict[str, dict[int, list[str]]]:
    """Map coverage context names onto pytest's junit ids.

    pytest reports `tests.test_bonds.test_x`; coverage may record `test_bonds.test_x` depending
    on import mode. Match on the longest shared dotted suffix.
    """
    by_suffix: dict[str, set[str]] = {}
    for tid in test_ids:
        parts = tid.split(".")
        for i in range(len(parts)):
            by_suffix.setdefault(".".join(parts[i:]), set()).add(tid)

    def resolve(ctx: str) -> str | None:
        parts = ctx.split(".")
        for i in range(len(parts)):
            hits = by_suffix.get(".".join(parts[i:]))
            if hits and len(hits) == 1:
                return next(iter(hits))
        return None

    out: dict[str, dict[int, list[str]]] = {}
    for file, lines in coverage.items():
        mapped = {ln: sorted({r for c in ids if (r := resolve(c))}) for ln, ids in lines.items()}
        mapped = {ln: ids for ln, ids in mapped.items() if ids}
        if mapped:
            out[file] = mapped
    return out


def _nodeid(file: str, classname: str, name: str) -> str:
    """Rebuild a runnable pytest node id: file.py::Class::test (parametrization dropped)."""
    module = Path(file).stem
    parts = classname.split(".")
    classes = parts[parts.index(module) + 1:] if module in parts else []
    return "::".join([file, *classes, name.split("[")[0]])


def _suite_limits() -> None:
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (SUITE_CPU, SUITE_CPU))
        resource.setrlimit(resource.RLIMIT_AS, (1024 * 1024 * 1024,) * 2)
    except (ImportError, ValueError, OSError):
        pass


def _parse_junit_case(case) -> tuple[str, str]:
    for tag, outcome in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
        node = case.find(tag)
        if node is not None:
            return outcome, (node.get("message") or "")[:500]
    return "passed", ""


def _merge_params(tests: list[TestResult]) -> list[TestResult]:
    """Parametrized cases share a coverage context; a function fails if any case fails."""
    merged: dict[str, TestResult] = {}
    rank = {"passed": 0, "skipped": 0, "failed": 2, "error": 2}
    for t in tests:
        cur = merged.get(t.name)
        if cur is None or rank[t.outcome] > rank[cur.outcome]:
            merged[t.name] = t
    return list(merged.values())


# --------------------------------------------------------------- localizing --

@dataclass
class FileLineScore:
    file: str
    line: int
    score: float
    ef: int
    ep: int


def rank_repo(coverage: dict[str, dict[int, list[str]]], passed: list[str], failed: list[str],
              formula: str = "ochiai") -> list[FileLineScore]:
    fn = FORMULAS[formula]
    p, f = set(passed), set(failed)
    out: list[FileLineScore] = []
    for file, lines in coverage.items():
        for line, ids in lines.items():
            s = set(ids)
            ef, ep = len(s & f), len(s & p)
            out.append(FileLineScore(file, line, fn(ef, ep, len(f) - ef, len(p) - ep), ef, ep))
    out.sort(key=lambda x: (-x.score, x.file, x.line))
    return out


def rank_of_file_line(target: tuple[str, int], ranking: list[FileLineScore]) -> int | None:
    """1-based rank of a file:line, pessimistic on ties (standard in SBFL evaluation)."""
    for s in ranking:
        if (s.file, s.line) == tuple(target):
            higher = sum(1 for r in ranking if r.score > s.score)
            same = sum(1 for r in ranking if r.score == s.score)
            return higher + same
    return None


def top_files(ranking: list[FileLineScore], k: int = 3) -> list[str]:
    files: list[str] = []
    for s in ranking:
        if s.score <= 0:
            break
        if s.file not in files:
            files.append(s.file)
        if len(files) == k:
            break
    return files

