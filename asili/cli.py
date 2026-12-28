"""Command line for an Asili Biogen node.

ponytail: argparse, not Typer or Click. Stdlib, zero install friction, and this
CLI is seven subcommands.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import traceback
from pathlib import Path

from . import evidence, seed, services, store


def main(argv: list[str] | None = None) -> int:
    """Run one command, and let nothing escape as a traceback.

    This is the guard the docstring of _main promises. Every path out of
    the program passes through here, so a new subcommand is covered the
    day it is written and nobody has to remember to wrap it.

    Three endings are told apart, because they mean different things to
    the person at the terminal:

    * **Ctrl-C** -- they meant to stop it. Say so on one line and exit
      130, the shell convention, so a script around this can tell an
      interrupt from a failure.
    * **A known problem** -- a missing file, a bad value, no disk space,
      a database another process is holding. Print the sentence and exit
      1. These are conditions, not defects, and a traceback would tell a
      botanist nothing they can act on.
    * **Anything else** -- a real bug. Print it, say it is a bug, and
      point at the issue tracker. The full traceback is still available
      with ASILI_TRACEBACK=1, which is how a contributor gets what they
      need without showing it to everyone else.

    Args:
        argv: arguments, or None to read sys.argv.

    Returns:
        A process exit code: 0 success, 1 handled failure, 130 interrupt.

    """
    try:
        return _main(argv)
    except KeyboardInterrupt:
        print("\nstopped.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        # `asili search x | head` closes the pipe under us. That is the
        # pipe working, not an error; stay quiet, as every unix tool does.
        return 0
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        if os.environ.get("ASILI_TRACEBACK"):
            traceback.print_exc()
        return 1
    except Exception as exc:  # noqa: BLE001 -- the outermost boundary
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(
            "\nThis one looks like a bug in asili rather than something you "
            "did.\nPlease report it, with the command you ran:\n"
            "  https://github.com/minjaezekiel/asili_biogen/issues\n"
            "For the full traceback: ASILI_TRACEBACK=1 asili ...",
            file=sys.stderr,
        )
        if os.environ.get("ASILI_TRACEBACK"):
            traceback.print_exc()
        return 1


def _main(argv: list[str] | None = None) -> int:
    """Parse arguments and run one command.

    Returns a process exit code: 0 for success, 1 for a handled failure.
    Handled failures print a sentence, never a traceback -- most users of
    this tool are not programmers. main() above is what keeps that promise.
    """
    ap = argparse.ArgumentParser(
        prog="asili",
        description="Open drug-discovery infrastructure for African pathogens "
        "and medicinal plants.",
        epilog="Database location: $ASILI_DB, default ~/.asili/asili.db",
    )
    ap.add_argument("--db", help="path to the node database")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create the node database")

    p = sub.add_parser("load", help="load the ethnobotany seed records")
    p.add_argument("--file", help="path to a plants.yaml")

    p = sub.add_parser("search", help="full-text search the node")
    p.add_argument("query")
    p.add_argument("--kind", help="plant, compound, protein, ...")
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("show", help="show one entity and what is claimed about it")
    p.add_argument("ref", help="e.g. 'Artemisia annua'")
    p.add_argument("--kind", default="plant")

    p = sub.add_parser("explain", help="full provenance for one assertion")
    p.add_argument("assertion_id", type=int)

    p = sub.add_parser("serve", help="open the web interface in a browser")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--no-browser", action="store_true")

    p = sub.add_parser("ask", help="ask a question; a local model drives the tools")
    p.add_argument("question")
    p.add_argument(
        "--model", default="qwen3:8b", help="an Ollama model with tool support"
    )
    p.add_argument("--host", default="http://localhost:11434")
    p.add_argument(
        "--timeout",
        type=int,
        default=900,
        help="seconds to wait per model reply (default 900)",
    )
    p.add_argument(
        "--report", metavar="FILE.html", help="write a printable report of the answer"
    )

    p = sub.add_parser("report", help="write a printable dossier for one plant")
    p.add_argument("species")
    p.add_argument("-o", "--out", help="output file (default: <species>.html)")
    p.add_argument("--author", default="")

    sub.add_parser("mcp", help="run as an MCP server over stdio (for AI clients)")
    sub.add_parser("models", help="list local models available through Ollama")
    sub.add_parser("stats", help="what this node holds")
    p = sub.add_parser("screen", help="dock a library of molecules against one target")
    p.add_argument("accession", help="PDB id or UniProt accession for the receptor")
    p.add_argument(
        "ligands",
        help="file of molecules: one per line, 'SMILES' or 'name<TAB>SMILES'. "
        "Use - to read from standard input.",
    )
    p.add_argument("--exhaustiveness", type=int, default=8, help="Vina search effort")
    p.add_argument(
        "--actives",
        help="optional file of known-active names, one per line. Given these, "
        "the screen also reports ROC-AUC, enrichment and the decoy-bias check.",
    )
    p.add_argument("--csv", help="write the full ranking to this CSV file")

    p = sub.add_parser("ingest", help="read a plate-reader CSV, QC it, record results")
    p.add_argument(
        "csv", help="the plate reader's CSV export. Use - for standard input."
    )
    p.add_argument(
        "--positive",
        required=True,
        help="untreated/full-signal control wells, comma separated, e.g. A1,B1,C1",
    )
    p.add_argument(
        "--negative",
        required=True,
        help="fully inhibited control wells, comma separated, e.g. A12,B12,C12",
    )
    p.add_argument("--solvent", help="DMSO-only control wells, comma separated")
    sub.add_parser("hitrate", help="this node's own confirmed-hit rate")

    sub.add_parser("sustainability", help="plants needing a non-harvest supply route")
    sub.add_parser("evidence", help="the evidence ladder")

    args = ap.parse_args(argv)

    if args.cmd == "evidence":  # needs no database
        for tier, meaning in evidence.TIERS.items():
            mark = "  <- prediction, never a fact" if tier == "C" else ""
            print(f"  {tier:<3} {meaning}{mark}")
        return 0

    if args.cmd == "serve":  # owns its own connections
        from . import web

        web.serve(args.db, port=args.port, open_browser=not args.no_browser)
        return 0

    if args.cmd == "mcp":  # speaks JSON-RPC on stdout
        from . import mcp_server

        mcp_server.run(args.db)
        return 0

    if args.cmd == "models":
        from . import agent

        found = agent.available()
        if not found:
            print(
                "no local models found.\n"
                "  1. install Ollama      https://ollama.com\n"
                "  2. ollama serve\n"
                "  3. ollama pull qwen3:8b      (any tool-capable model)\n"
                'then: asili ask "what does this node know about Moringa?"'
            )
            return 1
        for m in found:
            print("  " + m)
        return 0

    con = store.connect(args.db)
    if args.cmd == "init":
        store.init(con)
        print(f"initialised {args.db or store.default_path()}")
        print("next: asili load")
        return 0

    store.init(con)  # idempotent; keeps `asili load` usable on a fresh machine
    return _dispatch(args, con)


def _ingest_cmd(con, args) -> int:
    """Run `asili ingest`: parse a plate, gate it on QC, report the verdict.

    Prints the QC result before anything else, and exits non-zero on a
    rejected plate. The gate is the point: a plate that fails is repeated,
    not reported with a caveat.
    """
    csv_text = sys.stdin.read() if args.csv == "-" else Path(args.csv).read_text()

    def wells(value):
        return [w.strip().upper() for w in (value or "").split(",") if w.strip()]

    result = services.call(
        con,
        "ingest_plate",
        {
            "csv_text": csv_text,
            "positive_controls": wells(args.positive),
            "negative_controls": wells(args.negative),
            "solvent_controls": wells(args.solvent),
        },
    )
    if result.get("error"):
        print(f"could not read the plate: {result['error']}")
        return 1

    print(f"layout: {result['layout']}, {result['n_wells']} wells read")
    if result.get("unreadable_cells"):
        print(f"{len(result['unreadable_cells'])} cells could not be read as numbers")

    checks = result["checks"]
    print(f"\nZ-prime            : {checks.get('z_prime')}")
    print(f"controls overlap   : {checks.get('controls_overlap')}")
    if checks.get("solvent_drift_fraction") is not None:
        print(f"solvent drift      : {checks['solvent_drift_fraction']}")
    edge = checks.get("edge", {})
    if edge.get("checked"):
        print(f"edge effect        : ratio {edge['ratio']}, flagged {edge['flagged']}")
        print(f"                     {edge['advice']}")

    print(f"\n{result['verdict']}")
    for failure in result.get("failures", []):
        print(f"  - {failure}")

    if not result["passed"]:
        # Non-zero so a script that ingests plates in a loop stops on a bad
        # one rather than quietly recording nothing.
        return 1

    print(
        "\nNext: fit each compound's dose-response with `fit_curve`, then "
        "record it with `record_result`, passing the run id of the screen "
        "that proposed the compound so the result can feed calibration."
    )
    return 0


def _read_ligands(path: str) -> list[tuple[str, str]]:
    """Read a ligand file: one molecule per line, optionally name then SMILES.

    Blank lines and lines starting with # are skipped, so a file can carry
    comments recording where the library came from -- provenance that
    matters when a result is questioned months later.

    Args:
        path: a file, or "-" for standard input.

    Returns:
        (name, smiles) pairs. Unnamed molecules are labelled by line number,
        which keeps a 90-character SMILES out of report tables.

    """
    text = sys.stdin.read() if path == "-" else Path(path).read_text()
    out = []
    for n, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # Tab first: a name very often contains a space, so splitting on
        # space would turn "acetylsalicylic acid" into a name and a SMILES.
        if "\t" in line:
            name, _, smi = line.partition("\t")
        elif " " in line:
            name, _, smi = line.partition(" ")
        else:
            name, smi = f"line {n}", line
        out.append((name.strip(), smi.strip()))
    return out


def _screen_cmd(con, args) -> int:
    """Run `asili screen`: dock a library and print the whole ranking.

    Prints every molecule, never a top-N. The scientist decides what to
    cut; see docs/01-scope.md on never truncating the view.
    """
    from . import screen as _screen

    try:
        ligands = _read_ligands(args.ligands)
    except OSError as exc:
        print(f"cannot read {args.ligands}: {exc}")
        return 1
    if not ligands:
        print(f"no molecules found in {args.ligands}")
        return 1

    print(f"screening {len(ligands)} molecules against {args.accession} ...")
    print("One docking job per molecule. This is not quick.\n")

    result = services.call(
        con,
        "screen_library",
        {
            "accession": args.accession,
            "smiles": [smi for _, smi in ligands],
            "names": [name for name, _ in ligands],
            "exhaustiveness": args.exhaustiveness,
        },
    )
    if not result.get("ran"):
        print(f"could not screen: {result.get('reason') or result.get('error')}")
        if result.get("note"):
            print(result["note"])
        return 1

    sm = result["summary"]
    print(f"scored {sm['n_scored']} of {sm['n_ligands']} in {sm['seconds']}s")
    if sm["n_failed"]:
        print(f"{sm['n_failed']} failed to dock, listed at the end")
    print()

    print(f"{'rank':>5}  {'kcal/mol':>9}  name")
    for r in result["results"]:
        print(f"{r['rank']:>5}  {r['affinity_kcal_mol']:>9}  {r['name']}")
    for f in result.get("failures", []):
        print(f"{'--':>5}  {'failed':>9}  {f['name']} ({f['reason'][:60]})")

    print(f"\n{result['ceiling']}\n")

    if args.csv:
        import csv

        with open(args.csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["rank", "name", "smiles", "affinity_kcal_mol", "evidence"])
            for r in result["results"]:
                w.writerow(
                    [r["rank"], r["name"], r["smiles"], r["affinity_kcal_mol"], "C"]
                )
            # Failures go in the same file on purpose. A CSV that silently
            # holds only the molecules that worked is how a screen of 5,000
            # gets reported as a screen of 5,000 when 800 never ran.
            for f in result.get("failures", []):
                w.writerow(["", f["name"], f["smiles"], "", f"failed: {f['reason']}"])
        print(f"full ranking, failures included, written to {args.csv}")

    if args.actives:
        actives = [
            ln.strip()
            for ln in Path(args.actives).read_text().splitlines()
            if ln.strip() and not ln.startswith("#")
        ]
        m = _screen.measure(result, actives)
        print("\n--- enrichment ---")
        print(m["reading"])
        print(f"BEDROC(alpha=20): {m['bedroc_alpha20']}")
        for label, ef in m["enrichment"].items():
            print(
                f"  {label}: {ef['enrichment_factor']}x of chance "
                f"(ceiling {ef['ceiling']}x; "
                f"{ef['n_actives_found']} of {ef['n_screened']} in the slice)"
            )
        if m.get("warning"):
            print(f"\nWARNING: {m['warning']}")
        if m.get("actives_not_in_screen"):
            print(
                f"\nNot found in the screen at all: "
                f"{', '.join(m['actives_not_in_screen'])}. Check the names "
                f"match the ligand file."
            )
        print(
            "\nNo decoy-bias check was run here. Call the measure_enrichment "
            "tool with molecular weights to get one: a benchmark number "
            "without it is not trustworthy, because decoys separable by "
            "weight alone produce good-looking scores for no good reason."
        )
        print(f"\n{m['ceiling']}")

    return 0


def _dispatch(args, con) -> int:
    """Run the commands that need a database connection.

    Split from main() so that the commands which manage their own
    connections -- serve, mcp -- are handled before one is opened.
    """
    if args.cmd == "load":
        counts = seed.ingest(con, Path(args.file) if args.file else None)
        print(
            f"loaded {counts['plants']} plants, {counts['compounds']} compounds, "
            f"{counts['uses']} traditional uses (run {counts['run_id']})"
        )
        print("all records are verified=false until a named reviewer checks them")
        return 0

    if args.cmd == "search":
        hits = store.search(con, args.query, kind=args.kind, limit=args.limit)
        if not hits:
            print("no matches")
            return 1
        for h in hits:
            common = ", ".join(h["props"].get("common") or [])
            print(f"  [{h['kind']}] {h['ref']}" + (f"  ({common})" if common else ""))
        return 0

    if args.cmd == "show":
        e = store.get_entity(con, args.kind, args.ref)
        if not e:
            print(f"not found: {args.kind} {args.ref!r}", file=sys.stderr)
            return 1
        _show(con, e)
        return 0

    if args.cmd == "explain":
        out = store.explain(con, args.assertion_id)
        if not out:
            print("no such assertion", file=sys.stderr)
            return 1
        print(json.dumps(out, indent=2, default=str))
        return 0

    if args.cmd == "ask":
        from . import agent
        from . import report as rep

        print(f"asking {args.model} ...")
        try:
            out = agent.ask(
                con,
                args.question,
                model=args.model,
                host=args.host,
                timeout=args.timeout,
            )
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 1
        print("\n" + out["answer"] + "\n")
        if args.report:
            blocks = [
                rep.section(
                    "Answer",
                    "".join(
                        f"<p>{rep.escape(x)}</p>"
                        for x in out["answer"].split("\n")
                        if x.strip()
                    ),
                )
            ]
            if out["trace"]:
                blocks.append(
                    rep.section(
                        "What was run",
                        rep.table(
                            ["Tool", "Arguments"],
                            [
                                [
                                    rep.escape(t["tool"]),
                                    rep.escape(json.dumps(t["args"])),
                                ]
                                for t in out["trace"]
                            ],
                        ),
                    )
                )
                blocks.append(
                    rep.note(
                        f"Produced by {out['model']} over {out['rounds']} tool "
                        f"calls on this node. A machine-assembled answer, not a "
                        f"reviewed finding."
                    )
                )
            Path(args.report).write_text(
                rep.render("Research note", args.question, blocks)
            )
            print(f"wrote {args.report} -- open it and press Ctrl/Cmd-P to save as PDF")
        return 0

    if args.cmd == "report":
        from . import report as rep

        html = rep.dossier_for(con, args.species, author=args.author)
        if html is None:
            print(f"no such plant: {args.species!r}", file=sys.stderr)
            return 1
        out = Path(args.out or f"{args.species.replace(' ', '_')}.html")
        out.write_text(html)
        print(f"wrote {out} -- open it and press Ctrl/Cmd-P to save as PDF")
        return 0

    if args.cmd == "stats":
        s = store.stats(con)
        print(f"  entities         {s['entities']}")
        for k, n in s["by_kind"].items():
            print(f"    {k:<14} {n}")
        print(f"  assertions       {s['assertions']}")
        for k, n in s["by_evidence"].items():
            print(f"    {k:<14} {n}  {evidence.describe(k)}")
        print(f"  traditional uses {s['traditional_uses']}")
        print(f"  runs             {s['runs']}")
        return 0

    if args.cmd == "hitrate":
        r = services.call(con, "node_hit_rate", {})
        if r["hit_rate"] is None:
            print(r["note"])
            return 0
        print(r["statement"])
        print(f"\n{r['ceiling']}")
        return 0

    if args.cmd == "ingest":
        return _ingest_cmd(con, args)

    if args.cmd == "screen":
        return _screen_cmd(con, args)

    if args.cmd == "sustainability":
        rep = seed.sustainability_report(con)
        if not rep:
            print("no plants loaded; try: asili load")
            return 1
        print(f"{len(rep)} plants cannot be harvested freely:\n")
        for r in rep:
            note = "CITES " + r["cites"] if r.get("cites") else ""
            print(f"  {r['species']:<32} {r['concern']:<22} {note}")
        print("\n  avoidable = a renewable part of the same plant exists; use it.")
        print(
            "  destructive_* = needs cultivation, semi-synthesis or "
            "bioproduction (W3c)."
        )
        return 0

    return 1


def _show(con, e: dict) -> None:
    """Print an entity for a human reader.

    Safety facts are upper-cased (HARVEST, TOXICITY, UNVERIFIED) so they are
    visible when someone is skimming a terminal rather than reading it.
    """
    p = e["props"]
    print(f"{e['ref']}  [{e['kind']}]")
    if p.get("common"):
        print(f"  also called    {', '.join(p['common'])}")
    for key, label in (("part", "part used"), ("preparation", "preparation")):
        if p.get(key):
            print(f"  {label:<14} {', '.join(p[key])}")
    if p.get("harvest_concern") and p["harvest_concern"] != "none":
        print(
            f"  HARVEST        {p['harvest_concern']}"
            + (f"  (CITES {p['cites']})" if p.get("cites") else "")
        )
    if p.get("toxicity_flag"):
        print(f"  TOXICITY       {p['toxicity_flag']}")
    if p.get("interaction_risk"):
        print(f"  INTERACTS WITH {', '.join(p['interaction_risk'])}")
    if not p.get("verified", True):
        print("  UNVERIFIED     not checked against primary literature")

    uses = con.execute(
        "SELECT use_text, consent_status FROM traditional_use WHERE plant_entity = ?",
        (e["id"],),
    ).fetchall()
    if uses:
        print(f"  traditional    {', '.join(u['use_text'] for u in uses)}")
        print(f"  consent        {uses[0]['consent_status']}")

    claims = store.assertions_about(con, e["id"])
    if claims:
        print("  claims:")
        for c in claims:
            obj = c["object_ref"] or ""
            print(f"    [{c['evidence']}] #{c['id']:<4} {c['predicate']} {obj}")
    if p.get("teaches"):
        print(f"\n  {p['teaches']}")


if __name__ == "__main__":
    sys.exit(main())
