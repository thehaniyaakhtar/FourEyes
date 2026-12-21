"""FourEyes web app.  Run locally with:  streamlit run app.py"""

from __future__ import annotations

import json
import os
from pathlib import Path

import streamlit as st

from bench.cases import CASES
from foureyes import ui
from foureyes.agent import AgentConfig, debug
from foureyes.llm import PROVIDERS, OpenAICompatModel
from foureyes.report import run_id, to_json, to_markdown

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
    available = [p for p in PROVIDERS if secret(PROVIDERS[p]["key_env"])]
    provider = st.selectbox("Provider", list(PROVIDERS),
                            index=list(PROVIDERS).index(available[0]) if available else 0)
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
st.html(ui.hero(stats, model_name or PROVIDERS[provider]["default_model"]))

tab_debug, tab_bench, tab_how = st.tabs(["Debug a bug", "Benchmark", "How it works"])

# --------------------------------------------------------------------- debug --

with tab_debug:
    st.html("<div class='fp-section'>Case file</div>"
            "<p class='fp-sub'>Pick a bug from the benchmark or paste your own module and its pytest tests. "
            "Tests import from <code>solution</code>.</p>")
    labels = ["Write my own"] + [f"{c['name']} ({c['category']})" for c in CASES]
    choice = st.selectbox("Example", labels, index=labels.index(next(x for x in labels if x.startswith("vwap"))),
                          label_visibility="collapsed")
    case = CASES[labels.index(choice) - 1] if choice != labels[0] else None

    left, right = st.columns(2, gap="medium")
    with left:
        source = st.text_area("solution.py", height=290, key=f"src_{choice}",
                              value=case["buggy"] if case else "def add(a, b):\n    return a - b\n")
    with right:
        tests = st.text_area("test_solution.py", height=290, key=f"tst_{choice}",
                             value=case["visible"] if case else
                             "from solution import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n")

    runs = st.session_state.setdefault("runs", 0)
    limit_hit = runs >= MAX_RUNS_PER_SESSION and not user_key
    go = st.button("Find and fix the bug", type="primary", disabled=limit_hit)
    if limit_hit:
        st.info("This demo session has used its free runs. Add your own API key in the sidebar to keep going.")

    if go:
        model = None
        key = user_key.strip() or secret(PROVIDERS[provider]["key_env"])
        if len(source.splitlines()) > MAX_LINES:
            st.error(f"solution.py has {len(source.splitlines())} lines. The demo accepts up to {MAX_LINES}.")
        elif not key:
            st.error(f"No API key for {provider}. Paste one in the sidebar: Groq keys are free at "
                     "console.groq.com/keys.")
        else:
            model = OpenAICompatModel(provider, key, model_name.strip() or None)
            st.session_state.runs = runs + 1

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
    if agent_res:
        rows = [[name, f"{c['plausible']}/{c['n']}", f"{c['correct']}/{c['n']}", f"{c['loc1']}/{c['n']}",
                 c["calls_per_case"]] for name, c in agent_res["configs"].items()]
        st.html("<div class='fp-sheet'><h3>Agent ablation, model "
                f"<code>{ui.e(agent_res.get('model', ''))}</code></h3>" +
                ui.table(["Configuration", "Plausible", "Correct", "First guess on bug line", "Calls per bug"], rows)
                + "<p class='fp-sub' style='margin-top:10px'>naive = code and tests only, one answer. "
                  "evidence = plus test failures, lint and suspicious lines. foureyes = plus verification "
                  "and retries.</p></div>")
    else:
        st.html("<div class='fp-sheet'><h3>Agent ablation</h3><p class='fp-sub'>Not run yet. Run "
                "<code>python -m bench.run_eval</code> with an API key and commit <code>bench/results/</code>."
                "</p></div>")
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
<dt>Audit trail</dt><dd>Every run exports a report: inputs hash, model, evidence, each hypothesis and diff,
verification and guardrail results, and a decision that still requires human approval.</dd>
</dl></div>""")
