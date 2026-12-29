"""The web face. stdlib http.server, one HTML page, no build step.

ponytail: docs/03-stack.md specified SvelteKit. That needs Node, npm and a
build -- which a non-technical researcher on a university Windows machine
cannot be asked to install, and which breaks `pip install asili` as the whole
install. Vanilla HTML and fetch, served by the stdlib, costs nothing and runs
everywhere.

Known ceiling: no component model, no bundler, one page. If the UI grows past
a few screens, revisit SvelteKit then -- with a real reason, not a guess.
"""

from __future__ import annotations

import json
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from . import report, services, store

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Asili Biogen</title><style>
:root{--ink:#1a1a1a;--mute:#6b6b6b;--rule:#e3e1dc;--warn:#8a5a00;--stop:#8a1f11;
      --paper:#fffdf9;--accent:#1f5f4f;}
*{box-sizing:border-box;}
body{margin:0;padding:0 1.5rem 6rem;background:var(--paper);color:var(--ink);
     font:16px/1.6 Georgia,'Iowan Old Style',serif;}
header{max-width:46rem;margin:0 auto;padding:3.5rem 0 2rem;}
h1{font-size:1.6rem;margin:0 0 .3rem;font-weight:600;letter-spacing:-.01em;}
.tag{color:var(--mute);font-size:.95rem;margin:0;}
main{max-width:46rem;margin:0 auto;}
.search{display:flex;gap:.5rem;margin:2rem 0 .6rem;}
input{flex:1;font:inherit;padding:.7rem .9rem;border:1px solid var(--rule);
      border-radius:5px;background:#fff;}
input:focus{outline:2px solid var(--accent);outline-offset:-1px;}
button{font:inherit;font-size:.95rem;padding:.7rem 1.2rem;cursor:pointer;
       border:1px solid var(--ink);background:var(--ink);color:#fff;
       border-radius:5px;}
button.ghost{background:#fff;color:var(--ink);border-color:var(--rule);}
.hint{color:var(--mute);font-size:.87rem;margin:0 0 2rem;}
.hint b{font-weight:600;color:var(--ink);cursor:pointer;border-bottom:1px dotted;}
.card{border:1px solid var(--rule);border-radius:6px;background:#fff;
      padding:1rem 1.2rem;margin:.6rem 0;cursor:pointer;}
.card:hover{border-color:var(--accent);}
.card h3{margin:0 0 .2rem;font-size:1.05rem;font-weight:600;}
.card p{margin:0;color:var(--mute);font-size:.9rem;}
.row{display:flex;gap:.5rem;flex-wrap:wrap;margin:1.5rem 0;}
.tier{display:inline-block;min-width:1.8rem;text-align:center;padding:.1rem .35rem;
      border:1px solid var(--rule);border-radius:3px;background:#fff;
      font:600 .72rem/1.4 ui-monospace,Menlo,monospace;}
.tier.C{border-color:var(--warn);color:var(--warn);}
.panel{border:1px solid var(--rule);border-radius:6px;background:#fff;
       padding:1.3rem 1.5rem;margin:1rem 0;}
.panel h2{font-size:1.1rem;margin:0 0 .7rem;font-weight:600;}
dl{display:grid;grid-template-columns:10rem 1fr;gap:.35rem .8rem;margin:0;
   font-size:.95rem;}
dt{color:var(--mute);}
dd{margin:0;}
.flag{border-left:3px solid var(--warn);padding:.5rem 0 .5rem 1rem;
      margin:.8rem 0;color:var(--warn);font-size:.92rem;}
.flag.stop{border-color:var(--stop);color:var(--stop);}
.spin{color:var(--mute);font-size:.9rem;}
/* The live second counter: tabular figures so the number does not
   jitter as it ticks, and the accent colour so it reads as active
   rather than as a timestamp. */
.el{font-variant-numeric:tabular-nums;color:var(--accent);}
.note{margin-top:.2rem;font-style:italic;}
.err{border-left:3px solid var(--accent);}
/* The live trace. Monospace for the tool calls, because they are code
   and reading them as prose is harder; the running step is accented so
   the eye lands on what is happening now. */
.step{border-left:2px solid var(--rule);padding:.3rem 0 .3rem .7rem;
      margin:.1rem 0;font-size:.9rem;}
.step.run{border-left-color:var(--accent);}
.srow{display:flex;gap:.5rem;align-items:baseline;}
.mark{color:var(--mute);font-size:.7rem;}
.step.run .mark{color:var(--accent);}
.sname{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;
       flex:1;word-break:break-word;}
.step details{margin:.3rem 0 .1rem;}
.step summary{color:var(--mute);cursor:pointer;font-size:.85rem;}
.step pre{background:#f7f5f0;border:1px solid var(--rule);padding:.6rem;
          overflow-x:auto;font-size:.8rem;max-height:18rem;}
/* The tool browser. Collapsed by default -- twenty-four open forms is
   its own kind of hiding -- but every one of them is on the page. */
.tier-h{font-size:.8rem;text-transform:uppercase;letter-spacing:.08em;
        color:var(--mute);margin:1.4rem 0 .4rem;}
.tool{border:1px solid var(--rule);border-radius:3px;margin:.3rem 0;
      padding:.5rem .8rem;background:#fff;}
.tool summary{cursor:pointer;}
.tool code{font-size:.9rem;}
.tdesc{color:var(--mute);font-size:.85rem;}
.fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(14rem,1fr));
        gap:.5rem;margin:.7rem 0;}
.field{display:flex;flex-direction:column;gap:.2rem;font-size:.85rem;}
.field span{color:var(--mute);}
.field i{font-style:normal;opacity:.7;}
.field input{font-size:.9rem;padding:.4rem .5rem;}
.tool pre{background:#f7f5f0;border:1px solid var(--rule);padding:.6rem;
          overflow:auto;font-size:.8rem;max-height:26rem;}
#toolbox,#lab,#seq,#targets{margin-top:2.5rem;}
table.tgt{font-size:.82rem;}
table.tgt td,table.tgt th{padding:.3rem .45rem;vertical-align:top;}
.cmp{text-align:right;font-variant-numeric:tabular-nums;color:var(--mute);
     font-size:.78rem;}
th.cmp{writing-mode:vertical-rl;transform:rotate(180deg);white-space:nowrap;
       font-weight:400;}
.warnflag{color:var(--accent);font-size:.78rem;}
textarea{width:100%;font:inherit;font-family:ui-monospace,SFMono-Regular,
         Menlo,monospace;font-size:.85rem;padding:.6rem;border:1px solid
         var(--rule);border-radius:3px;background:#fff;resize:vertical;}
textarea:focus{outline:2px solid var(--accent);outline-offset:-1px;}
/* Sequence in numbered blocks of ten, the way it is printed everywhere,
   so a position can be counted off by eye rather than selected. */
pre.seq{background:#f7f5f0;border:1px solid var(--rule);padding:.6rem;
        overflow-x:auto;font-size:.8rem;line-height:1.5;}
footer{max-width:46rem;margin:4rem auto 0;color:var(--mute);font-size:.82rem;
       border-top:1px solid var(--rule);padding-top:1rem;}
a{color:var(--accent);}
.rep-h { font-size:1rem; margin:2.4rem 0 .4rem; font-weight:600; }
#reports code { font:.85em ui-monospace,SFMono-Regular,Menlo,monospace; }
</style></head><body>
<header>
  <h1>Asili Biogen</h1>
  <p class="tag">Open drug discovery. Read a sequence, pick a target, dock a
    library, bring your bench results back in &mdash; and see every
    candidate, not a shortlist.</p>
</header>
<main>
  <div class="search">
    <input id="q" placeholder="A compound, a target, a plant &mdash; or a question"
           autocomplete="off" autofocus>
    <button onclick="search()">Look up</button>
    <button class="ghost" id="askbtn" onclick="ask()">Ask the AI</button>
  </div>
  <p class="hint">Look up: <b onclick="go('Artemisia annua')">Artemisia annua</b>
    &middot; <b onclick="go('Prunus africana')">Prunus africana</b>
    &middot; <b onclick="go('Sutherlandia frutescens')">Sutherlandia frutescens</b></p>
  <p class="hint">Ask:
    <b onclick="askThis('Which plants in this node are used for fever, and what '
      + 'is the evidence for each?')">which plants are used for fever?</b>
    &middot; <b onclick="askThis('Write a report on Artemisia annua covering its '
      + 'constituents, how to extract them, and what a laboratory should do next.'
      )">write me a report on Artemisia annua</b></p>
  <p class="hint" id="nomodel" hidden></p>
  <div id="live" hidden></div>
  <div id="out"></div>
  <section id="lab">
    <h2 class="rep-h">Analyse your own results</h2>
    <p class="spin">A plate-reader export, as CSV. Either shape works: one
      row per well (<code>well,value</code>), or the grid the instrument
      prints. The file is read in this page and sent to the node running on
      your machine; it is not uploaded anywhere else.</p>
    <div class="search">
      <input type="file" id="csv" accept=".csv,.tsv,.txt">
    </div>
    <div class="search">
      <input id="pos" value="A1,B1,C1" placeholder="untreated control wells">
      <input id="neg" value="A12,B12,C12" placeholder="inhibited control wells">
      <button onclick="ingest()">Check quality</button>
    </div>
    <p class="hint">Untreated wells give the full signal, inhibited wells
      give the floor. Z&prime; is computed from the gap between them, and a
      plate below 0.5 is rejected rather than reported with a caveat.
      <b onclick="demoPlate()">load an example plate</b></p>
    <div id="labout"></div>
  </section>
  <section id="targets">
    <h2 class="rep-h">Find targets in a pathogen</h2>
    <p class="spin">Name an organism &mdash; or just the disease. Every
      protein it makes is ranked as a drug target, with each part of the
      score shown so you can disagree with it. The first run downloads a
      proteome and takes a minute or two; after that it is on your disk.</p>
    <div class="search">
      <input id="organism" placeholder="typhoid, TB, malaria, cholera, MRSA&hellip;"
             autocomplete="off">
      <button onclick="nominate()">Rank targets</button>
    </div>
    <p class="hint">
      <label><input type="checkbox" id="homology" checked> also search the
      human proteome for look-alikes (needs Docker; this is the part that
      predicts toxicity)</label></p>
    <div id="tgtout"></div>
  </section>
  <section id="seq">
    <h2 class="rep-h">Read a sequence</h2>
    <p class="spin">Paste DNA, RNA or protein &mdash; FASTA or raw, wrapped
      and numbered is fine. Or choose a <code>.fasta</code> file; it is read
      in this page and never leaves your machine.</p>
    <div class="search">
      <input type="file" id="fastafile" accept=".fa,.fasta,.fna,.faa,.txt,.seq">
    </div>
    <textarea id="seqtext" rows="5" spellcheck="false"
      placeholder="&gt;my_gene&#10;ATGACCGAACTGGCGCAA..."></textarea>
    <div class="search">
      <button onclick="readSeq()">Read it</button>
      <button class="ghost" onclick="orfSeq()">Find reading frames</button>
      <b class="hint" onclick="demoSeq()" style="align-self:center">
        load an example gene</b>
    </div>
    <div id="seqout"></div>
  </section>
  <section id="toolbox">
    <h2 class="rep-h">Everything this node can do</h2>
    <p class="spin">All <span id="ntools">&mdash;</span> tools, with the
      arguments each one takes. This is the same list an AI agent is given
      over MCP: the browser gets no extra tools and no private ones. Run
      any of them here and read the raw result.</p>
    <div id="tools"></div>
  </section>
  <section id="reports" hidden>
    <h2 class="rep-h">Saved reports</h2>
    <p class="spin">Written by an agent through <code>write_report</code>.
      Open one, then use your browser's Print to save it as a PDF.</p>
    <div id="replist"></div>
  </section>
</main>
<footer>
  Every claim carries an evidence tier. <span class="tier C">C</span> means a
  computational prediction with no experiment behind it &mdash; a different
  kind of claim from E0&ndash;E4, not a lower grade. Nothing here is medical
  advice.
</footer>
<script>
const out = document.getElementById('out');
const q = document.getElementById('q');

// Saved reports, loaded once on open. Hidden entirely when there are
// none: an empty panel labelled "Saved reports" tells a first-time user
// the feature is broken rather than unused.
async function loadReports() {
  try {
    const list = await (await fetch('/api/reports')).json();
    if (!list.length) return;
    document.getElementById('replist').innerHTML = list.map(r =>
      `<div class="card" onclick="window.open('${esc(r.url)}')">
         <h3>${esc(r.title)}</h3>
         <p>${esc(r.author)} &middot; ${esc(r.sha256.slice(0, 12))}
            &middot; click to open, then Print to save as PDF</p>
       </div>`).join('');
    document.getElementById('reports').hidden = false;
  } catch (e) { /* a node with no reports is not an error */ }
}
loadReports();
q.addEventListener('keydown', e => { if (e.key === 'Enter') search(); });

// Deep links: #q=moringa searches, #plant=Moringa%20oleifera opens a
// record. A researcher can then send a colleague the exact view they
// are looking at, which is how people actually share findings, and the
// documentation screenshots become reproducible by anyone.
// Called at the very bottom of this script, not here: it reaches
// search(), which reaches the `let` bindings below. Function
// declarations hoist but `let` does not, so running it from here throws
// a ReferenceError before the page has drawn anything at all.
function fromHash() {
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get('plant')) { go(h.get('plant')); }
  else if (h.get('ask')) { askThis(h.get('ask')); }
  else if (h.get('demo') === 'plate') { demoPlate(); }
  else if (h.get('demo') === 'seq') { demoSeq(); }
  else if (h.get('target')) {
    document.getElementById('organism').value = h.get('target');
    if (h.get('homology') === 'off') {
      document.getElementById('homology').checked = false;
    }
    nominate();
  }
  else if (h.get('demo') === 'orf') { demoSeq().then(orfSeq); }
  else if (h.get('q')) { q.value = h.get('q'); search(); }
}
addEventListener('hashchange', fromHash);

// A live counter, so the page is visibly doing something. Docking a
// library takes minutes, and a still screen during those minutes is
// indistinguishable from a hung one -- which is how the first crash was
// reported ("the browser kept restarting"). A ticking second count is
// the cheapest honest signal there is: no streaming protocol, no
// progress bar pretending to know a percentage it cannot know.
let timer = null;
function busy(label, note) {
  clearInterval(timer);
  const t0 = Date.now();
  const tick = () => {
    const s = Math.round((Date.now() - t0) / 1000);
    out.innerHTML = `<p class="spin">${esc(label)}&hellip; `
      + `<span class="el">${s}s</span></p>`
      + (note ? `<p class="spin note">${esc(note)}</p>` : '');
  };
  tick();
  timer = setInterval(tick, 1000);
}
function done() { clearInterval(timer); timer = null; }

// Every failure the browser can see ends up here: the server returning
// 500, the node being stopped mid-request, the machine losing its
// network. Each one used to leave "Searching..." on screen for ever.
async function call(tool, args) {
  try {
    const r = await fetch('/api/call', {method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({tool, args})});
    const body = await r.json().catch(() => ({error: `HTTP ${r.status}`}));
    if (!r.ok) return {error: body.error || `HTTP ${r.status}`};
    return body;
  } catch (e) {
    return {error: 'The node is not answering. Is `asili serve` still '
                 + 'running in your terminal? (' + e.message + ')'};
  }
}
function esc(s){const d=document.createElement('div');d.textContent=s??'';return d.innerHTML;}

// One place that decides whether a result is a failure, so no caller
// can forget to check and render an error object as though it were data.
function failed(r) { return !r || r.error; }
function showError(r) {
  done();
  out.innerHTML = `<div class="card err"><h3>That did not work</h3>`
    + `<p>${esc(r && r.error ? r.error : 'no answer from the node')}</p></div>`;
}

async function search() {
  const term = q.value.trim(); if (!term) return;
  busy('Searching');
  const hits = await call('find', {query: term});
  done();
  if (failed(hits)) return showError(hits);
  if (!hits.length) return nothingFound(term);
  // A loose match is not an answer. These rows share one word with the
  // query and nothing more, so say so above them: a reader who typed a
  // disease name must not read this list as a list of treatments.
  const loose = hits[0].match === 'any';
  const banner = loose
    ? `<div class="card err"><h3>No record matches all of that</h3>`
      + `<p>Nothing here contains every word of `
      + `"${esc(term)}". Shown below are records sharing a single word `
      + `with it. They are <b>not</b> answers to what you asked, and the `
      + `node is not claiming any of them treats it.</p></div>`
    : '';
  out.innerHTML = banner + hits.map(h => `<div class="card" onclick="go('${esc(h.ref)}')">
      <h3>${esc(h.ref)}</h3>
      <p>${esc(h.kind)}${h.props && h.props.common && h.props.common.length
          ? ' &middot; ' + esc(h.props.common.join(', ')) : ''}</p></div>`).join('');
}

// What the node does and does not hold. A blank "nothing found" invites
// the reader to conclude the software is broken, when usually the honest
// answer is that nobody has put that data in yet -- and for some
// questions, that the feature does not exist at all. Saying which is
// which is the whole difference between a dead end and a contribution.
const NOT_BUILT = [
  [/phage|bacteriophage|viral cure|virus.*(bacteri|treat)/i,
   'Phage therapy is not built. This node models small molecules binding '
   + 'to protein targets; matching a phage to a bacterial strain is a '
   + 'different kind of search and is on the roadmap, not in the code.'],
  [/typhoid|salmonella|tuberculosis|cholera|malaria.*vaccine|vaccine/i,
   'No records for that pathogen yet. The seed data is medicinal plants '
   + 'and their constituents, not a pathogen database. Adding one is a '
   + 'good first contribution -- see docs/07-roadmap.md.'],
  [/dose|dosage|how much|mg.kg/i,
   'Dosing is deliberately absent. Nothing in this node has been through '
   + 'a clinical trial, so any number here would be an invented one.'],
];

async function nothingFound(term) {
  let why = '';
  for (const [re, msg] of NOT_BUILT) if (re.test(term)) { why = msg; break; }
  const stats = await call('node_stats', {});
  const held = failed(stats) ? '' :
    `<p>This node holds ${stats.entities} entities and `
    + `${stats.assertions} recorded claims. Everything in it is listed `
    + `under Browse; nothing is hidden from you.</p>`;
  out.innerHTML = `<div class="card"><h3>Nothing found for "${esc(term)}"</h3>`
    + (why ? `<p>${esc(why)}</p>` : '')
    + `<p>Searches that work here: a species name (<em>Artemisia annua</em>), `
    + `a common name (<em>moringa</em>), an ailment named in a traditional `
    + `use (<em>fever</em>, <em>wound</em>), or a compound `
    + `(<em>artemisinin</em>).</p>`
    + held + `</div>`;
}

async function go(species) {
  q.value = species;
  busy('Loading ' + species);
  const p = await call('get_plant', {species});
  done();
  if (failed(p)) return showError(p);
  if (!p) { out.innerHTML = '<p class="spin">Not a plant in this node.</p>'; return; }
  busy('Reading the record for ' + species);
  const plan = await call('extraction_plan', {species: p.species});
  done();

  let h = `<div class="panel"><h2>${esc(p.species)}</h2><dl>`;
  const add = (k,v) => { if (v && v.length) h += `<dt>${k}</dt><dd>${esc(v)}</dd>`; };
  add('Also called', (p.common||[]).join(', '));
  add('Part used', (p.part||[]).join(', '));
  add('Preparation', (p.preparation||[]).join(', '));
  add('Traditional use', (p.traditional_uses||[]).map(u=>u.use_text).join(', '));
  add('Constituents', (p.compounds||[]).join(', '));
  h += `<dt>Evidence</dt><dd>${(p.evidence_tiers||[])
        .map(t=>`<span class="tier">${t}</span>`).join(' ')}</dd></dl>`;
  if (p.caveat) h += `<div class="flag stop">${esc(p.caveat)}</div>`;
  if (p.toxicity_flag) h += `<div class="flag stop">Toxicity: ${esc(p.toxicity_flag)}</div>`;
  if (p.interaction_risk && p.interaction_risk.length)
    h += `<div class="flag">May interfere with: ${esc(p.interaction_risk.join(', '))}
          &mdash; check before combining with any medicine.</div>`;
  if (p.harvest_concern && p.harvest_concern !== 'none')
    h += `<div class="flag">Harvest: ${esc(p.harvest_concern)}${
      p.harvest_concern === 'avoidable'
        ? ' &mdash; a renewable part of this plant serves the same use. Use it.'
        : ' &mdash; needs cultivation, semi-synthesis or bioproduction, never a harvest plan.'}${
      p.cites ? ' CITES ' + esc(p.cites) + '.' : ''}</div>`;
  h += '</div>';

  if (plan && plan.proposed_steps) {
    h += `<div class="panel"><h2>Suggested extraction <span class="tier C">C</span></h2>`;
    h += plan.proposed_steps.map(s =>
      `<p><b>${esc(s.method)}</b><br><span class="spin">${esc(s.polarity)}${
        s.targets.length ? ' &middot; ' + esc(s.targets.join(', ')) : ''}</span></p>`).join('');
    if (plan.mismatch_warning) h += `<div class="flag">${esc(plan.mismatch_warning)}</div>`;
    h += '</div>';
  }
  h += `<div class="row">
      <button onclick="window.open('/report/${encodeURIComponent(p.species)}')">
        Open printable report</button>
      <button class="ghost" onclick="out.scrollIntoView();search()">Back to results</button>
    </div>`;
  out.innerHTML = h;
}

// ---------------------------------------------------------------- ask
//
// The live view. Everything above this line is a lookup table: you type
// a name, you get a record. That is useful and it is not what most
// people come for. This is the part where you ask a question in your
// own words and watch the work happen -- which tool the model reached
// for, what it passed, what came back, in the order it happened.
//
// Showing the steps is not decoration. A model that drives scientific
// tools must be auditable by the person relying on it, and a single
// "here is your answer" at the end is not auditable by anyone. The
// trace is the evidence that the answer came from this node's data and
// not from the model's memory.

const live = document.getElementById('live');
let askModel = '';
let steps = [];
let runTimer = null;

// Is an AI available at all? Said once, at the top, rather than after
// someone has typed a question and waited.
async function checkModels() {
  let models = [];
  try { models = await (await fetch('/api/models')).json(); } catch (e) {}
  const btn = document.getElementById('askbtn');
  const note = document.getElementById('nomodel');
  if (models.length) {
    // Whatever is actually installed, not a name hardcoded here. A
    // button that fails because it asked for a model this machine does
    // not have is worse than no button.
    askModel = models[0];
    btn.title = 'using ' + askModel;
    btn.textContent = 'Ask ' + askModel.split(':')[0];
    return;
  }
  btn.disabled = true;
  note.hidden = false;
  note.innerHTML = '<b>No local AI model found, so "Ask" is switched off.</b> '
    + 'Look-up still works. To turn asking on, install Ollama from '
    + '<a href="https://ollama.com">ollama.com</a>, then run '
    + '<code>ollama pull qwen3:8b</code>. The model runs on your own '
    + 'machine; nothing you type leaves it.';
}
// Kept as a promise, not fired and forgotten: ask() waits on it,
// so a question sent from a deep link before the check returns
// still goes to a model this machine actually has.
const modelsReady = checkModels();

function askThis(q) { document.getElementById('q').value = q; ask(); }

// One step of the run, drawn as a row. Arguments and results are shown
// in full behind a disclosure triangle: summarised by default so the
// trace stays readable, complete when you want to check it.
function stepRow(s) {
  // The server's own measurement wins when it sent one: it timed the
  // actual work, while the browser can only time what it observed.
  const ms = s.serverMs != null ? s.serverMs : s.ms;
  const dur = ms == null ? '' : `<span class="el">${(ms/1000).toFixed(1)}s</span>`;
  const detail = s.detail
    ? `<details><summary>what it passed and what came back</summary>`
      + `<pre>${esc(s.detail)}</pre></details>` : '';
  return `<div class="step ${esc(s.state)}">`
    + `<div class="srow"><span class="mark">${s.state === 'run' ? '&#9679;' : '&#10003;'}`
    + `</span><span class="sname">${esc(s.label)}</span>${dur}</div>`
    + detail + `</div>`;
}
function draw() { live.innerHTML = steps.map(stepRow).join(''); }

function short(v) {
  const t = JSON.stringify(v);
  if (t === undefined) return '';
  return t.length > 70 ? t.slice(0, 70) + '\\u2026' : t;
}

async function ask() {
  const question = document.getElementById('q').value.trim();
  if (!question) return;
  await modelsReady;
  if (!askModel) return showError({error:
    'No local model is installed, so there is nothing to ask. '
    + 'Install Ollama from ollama.com and run `ollama pull qwen3:8b`.'});
  done();                       // stop any look-up counter
  clearInterval(runTimer);
  steps = [];
  out.innerHTML = '';
  live.hidden = false;
  const t0 = Date.now();

  // The elapsed time of the step in flight updates every second, so the
  // page is visibly alive during the long wait while a model thinks.
  runTimer = setInterval(() => {
    const last = steps[steps.length - 1];
    if (last && last.state === 'run') { last.ms = Date.now() - last.t0; draw(); }
  }, 250);

  const finish = (label) => {
    clearInterval(runTimer);
    const last = steps[steps.length - 1];
    if (last && last.state === 'run') { last.state = 'ok'; last.ms = Date.now() - last.t0; }
    if (label) steps.push({state:'ok', label, ms: Date.now() - t0, t0});
    draw();
  };

  let src;
  try {
    src = new EventSource('/api/ask?q=' + encodeURIComponent(question)
                        + '&model=' + encodeURIComponent(askModel));
  } catch (e) { return showError({error: e.message}); }

  src.onmessage = (ev) => {
    let e; try { e = JSON.parse(ev.data); } catch (_) { return; }
    const last = steps[steps.length - 1];
    if (last && last.state === 'run') { last.state = 'ok'; last.ms = Date.now() - last.t0; }

    if (e.type === 'ask') {
      steps.push({state:'ok', label:`asked ${e.model}`, t0:Date.now(), ms:0});
    } else if (e.type === 'thinking') {
      steps.push({state:'run', label:'the model is deciding what to do', t0:Date.now(), ms:0});
    } else if (e.type === 'tool') {
      steps.push({state:'run', label:`running ${e.name}(${short(e.args)})`,
                  t0:Date.now(), ms:0});
    } else if (e.type === 'thought') {
      if (last) last.serverMs = e.ms;
    } else if (e.type === 'result') {
      const last2 = steps[steps.length - 1];
      if (last2) {
        last2.detail = JSON.stringify({args:e.args, result:e.result}, null, 2);
        last2.serverMs = e.ms;
      }
    } else if (e.type === 'answer') {
      finish(null);
      showAnswer(e.text, question);
    } else if (e.type === 'error') {
      finish(null);
      src.close();
      showError({error: e.text});
    } else if (e.type === 'done') {
      finish(`finished after ${e.rounds} tool ${e.rounds === 1 ? 'round' : 'rounds'}`);
      src.close();
    }
    draw();
  };
  // An EventSource reconnects by default. There is nothing to reconnect
  // to here -- the run is over -- so close it and say what happened.
  src.onerror = () => {
    src.close();
    clearInterval(runTimer);
    const last = steps[steps.length - 1];
    if (last && last.state === 'run') {
      last.state = 'ok';
      steps.push({state:'ok', label:'the connection to the node ended', ms:0});
      draw();
    }
  };
}

// The answer, plus the one button that turns it into something a
// supervisor or a journal can read: a self-contained printable report,
// written by the same write_report tool an agent would call over MCP.
function showAnswer(text, question) {
  out.innerHTML = `<div class="card"><h3>Answer</h3>`
    + `<p>${esc(text).replace(/\\n/g, '<br>')}</p></div>`
    + `<div class="search"><button onclick="saveReport()">`
    + `Save this as a printable report</button></div>`;
  out.dataset.answer = text;
  out.dataset.question = question;
}

async function saveReport() {
  busyIn(out, 'Writing the report');
  // Section keys are `heading` and `body`, and `question` is required:
  // exactly the contract write_report gives an agent over MCP. This
  // button is not a private path into the node, it is the ordinary one.
  const r = await call('write_report', {
    title: out.dataset.question.slice(0, 80),
    question: out.dataset.question,
    sections: [
      {heading: 'Answer', body: out.dataset.answer},
      {heading: 'How this was produced',
       body: 'A model running on this machine chose and ran the tools '
           + 'listed below, through the same interface an external agent '
           + 'uses over MCP. Every claim carries its evidence tier.'},
      {heading: 'What the model actually did',
       body: steps.map(s => s.label).join('; ')},
    ],
  });
  if (failed(r)) return showError(r);
  out.innerHTML = `<div class="card"><h3>Report saved</h3>`
    + `<p>${esc(r.sha256.slice(0,12))} &middot; `
    + `<a href="${esc(r.url_on_a_running_node)}" target="_blank">open it</a>, `
    + `then use your browser's Print to save it as a PDF.</p></div>`;
  loadReports();
}

// busy(), but into any element: the answer panel has its own spinner
// while the look-up spinner may be running elsewhere.
function busyIn(el, label) {
  el.innerHTML = `<p class="spin">${esc(label)}&hellip;</p>`;
}

// ------------------------------------------------------- your own data
//
// The other half of the question "how do I use this": not looking things
// up, but bringing a measurement in. A plate-reader CSV is the real
// first artefact of a wet lab, so that is the door. It goes through
// ingest_plate, the same QC gate the CLI uses, and the same gate an
// agent must pass over MCP -- there is no softer path for the browser.
//
// The file never leaves the machine: FileReader reads it here and the
// text goes to the node on localhost. Saying so matters, because the
// people this is for are often working with unpublished results.

let lastPlate = null;

function wellList(id) {
  return document.getElementById(id).value
    .split(',').map(w => w.trim().toUpperCase()).filter(Boolean);
}

async function ingest(text) {
  const el = document.getElementById('labout');
  if (text === undefined) {
    const f = document.getElementById('csv').files[0];
    if (!f) { el.innerHTML = '<p class="spin">Choose a CSV first.</p>'; return; }
    try {
      text = await f.text();
    } catch (e) {
      el.innerHTML = `<div class="card err"><h3>Could not read that file</h3>`
        + `<p>${esc(e.message)}</p></div>`;
      return;
    }
  }
  busyIn(el, 'Parsing and checking the plate');
  const r = await call('ingest_plate', {
    csv_text: text,
    positive_controls: wellList('pos'),
    negative_controls: wellList('neg'),
  });
  if (failed(r)) { el.innerHTML = ''; return showError(r); }
  lastPlate = r;
  renderPlate(r);
}

// The verdict, in the order a person needs it: did it pass, on what
// number, and what was wrong if not. A rejected plate is not a failure
// of the software and the wording should not suggest it is.
function renderPlate(r) {
  const el = document.getElementById('labout');
  const ok = r.passed;
  const c = r.checks || {};
  const edge = c.edge || {};
  const rows = [];
  if (c.z_prime != null) rows.push(["Z&prime;", c.z_prime.toFixed(4)]);
  if (r.layout) rows.push(["Layout read", esc(r.layout)]);
  if (r.n_wells != null) rows.push(["Wells read", r.n_wells]);
  if (c.controls_overlap != null)
    rows.push(["Controls overlap", c.controls_overlap ? "yes" : "no"]);
  if (edge.ratio != null)
    rows.push(["Edge / interior", edge.ratio.toFixed(3)
      + (edge.flagged ? " &mdash; flagged" : "")]);
  if (r.unreadable_cells && r.unreadable_cells.length)
    rows.push(["Cells skipped", r.unreadable_cells.length]);

  const reasons = (r.failures || []).map(x => `<li>${esc(x)}</li>`).join('');
  el.innerHTML = `<div class="card${ok ? '' : ' err'}">`
    + `<h3>${esc(r.verdict || (ok ? 'Plate accepted' : 'Plate rejected'))}</h3>`
    + `<table>${rows.map(([k, v]) => `<tr><td>${k}</td><td>${v}</td></tr>`).join('')}`
    + `</table>`
    + (reasons ? `<ul>${reasons}</ul>` : '')
    + (edge.advice ? `<p class="spin">${esc(edge.advice)}</p>` : '')
    + (ok ? '' : `<p>Nothing is recorded from a rejected plate. Repeat it
         rather than reporting it with a caveat: a bad plate that reaches
         the model teaches the wrong thing, and from then on the error is
         invisible.</p>`)
    + `</div>`
    + `<div class="search">`
    + `<button onclick="askPlate()">Ask the AI about this plate</button>`
    + `<button class="ghost" onclick="platePdf()">Save as a printable report</button>`
    + `</div>`;
}

// Hand the model the numbers, not a description of them. It then uses
// the ordinary tools -- fit_curve, record_result -- on real values.
function askPlate() {
  if (!lastPlate) return;
  const wells = lastPlate.wells || {};
  const sample = Object.entries(wells).slice(0, 96)
    .map(([w, v]) => `${w}=${v}`).join(' ');
  const z = (lastPlate.checks || {}).z_prime;
  askThis(
    `I ran a plate. Quality control ${lastPlate.passed ? 'passed' : 'failed'}`
    + (z != null ? ` with Z-prime ${z.toFixed(3)}` : '')
    + `. The readings are: ${sample}. Untreated controls `
    + `${wellList('pos').join(',')}, inhibited controls `
    + `${wellList('neg').join(',')}. Tell me what this plate shows, say `
    + `plainly whether it can be trusted, and what I should do next.`);
}

// A report carrying the plate map itself, drawn by the node as inline
// SVG so the file stays self-contained and prints the same everywhere.
async function platePdf() {
  if (!lastPlate) return;
  const el = document.getElementById('labout');
  busyIn(el, 'Writing the report');
  const r = await call('write_report', {
    title: 'Plate QC report',
    question: 'Does this plate pass quality control, and what does it show?',
    sections: [
      {heading: 'Verdict',
       body: lastPlate.passed
         ? 'This plate passed quality control.'
         : 'This plate was rejected by quality control and nothing from it '
           + 'has been recorded.'},
      {figure: 'plate', wells: lastPlate.wells, heading: 'Plate readings',
       caption: ((lastPlate.checks || {}).z_prime != null)
         ? `Z-prime ${lastPlate.checks.z_prime.toFixed(4)}. `
           + `${lastPlate.n_wells} wells.` : ''},
    ],
  });
  if (failed(r)) { el.innerHTML = ''; return showError(r); }
  el.innerHTML = `<div class="card"><h3>Report saved</h3>`
    + `<p><a href="${esc(r.url_on_a_running_node)}" target="_blank">open it</a>,`
    + ` then use your browser's Print to save it as a PDF.</p></div>`;
  loadReports();
}

// A plate anyone can try without owning a plate reader. Eight untreated
// wells high, eight inhibited wells low, a dose series between them --
// enough for Z-prime to mean something and for a curve to be fitted.
function demoPlate() {
  const rows = ['A','B','C','D','E','F','G','H'];
  const lines = ['well,value'];
  for (const [ri, row] of rows.entries()) {
    for (let col = 1; col <= 12; col++) {
      let v;
      if (col === 1) v = 1.00 + (ri % 3) * 0.012;        // untreated
      else if (col === 12) v = 0.05 + (ri % 3) * 0.010;  // fully inhibited
      else {
        const dose = Math.pow(10, (col - 2) / 2.5 - 1);  // 0.1 -> ~40 uM
        v = 0.05 + 0.95 / (1 + dose / 2.0) + (ri % 3) * 0.008;
      }
      lines.push(`${row}${col},${v.toFixed(4)}`);
    }
  }
  document.getElementById('pos').value = 'A1,B1,C1,D1,E1,F1,G1,H1';
  document.getElementById('neg').value = 'A12,B12,C12,D12,E12,F12,G12,H12';
  ingest(lines.join('\\n'));
}

// ----------------------------------------------------------- the tools
//
// Every tool, listed and runnable, with a form built from the tool's own
// JSON schema. Written this way for one reason: a hand-built panel per
// tool means the UI shows whichever features somebody remembered, and
// the rest -- docking, screening, structures, derivatisation, hit rates
// -- stay invisible to anyone who is not reading the source. That is
// the same failure as a screening run that shows only the top ten: the
// user is quietly shown a subset and never told what was left out.
//
// So the list is generated. A tool added to services.py tomorrow
// appears here with no change to this file.

async function loadTools() {
  let cat = [];
  try { cat = await (await fetch('/api/tools')).json(); } catch (e) { return; }
  document.getElementById('ntools').textContent = cat.length;

  // Grouped by policy tier, in the order work actually happens, so the
  // list reads as a workflow rather than as an alphabetical dump.
  const order = ['discover', 'analyse', 'design', 'simulate', 'record', 'govern'];
  const groups = {};
  for (const t of cat) (groups[t.policy] = groups[t.policy] || []).push(t);

  const tiers = Object.keys(groups).sort(
    (a, b) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99));

  document.getElementById('tools').innerHTML = tiers.map(tier =>
    `<h3 class="tier-h">${esc(tier)}</h3>` + groups[tier].map(toolCard).join('')
  ).join('');
}

function toolCard(t) {
  const props = (t.schema && t.schema.properties) || {};
  const required = (t.schema && t.schema.required) || [];
  const fields = Object.entries(props).map(([name, spec]) => {
    const req = required.includes(name);
    const type = spec.type === 'array'
      ? `list of ${(spec.items && spec.items.type) || 'value'}, comma separated`
      : (spec.type || 'string');
    return `<label class="field"><span>${esc(name)}`
      + `${req ? '' : ' <i>optional</i>'}</span>`
      + `<input data-tool="${esc(t.name)}" data-arg="${esc(name)}"`
      + ` data-type="${esc(spec.type || 'string')}"`
      + ` placeholder="${esc(type)}"></label>`;
  }).join('');

  return `<details class="tool"><summary><code>${esc(t.name)}</code>`
    + ` <span class="tdesc">${esc(t.description.replace(/^\\[\\w+\\]\\s*/, ''))}`
    + `</span></summary>`
    + (fields ? `<div class="fields">${fields}</div>`
              : `<p class="spin">Takes no arguments.</p>`)
    + `<div class="search"><button onclick="runTool('${esc(t.name)}')">Run`
    + `</button></div><div id="r-${esc(t.name)}"></div></details>`;
}

// Values come out of text inputs as strings. The schema says what each
// one should be, so convert here rather than making every user type
// valid JSON -- and if a number will not parse, say so against that
// field instead of sending nonsense to the node.
function collectArgs(name) {
  const args = {};
  const bad = [];
  document.querySelectorAll(`input[data-tool="${CSS.escape(name)}"]`).forEach(el => {
    const raw = el.value.trim();
    if (!raw) return;
    const t = el.dataset.type;
    if (t === 'integer' || t === 'number') {
      const n = Number(raw);
      if (Number.isNaN(n)) { bad.push(`${el.dataset.arg} is not a number`); return; }
      args[el.dataset.arg] = t === 'integer' ? Math.round(n) : n;
    } else if (t === 'array') {
      args[el.dataset.arg] = raw.split(',').map(x => x.trim()).filter(Boolean);
    } else if (t === 'boolean') {
      args[el.dataset.arg] = /^(true|yes|1)$/i.test(raw);
    } else {
      args[el.dataset.arg] = raw;
    }
  });
  return {args, bad};
}

async function runTool(name) {
  const el = document.getElementById('r-' + name);
  const {args, bad} = collectArgs(name);
  if (bad.length) {
    el.innerHTML = `<div class="card err"><p>${esc(bad.join('; '))}</p></div>`;
    return;
  }
  const t0 = Date.now();
  busyIn(el, `Running ${name}`);
  const r = await call(name, args);
  const secs = ((Date.now() - t0) / 1000).toFixed(1);
  // The raw result, in full. Docking returns every pose, screening every
  // candidate including the failures: truncating it here would undo the
  // one guarantee the node makes about its own output.
  el.innerHTML = `<p class="spin">${esc(name)} finished in `
    + `<span class="el">${secs}s</span></p>`
    + `<pre>${esc(JSON.stringify(r, null, 2))}</pre>`;
}
loadTools();

// -------------------------------------------------------- sequence view
//
// The front of the funnel. Everything else in this node works on any
// organism already -- docking, screening, the bench loop -- but until
// there was a way to read a sequence there was no way in from a
// pathogen's own genome, which is the thing the whole platform is for.

function seqInput() { return document.getElementById('seqtext').value.trim(); }

document.getElementById('fastafile').addEventListener('change', async (ev) => {
  const f = ev.target.files[0];
  if (!f) return;
  try {
    // A chromosome is tens of megabytes and would wedge the textarea.
    // Read it, say so, and work from the first part.
    const text = await f.text();
    const cut = 400000;
    document.getElementById('seqtext').value = text.slice(0, cut);
    if (text.length > cut) {
      document.getElementById('seqout').innerHTML =
        `<div class="card err"><p>That file is ${(text.length/1e6).toFixed(1)} MB. `
        + `The first ${cut/1000} kb was loaded. Whole-chromosome work belongs `
        + `on the command line, not in a textarea.</p></div>`;
    }
  } catch (e) {
    document.getElementById('seqout').innerHTML =
      `<div class="card err"><p>Could not read that file: ${esc(e.message)}</p></div>`;
  }
});

async function readSeq() {
  const el = document.getElementById('seqout');
  const text = seqInput();
  if (!text) { el.innerHTML = '<p class="spin">Paste a sequence first.</p>'; return; }
  busyIn(el, 'Reading');
  const r = await call('read_sequence', {sequence: text});
  if (failed(r)) { el.innerHTML = ''; return showError(r); }
  if (!r.read) { el.innerHTML = `<div class="card err"><p>${esc(r.reason)}</p></div>`;
                 return; }
  el.innerHTML = r.records.map(rec => {
    const rows = [['Kind', rec.kind], ['Length', rec.length + ' residues']];
    if (rec.gc_percent != null) rows.push(['GC content', rec.gc_percent + '%']);
    if (rec.ambiguous) rows.push(['Unreadable (N)', rec.ambiguous]);
    const counts = Object.entries(rec.counts)
      .map(([k, v]) => `${k} ${v}`).join(' &middot; ');
    return `<div class="card"><h3>${esc(rec.id || 'sequence')}`
      + `${rec.description ? ' <span class="tdesc">'
          + esc(rec.description) + '</span>' : ''}</h3>`
      + `<table>${rows.map(([k, v]) =>
           `<tr><td>${esc(k)}</td><td>${esc(String(v))}</td></tr>`).join('')}`
      + `</table><p class="spin">${counts}</p>`
      // Monospace, in blocks of ten, the way sequence is printed
      // everywhere -- so a position can be counted off by eye.
      + `<pre class="seq">${esc(blocks(rec.preview))}`
      + `${rec.truncated_preview ? '\\n... (first 240 shown)' : ''}</pre></div>`;
  }).join('');
}

function blocks(seq, per = 10, perline = 60) {
  const out = [];
  for (let i = 0; i < seq.length; i += perline) {
    const line = seq.slice(i, i + perline);
    const grouped = line.match(new RegExp('.{1,' + per + '}', 'g')) || [];
    out.push(String(i + 1).padStart(6, ' ') + '  ' + grouped.join(' '));
  }
  return out.join('\\n');
}

async function orfSeq() {
  const el = document.getElementById('seqout');
  const text = seqInput();
  if (!text) { el.innerHTML = '<p class="spin">Paste a sequence first.</p>'; return; }
  busyIn(el, 'Searching six reading frames');
  const r = await call('find_orfs', {sequence: text, min_aa: 50});
  if (failed(r)) { el.innerHTML = ''; return showError(r); }
  if (!r.ran) { el.innerHTML = `<div class="card err"><p>${esc(r.reason)}</p></div>`;
                return; }
  if (!r.n_orfs) {
    el.innerHTML = `<div class="card"><h3>No reading frame of 50 residues `
      + `or more</h3><p>In ${r.sequence_length} bases. Short sequences `
      + `often have none, and that is the correct answer rather than a `
      + `failure.</p></div>`;
    return;
  }
  const rows = r.orfs.slice(0, 25).map(o =>
    `<tr><td>${o.strand}${o.frame}</td><td>${o.start}&ndash;${o.end}</td>`
    + `<td>${o.length_aa} aa</td>`
    + `<td><code>${esc(o.protein.slice(0, 32))}`
    + `${o.protein.length > 32 ? '&hellip;' : ''}</code></td></tr>`).join('');
  // The ceiling travels with the result, here as on every C-tier claim.
  el.innerHTML = `<div class="card"><h3>${r.n_orfs} reading `
    + `frame${r.n_orfs === 1 ? '' : 's'} <span class="tier C" `
    + `title="Computational prediction, no experimental evidence">C</span></h3>`
    + `<table><thead><tr><th>Frame</th><th>Position</th><th>Length</th>`
    + `<th>Protein</th></tr></thead><tbody>${rows}</tbody></table>`
    + (r.n_orfs > 25 ? `<p class="spin">Showing the 25 longest of `
        + `${r.n_orfs}. Use the find_orfs tool below for all of them.</p>` : '')
    + `</div><div class="card err"><h3>What this does not tell you</h3>`
    + `<p>${esc(r.ceiling)}</p></div>`;
}

// A real gene, so the example is not a toy: the first 480 bases of
// Mycobacterium tuberculosis inhA (Rv1484), the enoyl-ACP reductase
// that isoniazid targets. Shipped as text rather than fetched, so this
// works with the network down.
const INHA_START =
  'ATGACAGGACTGCTGGACGGCAAACGGATTCTGGTTAGCGGAATCATCACCGACTCGTCGATCGCGTTCCA' +
  'CATCGCACGGGTAGCCCAGGAACAGGGCGCCCAGCTGGTGCTGACCGGCTTCGACCGGCTCAGGCTGATTC' +
  'AGCGCATCACCGACCGGCTGCCGGCAAAGGCCCCGCTGCTCGAACTCGACGTGCAAAACGAGGAACACCTG' +
  'GCCAGCTTGGCCGGCCGGGTGACCGAGGCGATCGGCGCGGGGAACAAGCTCGACGGGGTGGTGCACTCGAT' +
  'TGGGTTCATGCCGCAGACCGGGATGGGCATCAACCCGTTCTTCGACGCGCCGTACGCGGACGTGTCCAAGG' +
  'GCATCCACATCTCGGCGTATTCGTATGCTTCGATGGCCAAGGCGCTGCTGCCGATCATGAACCCCGGCGGT' +
  'TCCATCGTCGGTATGGACTTCGACCCGAGCCGGGCGATGCCCGCCTACAACTGGATGACGGTCGCCAAGAG';

// Returns the promise so a caller can wait: #demo=orf used to fire the
// read and the ORF search together, and whichever finished last won the
// panel. Two async writers to one element is always this bug.
function demoSeq() {
  document.getElementById('seqtext').value =
    '>Rv1484 inhA M. tuberculosis enoyl-ACP reductase (first 480 bases)\\n'
    + INHA_START;
  return readSeq();
}

// ------------------------------------------------------------ targets
//
// The question a scientist starts from: of the four thousand things
// this pathogen makes, which are worth attacking? Everything downstream
// -- structures, docking, screening -- already worked on any organism;
// this is what feeds it.
//
// The table shows every protein, never a shortlist, and every component
// of every score. A total with no breakdown is an oracle, and the one
// thing this project refuses to be is an oracle.

let lastTargets = null;

async function nominate() {
  const el = document.getElementById('tgtout');
  const organism = document.getElementById('organism').value.trim();
  if (!organism) {
    el.innerHTML = '<p class="spin">Name an organism or a disease.</p>';
    return;
  }
  const homology = document.getElementById('homology').checked;
  busyIn(el, homology
    ? `Fetching the ${organism} proteome and searching the human one`
    : `Fetching and ranking the ${organism} proteome`);
  const t0 = Date.now();
  const r = await call('nominate_targets', {
    organism, check_human_homology: homology});
  if (failed(r)) { el.innerHTML = ''; return showError(r); }
  if (!r.fetched && r.reason) {
    el.innerHTML = `<div class="card err"><h3>Not found</h3>`
      + `<p>${esc(r.reason)}</p>`
      + (r.known ? `<p>Known here: ${r.known.map(esc).join(', ')}. `
          + `Any UniProt proteome id works too.</p>` : '')
      + `</div>`;
    return;
  }
  lastTargets = r;
  renderTargets(r, ((Date.now() - t0) / 1000).toFixed(0));
}

function renderTargets(r, secs) {
  const el = document.getElementById('tgtout');
  const s = r.summary || {};
  const keys = Object.keys(r.weights || {});

  const head = `<tr><th>#</th><th>Protein</th><th>Score</th>`
    + keys.map(k => `<th class="cmp">${esc(k.replace(/_/g, ' '))}</th>`).join('')
    + `</tr>`;
  // Draw a window, say so, and let the reader page through. The whole
  // ranking is in the response -- this is a rendering limit, not a
  // filter, and the wording has to make that difference obvious.
  const SHOW = 60;
  const body = r.targets.slice(0, SHOW).map(t => {
    const gene = (t.genes || '').split(' ')[0] || t.accession;
    const flag = t.flags && t.flags.length
      ? `<br><span class="warnflag">${esc(t.flags[0])}</span>` : '';
    return `<tr><td>${t.rank}</td>`
      + `<td><b>${esc(gene)}</b> <span class="tdesc">${esc(t.accession)}</span><br>`
      + `<span class="tdesc">${esc((t.protein || '').slice(0, 70))}</span>${flag}</td>`
      + `<td><b>${t.score}</b></td>`
      + keys.map(k => `<td class="cmp">${(t.components || {})[k] || ''}</td>`).join('')
      + `</tr>`;
  }).join('');

  el.innerHTML = `<div class="card"><h3>${esc(r.organism || '')} `
    + `<span class="tier C" title="Computational prediction, no `
    + `experimental evidence">C</span></h3>`
    + `<p class="spin">${r.n_proteins} proteins ranked in ${secs}s &middot; `
    + `${s.n_enzymes} enzymes &middot; ${s.n_with_structure} with a structure`
    + (s.homology_searched
        ? ` &middot; <b>${s.n_with_human_homologue}</b> have a human look-alike`
        : ` &middot; human homology <b>not searched</b>`)
    + `</p>`
    + (r.human_homology_unavailable
        ? `<p class="spin"><b>Homology unknown:</b> `
          // A pinned image digest is 71 characters of hex and tells a
          // reader nothing. Keep the sentence, drop the digest.
          + `${esc(r.human_homology_unavailable.replace(/@sha256:[0-9a-f]+/g, ''))} `
          + `Proteins are not being `
          + `treated as human-free &mdash; they are being treated as `
          + `unchecked, which is the safe direction.</p>` : '')
    + `<table class="tgt"><thead>${head}</thead><tbody>${body}</tbody></table>`
    + `<p class="spin">Showing the first ${Math.min(SHOW, r.n_proteins)} rows of `
    + `${r.n_proteins}. The rest were <b>not</b> filtered out &mdash; the whole `
    + `ranking is in the response, and <code>nominate_targets</code> returns `
    + `all of it to the CLI and to an agent.</p></div>`
    + `<div class="card err"><h3>How much to trust this</h3>`
    + `<p>${esc(r.ceiling)}</p></div>`
    + `<div class="search">`
    + `<button onclick="askTargets()">Ask the AI about these</button></div>`;
}

function askTargets() {
  if (!lastTargets) return;
  const top = lastTargets.targets.slice(0, 15)
    .map(t => `${(t.genes || '').split(' ')[0] || t.accession} (score ${t.score}`
      + (t.human_homologue
          ? `, ${Math.round(t.human_homologue.identity * 100)}% human-like)` : ')'))
    .join('; ');
  askThis(`I ranked the ${lastTargets.organism} proteome for drug targets. `
    + `The top of the list is: ${top}. Which of these would you pursue and `
    + `why? Say plainly what evidence is missing before any of them should `
    + `be taken to a laboratory.`);
}

fromHash();  // last: everything it touches is defined by here
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    """Serves the single-page UI, a JSON tool API, and printable reports.

    Routes:
        GET  /                 the page
        GET  /api/tools        the catalogue, for debugging and clients
        GET  /report/<species> a printable dossier
        GET  /report/blob/<sha256> a report written by write_report
        GET  /api/reports      past reports, newest first
        POST /api/call         {"tool": name, "args": {...}} -> JSON

    Deliberately bound to 127.0.0.1 by serve(): this is a personal research
    node, not a public service, and it has no authentication because it is
    not meant to be reachable from anywhere else.
    """

    db = None  # path; each request opens its own connection
    server_version = "asili"

    # ponytail: a connection per request, not one shared with a lock. SQLite
    # objects cannot cross threads, opening one is microseconds, and WAL mode
    # makes concurrent readers free. A lock would serialise reads for nothing.
    def _con(self):
        """Open a connection for this request. See the note above."""
        con = store.connect(self.db)
        store.init(con)
        return con

    #: Seconds a single request may hold a worker thread. Without this a
    #: client that announces Content-Length: 99999 and then sends two
    #: bytes blocks rfile.read() for ever, and that thread never comes
    #: back. Enough of those and the node stops answering anyone --
    #: found by sending exactly that during a stress test. It is not a
    #: remote threat while the server binds to 127.0.0.1, but a node is
    #: meant to be shared eventually, and a wedged thread is a bug now.
    timeout = 60

    #: Largest request body accepted, 32 MB. Sequence files and plate
    #: exports are the big ones and are nowhere near this; a number
    #: larger than this is a mistake or an attack, and either way the
    #: answer is to say so rather than to allocate the memory.
    MAX_BODY = 32 * 1024 * 1024

    def log_message(self, *a):
        """Silence the default per-request logging to stderr."""

    def _send(self, body: bytes, ctype: str, code: int = 200):
        """Write one complete response. Always sets Content-Length."""
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        """Serve the page, the tool catalogue, or a printable report."""
        self._guarded(self._get)

    def do_POST(self):
        """Run one tool and return its result as JSON."""
        self._guarded(self._post)

    def _guarded(self, handler):
        """Run one request handler so that no failure kills the server.

        http.server runs each request on its own thread, and an exception
        escaping a handler prints a traceback to the terminal and drops
        the connection with no response. The browser shows that as the
        page hanging or reloading, which is exactly how a crash here was
        first reported: a search for "viral cure for bacteria typhoid"
        made FTS5 raise, and the UI appeared to restart itself.

        So every request ends in a response. A broken pipe is the browser
        navigating away mid-response and is not worth a word. Everything
        else becomes a 500 with the exception type, which is enough for a
        bug report, and is also printed to the terminal, where the person
        running the node can see it.
        """
        try:
            handler()
        except (BrokenPipeError, ConnectionResetError):
            return  # the browser left; there is nobody to answer
        except Exception as exc:  # noqa: BLE001 -- the request boundary
            print(f"asili: {self.command} {self.path}: {exc!r}", file=sys.stderr)
            try:
                self._send(f"{type(exc).__name__}: {exc}".encode(), "text/plain", 500)
            except OSError:
                pass  # the socket went too; nothing left to do

    def _get(self):
        """Route one GET."""
        path = urlparse(self.path).path
        if path == "/":
            return self._send(PAGE.encode(), "text/html; charset=utf-8")
        # Past reports, newest first, so the UI can offer them without
        # anyone pasting a hash.
        if path == "/api/reports":
            rows = store.entities(self._con(), "report")
            listing = [
                {
                    "sha256": r["ref"],
                    "url": f"/report/blob/{r['ref']}",
                    "title": r["props"].get("title", "untitled"),
                    "author": r["props"].get("author", ""),
                }
                for r in rows
            ]
            return self._send(json.dumps(listing[::-1]).encode(), "application/json")
        # The whole catalogue, schemas included. The page builds a form
        # per tool from this, so every tool the node has is reachable
        # from the browser the day it is written -- nobody has to
        # remember to add a panel, and nothing stays hidden behind the
        # handful of buttons somebody thought to build.
        if path == "/api/tools":
            schemas = {t["name"]: t["inputSchema"] for t in services.tool_schemas()}
            cat = [
                {
                    "name": n,
                    "policy": pol,
                    "description": desc,
                    "schema": schemas.get(n, {}),
                }
                for n, (_fn, pol, desc) in sorted(services.CATALOGUE.items())
            ]
            return self._send(json.dumps(cat).encode(), "application/json")
        # Reports an agent wrote, addressed by content hash. The hash is
        # the address on purpose: the same report always has the same URL,
        # so it can be cited in a paper and re-fetched years later.
        # The live view. A question goes in, and every step of the work
        # comes back as it happens rather than all at once at the end:
        # which tool the model chose, what it passed, what came back.
        # Server-sent events, because they are one HTTP response and a
        # stdlib server can write them -- no websocket, no dependency.
        # Which local models exist, so the page can say up front whether
        # asking is even possible. Promising an AI and then failing when
        # the question is sent is worse than saying so at the start.
        if path == "/api/models":
            from . import agent

            return self._send(
                json.dumps(agent.available()).encode(), "application/json"
            )
        if path == "/api/ask":
            return self._ask(parse_qs(urlparse(self.path).query))
        if path.startswith("/report/blob/"):
            sha = unquote(path[len("/report/blob/") :]).strip().lower()
            # A path component reaches the filesystem through blob_path, so
            # it is checked here rather than trusted: only a hex digest.
            if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
                return self._send(b"not a content hash", "text/plain", 400)
            data = store.get_blob(self._con(), sha)
            if data is None:
                return self._send(b"no such report on this node", "text/plain", 404)
            return self._send(data, "text/html; charset=utf-8")
        if path.startswith("/report/"):
            con = self._con()
            species = unquote(path[len("/report/") :])
            html = report.dossier_for(con, species)
            if html is None:
                return self._send(b"not found", "text/plain", 404)
            return self._send(html.encode(), "text/html; charset=utf-8")
        self._send(b"not found", "text/plain", 404)

    def _ask(self, params):
        """Stream one agent run to the browser as server-sent events.

        Each event is one line of JSON. The browser renders them as they
        arrive, so a run that takes two minutes shows two minutes of
        work instead of two minutes of nothing. The connection staying
        open *is* the progress indicator: if it closes, the run ended.

        Nothing here raises. A missing model, an unreachable Ollama, a
        bug in a tool -- each becomes an `error` event the page can
        display, because a half-written event stream shows the user a
        frozen page with no explanation.
        """
        from . import agent

        question = (params.get("q") or [""])[0].strip()
        model = (params.get("model") or ["qwen3:8b"])[0]

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        def emit(event):
            self.wfile.write(f"data: {json.dumps(event, default=str)}\n\n".encode())
            self.wfile.flush()

        if not question:
            emit({"type": "error", "text": "no question given"})
            return
        try:
            result = agent.ask(
                self._con(),
                question,
                model=model,
                verbose=False,
                on_event=emit,
            )
            emit({"type": "done", "rounds": result["rounds"]})
        except Exception as exc:  # noqa: BLE001 -- must reach the page as text
            emit({"type": "error", "text": f"{exc}"})

    def _post(self):
        """Run one tool and return its result as JSON.

        Errors become a 400 carrying the message, never a stack trace: the
        caller is either a browser or a language model, and both do better
        with a sentence than with a traceback.
        """
        if urlparse(self.path).path != "/api/call":
            return self._send(b"not found", "text/plain", 404)
        try:
            # Inside the try: a malformed Content-Length is a bad request,
            # not a server fault, and int() on one raises.
            n = int(self.headers.get("Content-Length") or 0)
            if n < 0:
                raise ValueError("negative Content-Length")
            if n > self.MAX_BODY:
                return self._send(
                    json.dumps(
                        {"error": f"body too large: {n} bytes, limit {self.MAX_BODY}"}
                    ).encode(),
                    "application/json",
                    413,
                )
            body = self.rfile.read(n) if n else b"{}"
            # A client may promise more than it sends. The socket timeout
            # above stops that hanging for ever; this turns the short read
            # into a clear 400 rather than a confusing JSON parse error.
            if len(body) < n:
                raise ValueError(
                    f"request ended early: {len(body)} of {n} bytes arrived"
                )
            req = json.loads(body or b"{}")
            result = services.call(
                self._con(), req.get("tool", ""), req.get("args") or {}
            )
        except Exception as exc:  # surface, never swallow
            return self._send(
                json.dumps({"error": str(exc)}).encode(), "application/json", 400
            )
        return self._send(json.dumps(result, default=str).encode(), "application/json")


def serve(db=None, port: int = 8787, open_browser: bool = True) -> None:
    """Run the web interface until interrupted.

    This is the entry point for non-technical users: one command, a browser
    opens, and no further terminal use is required.

    Args:
        db: database path, or None for the default node.
        port: localhost port.
        open_browser: set False for headless use and tests.

    """
    store.init(store.connect(db))  # ensure the schema exists once
    Handler.db = db
    url = f"http://127.0.0.1:{port}"
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Asili Biogen is running at {url}\nPress Ctrl-C to stop.")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
