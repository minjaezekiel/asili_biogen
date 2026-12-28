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
.fig { margin:1.6rem 0; padding:0; break-inside:avoid; page-break-inside:avoid; }
.fig figcaption { color:var(--mute); font-size:.85rem; text-align:center;
                  margin-top:.4rem; }
.fig svg { border:1px solid var(--rule); border-radius:3px; }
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
    "Print or save as PDF</button></div>"
)


def escape(x) -> str:
    """HTML-escape any value. Public: callers outside this module need it."""
    return html.escape(str(x if x is not None else ""))


def tier_badge(t: str) -> str:
    """Render an evidence tier as a badge, with its meaning as a tooltip.

    C is styled differently from E0-E4 on purpose: it is a different kind of
    claim, not a lower grade on the same scale.
    """
    cls = "tier C" if t == "C" else "tier"
    return (
        f'<span class="{cls}" title="{escape(evidence.describe(t))}">{escape(t)}</span>'
    )


def section(title: str, body: str, badge: str = "") -> str:
    """One report section.

    The title is escaped, always: plant names and drug names reach this
    from a YAML file a stranger may have edited, and a report is a thing
    people open in a browser. Markup that belongs in the heading -- an
    evidence badge -- goes through `badge`, which is the only part
    trusted as HTML. Concatenating a badge onto `title` instead prints
    the tag itself, which is what this heading used to do.

    Args:
        title: heading text, escaped here.
        body: trusted HTML; escape before passing it.
        badge: trusted HTML appended inside the heading, e.g. tier_badge.

    Returns:
        The section's HTML.

    """
    return f"<h2>{escape(title)}{badge}</h2>\n{body}"


def table(headers: list[str], rows: list[list[str]]) -> str:
    """Render a table. Cells are trusted HTML -- escape() them first."""
    if not rows:
        return '<p class="prov">no rows</p>'
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def note(text: str, kind: str = "") -> str:
    """A callout. kind is "" (neutral), "warn" (amber) or "stop" (red).

    Text is escaped here, because notes usually carry messages from tool
    output rather than hand-written markup.
    """
    return f'<div class="note {kind}">{escape(text)}</div>'


def render(
    title: str, question: str, blocks: list[str], author: str = "", node: str = ""
) -> str:
    """Assemble a printable report."""
    meta = " · ".join(
        filter(None, [author, node, date.today().isoformat(), "Asili Biogen"])
    )
    caveat = note(
        "Every claim in this report carries an evidence tier. C means a "
        "computational prediction with no experimental evidence behind it, and "
        "is a different kind of claim from E0-E4, not a lower grade. Nothing "
        "here is a clinical recommendation.",
        "warn",
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title><style>{CSS}</style></head>
<body>
<h1>{escape(title)}</h1>
<p class="sub">{escape(meta)}</p>
{PRINT_BUTTON}
<h2>Question</h2>
<p>{escape(question)}</p>
{caveat}
{chr(10).join(blocks)}
<h2>Evidence ladder</h2>
{
        table(
            ["Tier", "Meaning"],
            [[tier_badge(t), escape(m)] for t, m in evidence.TIERS.items()],
        )
    }
{PRINT_BUTTON}
</body></html>"""


def plant_report(
    plant: dict,
    extraction: dict | None = None,
    interactions: list[dict] | None = None,
    author: str = "",
) -> str:
    """A complete, printable dossier for one medicinal plant."""
    sp = plant["species"]
    blocks = []

    rows = [
        ["Also called", escape(", ".join(plant.get("common") or []) or "--")],
        ["Part used", escape(", ".join(plant.get("part") or []))],
        ["Traditional preparation", escape(", ".join(plant.get("preparation") or []))],
        [
            "Traditional uses",
            escape(", ".join(u["use_text"] for u in plant.get("traditional_uses", []))),
        ],
        [
            "Evidence tiers present",
            " ".join(tier_badge(t) for t in plant.get("evidence_tiers", [])),
        ],
    ]
    blocks.append(section("The plant", table(["", ""], rows)))

    if plant.get("caveat"):
        blocks.append(note(plant["caveat"], "stop"))

    if plant.get("compounds"):
        blocks.append(
            section(
                "Known constituents",
                "<ul>"
                + "".join(f"<li>{escape(c)}</li>" for c in plant["compounds"])
                + "</ul>",
            )
        )

    safety = []
    if plant.get("toxicity_flag"):
        safety.append(note("Toxicity: " + plant["toxicity_flag"], "stop"))
    if plant.get("interaction_risk"):
        safety.append(
            note(
                "Documented interaction risk: " + ", ".join(plant["interaction_risk"]),
                "warn",
            )
        )
    if not safety:
        safety.append(
            note(
                "No toxicity or interaction record in this node. "
                "That means UNKNOWN, not safe.",
                "warn",
            )
        )
    blocks.append(section("Safety", "".join(safety)))

    hc = plant.get("harvest_concern")
    if hc and hc != "none":
        msg = (
            "A renewable part of this same plant serves the same use. Use it."
            if hc == "avoidable"
            else "Harvesting this part damages or kills the plant. A lead from "
            "this species must produce a cultivation, semi-synthesis or "
            "bioproduction route -- never a harvest plan."
        )
        extra = f" CITES {plant['cites']}." if plant.get("cites") else ""
        blocks.append(section("Sustainability", note(f"{hc}. {msg}{extra}", "warn")))

    if extraction:
        rows = [
            [
                escape(s["method"]),
                escape(s["polarity"]),
                escape(", ".join(s["targets"])),
            ]
            for s in extraction["proposed_steps"]
        ]
        body = table(["Proposed method", "Polarity", "Targets"], rows)
        if extraction.get("mismatch_warning"):
            body += note(extraction["mismatch_warning"], "warn")
        body += (
            "<h3>Before any hit is ranked</h3><ul>"
            + "".join(
                f"<li>{escape(x)}</li>"
                for x in extraction["mandatory_before_any_hit_is_ranked"]
            )
            + "</ul>"
        )
        body += note(extraction["note"])
        blocks.append(section("Extraction plan ", body, tier_badge("C")))

    for ic in interactions or []:
        kind = "stop" if ic["shared_pathway"] else "warn"
        body = note(f"{ic['drug']} ({ic['drug_class']}): {ic['flag']}", kind)
        body += note(ic["ceiling"])
        blocks.append(section(f"Interaction: {ic['drug']} ", body, tier_badge("C")))

    prov = plant.get("traditional_uses") or []
    if prov:
        rows = [
            [
                escape(u["use_text"]),
                escape(u["source_kind"]),
                escape(u["source_ref"]),
                escape(u.get("community") or "--"),
                escape(u["consent_status"]),
            ]
            for u in prov
        ]
        blocks.append(
            section(
                "Provenance and consent",
                table(["Use", "Source kind", "Source", "Community", "Consent"], rows)
                + note(
                    "Attribution is a query result, not a promise. Records "
                    "marked published_literature derive from published sources; "
                    "field records require prior informed consent and an "
                    "access-and-benefit-sharing agreement under the Nagoya "
                    "Protocol."
                ),
            )
        )

    return render(
        f"{sp}: discovery dossier",
        f"What does this node know about {sp}, and what should a laboratory do next?",
        blocks,
        author=author,
    )


#: Co-administered drugs screened by default when a plant has a known risk.
DEFAULT_SCREEN_AGAINST = ("efavirenz", "rifampicin")


def dossier_for(con, species: str, author: str = "") -> str | None:
    """Assemble a plant's full printable dossier. One builder, every face.

    Returns None if the node does not hold that plant.
    """
    from . import services

    plant = services.get_plant(con, species)
    if not plant:
        return None
    name = plant["species"]
    drugs = DEFAULT_SCREEN_AGAINST if plant.get("interaction_risk") else ()
    return plant_report(
        plant,
        services.extraction_plan(con, name),
        [services.interaction_check(con, name, d) for d in drugs],
        author=author,
    )


def figure(svg: str, caption: str = "") -> str:
    """Wrap a chart with its caption, kept on one page when printed.

    A figure split across a page break is a figure nobody reads, which is
    why `break-inside: avoid` is on the wrapper rather than left to luck.
    """
    if not svg:
        return ""
    body = f'<figure class="fig">{svg}'
    if caption:
        body += f"<figcaption>{escape(caption)}</figcaption>"
    return body + "</figure>"


def screen_report(
    result: dict,
    enrichment: dict | None = None,
    actives=(),
    question: str = "",
    author: str = "",
) -> str:
    """A printable dossier for one library screen, with figures.

    Shows the ranking as a chart *and* the complete list as a table. The
    chart fits forty bars on a page and says how many it left out; the
    table carries every compound, because the platform's one rule is that
    the whole view stays available (docs/01-scope.md).

    Args:
        result: the dict from screen.screen() or the screen_library tool.
        enrichment: optionally, the dict from screen.measure(), which adds
            an ROC curve and the enrichment figures.
        actives: names of known actives, marked in the chart.
        question: what the screen was run to answer, printed at the top.
        author: who ran it.

    Returns:
        Self-contained HTML, ready to print.

    """
    from . import charts

    rows = result.get("results", [])
    failures = result.get("failures", [])
    summary = result.get("summary", {})
    blocks = []

    blocks.append(
        section(
            "What was run",
            table(
                ["", ""],
                [
                    ["Receptor", escape(result.get("receptor", "—"))],
                    ["Molecules submitted", escape(summary.get("n_ligands", "—"))],
                    ["Scored", escape(summary.get("n_scored", "—"))],
                    ["Failed to dock", escape(summary.get("n_failed", 0))],
                    ["Search effort", escape(summary.get("exhaustiveness", "—"))],
                    ["Wall time", f"{escape(summary.get('seconds', '—'))} s"],
                    ["Box", escape((result.get("box") or {}).get("mode", "—"))],
                ],
            ),
        )
    )

    blocks.append(
        figure(
            charts.ranking(rows, highlight=actives),
            "Docking score by compound. More negative is better. A score is "
            "a ranking aid, not an affinity.",
        )
    )

    if enrichment and enrichment.get("roc_auc") is not None:
        scores = [r["affinity_kcal_mol"] for r in rows]
        wanted = {str(a) for a in actives}
        labels = [1 if r["name"] in wanted else 0 for r in rows]
        blocks.append(
            figure(
                charts.roc(scores, labels),
                "ROC against the known actives. The dashed diagonal is chance.",
            )
        )
        ef_rows = [
            [
                escape(label),
                escape(ef["enrichment_factor"]),
                escape(ef["ceiling"]),
                f"{escape(ef['n_actives_found'])} / {escape(ef['n_screened'])}",
            ]
            for label, ef in enrichment["enrichment"].items()
        ]
        blocks.append(
            section(
                "Enrichment",
                f"<p>{escape(enrichment['reading'])}</p>"
                + table(
                    ["Cut-off", "Enrichment", "Ceiling", "Actives in slice"], ef_rows
                )
                + note(enrichment["ceiling"], "warn")
                + (
                    note(enrichment["warning"], "stop")
                    if enrichment.get("warning")
                    else ""
                )
                + (
                    note(enrichment["decoy_bias"]["verdict"], "stop")
                    if enrichment.get("decoy_bias", {}).get("confounded")
                    else ""
                ),
            )
        )

    blocks.append(
        section(
            "Complete ranking",
            "<p>Every molecule submitted appears below, failures included. "
            "The chart above shows only what fits on a page.</p>"
            + table(
                ["Rank", "Compound", "kcal/mol", "Tier"],
                [
                    [
                        escape(r.get("rank", "—")),
                        escape(r.get("name", "?")),
                        escape(r.get("affinity_kcal_mol", "—")),
                        tier_badge("C"),
                    ]
                    for r in rows
                ]
                + [
                    [
                        "—",
                        escape(f.get("name", "?")),
                        "not scored",
                        escape(f.get("reason", "")),
                    ]
                    for f in failures
                ],
            ),
        )
    )

    if result.get("ceiling"):
        blocks.append(note(result["ceiling"], "warn"))

    return render(
        title=f"Screen: {result.get('receptor', 'target')}",
        question=question
        or f"Which of {summary.get('n_ligands', 'these')} "
        f"molecules are worth testing against "
        f"{result.get('receptor', 'this target')}?",
        blocks=blocks,
        author=author,
    )


def assay_report(
    compound: str,
    target: str,
    fit: dict,
    concentrations,
    responses,
    plate: dict | None = None,
    question: str = "",
    author: str = "",
) -> str:
    """A printable dossier for one dose-response measurement.

    The figure a bench scientist wants on paper: measured points with the
    fitted curve drawn through them, so a reader can judge the fit instead
    of taking an R-squared on trust.

    Args:
        compound: what was tested.
        target: what it was tested against.
        fit: the dict from bench.fit_dose_response().
        concentrations: the doses tested.
        responses: the readings, same order.
        plate: optionally, the QC verdict from bench.qc(), which adds the
            plate heatmap and the QC table.
        question: what the assay was run to answer.
        author: who ran it.

    Returns:
        Self-contained HTML, ready to print.

    """
    from . import charts

    blocks = [
        figure(
            charts.dose_response(
                fit, concentrations, responses, title=f"{compound} against {target}"
            ),
            "Open circles are measured readings; the line is the fitted "
            "four-parameter logistic.",
        )
    ]

    result_rows = [
        [
            "IC50",
            f"{escape(fit.get('ic50'))} {escape(fit.get('unit', ''))}"
            if fit.get("ic50")
            else escape(fit.get("ic50_bound", "not determined")),
        ],
        ["Hill slope", escape(fit.get("hill_slope", "—"))],
        ["R²", escape(fit.get("r_squared", "—"))],
        ["Points", escape(fit.get("n_points", "—"))],
        ["Range tested", escape(fit.get("concentration_range", "—"))],
        ["Evidence", tier_badge(fit.get("evidence", "E1"))],
    ]
    warnings = "".join(
        note(fit[key], "warn")
        for key in ("reason", "hill_warning", "fit_warning")
        if fit.get(key)
    )
    blocks.append(section("Result", table(["", ""], result_rows) + warnings))

    if plate:
        qc_rows = [
            [escape(k), escape(v)]
            for k, v in plate.get("checks", {}).items()
            if not isinstance(v, dict)
        ]
        blocks.append(
            section(
                "Plate quality",
                f"<p>{escape(plate.get('verdict', ''))}</p>"
                + table(["Check", "Value"], qc_rows)
                + "".join(note(f, "stop") for f in plate.get("failures", [])),
            )
        )
        if plate.get("wells"):
            blocks.append(
                figure(
                    charts.plate_heatmap(plate["wells"]),
                    "Readings in plate orientation. Dark is high. A dried "
                    "edge or a missed row shows here and nowhere else.",
                )
            )

    return render(
        title=f"Assay: {compound} against {target}",
        question=question or f"What concentration of {compound} inhibits {target}?",
        blocks=blocks,
        author=author,
    )
