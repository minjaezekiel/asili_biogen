"""Screen many ligands against one receptor, and keep the whole ranking.

The README's headline claim is that a scientist sees *every* candidate with
an estimate attached, not a shortlist chosen for them. This module is where
that claim is either kept or broken, so it is built around two rules taken
from docs/01-scope.md:

1. **Never truncate the view.** `screen()` returns a result for every
   ligand it was given, including the ones that failed, in rank order.
   Callers may display the top 20; the function does not decide that for
   them. A tool that silently drops the bottom of the list removes the
   scientist's ability to disagree with it.
2. **A score is not a probability.** Vina numbers come back at evidence
   tier C with the ceiling text attached, and `rank` is explicitly a
   position in this run, not a claim about activity. Converting scores to
   calibrated probabilities needs bench outcomes to calibrate against
   (docs/10-bench-loop.md) and is not done here.

The receptor is converted once for the whole library rather than once per
ligand, which is the only reason screening a few thousand compounds is
practical at all.

Failures are first-class. One ligand RDKit cannot parse must not end a run
of ten thousand, so every ligand's outcome is recorded and the summary says
how many failed and why. A screen that quietly skipped 800 inputs and
reported a lovely ranking of the rest is worse than one that crashed.
"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path

from . import dock, enrichment, runner

#: Report progress no more often than this, in seconds. A screen is a long
#: job and silence reads as a hang, but a line per ligand buries the signal.
PROGRESS_EVERY = 30.0


def screen(
    receptor_pdb: str,
    ligands,
    box: dict | None = None,
    exhaustiveness: int = 8,
    timeout_per_ligand: int = 600,
    progress=None,
) -> dict:
    """Dock a library against one receptor and return the complete ranking.

    Args:
        receptor_pdb: the receptor as PDB text.
        ligands: SMILES strings, or `(name, smiles)` pairs. Names are kept
            in the output so a result can be traced back to its compound;
            unnamed ligands are labelled by their position in the input.
        box: from `dock.binding_site()`. Computed once here when omitted.
        exhaustiveness: Vina's search effort per ligand. The default of 8
            is Vina's own; raise it for a blind box, lower it only if you
            intend to re-dock the top of the list more carefully.
        timeout_per_ligand: seconds before one ligand's job is killed. One
            pathological molecule should cost a slot, not the campaign.
        progress: optional callable taking a dict, invoked at most every
            PROGRESS_EVERY seconds. The CLI prints it; a library caller
            can ignore it.

    Returns:
        `results`, every ligand in rank order with its score, tier and
        ceiling; `failures`, those that could not be docked and why;
        `summary`, the counts and timing; and `ran: False` with
        instructions when there is no docking engine at all.

    """
    pairs = _normalise(ligands)
    if not pairs:
        return {"ran": False, "reason": "no ligands given"}

    cap = runner.capability()
    box = box or dock.binding_site(receptor_pdb)
    if "error" in box:
        return {"ran": False, "reason": box["error"], "capability": cap}

    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)

        # Once for the library, not once per ligand. This is the whole
        # point of having a screen() separate from calling dock() in a loop.
        conv = dock.prepare_receptor(receptor_pdb, work)
        if not conv["ok"]:
            return {
                "ran": False,
                "reason": conv["reason"],
                "capability": conv.get("capability", cap),
                "box": box,
                "n_ligands": len(pairs),
                "note": "Nothing was docked. Install a container runtime, "
                "or native vina and obabel, and run again.",
            }

        results, failures = [], []
        last_report = started
        for position, (name, smiles) in enumerate(pairs, start=1):
            outcome = _one(work, name, smiles, box, exhaustiveness, timeout_per_ligand)
            (results if outcome.get("ok") else failures).append(outcome)

            now = time.monotonic()
            if progress and (
                now - last_report >= PROGRESS_EVERY or position == len(pairs)
            ):
                last_report = now
                done = len(results) + len(failures)
                progress(
                    {
                        "done": done,
                        "total": len(pairs),
                        "failed": len(failures),
                        "seconds": round(now - started, 1),
                        "seconds_remaining_estimate": round(
                            (now - started) / done * (len(pairs) - done), 1
                        )
                        if done
                        else None,
                    }
                )

    # Best (most negative) first. Ties keep input order, which is stable
    # and therefore reproducible; it is not a claim that one is better.
    results.sort(key=lambda r: r["affinity_kcal_mol"])
    for rank, r in enumerate(results, start=1):
        r["rank"] = rank

    return {
        "ran": True,
        "box": box,
        "results": results,
        "failures": failures,
        "summary": {
            "n_ligands": len(pairs),
            "n_scored": len(results),
            "n_failed": len(failures),
            "seconds": round(time.monotonic() - started, 1),
            "exhaustiveness": exhaustiveness,
            "best_affinity_kcal_mol": results[0]["affinity_kcal_mol"]
            if results
            else None,
        },
        "evidence": "C",
        "ceiling": (
            "EVERY SCORE HERE IS A RANKING AID, NOT AN AFFINITY. The order is "
            "a hypothesis about where to spend bench time. Rank 1 is not a "
            "hit and rank 500 is not dead: Vina scores correlate weakly with "
            "measured binding. Nothing in this list has been measured. "
            "Before trusting the order at all, measure its enrichment on a "
            "benchmark for this target class -- asili.enrichment does that -- "
            "and read the number beside the decoy-bias check."
        ),
        "rank_meaning": (
            "`rank` is a position in this run only. It is not calibrated and "
            "not a probability of activity; turning scores into probabilities "
            "requires bench outcomes to calibrate against (docs/10-bench-loop.md)."
        ),
    }


def _normalise(ligands) -> list[tuple[str, str]]:
    """Accept bare SMILES or (name, smiles) pairs, and always return pairs.

    Unnamed ligands get a positional label rather than their SMILES, so a
    report can refer to "ligand 847" without printing a 90-character string
    into a table cell.
    """
    out = []
    for i, item in enumerate(ligands, start=1):
        if isinstance(item, str):
            out.append((f"ligand {i}", item))
        else:
            name, smiles = item
            out.append((str(name) if name else f"ligand {i}", smiles))
    return out


def _one(work: Path, name, smiles, box, exhaustiveness, timeout) -> dict:
    """Dock a single ligand into an already-prepared receptor.

    Never raises. A screen's value is that it finishes, so every failure
    mode -- an unparseable SMILES, a Vina crash, a timeout -- is returned
    as a record with a reason rather than thrown.
    """
    prepared = dock.prepare_ligand(smiles)
    if not prepared["ok"]:
        return {
            "ok": False,
            "name": name,
            "smiles": smiles,
            "reason": prepared["reason"],
        }

    (work / "ligand.pdbqt").write_text(prepared["pdbqt"])
    result = dock.run_vina(work, box, exhaustiveness, num_modes=3, timeout=timeout)

    if not result.get("ran"):
        return {"ok": False, "name": name, "smiles": smiles, "reason": result["reason"]}
    if result.get("timed_out"):
        return {
            "ok": False,
            "name": name,
            "smiles": smiles,
            "reason": f"timed out after {timeout}s",
        }
    if not result.get("ok"):
        return {
            "ok": False,
            "name": name,
            "smiles": smiles,
            "reason": "Vina exited non-zero",
            "stderr": result.get("stderr", "")[-400:],
        }

    poses = dock.parse_vina_log(result["stdout"])
    if not poses:
        return {
            "ok": False,
            "name": name,
            "smiles": smiles,
            "reason": "Vina reported success but returned no poses",
        }
    return {
        "ok": True,
        "name": name,
        "smiles": smiles,
        "affinity_kcal_mol": poses[0]["affinity_kcal_mol"],
        "n_poses": len(poses),
        "seconds": result["seconds"],
        "evidence": "C",
    }


def measure(screen_result: dict, actives, properties=None) -> dict:
    """Score a completed screen against a set of known actives.

    The bridge between screening and `asili.enrichment`: give it a screen
    and the names of the compounds known to be active, and it reports
    whether the ranking would have found them faster than chance.

    Ligands that failed to dock are **excluded from the metrics and
    counted**, because scoring them as "worst" would flatter the method --
    a molecule RDKit could not parse is not a correctly rejected inactive.

    Args:
        screen_result: the dict returned by `screen()`.
        actives: names (as given to `screen()`) of the known actives.
        properties: optional {name: value} of one physicochemical property,
            to run the decoy-bias check. Supply it: a benchmark number
            without that check is not trustworthy.

    Returns:
        The full enrichment report, plus how many known actives were lost
        to docking failures -- a number that must be reported, since
        losing actives silently inflates every metric below it.

    """
    if not screen_result.get("ran"):
        return {"ran": False, "reason": screen_result.get("reason")}

    wanted = {str(a) for a in actives}
    scored = screen_result["results"]
    scores = [r["affinity_kcal_mol"] for r in scored]
    labels = [1 if r["name"] in wanted else 0 for r in scored]

    failed_names = {f["name"] for f in screen_result.get("failures", [])}
    lost_actives = sorted(wanted & failed_names)
    unknown = sorted(wanted - {r["name"] for r in scored} - failed_names)

    props = None
    if properties:
        props = [properties.get(r["name"]) for r in scored]
        if any(v is None for v in props):
            props = None

    out = enrichment.report(scores, labels, properties=props)
    out["actives_lost_to_failures"] = lost_actives
    out["actives_not_in_screen"] = unknown
    if lost_actives:
        out["warning"] = (
            f"{len(lost_actives)} known active(s) failed to dock and are "
            f"excluded: {', '.join(lost_actives)}. Every metric here is "
            f"measured on what survived, which flatters the method. Fix the "
            f"failures before quoting these numbers."
        )
    if properties and props is None:
        out["decoy_bias_skipped"] = (
            "A property was missing for at least one scored ligand, so the "
            "decoy-bias check was skipped rather than run on a subset."
        )
    return out
