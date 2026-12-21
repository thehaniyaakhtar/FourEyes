"""HTML/CSS building blocks for the Streamlit app ("audit ledger" design).

The name comes from the banking four-eyes (maker-checker) principle: the LLM is the
maker, tests and guardrails are the checker, and a human is the final approver.

Design idea: in a bank, an automated change is a claim that needs evidence and
sign-off. The UI reads like a ledger: ruled rows, navy ink, and a rubber-stamp
verdict on every attempt. The stamp is the one loud element; the rest is quiet.
"""

from __future__ import annotations

import html

INK = "#14213D"
PROOF = "#1D7A4C"
REJECT = "#B42318"
HEAT = (194, 65, 12)

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans+Condensed:wght@600;700&family=IBM+Plex+Sans:wght@400;500;600&display=swap');
:root{--paper:#F5F7FA;--sheet:#FFFFFF;--ink:#14213D;--ink2:#4A5568;--rule:#D6DCE5;
      --proof:#1D7A4C;--gold:#E0B341;--reject:#B42318;--mono:'IBM Plex Mono',ui-monospace,Menlo,monospace;}
html,body,[data-testid="stAppViewContainer"],[data-testid="stSidebar"],.stMarkdown,button,input,textarea,select,label
  {font-family:'IBM Plex Sans',system-ui,sans-serif !important;color:var(--ink);}
[data-testid="stAppViewContainer"]{background:var(--paper);}
[data-testid="stHeader"]{background:transparent;}
[data-testid="stToolbar"],[data-testid="stDecoration"]{display:none;}
.block-container{max-width:1180px;padding-top:2.2rem;}
[data-testid="stSidebar"]{background:#EDF1F6;border-right:1px solid var(--rule);}
textarea{font-family:var(--mono) !important;font-size:13px !important;line-height:1.55 !important;
  background:var(--sheet) !important;}
.stTabs [data-baseweb="tab-list"]{gap:28px;border-bottom:1px solid var(--rule);}
.stTabs [data-baseweb="tab"]{padding:10px 0;font-weight:500;}
.stButton>button[kind="primary"],.stDownloadButton>button{background:var(--gold);border:1px solid #C99A22;
  color:var(--ink);border-radius:4px;font-weight:600;padding:.6rem 1.3rem;box-shadow:0 2px 0 #B38716;}
.stButton>button[kind="primary"]:hover{background:#EBC25A;border-color:#C99A22;color:var(--ink);}
.stButton>button[kind="primary"]:active{transform:translateY(2px);box-shadow:none;}
.stDownloadButton>button{background:var(--sheet);color:var(--ink);}
.stDownloadButton>button:hover{border-color:var(--ink);color:var(--ink);}
:focus-visible{outline:2px solid #3B6FD8 !important;outline-offset:2px;}

.fp-hero{isolation:isolate;display:grid;grid-template-columns:1.1fr 1fr;gap:48px;align-items:center;padding:6px 0 26px;}
.fp-hero>*{min-width:0;}
.fp-mark{display:inline-flex;align-items:center;gap:9px;margin-bottom:20px;font-family:'IBM Plex Sans Condensed',sans-serif !important;
  font-weight:700;font-size:19px;color:var(--ink);}
.fp-mark i{display:inline-flex;gap:3px;}
.fp-mark i::before,.fp-mark i::after{content:"";width:13px;height:13px;border-radius:50%;border:2.5px solid var(--ink);}
.fp-mark i::after{border-color:var(--gold);background:var(--gold);}
.fp-hero h1{font-family:'IBM Plex Sans Condensed',sans-serif !important;font-weight:700;font-size:56px;line-height:1.02;
  letter-spacing:-.015em;margin:0 0 18px;color:var(--ink) !important;}
.fp-hero p{font-size:17px;line-height:1.6;color:var(--ink2);max-width:54ch;margin:0;}
.fp-hero p b{color:var(--ink);font-weight:600;}
.fp-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));border:1px solid var(--rule);
  border-bottom:3px solid var(--ink);background:var(--sheet);border-radius:4px;margin:0 0 30px;}
.fp-stat{padding:14px 16px;border-right:1px solid var(--rule);}
.fp-stat:last-child{border-right:none;}
.fp-stat b{display:block;font-family:'IBM Plex Sans Condensed',sans-serif !important;font-size:32px;line-height:1.05;
  color:var(--ink);font-variant-numeric:tabular-nums;}
.fp-stat span{font-size:13px;color:var(--ink2);}

.fp-demo{position:relative;background:var(--sheet);border:1px solid var(--rule);border-radius:4px;padding:14px 18px 18px;
  font-family:var(--mono);font-size:12.5px;color:var(--ink);padding-bottom:70px;}
.fp-demo::before{content:"";position:absolute;inset:7px -7px -7px 7px;border:1px solid var(--rule);border-radius:4px;
  background:#EEF1F6;z-index:-1;}
.fp-demo .bar{display:flex;justify-content:space-between;font-family:'IBM Plex Sans',sans-serif;font-size:12.5px;
  color:var(--ink2);border-bottom:2px solid var(--ink);padding-bottom:7px;margin-bottom:8px;}
.fp-demo .bar b{color:var(--ink);font-weight:600;}
.fp-demo .l{white-space:pre;padding:1px 6px;border-radius:2px;line-height:1.75;overflow:hidden;}
.fp-demo .ln{color:#8A94A6;display:inline-block;width:18px;}
.fp-demo .fix{background:#E7F4EC;}
.fp-sign{display:grid;grid-template-columns:76px 1fr 22px;gap:4px 10px;align-items:end;margin-top:14px;
  font-family:'IBM Plex Sans',sans-serif;font-size:13px;}
.fp-sign dt{color:var(--ink2);}
.fp-sign dd{margin:0;border-bottom:1px solid var(--ink);padding-bottom:2px;font-family:var(--mono);font-size:12px;}
.fp-sign em{font-style:normal;color:var(--proof);font-weight:700;text-align:center;}
.fp-sign em.wait{color:#B7791F;}
.fp-demo .fp-stamp{right:20px;top:auto;bottom:12px;font-size:21px;}
@media (prefers-reduced-motion:no-preference){
  .fp-demo .bug{animation:bug 9s infinite;}
  .fp-demo .bug .t{animation:strike 9s infinite;}
  .fp-demo .fix{animation:fixin 9s infinite;}
  .fp-demo .s1{animation:sign1 9s infinite;}
  .fp-demo .s2{animation:sign2 9s infinite;}
  .fp-demo .fp-stamp{animation:slam 9s infinite;}
}
@keyframes sign1{0%,44%{opacity:0}49%,94%{opacity:1}100%{opacity:0}}
@keyframes sign2{0%,58%{opacity:0}63%,94%{opacity:1}100%{opacity:0}}
@keyframes bug{0%,10%{background:transparent}18%,94%{background:rgba(194,65,12,.2)}100%{background:transparent}}
@keyframes strike{0%,26%{text-decoration:none;opacity:1}32%,94%{text-decoration:line-through;opacity:.5}100%{opacity:1}}
@keyframes fixin{0%,32%{opacity:0;transform:translateX(-10px)}40%,94%{opacity:1;transform:none}100%{opacity:0}}
@keyframes slam{0%,70%{opacity:0;transform:rotate(-7deg) scale(2.2)}75%{opacity:.95;transform:rotate(-7deg) scale(.94)}
  78%,94%{opacity:.92;transform:rotate(-7deg) scale(1)}100%{opacity:0;transform:rotate(-7deg) scale(1)}}

.fp-section{font-family:'IBM Plex Sans Condensed',sans-serif !important;font-weight:700;font-size:26px;margin:26px 0 4px;padding-left:12px;border-left:4px solid var(--gold);}
.fp-sub{color:var(--ink2);font-size:14px;margin:0 0 14px;}

.fp-steps{display:grid;grid-template-columns:repeat(5,1fr);border:1px solid var(--rule);background:var(--sheet);
  border-radius:4px;margin:8px 0 22px;}
.fp-step{padding:12px 14px;border-right:1px solid var(--rule);font-size:13px;position:relative;}
.fp-step:last-child{border-right:none;}
.fp-step b{display:block;font-size:14px;margin-top:2px;}
.fp-step span{color:var(--ink2);}
.fp-step .n{font-family:var(--mono);font-size:12px;color:var(--ink2);}
.fp-step.active{background:#FFF8E6;box-shadow:inset 0 -3px 0 var(--gold);}
.fp-step.active b::after{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:#C99A22;
  margin-left:7px;vertical-align:middle;}
@media (prefers-reduced-motion:no-preference){.fp-step.active b::after{animation:pulse 1s ease-in-out infinite;}}
@keyframes pulse{50%{opacity:.25;transform:scale(.7)}}
.fp-step.done{box-shadow:inset 0 -3px 0 var(--proof);}
.fp-step.failed{box-shadow:inset 0 -3px 0 var(--reject);}
.fp-step.skipped{opacity:.45;}

.fp-sheet{background:var(--sheet);border:1px solid var(--rule);border-radius:4px;padding:20px 22px;margin:0 0 18px;}
.fp-sheet h3{font-family:'IBM Plex Sans Condensed',sans-serif !important;font-weight:700;font-size:19px;margin:0 0 10px;}
.fp-kv{display:grid;grid-template-columns:150px 1fr;gap:6px 18px;font-size:14.5px;line-height:1.55;margin:4px 0 12px;}
.fp-kv dt{color:var(--ink2);overflow-wrap:anywhere;}
.fp-kv dd{overflow-wrap:anywhere;}
.fp-kv dd{margin:0;}
.fp-hyp{font-size:17px;line-height:1.5;margin:0 0 12px;max-width:75ch;}
.fp-attempt{position:relative;padding-right:170px;}

.fp-stamp{position:absolute;right:22px;top:18px;transform:rotate(-6deg);font-family:'IBM Plex Sans Condensed',sans-serif !important;
  font-weight:700;font-size:20px;letter-spacing:.08em;padding:6px 12px;border:3px double currentColor;
  border-radius:6px;text-align:center;line-height:1.1;opacity:.92;}
.fp-stamp small{display:block;font-size:11px;letter-spacing:.02em;font-weight:600;}
.fp-stamp.ok{color:var(--proof);} .fp-stamp.no{color:var(--reject);}
@media (prefers-reduced-motion:no-preference){.fp-stamp.fresh{animation:stamp .28s ease-out;}}
@keyframes stamp{from{transform:rotate(-6deg) scale(1.6);opacity:0}to{transform:rotate(-6deg) scale(1);opacity:.92}}

.fp-code{font-family:var(--mono);font-size:12.8px;line-height:1.6;border:1px solid var(--rule);border-radius:4px;
  overflow:auto;background:#FBFCFD;}
.fp-code table{border-collapse:collapse;width:100%;}
.fp-code td{padding:0 10px;white-space:pre;}
.fp-code td.ln{color:#6B7689;text-align:right;width:1%;user-select:none;border-right:1px solid var(--rule);}
.fp-code td.sc{color:#6B7689;width:1%;font-size:11px;}
.fp-code tr.add td{background:#E7F4EC;} .fp-code tr.del td{background:#FBE9E7;}
.fp-code tr.hunk td{color:#6B7689;background:#F1F4F8;}
.fp-code tr.file td{font-weight:500;color:var(--ink);background:#E6EAF0;border-top:1px solid var(--rule);}
.fp-code .guess{color:var(--reject);font-weight:500;}
.fp-flag{font-size:13.5px;padding:7px 10px;border-left:3px solid var(--reject);background:#FDF3F2;margin:6px 0;}
.fp-flag.warn{border-left-color:#B7791F;background:#FDF8EC;}
details.fp-out summary{cursor:pointer;color:var(--ink2);font-size:13.5px;margin-top:10px;}
details.fp-out pre{font-family:var(--mono);font-size:12px;background:#FBFCFD;border:1px solid var(--rule);
  padding:10px;border-radius:4px;max-height:280px;overflow:auto;}

.fp-verdict{display:flex;gap:28px;align-items:center;border-top:2px solid var(--ink);padding:22px 0 6px;margin-top:6px;}
.fp-verdict .fp-stamp{position:static;font-size:30px;padding:10px 18px;}
.fp-verdict p{margin:0;font-size:16px;line-height:1.55;max-width:62ch;}

.fp-verdict .fp-sign{margin-top:12px;max-width:560px;grid-template-columns:90px 1fr 22px;}
.fp-acts{margin:0;padding-left:20px;}
.fp-acts li{margin:0 0 4px;}
.fp-acts code{font-family:var(--mono);font-size:12.5px;background:#EEF1F6;padding:1px 6px;border-radius:3px;margin-right:8px;}
.fp-acts span{color:var(--ink2);font-size:13px;}
.fp-chain{font-family:var(--mono);font-size:12.5px;line-height:1.7;margin:0;padding-left:18px;}
.fp-lock{font-size:14px;line-height:1.55;padding:10px 14px;border-left:4px solid var(--gold);background:#FFF8E6;border-radius:3px;margin:0 0 14px;max-width:90ch;}
.fp-limits{list-style:none;padding:0;margin:4px 0 0;display:grid;gap:6px;font-size:14px;max-width:78ch;}
.fp-limits li{padding-left:18px;position:relative;line-height:1.5;color:var(--ink2);}
.fp-limits li::before{content:"";position:absolute;left:0;top:.55em;width:8px;height:8px;border:2px solid var(--gold);border-radius:50%;}
.fp-lines{width:100%;border-collapse:collapse;font-size:13.5px;margin:4px 0 12px;}
.fp-lines td{padding:5px 8px;border-bottom:1px solid var(--rule);}
.fp-lines td code{font-family:var(--mono);font-size:12.5px;}
.fp-lines td.sc{font-variant-numeric:tabular-nums;width:60px;}
.fp-bars{display:grid;grid-template-columns:110px 1fr 54px;gap:8px 14px;align-items:center;font-size:14px;}
.fp-bar{height:12px;background:#E6EAF0;border-radius:2px;overflow:hidden;}
.fp-bar i{display:block;height:100%;background:linear-gradient(90deg,var(--ink),#2F4A86);}
.fp-table{width:100%;border-collapse:collapse;font-size:14px;background:var(--sheet);}
.fp-table th{text-align:left;font-weight:600;border-bottom:2px solid var(--ink);padding:8px 10px;}
.fp-table td{border-bottom:1px solid var(--rule);padding:7px 10px;font-variant-numeric:tabular-nums;}
@media (max-width:820px){.fp-limits{grid-template-columns:1fr;}.fp-hero{grid-template-columns:1fr;gap:28px;}.fp-hero h1{font-size:40px;}.fp-stats{grid-template-columns:1fr 1fr;}.fp-stat{border-bottom:1px solid var(--rule);}.fp-demo{font-size:10.5px;padding:12px 10px 64px;}.fp-demo::before{display:none;}.fp-hero p{font-size:16px;}
  .fp-steps{grid-template-columns:1fr 1fr;}.fp-attempt{padding-right:22px;padding-top:70px;}
  .fp-kv{grid-template-columns:1fr;}}
</style>
"""

e = html.escape

STAGES = [
    ("Run tests", "in a sandbox"),
    ("Static analysis", "ruff"),
    ("Locate", "Ochiai ranking"),
    ("Propose fix", "LLM hypothesis"),
    ("Verify", "tests + guardrails"),
]


def hero(stats: list[tuple[str, str]], model: str) -> str:
    cells = "".join(f"<div class='fp-stat'><b>{e(v)}</b><span>{e(k)}</span></div>" for k, v in stats)
    return f"""
<div class="fp-hero">
  <div>
    <div class="fp-mark"><i aria-hidden="true"></i>FourEyes</div>
    <h1>No AI fix ships without a second pair of eyes.</h1>
    <p>Banks never let one person make and approve a change. FourEyes applies that rule to AI-written code:
    the <b>model proposes</b> a fix, your <b>tests and guardrails check</b> it, and a <b>human approves</b>
    with a full audit record. Point it at a GitHub repo or a single file.</p>
  </div>
  <div class="fp-demo" aria-label="Animated example: a VWAP bug is fixed by the model and checked by the tests">
    <div class="bar"><b>vwap.py</b><span>test_weighted failing</span></div>
    <div class="l"><span class="ln">5</span>notional = sum(p * v for p, v in trades)</div>
    <div class="l"><span class="ln">6</span>volume = sum(v for _, v in trades)</div>
    <div class="l bug"><span class="ln">7</span><span class="t">return round(notional / len(trades), 4)</span></div>
    <div class="l fix"><span class="ln">7</span>return round(notional / volume, 4)</div>
    <dl class="fp-sign">
      <dt>Maker</dt><dd class="s1">{e(model)}</dd><em class="s1">✓</em>
      <dt>Checker</dt><dd class="s2">3/3 tests, guardrails clear</dd><em class="s2">✓</em>
    </dl>
    {stamp(True, "3/3 tests passing")}
  </div>
</div>
<div class="fp-stats">{cells}</div>"""


REPO_STAGES = [
    ("Fetch repo", "from GitHub"),
    ("Run test suite", "with coverage"),
    ("Locate", "across all files"),
    ("Propose fix", "LLM hypothesis"),
    ("Verify", "full suite + guardrails"),
]


def steps(states: list[str], notes: list[str], stages: list[tuple[str, str]] = STAGES) -> str:
    cells = []
    for i, ((title, sub), state, note) in enumerate(zip(stages, states, notes, strict=True), 1):
        cells.append(f"<div class='fp-step {state}'><span class='n'>{i}</span><b>{e(title)}</b>"
                     f"<span>{e(note or sub)}</span></div>")
    return f"<div class='fp-steps' role='list' aria-label='Pipeline progress'>{''.join(cells)}</div>"


def heatmap(source: str, ranking, guess: set[int] | None = None) -> str:
    scores = {s.line: s.score for s in ranking}
    top = max(scores.values(), default=0) or 1
    rows = []
    for i, line in enumerate(source.splitlines(), 1):
        s = scores.get(i, 0) / top
        bg = f"background:rgba({HEAT[0]},{HEAT[1]},{HEAT[2]},{0.06 + 0.32 * s:.2f})" if s > 0 else ""
        mark = "<span class='guess'>  ◀ model's suspect</span>" if guess and i in guess else ""
        sc = f"{scores[i]:.2f}" if i in scores else ""
        rows.append(f"<tr style='{bg}'><td class='ln'>{i}</td><td class='sc'>{sc}</td>"
                    f"<td>{e(line) or ' '}{mark}</td></tr>")
    return f"<div class='fp-code'><table>{''.join(rows)}</table></div>"


def diff(text: str) -> str:
    rows = []
    for line in text.splitlines():
        if line.startswith("--- "):
            continue
        if line.startswith("+++ "):
            path = line[4:].removeprefix("b/")
            rows.append(f"<tr class='file'><td>{e(path)}</td></tr>")
            continue
        cls = "hunk" if line.startswith("@@") else "add" if line.startswith("+") else \
            "del" if line.startswith("-") else ""
        rows.append(f"<tr class='{cls}'><td>{e(line) or ' '}</td></tr>")
    return f"<div class='fp-code'><table>{''.join(rows)}</table></div>"


def limits(items: list[str]) -> str:
    return "<ul class='fp-limits'>" + "".join(f"<li>{e(x)}</li>" for x in items) + "</ul>"


def suspicious_table(rows: list[tuple[str, float, str]]) -> str:
    body = "".join(f"<tr><td>{e(loc)}</td><td class='sc'>{sc:.2f}</td><td><code>{e(code)}</code></td></tr>"
                   for loc, sc, code in rows)
    return f"<table class='fp-lines'>{body}</table>"


def stamp(ok: bool, small: str, fresh: bool = False) -> str:
    word = "VERIFIED" if ok else "REJECTED"
    return (f"<div class='fp-stamp {'ok' if ok else 'no'}{' fresh' if fresh else ''}' role='img' "
            f"aria-label='{word}: {e(small)}'>{word}<small>{e(small)}</small></div>")


def attempt_card(a) -> str:
    v = a.verification
    blocked = any(f.blocking for f in a.flags)
    small = v.summary() if v else ("blocked by guardrails" if blocked else "no code returned")
    if v and v.all_passed and not a.accepted:
        small = "blocked by guardrails"
    flags = "".join(f"<div class='fp-flag{'' if f.blocking else ' warn'}'>{e(str(f))}</div>" for f in a.flags)
    out = ""
    if v and not a.accepted and v.output.strip():
        out = (f"<details class='fp-out'><summary>Test output sent back to the model</summary>"
               f"<pre>{e(v.output[-1500:])}</pre></details>")
    actions = getattr(a, "actions", [])
    investigation = ""
    if actions:
        items = "".join(f"<li><code>{e(act)}</code><span>{e(obs)}</span></li>" for act, obs in actions)
        investigation = f"<dt>Investigated</dt><dd><ol class='fp-acts'>{items}</ol></dd>"
    quick = f"<dt>Affected tests</dt><dd>{e(a.targeted)}</dd>" if getattr(a, "targeted", "") else ""
    return f"""
<div class="fp-sheet fp-attempt">
  {stamp(a.accepted, small, fresh=True)}
  <h3>Attempt {a.number}</h3>
  <p class="fp-hyp">{e(a.hypothesis)}</p>
  <dl class="fp-kv">
    {investigation}
    {"<dt>Answered by</dt><dd><code>" + e(a.answered_by) + "</code></dd>" if getattr(a, "answered_by", "") else ""}
    <dt>Suspected lines</dt><dd>{e(', '.join(map(str, a.buggy_lines)) or 'not given')}</dd>
    <dt>Why</dt><dd>{e(a.explanation or 'not given')}</dd>
    {quick}
    <dt>Time</dt><dd>{a.seconds:.1f} s</dd>
  </dl>
  {diff(a.diff) if a.diff else ''}
  {flags}{out}
</div>"""


def verdict(ok: bool, headline: str, body: str, maker: str = "", checker: str = "") -> str:
    sign = ""
    if maker:
        sign = (f"<dl class='fp-sign'><dt>Maker</dt><dd>{e(maker)}</dd><em>✓</em>"
                f"<dt>Checker</dt><dd>{e(checker)}</dd><em class='{'' if ok else 'wait'}'>{'✓' if ok else '✗'}</em>"
                f"<dt>Approver</dt><dd>you, after review</dd><em class='wait'>…</em></dl>")
    return (f"<div class='fp-verdict'>{stamp(ok, headline)}<div><p>{e(body)}</p>{sign}</div></div>")


def bars(rows: list[tuple[str, int, int]]) -> str:
    cells = "".join(
        f"<div>{e(label)}</div><div class='fp-bar' role='img' aria-label='{v} of {n}'>"
        f"<i style='width:{100 * v / n:.0f}%'></i></div><div>{v}/{n}</div>"
        for label, v, n in rows)
    return f"<div class='fp-bars'>{cells}</div>"


def table(headers: list[str], rows: list[list]) -> str:
    th = "".join(f"<th>{e(h)}</th>" for h in headers)
    tr = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table class='fp-table'><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>"
