"""Reports as self-contained HTML, printed to PDF by the browser.

ponytail: no reportlab, no WeasyPrint, no wkhtmltopdf, no LaTeX. Every one of
them needs system libraries that break the "installs anywhere" promise -- Cairo
and Pango on Windows are a support burden on their own. Every computer that can
open this file already has a PDF writer: Ctrl/Cmd-P -> Save as PDF. The @page
and print rules below handle pagination, margins and page numbers.

Upgrade path if a headless server ever needs PDFs with no human: add Playwright
as an optional extra and call page.pdf() on this same HTML. The HTML does not
change.
"""

from __future__ import annotations

import html
import json
from datetime import date

from . import evidence

CSS = """
:root { --ink:#1a1a1a; --mute:#6b6b6b; --rule:#e0ded9; --warn:#8a5a00;
        --stop:#8a1f11; --paper:#fffdf9; }
* { box-sizing:border-box; }
body { max-width:46rem; margin:0 auto; padding:3rem 1.5rem 6rem;
       font:16px/1.65 Georgia,'Iowan Old Style',serif; color:var(--ink);
       background:var(--paper); }
h1 { font-size:1.9rem; line-height:1.2; margin:0 0 .3rem; }
h2 { font-size:1.15rem; margin:2.6rem 0 .8rem; padding-bottom:.3rem;
     border-bottom:1px solid var(--rule); font-weight:600; }
h3 { font-size:1rem; margin:1.6rem 0 .4rem; font-weight:600; }
.sub { color:var(--mute); font-size:.9rem; margin:0 0 2rem; }
p, li { margin:0 0 .8rem; }
ul { padding-left:1.1rem; }
table { width:100%; border-collapse:collapse; margin:1rem 0; font-size:.92rem; }
th, td { text-align:left; padding:.45rem .6rem; border-bottom:1px solid var(--rule);
         vertical-align:top; }
th { font-weight:600; color:var(--mute); font-size:.8rem;
     text-transform:uppercase; letter-spacing:.04em; }
.tier { display:inline-block; min-width:1.9rem; text-align:center;
        padding:.1rem .35rem; border:1px solid var(--rule); border-radius:3px;
        font:600 .75rem/1.4 ui-monospace,SFMono-Regular,Menlo,monospace;
        background:#fff; }
.tier.C { border-color:var(--warn); color:var(--warn); }
.note { border-left:3px solid var(--rule); padding:.6rem 0 .6rem 1rem;
        margin:1.2rem 0; color:var(--mute); font-size:.93rem; }
.note.warn { border-color:var(--warn); color:var(--warn); }
.note.stop { border-color:var(--stop); color:var(--stop); }
.prov { font:.8rem/1.6 ui-monospace,SFMono-Regular,Menlo,monospace;
        color:var(--mute); white-space:pre-wrap; word-break:break-word; }
.noprint { margin:2rem 0; }
button { font:inherit; font-size:.9rem; padding:.5rem 1.1rem; cursor:pointer;
         border:1px solid var(--ink); background:var(--ink); color:#fff;
         border-radius:4px; }
@media print {
  @page { margin:18mm 16mm; }
  body { max-width:none; padding:0; background:#fff; font-size:11pt; }
  .noprint { display:none !important; }
  h2 { break-after:avoid; } h3 { break-after:avoid; }
  table, .note { break-inside:avoid; }
  a[href^="http"]::after { content:" (" attr(href) ")"; font-size:.8em;
                           color:var(--mute); }
}
"""

PRINT_BUTTON = (
    '<div class="noprint"><button onclick="window.print()">'
    'Print or save as PDF</button></div>'
)


def _e(x) -> str:
    return html.escape(str(x if x is not None else ""))


def tier_badge(t: str) -> str:
    cls = "tier C" if t == "C" else "tier"
    return f'<span class="{cls}" title="{_e(evidence.describe(t))}">{_e(t)}</span>'


def section(title: str, body: str) -> str:
    return f"<h2>{_e(title)}</h2>\n{body}"


def table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return '<p class="prov">no rows</p>'
    head = "".join(f"<th>{_e(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def note(text: str, kind: str = "") -> str:
    return f'<div class="note {kind}">{_e(text)}</div>'


def render(title: str, question: str, blocks: list[str],
           author: str = "", node: str = "") -> str:
    """Assemble a printable report."""
    meta = " · ".join(filter(None, [
        author, node, date.today().isoformat(), "Asili Biogen"]))
    caveat = note(
        "Every claim in this report carries an evidence tier. C means a "
        "computational prediction with no experimental evidence behind it, and "
        "is a different kind of claim from E0-E4, not a lower grade. Nothing "
        "here is a clinical recommendation.", "warn")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_e(title)}</title><style>{CSS}</style></head>
<body>
<h1>{_e(title)}</h1>
<p class="sub">{_e(meta)}</p>
{PRINT_BUTTON}
<h2>Question</h2>
<p>{_e(question)}</p>
{caveat}
{chr(10).join(blocks)}
<h2>Evidence ladder</h2>
{table(["Tier", "Meaning"],
       [[tier_badge(t), _e(m)] for t, m in evidence.TIERS.items()])}
{PRINT_BUTTON}
</body></html>"""


def plant_report(plant: dict, extraction: dict | None = None,
                 interactions: list[dict] | None = None, author: str = "") -> str:
    """A complete, printable dossier for one medicinal plant."""
    sp = plant["species"]
    blocks = []

    rows = [["Also called", _e(", ".join(plant.get("common") or []) or "--")],
            ["Part used", _e(", ".join(plant.get("part") or []))],
            ["Traditional preparation", _e(", ".join(plant.get("preparation") or []))],
            ["Traditional uses", _e(", ".join(
                u["use_text"] for u in plant.get("traditional_uses", [])))],
            ["Evidence tiers present", " ".join(
                tier_badge(t) for t in plant.get("evidence_tiers", []))]]
    blocks.append(section("The plant", table(["", ""], rows)))

    if plant.get("caveat"):
        blocks.append(note(plant["caveat"], "stop"))

    if plant.get("compounds"):
        blocks.append(section("Known constituents", "<ul>" + "".join(
            f"<li>{_e(c)}</li>" for c in plant["compounds"]) + "</ul>"))

    safety = []
    if plant.get("toxicity_flag"):
        safety.append(note("Toxicity: " + plant["toxicity_flag"], "stop"))
    if plant.get("interaction_risk"):
        safety.append(note("Documented interaction risk: "
                           + ", ".join(plant["interaction_risk"]), "warn"))
    if not safety:
        safety.append(note("No toxicity or interaction record in this node. "
                           "That means UNKNOWN, not safe.", "warn"))
    blocks.append(section("Safety", "".join(safety)))

    hc = plant.get("harvest_concern")
    if hc and hc != "none":
        msg = ("A renewable part of this same plant serves the same use. Use it."
               if hc == "avoidable" else
               "Harvesting this part damages or kills the plant. A lead from "
               "this species must produce a cultivation, semi-synthesis or "
               "bioproduction route -- never a harvest plan.")
        extra = (f" CITES {plant['cites']}." if plant.get("cites") else "")
        blocks.append(section("Sustainability",
                              note(f"{hc}. {msg}{extra}", "warn")))

    if extraction:
        rows = [[_e(s["method"]), _e(s["polarity"]), _e(", ".join(s["targets"]))]
                for s in extraction["proposed_steps"]]
        body = table(["Proposed method", "Polarity", "Targets"], rows)
        if extraction.get("mismatch_warning"):
            body += note(extraction["mismatch_warning"], "warn")
        body += "<h3>Before any hit is ranked</h3><ul>" + "".join(
            f"<li>{_e(x)}</li>"
            for x in extraction["mandatory_before_any_hit_is_ranked"]) + "</ul>"
        body += note(extraction["note"])
        blocks.append(section("Extraction plan  " + tier_badge("C"), body))

    for ic in interactions or []:
        kind = "stop" if ic["shared_pathway"] else "warn"
        body = note(f"{ic['drug']} ({ic['drug_class']}): {ic['flag']}", kind)
        body += note(ic["ceiling"])
        blocks.append(section(f"Interaction: {ic['drug']}  " + tier_badge("C"), body))

    prov = plant.get("traditional_uses") or []
    if prov:
        rows = [[_e(u["use_text"]), _e(u["source_kind"]), _e(u["source_ref"]),
                 _e(u.get("community") or "--"), _e(u["consent_status"])]
                for u in prov]
        blocks.append(section(
            "Provenance and consent",
            table(["Use", "Source kind", "Source", "Community", "Consent"], rows)
            + note("Attribution is a query result, not a promise. Records "
                   "marked published_literature derive from published sources; "
                   "field records require prior informed consent and an "
                   "access-and-benefit-sharing agreement under the Nagoya "
                   "Protocol.")))

    return render(f"{sp}: discovery dossier",
                  f"What does this node know about {sp}, and what should a "
                  f"laboratory do next?", blocks, author=author)
