"""FourEyes web app.  Run locally with:  streamlit run app.py"""

from __future__ import annotations

import json
import os
from pathlib import Path

import streamlit as st

from bench.cases import CASES
from foureyes import ui
from foureyes.agent import AgentConfig, debug
from foureyes import recordings
from foureyes.llm import FALLBACK_ORDER, PROVIDERS, OpenAICompatModel, build_chain, load_recording
from foureyes.report import run_id, to_json, to_markdown
from foureyes.repo import LIMITS
from foureyes.repo_agent import RepoConfig, debug_repo

ROOT = Path(__file__).parent
RESULTS = ROOT / "bench" / "results"
MAX_LINES = 300
MAX_RUNS_PER_SESSION = 15  # protects the free-tier API quota on the public demo

st.set_page_config(page_title="FourEyes: a second pair of eyes for AI-written fixes", page_icon="👓", layout="wide")
st.markdown(ui.CSS, unsafe_allow_html=True)


def secret(name: str) -> str | None:
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:  # no secrets file when running locally
        pass
    return os.environ.get(name)


def load_json(name: str) -> dict | None:
    p = RESULTS / name
    return json.loads(p.read_text()) if p.exists() else None


sbfl = load_json("sbfl.json")
agent_res = load_json("agent.json")
n_cases = len(CASES)
n_hidden = sum(c["hidden"].count("def test_") for c in CASES)

# ------------------------------------------------------------------ sidebar --

with st.sidebar:
    st.markdown("### Model")
    available = [p for p in FALLBACK_ORDER if secret(PROVIDERS[p]["key_env"])]
    provider = st.selectbox("Provider", ["auto"] + list(PROVIDERS),
                            format_func=lambda p: "Auto: use every free key, switch if one is busy" if p == "auto" else p)
    if provider == "auto":
        model_name, user_key = "", ""
        st.caption("Order: " + (" → ".join(available) if available else "no keys configured")
                   + ". If a provider is rate-limited or down, FourEyes moves to the next one immediately.")
    else:
        model_name = st.text_input("Model ID", value=secret("FOUREYES_MODEL") or PROVIDERS[provider]["default_model"])
        user_key = st.text_input("Your own API key (optional)", type="password",
                                 help="Used for this browser session only and never stored.")
    st.markdown("### Agent")
    max_attempts = st.slider("Attempts before giving up", 1, 5, 3)
    use_test_output = st.checkbox("Show the model real test failures", True)
    use_lint = st.checkbox("Show the model static analysis", True)
    use_sbfl = st.checkbox("Show the model suspicious lines", True)
    st.caption("Untick all three and set attempts to 1 to see the plain "
               "\"paste it into a chatbot\" baseline.")

# --------------------------------------------------------------------- hero --

stats = [("Seeded bugs, mostly finance logic", str(n_cases)),
         ("Hidden tests the agent never sees", str(n_hidden))]
if agent_res and "foureyes" in agent_res.get("configs", {}):
    c = agent_res["configs"]["foureyes"]
    stats.append(("Fixed and correct on hidden tests", f"{c['correct']}/{c['n']}"))
if sbfl:
    stats.append(("Bugs ranked top 3 by statistics alone",
                  f"{sbfl['summary']['ochiai']['top3']}/{sbfl['n']}"))
stats.append(("Guardrail checks on every patch", "3"))
st.html(ui.hero(stats, model_name or PROVIDERS[(available or ["groq"])[0] if provider == "auto" else provider]["default_model"]))

tab_repo, tab_debug, tab_bench, tab_how = st.tabs(["Fix a GitHub repo", "Debug a snippet", "Benchmark", "How it works"])

DEMOS = {
    "ledgerkit (main): bond accrued interest is wrong": "https://github.com/thehaniyaakhtar/ledgerkit",
    "ledgerkit (bug/fx-cross-rate): currency conversion is wrong":
        "https://github.com/thehaniyaakhtar/ledgerkit/tree/bug/fx-cross-rate",
    "ledgerkit (bug/var-off-by-one): Value-at-Risk is understated":
        "https://github.com/thehaniyaakhtar/ledgerkit/tree/bug/var-off-by-one",
    "My own repo": "",
}

# Public demo lock. Code we run shares the server with the app's API key, and a process-level
# sandbox can't fully hide that key from determined code on shared hosting. So when this deployment
# has its own key, only the built-in examples and demo repos run. Your own code runs locally, in the
# GitHub Action, or on a deployment without a server key (visitors then bring their own keys).
SERVER_KEY = any(secret(PROVIDERS[p]["key_env"]) for p in PROVIDERS)
ALLOW_CUSTOM = (secret("FOUREYES_ALLOW_CUSTOM_CODE") or "").lower() == "true" or not SERVER_KEY
LOCK_NOTE = ("<div class='fp-lock'><b>Public demo:</b> this deployment only runs its built-in examples. Running "
             "unknown code on shared hosting next to the demo's API key isn't safe, so to debug your own code, "
             "run FourEyes locally or add the GitHub Action to your repo.</div>")


def get_model(recording: dict | None = None):
    if recording:
        return load_recording(recording["path"])  # replayed replies cost nothing, so no run limit
    if provider == "auto":
        model = build_chain({p: secret(PROVIDERS[p]["key_env"]) for p in PROVIDERS})
    else:
        key = user_key.strip() or secret(PROVIDERS[provider]["key_env"])
        model = OpenAICompatModel(provider, key, model_name.strip() or None) if key else None
    if model is None:
        st.error("No API key configured. Free, card-free keys: console.groq.com/keys, aistudio.google.com/apikey "
                 "or openrouter.ai/keys. Demos with a recording can still use Replay recorded run.")
        return None
    st.session_state.runs = st.session_state.get("runs", 0) + 1
    model.notify = lambda msg: st.toast(msg)
    return model


def replay_caption(rec: dict) -> str:
    return (f"Replays {rec['model']} replies recorded on {rec['recorded_at']}. The repo download, tests, ranking "
            "and verification still run live.")


# ---------------------------------------------------------------------- repo --

with tab_repo:
    st.html("<div class='fp-section'>Fix a GitHub repo</div>"
            "<p class='fp-sub'>Paste a link to a public repository. FourEyes runs its test suite, finds the most "
            "suspicious lines across every file, and returns a verified patch for you to review.</p>"
            "<div class='fp-sheet'><h3>What repo mode can handle</h3>" + ui.limits(LIMITS) + "</div>")
    demo_names = list(DEMOS) if ALLOW_CUSTOM else [d for d in DEMOS if DEMOS[d]]
    if not ALLOW_CUSTOM:
        st.html(LOCK_NOTE)
    demo = st.selectbox("Try a demo repo with a planted bug" + (", or use your own" if ALLOW_CUSTOM else ""),
                        demo_names)
    repo_url = st.text_input("GitHub link", value=DEMOS[demo], key=f"url_{demo}", disabled=not ALLOW_CUSTOM,
                             placeholder="https://github.com/owner/repo or .../tree/branch")
    o1, o2 = st.columns(2)
    explore_on = o1.toggle("Let the model investigate (up to 2 actions)", value=True,
                           help="Open files, search the code, list callers or run single tests before proposing a fix.")
    deps_on = o2.toggle("Install dependencies (pre-built wheels only)", value=False,
                        help="Up to 8 packages, cached between runs. Packages that need compiling are refused.")
    runs = st.session_state.setdefault("runs", 0)
    limit_hit = runs >= MAX_RUNS_PER_SESSION and not user_key
    rec_repo = recordings.available(repo_url) if repo_url.strip() else None
    b1, b2, _ = st.columns([1, 1, 3])
    go_repo = b1.button("Find and fix the bug", type="primary", disabled=limit_hit or not repo_url.strip(),
                        key="go_repo")
    replay_repo = b2.button("Replay recorded run", key="replay_repo", disabled=rec_repo is None,
                            help="Available for demos that have a recorded run.")
    if rec_repo:
        st.caption(replay_caption(rec_repo))
    if limit_hit:
        st.info("This demo session has used its free runs. Add your own API key in the sidebar to keep going.")
    if (go_repo or replay_repo) and not ALLOW_CUSTOM and repo_url.strip() not in DEMOS.values():
        st.error("This public demo only runs its built-in demo repos.")
        go_repo = replay_repo = False

    if (go_repo or replay_repo) and (model := get_model(rec_repo if replay_repo else None)):
        cfg = RepoConfig(max_attempts=max_attempts, explore_steps=2 if explore_on else 0, install_deps=deps_on)
        states, notes = ["active", "", "", "", ""], ["downloading…", "", "", "", ""]
        step_slot, ev_slot = st.empty(), st.empty()
        parts: list[str] = []
        report = None
        source_text: dict[str, str] = {}

        def stage(i: int, state: str, note: str = "") -> None:
            states[i], notes[i] = state, note
            step_slot.html(ui.steps(states, notes, ui.REPO_STAGES))

        stage(0, "active", "downloading…")
        for ev in debug_repo(repo_url.strip(), model, cfg):
            kind = ev["type"]
            if kind == "repo":
                info = ev["info"]
                stage(0, "done", f"{len(info.source_files)} source, {len(info.test_files)} test files")
                stage(1, "active", "running…")
                source_text = {f: (info.root / f).read_text(errors="ignore") for f in info.source_files}
            elif kind == "initial_run":
                r = ev["run"]
                stage(1, "done" if r.tests else "failed", r.summary())
                failing = "".join(f"<dt>{ui.e(t.name.split('.')[-1])}</dt><dd>{ui.e(t.message[:200])}</dd>"
                                  for t in r.tests if t.outcome in ("failed", "error"))
                parts.append(f"<h3>Evidence</h3><dl class='fp-kv'><dt>Test suite</dt><dd>{ui.e(r.summary())}</dd>"
                             f"{failing}</dl>")
            elif kind == "ranking":
                rk, files = ev["ranking"], ev["files"]
                top = rk[0] if rk else None
                stage(2, "done", f"top: {top.file.split('/')[-1]}:{top.line}" if top else "no signal")
                rows = []
                for x in [x for x in rk if x.score > 0][:6]:
                    lines = source_text.get(x.file, "").splitlines()
                    rows.append((f"{x.file}:{x.line}", x.score, lines[x.line - 1].strip() if x.line <= len(lines) else ""))
                parts.append("<dl class='fp-kv'><dt>Most suspicious</dt><dd>Lines run mostly by failing tests, "
                             "across every file in the repo.</dd></dl>" + ui.suspicious_table(rows))
                if top and top.file in source_text:
                    parts.append(f"<dl class='fp-kv'><dt>Hottest file</dt><dd><code>{ui.e(top.file)}</code></dd></dl>"
                                 + ui.heatmap(source_text[top.file], [x for x in rk if x.file == top.file]))
                if ev.get("chains"):
                    parts.append("<dl class='fp-kv'><dt>Call chain</dt><dd><ul class='fp-chain'>" +
                                 "".join(f"<li>{ui.e(c)}</li>" for c in ev["chains"][:3]) + "</ul></dd></dl>")
                parts.append(f"<dl class='fp-kv'><dt>Sent to the model</dt><dd>{ui.e(', '.join(files))} and the "
                             "failing test files (read-only)</dd></dl>")
            elif kind == "deps":
                how = "from cache" if ev["cached"] else f"in {ev['seconds']:.0f} s"
                parts.append(f"<dl class='fp-kv'><dt>Dependencies</dt><dd>installed {ui.e(', '.join(ev['packages']))} "
                             f"as pre-built wheels {how}</dd></dl>")
            elif kind == "action":
                stage(3, "active", f"investigating: {ev['action'].split()[0].lower()}")
            elif kind == "lint" and ev["findings"]:
                parts.append("<dl class='fp-kv'><dt>Static analysis</dt><dd>" +
                             "<br>".join(ui.e(x) for x in ev["findings"][:8]) + "</dd></dl>")
            elif kind == "step" and "asking" in ev["text"]:
                stage(3, "active", ev["text"].split(":")[0].lower() + "…")
                stage(4, "", "")
            elif kind == "step" and ("affected tests" in ev["text"] or "full suite" in ev["text"]):
                stage(3, "done", "patch received")
                stage(4, "active", "affected tests…" if "affected" in ev["text"] else "full suite…")
            elif kind == "attempt":
                a = ev["attempt"]
                if a.verification is None:
                    stage(3, "done" if a.files else "failed", "patch received" if a.files else "no patch")
                stage(4, "done" if a.accepted else "failed", "verified" if a.accepted else "rejected")
                st.html(ui.attempt_card(a))
            elif kind == "error":
                idx = next((i for i, x in enumerate(states) if x in ("active", "")), 0)
                stage(idx, "failed", "stopped")
                st.error(ev["text"])
            elif kind == "done":
                report = ev["report"]
            if parts:
                ev_slot.html("<div class='fp-sheet'>" + "".join(parts) + "</div>")

        if report and report.initial_run is not None:
            if report.fixed and not report.attempts:
                st.html(ui.verdict(True, "no change", report.note))
            elif report.fixed:
                a = report.final_attempt
                st.html(ui.verdict(True, a.verification.summary(),
                                   f"The patch fixes the failing tests without breaking any others "
                                   f"({a.verification.summary()}). Maker and checker have signed; the last "
                                   "signature is yours.", maker=model.name,
                                   checker=f"{a.verification.summary()}, guardrails clear"))
                st.code("git apply foureyes-fix.patch", language="bash")
            elif report.attempts:
                st.html(ui.verdict(False, "no verified fix", report.note + " The audit report has the evidence.",
                                   maker=model.name, checker="rejected every proposed patch"))
            rid = run_id(repo_url, "")
            c1, c2, c3, _ = st.columns([1, 1, 1, 2])
            if report.fixed and report.final_source:
                c1.download_button("Download fix.patch", report.final_source, "foureyes-fix.patch")
            c2.download_button("Audit report (.md)", to_markdown(report, "", cfg), f"foureyes-{rid}.md",
                               key="repo_md")
            c3.download_button("Audit report (.json)", to_json(report, "", cfg), f"foureyes-{rid}.json",
                               key="repo_json")

# --------------------------------------------------------------------- debug --

with tab_debug:
    st.html("<div class='fp-section'>Case file</div>"
            "<p class='fp-sub'>Pick a bug from the benchmark or paste your own module and its pytest tests. "
            "Tests import from <code>solution</code>.</p>")
    if not ALLOW_CUSTOM:
        st.html(LOCK_NOTE)
    labels = (["Write my own"] if ALLOW_CUSTOM else []) + [f"{c['name']} ({c['category']})" for c in CASES]
    choice = st.selectbox("Example", labels, index=labels.index(next(x for x in labels if x.startswith("vwap"))),
                          label_visibility="collapsed")
    case = next((c for c in CASES if choice.startswith(c["name"] + " (")), None)

    left, right = st.columns(2, gap="medium")
    with left:
        source = st.text_area("solution.py", height=290, key=f"src_{choice}", disabled=not ALLOW_CUSTOM,
                              value=case["buggy"] if case else "def add(a, b):\n    return a - b\n")
    with right:
        tests = st.text_area("test_solution.py", height=290, key=f"tst_{choice}", disabled=not ALLOW_CUSTOM,
                             value=case["visible"] if case else
                             "from solution import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n")

    runs = st.session_state.setdefault("runs", 0)
    limit_hit = runs >= MAX_RUNS_PER_SESSION and not user_key
    rec_snip = recordings.available(case["name"]) if case else None
    b1, b2, _ = st.columns([1, 1, 3])
    go = b1.button("Find and fix the bug", type="primary", disabled=limit_hit, key="go_snippet")
    replay_snip = b2.button("Replay recorded run", key="replay_snip", disabled=rec_snip is None,
                            help="Available for examples that have a recorded run.")
    if rec_snip:
        st.caption(replay_caption(rec_snip).replace("repo download, tests", "tests"))
    if limit_hit:
        st.info("This demo session has used its free runs. Add your own API key in the sidebar to keep going.")

    if go or replay_snip:
        model = None
        if len(source.splitlines()) > MAX_LINES:
            st.error(f"solution.py has {len(source.splitlines())} lines. The demo accepts up to {MAX_LINES}.")
        elif not ALLOW_CUSTOM and not (case and source == case["buggy"] and tests == case["visible"]):
            st.error("This public demo only runs its built-in examples.")
        else:
            model = get_model(rec_snip if replay_snip else None)

        if model:
            cfg = AgentConfig(use_test_output=use_test_output, use_lint=use_lint,
                              use_sbfl=use_sbfl, max_attempts=max_attempts)
            states = ["active", "", "", "", ""]
            notes = ["running…", "", "", "", ""]
            if not use_lint:
                states[1], notes[1] = "skipped", "off"
            if not use_sbfl:
                states[2], notes[2] = "skipped", "off"
            step_slot = st.empty()
            step_slot.html(ui.steps(states, notes))
            evidence_slot = st.empty()
            ev_parts: list[str] = []
            heat_idx: int | None = None
            report = None

            def set_stage(i: int, state: str, note: str = "") -> None:
                states[i], notes[i] = state, note
                step_slot.html(ui.steps(states, notes))

            for ev in debug(source, tests, model, cfg):
                kind = ev["type"]
                if kind == "initial_run":
                    r = ev["run"]
                    set_stage(0, "done" if r.tests or r.timed_out else "failed", r.summary())
                    failing = "".join(f"<dt>{ui.e(t.name)}</dt><dd>{ui.e(t.message[:220])}</dd>"
                                      for t in r.tests if t.outcome in ("failed", "error"))
                    if r.timed_out:
                        failing += "<dt>Timeout</dt><dd>Killed by the CPU limit, probably an infinite loop.</dd>"
                    ev_parts.append(f"<h3>Evidence</h3><dl class='fp-kv'><dt>Original code</dt>"
                                    f"<dd>{ui.e(r.summary())}</dd>{failing}</dl>")
                elif kind == "lint":
                    f = ev["findings"]
                    set_stage(1, "done", f"{len(f)} finding{'s' * (len(f) != 1)}")
                    ev_parts.append("<dl class='fp-kv'><dt>Static analysis</dt><dd>" +
                                    ("<br>".join(ui.e(x) for x in f) or
                                     "No findings, so the bug is in the logic.") + "</dd></dl>")
                elif kind == "ranking":
                    top = ev["ranking"][0] if ev["ranking"] else None
                    set_stage(2, "done", f"top: line {top.line}" if top else "no signal")
                    heat_idx = len(ev_parts)
                    ev_parts.append("<dl class='fp-kv'><dt>Suspicious lines</dt><dd>Shaded by Ochiai score: "
                                    "darker means run mostly by failing tests.</dd></dl>"
                                    + ui.heatmap(source, ev["ranking"]))
                elif kind == "step" and "asking" in ev["text"]:
                    if states[1] == "":
                        set_stage(1, "skipped", "")
                    if states[2] == "":
                        set_stage(2, "skipped", "no coverage")
                    n = ev["text"].split(":")[0]
                    set_stage(3, "active", f"{n.lower()}…")
                    set_stage(4, "", "")
                elif kind == "step" and "verifying" in ev["text"]:
                    set_stage(3, "done", "patch received")
                    set_stage(4, "active", "re-running tests…")
                elif kind == "attempt":
                    a = ev["attempt"]
                    if a.verification is None:
                        set_stage(3, "failed", "no code returned")
                    set_stage(4, "done" if a.accepted else "failed",
                              "verified" if a.accepted else "rejected")
                    st.html(ui.attempt_card(a))
                elif kind == "error":
                    set_stage(3, "failed", "model error")
                    st.error(ev["text"])
                elif kind == "done":
                    report = ev["report"]
                if ev_parts:
                    evidence_slot.html("<div class='fp-sheet'>" + "".join(ev_parts) + "</div>")

            if report and report.ranking and report.attempts and heat_idx is not None:
                ev_parts[heat_idx] = ("<dl class='fp-kv'><dt>Suspicious lines</dt><dd>Shaded by Ochiai score; "
                                      "the arrow marks the model's first suspect.</dd></dl>"
                                      + ui.heatmap(source, report.ranking, set(report.attempts[0].buggy_lines)))
                evidence_slot.html("<div class='fp-sheet'>" + "".join(ev_parts) + "</div>")
            if report:
                if report.fixed and not report.attempts:
                    st.html(ui.verdict(True, "no change", report.note))
                elif report.fixed:
                    a = report.final_attempt
                    tokens = model.usage.prompt_tokens + model.usage.completion_tokens
                    body = (f"{a.verification.summary()} after {len(report.attempts)} attempt(s), "
                            f"{model.usage.calls} model call(s)" + (f", {tokens:,} tokens" if tokens else "") +
                            ". Maker and checker have signed; the last signature is yours.")
                    st.html(ui.verdict(True, a.verification.summary(), body, maker=model.name,
                                       checker=f"{a.verification.summary()}, guardrails clear"))
                else:
                    st.html(ui.verdict(False, "no verified fix",
                                       report.note + " Escalate to a developer; the audit report has the evidence.",
                                       maker=model.name, checker="rejected every proposed patch"))
                rid = run_id(source, tests)
                c1, c2, c3, _ = st.columns([1, 1, 1, 2])
                if report.fixed and report.final_source:
                    c1.download_button("Download fixed file", report.final_source, "solution.py")
                c2.download_button("Audit report (.md)", to_markdown(report, tests, cfg), f"foureyes-{rid}.md")
                c3.download_button("Audit report (.json)", to_json(report, tests, cfg), f"foureyes-{rid}.json")

# ----------------------------------------------------------------- benchmark --

with tab_bench:
    st.html(f"<div class='fp-section'>How well does it work?</div><p class='fp-sub'>{n_cases} seeded bugs: "
            "off-by-one errors, boundary conditions, aliasing, closures, swallowed exceptions, an infinite "
            "loop. Each has visible tests the agent sees and hidden tests used only for scoring. "
            "Passing visible tests makes a patch <em>plausible</em>; passing hidden tests too makes it "
            "<em>correct</em>.</p>")
    agent_runs = [agent_res] if agent_res else []
    agent_runs += [json.loads(p.read_text()) for p in sorted(RESULTS.glob("agent-*.json"))]
    for res in agent_runs:
        rows = [[name, f"{c['plausible']}/{c['n']}", f"{c['correct']}/{c['n']}", f"{c['loc1']}/{c['n']}",
                 c["calls_per_case"]] for name, c in res["configs"].items()]
        st.html("<div class='fp-sheet'><h3>Agent ablation, model "
                f"<code>{ui.e(res.get('model', ''))}</code></h3>" +
                ui.table(["Configuration", "Plausible", "Correct", "First guess on bug line", "Calls per bug"], rows)
                + "<p class='fp-sub' style='margin-top:10px'>naive = code and tests only, one answer. "
                  "evidence = plus test failures, lint and suspicious lines. foureyes = plus verification "
                  "and retries. One run each, so differences of a case or two are within noise.</p></div>")
    if not agent_runs:
        st.html("<div class='fp-sheet'><h3>Agent ablation</h3><p class='fp-sub'>Not run yet. Run "
                "<code>python -m bench.run_eval</code> with an API key and commit <code>bench/results/</code>."
                "</p></div>")
    repo_sbfl = load_json("repo_sbfl.json")
    repo_agent_res = load_json("repo_agent.json")
    if repo_sbfl:
        rows = [[r["case"], r["bug"], r["rank"] or "not ranked", r["executed_lines"],
                 "yes" if r["bug_file_sent"] else "no"] for r in repo_sbfl["rows"]]
        extra = ""
        if repo_agent_res:
            extra = ui.table(["Configuration", "Fixed", "Correct (+ hidden tests)", "First guess within 1 line",
                              "Calls per bug"],
                             [[n, f"{c['fixed']}/{c['n']}", f"{c['correct']}/{c['n']}", f"{c['loc1']}/{c['n']}",
                               c["calls_per_case"]] for n, c in repo_agent_res["configs"].items()])
        st.html("<div class='fp-sheet'><h3>Repo mode on ledgerkit</h3><p class='fp-sub'>Where the real bug line "
                "ranks among every executed line in the repository, before any AI is involved.</p>"
                + ui.table(["Case", "Bug", "Rank", "Executed lines", "Bug file sent to model"], rows)
                + (f"<p class='fp-sub' style='margin-top:14px'>Real runs with {ui.e(repo_agent_res.get('model', ''))}: "
                   f"fixed context vs. an agent allowed to investigate. Each fix is also checked against hidden "
                   f"tests the agent never saw.</p>{extra}"
                   if extra else "") + "</div>")
    if sbfl:
        s = sbfl["summary"]
        bar_rows = [(f, s[f]["top3"], sbfl["n"]) for f in s]
        per_case = [[r["case"], r["category"], ", ".join(map(str, r["truth"])),
                     r["ranks"]["ochiai"] or "not ranked"] for r in sbfl["rows"]]
        st.html("<div class='fp-sheet'><h3>Fault localization without an LLM</h3>"
                "<p class='fp-sub'>Bugs whose real line lands in the top 3 suspicious lines, by formula.</p>"
                + ui.bars(bar_rows) +
                "<p class='fp-sub' style='margin-top:14px'>Small programs with two or three tests produce "
                "many ties, so statistics alone is a weak debugger. FourEyes uses it as a hint for the model, "
                "and Ochiai is the default because it ranked best.</p>"
                + ui.table(["Bug", "Type", "Real bug line", "Ochiai rank"], per_case) + "</div>")

# --------------------------------------------------------------- how it works --

with tab_how:
    st.html("<div class='fp-section'>How it works</div>"
            "<p class='fp-sub'>An AI's patch is treated as a hypothesis. It is accepted only when independent "
            "checks agree.</p>")
    a, b = st.columns([1, 1.25], gap="large")
    with a:
        st.graphviz_chart("""
digraph {
  rankdir=TB; bgcolor="transparent"; nodesep=0.3; ranksep=0.32;
  node [shape=box, style="rounded,filled", fillcolor="white", color="#D6DCE5", fontname="Helvetica",
        fontcolor="#14213D", fontsize=11, width=2.6];
  edge [color="#4A5568", fontname="Helvetica", fontsize=10, fontcolor="#4A5568"];
  run [label="1. Run tests in a sandbox\\nrecord coverage per test"];
  lint [label="2. Static analysis (ruff)"];
  sbfl [label="3. Rank suspicious lines (Ochiai)"];
  llm [label="4. LLM: hypothesis + patch", fillcolor="#EEF3FC", color="#3B6FD8"];
  verify [label="5. Re-run tests + guardrails"];
  done [label="Verified fix + audit report", fillcolor="#E7F4EC", color="#1D7A4C"];
  run -> lint -> sbfl -> llm -> verify;
  verify -> done [label=" all pass"];
  verify -> llm [label=" rejected: send back\\n failure and diff", style=dashed, constraint=false];
}""", width="stretch")
    with b:
        st.html("""<div class='fp-sheet'><dl class='fp-kv'>
<dt>Sandbox</dt><dd>Separate process with CPU, memory and time limits and an empty environment, so user code
cannot read the API key. coverage.py records which test ran which line.</dd>
<dt>Static analysis</dt><dd>ruff finds undefined names, unused variables and known bug patterns at no cost.</dd>
<dt>Fault localization</dt><dd>Ochiai score = ef / √((ef + nf)(ef + ep)). Lines run mainly by failing tests
score high. It is a cheap statistical prior for the model.</dd>
<dt>LLM reasoning</dt><dd>The model receives the evidence and must state a root cause, the suspected lines and a
complete corrected file in a strict format. Any OpenAI-compatible provider works.</dd>
<dt>Verification</dt><dd>The patch must pass every test. Guardrails then reject patches that hard-code values
from the test assertions or change a function's signature. Rejections go back to the model.</dd>
<dt>Repo mode</dt><dd>Downloads a public GitHub repo (no dependency installs), runs the whole suite with
per-test coverage, ranks lines across every file, sends only the 3 most suspicious files to the model, and
verifies the patch against the full suite. The output is a patch you apply with git.</dd>
<dt>Audit trail</dt><dd>Every run exports a report: inputs hash, model, evidence, each hypothesis and diff,
verification and guardrail results, and a decision that still requires human approval.</dd>
</dl></div>""")
