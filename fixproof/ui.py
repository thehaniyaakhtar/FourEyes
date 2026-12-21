"""HTML/CSS building blocks for the Streamlit app ("audit ledger" design).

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

.fp-hero{position:relative;overflow:hidden;background:var(--ink);color:#fff;border-radius:8px;
  padding:34px 38px 0;margin-bottom:30px;
  background-image:repeating-linear-gradient(0deg,rgba(255,255,255,.045) 0 1px,transparent 1px 30px),
    radial-gradient(120% 90% at 100% 0%,#22386a 0%,var(--ink) 60%);}
.fp-hero-grid{display:grid;grid-template-columns:1.15fr 1fr;gap:40px;align-items:center;}
.fp-hero-grid>*{min-width:0;}
.fp-mark{font-family:'IBM Plex Sans Condensed',sans-serif !important;font-weight:700;font-size:15px;letter-spacing:.04em;
  display:inline-flex;gap:8px;align-items:center;border:2px solid var(--gold);color:var(--gold);padding:2px 9px;
  border-radius:3px;margin-bottom:20px;}
.fp-hero h1{font-family:'IBM Plex Sans Condensed',sans-serif !important;font-weight:700;font-size:60px;line-height:1;
  letter-spacing:-.015em;margin:0 0 18px;color:#fff !important;}
.fp-hero p{font-size:17px;line-height:1.6;color:#C9D3E6;max-width:52ch;margin:0;}
.fp-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));margin-top:30px;border-top:1px solid rgba(255,255,255,.16);}
.fp-stat{padding:16px 18px 20px 0;}
.fp-stat+.fp-stat{padding-left:18px;border-left:1px solid rgba(255,255,255,.16);}
.fp-stat b{display:block;font-family:'IBM Plex Sans Condensed',sans-serif !important;font-size:34px;line-height:1.05;
  color:var(--gold);font-variant-numeric:tabular-nums;}
.fp-stat span{font-size:13px;color:#AEB9CF;}

.fp-demo{background:#FBFCFD;color:var(--ink);border-radius:6px;padding:16px 18px 74px;position:relative;
  box-shadow:0 18px 40px rgba(0,0,0,.35);transform:rotate(1.2deg);font-family:var(--mono);font-size:12.5px;}
.fp-demo .bar{display:flex;justify-content:space-between;font-family:'IBM Plex Sans',sans-serif;font-size:12px;
  color:var(--ink2);border-bottom:1px solid var(--rule);padding-bottom:8px;margin-bottom:10px;}
.fp-demo .l{white-space:pre;padding:2px 6px;border-radius:3px;line-height:1.7;}
.fp-demo .ln{color:#8A94A6;display:inline-block;width:18px;}
.fp-demo .bug{position:relative;}
.fp-demo .fix{background:#E7F4EC;}
.fp-demo .ticks{font-family:'IBM Plex Sans',sans-serif;font-size:12.5px;margin-top:12px;display:flex;gap:12px;color:var(--proof);}
.fp-demo .fp-stamp{right:18px;top:auto;bottom:14px;font-size:22px;}
@media (prefers-reduced-motion:no-preference){
  .fp-demo .bug{animation:bug 8s infinite;}
  .fp-demo .bug .t{animation:strike 8s infinite;}
  .fp-demo .fix{animation:fixin 8s infinite;}
  .fp-demo .ticks i{animation:tick 8s infinite;opacity:0;}
  .fp-demo .ticks i:nth-child(2){animation-delay:.25s}.fp-demo .ticks i:nth-child(3){animation-delay:.5s}
  .fp-demo .fp-stamp{animation:slam 8s infinite;}
}
@keyframes bug{0%,12%{background:transparent}20%,92%{background:rgba(194,65,12,.22)}100%{background:transparent}}
@keyframes strike{0%,30%{text-decoration:none;opacity:1}36%,92%{text-decoration:line-through;opacity:.5}100%{opacity:1}}
@keyframes fixin{0%,38%{opacity:0;transform:translateX(-10px);max-height:0}46%,92%{opacity:1;transform:none;max-height:30px}100%{opacity:0;max-height:0}}
@keyframes tick{0%,52%{opacity:0}58%,92%{opacity:1}100%{opacity:0}}
@keyframes slam{0%,66%{opacity:0;transform:rotate(-8deg) scale(2.2)}71%{opacity:.95;transform:rotate(-8deg) scale(.94)}
  74%,92%{opacity:.92;transform:rotate(-8deg) scale(1)}100%{opacity:0;transform:rotate(-8deg) scale(1)}}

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
.fp-kv dt{color:var(--ink2);}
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
.fp-code .guess{color:var(--reject);font-weight:500;}
.fp-flag{font-size:13.5px;padding:7px 10px;border-left:3px solid var(--reject);background:#FDF3F2;margin:6px 0;}
.fp-flag.warn{border-left-color:#B7791F;background:#FDF8EC;}
details.fp-out summary{cursor:pointer;color:var(--ink2);font-size:13.5px;margin-top:10px;}
details.fp-out pre{font-family:var(--mono);font-size:12px;background:#FBFCFD;border:1px solid var(--rule);
  padding:10px;border-radius:4px;max-height:280px;overflow:auto;}

.fp-verdict{display:flex;gap:28px;align-items:center;border-top:2px solid var(--ink);padding:22px 0 6px;margin-top:6px;}
.fp-verdict .fp-stamp{position:static;font-size:30px;padding:10px 18px;}
.fp-verdict p{margin:0;font-size:16px;line-height:1.55;max-width:62ch;}

.fp-bars{display:grid;grid-template-columns:110px 1fr 54px;gap:8px 14px;align-items:center;font-size:14px;}
.fp-bar{height:12px;background:#E6EAF0;border-radius:2px;overflow:hidden;}
.fp-bar i{display:block;height:100%;background:linear-gradient(90deg,var(--ink),#2F4A86);}
.fp-table{width:100%;border-collapse:collapse;font-size:14px;background:var(--sheet);}
.fp-table th{text-align:left;font-weight:600;border-bottom:2px solid var(--ink);padding:8px 10px;}
.fp-table td{border-bottom:1px solid var(--rule);padding:7px 10px;font-variant-numeric:tabular-nums;}
@media (max-width:820px){.fp-hero{padding:24px 20px 0;}.fp-hero-grid{grid-template-columns:1fr;}.fp-hero h1{font-size:40px;}.fp-stats{grid-template-columns:1fr 1fr;}.fp-stat:nth-child(3){padding-left:0;border-left:none;}.fp-demo{transform:none;font-size:10.5px;padding:14px 12px 70px;overflow-x:auto;}.fp-hero p{font-size:16px;}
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


def hero(stats: list[tuple[str, str]]) -> str:
    cells = "".join(f"<div class='fp-stat'><b>{e(v)}</b><span>{e(k)}</span></div>" for k, v in stats)
    return f"""
<div class="fp-hero">
  <div class="fp-hero-grid">
    <div>
      <div class="fp-mark">FixProof</div>
      <h1>Every AI fix comes with proof.</h1>
      <p>Give it a failing Python module and its tests. FixProof gathers evidence, asks an LLM for the
      root cause, and accepts a patch only after your tests and its guardrails sign off. Every run leaves
      an audit record.</p>
    </div>
    <div class="fp-demo" aria-label="Animated example: a VWAP bug is found, fixed and verified">
      <div class="bar"><span>vwap.py</span><span>test_weighted failing</span></div>
      <div class="l"><span class="ln">5</span>notional = sum(p * v for p, v in trades)</div>
      <div class="l"><span class="ln">6</span>volume = sum(v for _, v in trades)</div>
      <div class="l bug"><span class="ln">7</span><span class="t">return round(notional / len(trades), 4)</span></div>
      <div class="l fix"><span class="ln">7</span>return round(notional / volume, 4)</div>
      <div class="ticks"><i>✓ test_empty</i><i>✓ test_single</i><i>✓ test_weighted</i></div>
      {stamp(True, "3/3 tests passing")}
    </div>
  </div>
  <div class="fp-stats">{cells}</div>
</div>"""


def steps(states: list[str], notes: list[str]) -> str:
    cells = []
    for i, ((title, sub), state, note) in enumerate(zip(STAGES, states, notes, strict=True), 1):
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
        if line.startswith(("---", "+++")):
            continue
        cls = "hunk" if line.startswith("@@") else "add" if line.startswith("+") else \
            "del" if line.startswith("-") else ""
        rows.append(f"<tr class='{cls}'><td>{e(line) or ' '}</td></tr>")
    return f"<div class='fp-code'><table>{''.join(rows)}</table></div>"


def stamp(ok: bool, small: str, fresh: bool = False) -> str:
    word = "VERIFIED" if ok else "REJECTED"
    return (f"<div class='fp-stamp {'ok' if ok else 'no'}{' fresh' if fresh else ''}' role='img' "
            f"aria-label='{word}: {e(small)}'>{word}<small>{e(small)}</small></div>")


def attempt_card(a) -> str:
    v = a.verification
    small = v.summary() if v else "no code returned"
    if v and v.all_passed and not a.accepted:
        small = "blocked by guardrails"
    flags = "".join(f"<div class='fp-flag{'' if f.blocking else ' warn'}'>{e(str(f))}</div>" for f in a.flags)
    out = ""
    if v and not a.accepted and v.output.strip():
        out = (f"<details class='fp-out'><summary>Test output sent back to the model</summary>"
               f"<pre>{e(v.output[-1500:])}</pre></details>")
    return f"""
<div class="fp-sheet fp-attempt">
  {stamp(a.accepted, small, fresh=True)}
  <h3>Attempt {a.number}</h3>
  <p class="fp-hyp">{e(a.hypothesis)}</p>
  <dl class="fp-kv">
    <dt>Suspected lines</dt><dd>{e(', '.join(map(str, a.buggy_lines)) or 'not given')}</dd>
    <dt>Why</dt><dd>{e(a.explanation or 'not given')}</dd>
    <dt>Time</dt><dd>{a.seconds:.1f} s</dd>
  </dl>
  {diff(a.diff) if a.diff else ''}
  {flags}{out}
</div>"""


def verdict(ok: bool, headline: str, body: str) -> str:
    return (f"<div class='fp-verdict'>{stamp(ok, headline)}<p>{e(body)}</p></div>")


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
