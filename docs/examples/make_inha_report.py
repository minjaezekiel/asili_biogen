#!/usr/bin/env python3
"""Turn the InhA screen into a report, and then into a PDF.

Run docs/examples/run_inha_screen.py first; this reads its JSON.

    python docs/examples/make_inha_report.py           # writes ./inha_report.html

Then open that file in any browser and press Print, choosing *Save as
PDF*. That is the whole PDF path: no WeasyPrint, no wkhtmltopdf, no
Cairo or Pango to install on Windows. Every machine already has a
browser, and a browser is a better print engine than anything this
project could ship. inha-tb-virtual-screen.pdf in this folder was made
exactly that way.

An AI agent produces the identical file by calling write_report over
MCP; this script is the same call with the prose written by hand so it
can be read.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from asili import enrichment, services, store

#: The five molecules with published InhA activity, as in the screen.
ACTIVE = {"triclosan", "hexachlorophene", "isoniazid", "ethionamide", "genz-10850"}


def main(out_dir: Path) -> int:
    """Read the screen, measure it, and compose the report."""
    raw = out_dir / "inha_screen.json"
    if not raw.exists():
        print(f"no {raw}. Run run_inha_screen.py first.")
        return 1
    res = json.loads(raw.read_text())

    db = out_dir / "inha.db"
    con = store.connect(db)
    store.init(con)

    rows = res["results"]
    scores = [r["affinity_kcal_mol"] for r in rows]
    labels = [1 if r["name"] in ACTIVE else 0 for r in rows]
    metrics = enrichment.report(scores, labels)

    for i, r in enumerate(rows, 1):
        mark = "  <- known active" if r["name"] in ACTIVE else ""
        print(
            f"  {i:>2}. {r['name']:<22} {r['affinity_kcal_mol']:>6.1f} kcal/mol{mark}"
        )

    sections = [
        {
            "heading": "Summary",
            "body": f"Fourteen molecules were docked against Mycobacterium tuberculosis "
            f"enoyl-ACP reductase (InhA, PDB 4R9S), the target of isoniazid. "
            f"{res['summary']['n_scored']} were scored and "
            f"{res['summary']['n_failed']} failed to prepare. The five known InhA "
            f"binders recovered a ROC-AUC of {metrics['roc_auc']}. Every molecule "
            f"submitted is listed below, including the one that failed.",
        },
        {
            "heading": "Why this target",
            "body": "Tuberculosis killed an estimated 1.25 million people in 2023. InhA "
            "catalyses the last step of mycolic acid synthesis in the "
            "M. tuberculosis cell wall. It is the target of isoniazid, a "
            "first-line drug since 1952, and resistance to isoniazid is most often "
            "a katG mutation that blocks the prodrug's activation rather than a "
            "change in InhA itself -- which is precisely why a molecule binding "
            "InhA directly, needing no activation, is worth looking for.",
        },
        {
            "heading": "What was done",
            "body": "The structure was fetched live from the RCSB PDB and stored by "
            "content hash. The docking box was centred automatically on the bound "
            "NAD cofactor rather than on the whole protein. The receptor was "
            "stripped of waters and heteroatoms and converted once; each ligand "
            "was prepared and docked with AutoDock Vina 1.1.2 in a container "
            "pinned by digest, at exhaustiveness 8.",
        },
        {
            "figure": "ranking",
            "results": rows,
            "highlight": sorted(ACTIVE),
            "heading": "Every molecule, ranked",
            "caption": "Lower is better. Known InhA binders marked. Nothing is "
            "omitted: this is the full submitted set minus the one "
            "molecule that failed to prepare, which is listed separately.",
        },
        {
            "figure": "roc",
            "scores": scores,
            "labels": labels,
            "heading": "Did the ranking separate binders from non-binders?",
            "caption": f"ROC-AUC {metrics['roc_auc']}. With five actives in "
            f"{len(rows)} molecules this is a wiring check, not a "
            f"benchmark.",
        },
        {
            "heading": "Failures, not hidden",
            "table": {
                "headers": ["Molecule", "Why it failed"],
                "rows": [[f["name"], f.get("reason", "")] for f in res["failures"]]
                or [["none", ""]],
            },
        },
        {
            "heading": "Isoniazid ranks eighth, and that is the right answer",
            "body": "The first-line drug for this target scored -5.9 kcal/mol, below four "
            "molecules that are not InhA drugs at all. This is not a failure of "
            "the screen; it is the screen being correct about a thing docking "
            "cannot do. Isoniazid is a prodrug. It is inert against InhA until "
            "the catalase-peroxidase KatG oxidises it, and what actually "
            "inhibits the enzyme is the covalent isoniazid-NAD adduct formed in "
            "situ. Docking the parent molecule asks whether isoniazid binds "
            "InhA, and the honest answer to that question is: poorly. Any "
            "ranking that had placed it first would have been right by accident. "
            "The practical lesson is the one that matters for every screen run "
            "here -- a docking score answers 'does this shape fit this pocket', "
            "and it knows nothing about activation, covalent chemistry, uptake "
            "or efflux.",
        },
        {
            "heading": "What this does not show",
            "note": "Every score here is tier C: a computational prediction with no "
            "experiment behind it. A docking score is not an affinity and it is "
            "not a cure. The actives here are large chlorinated aromatics and the "
            "decoys are small polar metabolites, so molecular weight alone "
            "separates much of this set -- the ROC-AUC above is therefore "
            "optimistic and must not be quoted as this platform's selectivity. "
            "Nothing in this report is medical advice, and no molecule here has "
            "been tested against M. tuberculosis in any laboratory.",
            "kind": "stop",
        },
        {
            "heading": "What a laboratory would do next",
            "body": "Confirm the top-ranked molecules in an InhA enzyme assay, then "
            "whole-cell M. tuberculosis MIC, then a cytotoxicity counter-screen "
            "for selectivity index. Results go back in through ingest_plate, "
            "which gates them on Z-prime before they are recorded at tier E1. "
            "Only then has anything here earned the word evidence.",
        },
    ]
    rep = services.call(
        con,
        "write_report",
        {
            "title": "InhA (M. tuberculosis): virtual screen of 14 molecules",
            "question": "Which of these molecules are predicted to bind InhA, "
            "the isoniazid target, and how much should that be trusted?",
            "author": "Asili Biogen node",
            "db_path": str(db),
            "sections": sections,
        },
    )
    html = store.get_blob(con, rep["sha256"]).decode()
    path = out_dir / "inha_report.html"
    path.write_text(html)
    con.close()

    print(f"\n  report {rep['sha256'][:16]}  {rep['bytes']} bytes")
    print(f"  wrote {path}")
    print("  open it in a browser and press Print -> Save as PDF")
    return 0


if __name__ == "__main__":
    here = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()
    sys.exit(main(here))
