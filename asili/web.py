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
from urllib.parse import unquote, urlparse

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
footer{max-width:46rem;margin:4rem auto 0;color:var(--mute);font-size:.82rem;
       border-top:1px solid var(--rule);padding-top:1rem;}
a{color:var(--accent);}
.rep-h { font-size:1rem; margin:2.4rem 0 .4rem; font-weight:600; }
#reports code { font:.85em ui-monospace,SFMono-Regular,Menlo,monospace; }
</style></head><body>
<header>
  <h1>Asili Biogen</h1>
  <p class="tag">Ask about a medicinal plant, a compound, or a pathogen.</p>
</header>
<main>
  <div class="search">
    <input id="q" placeholder="Try: Moringa, or bitter leaf, or malaria"
           autocomplete="off" autofocus>
    <button onclick="search()">Search</button>
  </div>
  <p class="hint">Examples:
    <b onclick="go('Artemisia annua')">Artemisia annua</b> ·
    <b onclick="go('Prunus africana')">Prunus africana</b> ·
    <b onclick="go('Sutherlandia frutescens')">Sutherlandia frutescens</b></p>
  <div id="out"></div>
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

async function call(tool, args) {
  const r = await fetch('/api/call', {method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({tool, args})});
  return r.json();
}
function esc(s){const d=document.createElement('div');d.textContent=s??'';return d.innerHTML;}

async function search() {
  const term = q.value.trim(); if (!term) return;
  out.innerHTML = '<p class="spin">Searching&hellip;</p>';
  const hits = await call('find', {query: term});
  if (!hits || !hits.length) {
    out.innerHTML = '<p class="spin">Nothing found. Try a species name, a '
      + 'common name, or an ailment.</p>'; return; }
  out.innerHTML = hits.map(h => `<div class="card" onclick="go('${esc(h.ref)}')">
      <h3>${esc(h.ref)}</h3>
      <p>${esc(h.kind)}${h.props && h.props.common && h.props.common.length
          ? ' &middot; ' + esc(h.props.common.join(', ')) : ''}</p></div>`).join('');
}

async function go(species) {
  q.value = species;
  out.innerHTML = '<p class="spin">Loading&hellip;</p>';
  const p = await call('get_plant', {species});
  if (!p) { out.innerHTML = '<p class="spin">Not a plant in this node.</p>'; return; }
  const plan = await call('extraction_plan', {species: p.species});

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
        if path == "/api/tools":
            cat = {
                n: {"policy": p, "description": d}
                for n, (_, p, d) in services.CATALOGUE.items()
            }
            return self._send(json.dumps(cat).encode(), "application/json")
        # Reports an agent wrote, addressed by content hash. The hash is
        # the address on purpose: the same report always has the same URL,
        # so it can be cited in a paper and re-fetched years later.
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
            req = json.loads(self.rfile.read(n) or b"{}")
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
