"""Command line for an Asili Biogen node.

ponytail: argparse, not Typer or Click. Stdlib, zero install friction, and this
CLI is seven subcommands.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import evidence, seed, store


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run one command.

    Returns a process exit code: 0 for success, 1 for a handled failure.
    Handled failures print a sentence, never a traceback -- most users of
    this tool are not programmers.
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
