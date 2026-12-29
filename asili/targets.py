"""Target nomination: a proteome in, every protein ranked, nothing hidden.

This is the join the platform was missing. Downstream of it, everything
already worked on any organism -- fetch a structure, dock a library,
measure enrichment, take bench results back in. Upstream of it,
`asili/genome.py` can now read sequence. What was absent is the question
between the two, and it is the one a scientist actually starts from:

    of the four thousand things this pathogen makes,
    which ones are worth attacking?

The answer here is a **ranking of every protein**, not a shortlist. That
is the rule in docs/01-scope.md and it matters more here than anywhere
else in the codebase: a shortlist of ten targets silently discards 3,990
proteins on the strength of a heuristic nobody validated, and the ones
discarded are exactly where an unexpected drug would come from. Every
protein is returned, with every component of its score visible, so a
scientist can disagree with the weighting and re-sort on whichever
column they trust.

How well it actually works
--------------------------
Measured, not asserted. Run against the full *M. tuberculosis* H37Rv
reference proteome (3,997 proteins) and scored against the 14 genes
behind validated TB drugs -- inhA, rpoB, katG, pncA, embB, gyrA, atpE,
ddn, alr, ethA, rpsL, folP1, dfrA, murA:

    ROC-AUC                 0.80
    median rank of knowns   387 of 3997   (1998 if it were random)
    in the top 10%          7 of 14       (1.4 expected by chance)
    in the top 20%          10 of 14      (2.8 expected by chance)
    EF at 1%                0.0x          <- see below

That is clearly better than chance, and the last line is the one to read
twice. **Nothing validated appears in the top 1%.** This heuristic sorts
a proteome into roughly-promising and roughly-not; it does not pick
winners, and a user who reads only the first forty rows gains nothing
over reading the first four hundred. Scores also tie heavily -- 26
distinct values across 3,997 proteins -- so the ordering within a tied
block is alphabetical, not meaningful.

What human homology does, and what it costs
-------------------------------------------
Turning the MMseqs2 search on moves the median rank of known targets
from 590 to 387 and top-10% recall from 5 to 7 of 14, and it more than
doubles the number of distinct scores, which is how it earns its place.
It also lowers ROC-AUC very slightly, and the reason is worth knowing:
it pushes **rpsL to rank 3687** for being 46% identical to a human
ribosomal protein. rpsL is the streptomycin target. Streptomycin works
anyway, because aminoglycoside selectivity comes from differences in
16S rRNA rather than in the protein. So the heuristic is confidently
wrong about one of the fourteen, for a reason no annotation could have
told it. Treat a homology penalty as a question to answer, not a veto.

The weights were read from the medicinal-chemistry literature, not
fitted to outcomes. They could be fitted -- the numbers above are a
starting point for exactly that -- but fitting them to fourteen genes
from one organism would produce a model of M. tuberculosis drug history,
not of druggability.

What is real: human homology, when MMseqs2 is available, is a genuine
sequence comparison against the human reference proteome, and a close
human homologue is the single most reliable predictor that a drug
against a target will be toxic. Essentiality, when supplied, is real
experimental data.

What is not real: everything inferred from an annotation string.
"Enzyme" is a decent druggability prior and nothing more.

What is missing, and why it is not faked here: essentiality from the
organism itself (needs TnSeq or a knockout library), expression in the
infecting state, resistance liability, and whether a pocket actually
exists -- the last of which this node *can* answer, one protein at a
time, through `binding_site` on a fetched structure.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from . import runner

#: MMseqs2, pinned by digest. Same discipline as the docking images: a
#: floating tag means a result cannot be reproduced next year.
MMSEQS_IMAGE = (  # mmseqs2:17.b804f--hd6d6fdc_1
    "quay.io/biocontainers/mmseqs2"
    "@sha256:912f11bbc736cdb5786378f81a1c3a617d140f19ee2e4f2ec55872db32c48273"
)

#: Sequence identity above which a human homologue is treated as a real
#: selectivity problem. 30% over a substantial alignment is the classic
#: threshold for "probably the same fold and probably the same pocket".
HOMOLOGY_WARN = 0.30

#: ...and the level at which it is close enough to be disqualifying on
#: its own unless there is a very good reason.
HOMOLOGY_STOP = 0.50

#: Component weights. Deliberately small integers, deliberately few, and
#: deliberately visible: a reader should be able to recompute any score
#: by hand from the components in the result. They are a reading of the
#: literature, not a fit to data -- see the module docstring.
WEIGHTS = {
    "essential": 4.0,  # the strongest signal there is, when known
    "not_human_like": 3.0,  # selectivity; the commonest reason a drug fails
    "enzyme": 2.0,  # the most druggable protein class historically
    "has_structure": 1.5,  # you cannot dock what you cannot see
    "characterised": 1.0,  # an unknown function is an unknown mechanism
    "accessible": 1.0,  # surface or secreted: no cell entry needed
    "tractable_size": 0.5,  # very small and very large are both awkward
}

_EC = re.compile(r"\b\d+\.[\d-]+\.[\d-]+\.[\d-]+\b")


def _is_enzyme(row: dict) -> bool:
    """Whether UniProt gives this protein an EC number."""
    return bool(_EC.search(row.get("ec", "") or ""))


def _is_characterised(row: dict) -> bool:
    """Whether anyone knows what this protein does.

    Two signals, because either alone is wrong often enough to matter: a
    FUNCTION comment, and a name that is not a placeholder. UniProt
    names unknown proteins "Uncharacterized protein", and a target whose
    function nobody knows cannot have a mechanism of action written for
    it.
    """
    name = (row.get("protein") or "").lower()
    if "uncharacterized" in name or "putative" in name or "hypothetical" in name:
        return False
    return bool(row.get("function"))


def _is_accessible(row: dict) -> bool:
    """Whether a drug can reach it without crossing the cell envelope.

    Secreted proteins and outer-surface proteins are reachable by
    molecules that would never get inside, which matters enormously for
    organisms like M. tuberculosis whose envelope defeats most drugs.
    Membrane-spanning proteins are counted too: the span itself is in
    the membrane, but these are the classic drug targets.
    """
    loc = (row.get("location") or "").lower()
    if row.get("transmem"):
        return True
    return any(
        w in loc for w in ("secreted", "cell surface", "cell wall", "outer membrane")
    )


def _tractable_size(row: dict) -> bool:
    """Whether the protein is in the size range that behaves in a lab.

    Under ~100 residues there is usually no pocket worth the name; over
    ~1500 the protein is likely multi-domain, hard to express and hard
    to crystallise. Neither bound is a law, which is why this is the
    lightest-weighted component.
    """
    n = row.get("length") or 0
    return 100 <= n <= 1500


def _has_structure(row: dict) -> bool:
    """Whether a structure exists to dock into, experimental or predicted."""
    return bool(row.get("pdb") or row.get("alphafold"))


def human_homology(
    query_fasta: str,
    human_fasta: str,
    min_identity: float = 0.25,
    timeout: int = 1800,
) -> dict:
    """Search a proteome against the human proteome with MMseqs2.

    This is the only component of the score that is a real measurement
    rather than a reading of an annotation string, and it is the one that
    matters most. A target with a close human homologue will usually have
    a human protein with the same pocket, and a drug that fits one will
    often fit the other. That is how a promising antibacterial becomes a
    toxicity finding in year three.

    Degrades rather than fails, like every other heavy tool here: with no
    container runtime it returns `available: False` and an install hint,
    and nomination proceeds with homology marked unknown instead of
    silently scoring every protein as though it were human-free -- which
    would be the dangerous default.

    Args:
        query_fasta: the pathogen proteome, in FASTA.
        human_fasta: the human reference proteome, in FASTA.
        min_identity: report hits at or above this fractional identity.
        timeout: seconds before the search is killed.

    Returns:
        `available`, and when it ran, `best` mapping each query accession
        to its best human hit: identity, alignment length, e-value. A
        protein absent from `best` had no hit above the threshold, which
        is good news for that target.

    """
    # ignore_cleanup_errors: the container may run as root and leave
    # files the host user cannot remove. A search that succeeded must
    # not fail on tidying up afterwards.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        (work / "query.fasta").write_text(query_fasta)
        (work / "human.fasta").write_text(human_fasta)

        # easy-search does the index-search-convert dance in one call.
        # --min-seq-id filters inside the search, which is much cheaper
        # than returning everything and filtering here.
        #
        # Its scratch directory is /tmp inside the container, never the
        # mounted /work. MMseqs2 runs as root there and creates scratch
        # subdirectories the host user cannot open, let alone delete, so
        # scratch on the mount leaves undeletable litter behind on Linux
        # (macOS hides this: Docker Desktop remaps the ownership).
        out = runner.run(
            [
                "mmseqs",
                "easy-search",
                "/work/query.fasta",
                "/work/human.fasta",
                "/work/hits.tsv",
                "/tmp/mmseqs",
                "--min-seq-id",
                str(min_identity),
                "-s",
                "5.7",
                "--format-output",
                "query,target,fident,alnlen,evalue,bits",
                "--threads",
                "4",
                "-v",
                "1",
            ],
            image=MMSEQS_IMAGE,
            native="mmseqs",
            mounts={work: "/work"},
            timeout=timeout,
        )
        if not out.get("ran"):
            return {
                "available": False,
                "reason": out.get("reason", "mmseqs2 did not run"),
                "hint": "Install Docker, Podman or Apptainer, or put mmseqs "
                "on PATH. Without it, human homology is reported as "
                "unknown rather than assumed absent.",
            }
        if out.get("exit_code"):
            return {
                "available": False,
                "reason": f"mmseqs2 exited {out['exit_code']}: "
                f"{(out.get('stderr') or '')[-400:]}",
            }

        hits_file = work / "hits.tsv"
        if not hits_file.exists():
            return {"available": True, "best": {}, "n_with_homologue": 0}

        best: dict[str, dict] = {}
        for line in hits_file.read_text().splitlines():
            parts = line.split("\t")
            if len(parts) < 5:
                continue
            q, target, fident, alnlen, evalue = parts[:5]
            # UniProt FASTA ids look like sp|P9WGR1|INHA_MYCTU.
            acc = q.split("|")[1] if "|" in q else q
            ident = float(fident)
            if acc not in best or ident > best[acc]["identity"]:
                best[acc] = {
                    "human_hit": target.split("|")[1] if "|" in target else target,
                    "identity": round(ident, 3),
                    "alignment_length": int(alnlen),
                    "evalue": float(evalue),
                }
        return {
            "available": True,
            "best": best,
            "n_with_homologue": len(best),
            "seconds": out.get("seconds"),
        }


def score_one(
    row: dict,
    homology: dict | None = None,
    essential: bool | None = None,
) -> dict:
    """Score one protein, showing every component that produced the score.

    The components are returned alongside the total on purpose. A total
    with no breakdown is an oracle, and an oracle is the thing this
    project refuses to be: a scientist must be able to see that a
    protein scored well only because it is an enzyme, disagree, and
    re-sort on something else.

    Args:
        row: one parsed annotation row.
        homology: this protein's best human hit, or None if the search
            did not run. `{}` means it ran and found nothing.
        essential: True, False, or None when nobody has measured it.

    Returns:
        The row, plus `components`, `score`, `flags` and `missing`.

    """
    comp: dict[str, float] = {}
    flags: list[str] = []
    missing: list[str] = []

    comp["enzyme"] = WEIGHTS["enzyme"] if _is_enzyme(row) else 0.0
    comp["characterised"] = WEIGHTS["characterised"] if _is_characterised(row) else 0.0
    comp["has_structure"] = WEIGHTS["has_structure"] if _has_structure(row) else 0.0
    comp["accessible"] = WEIGHTS["accessible"] if _is_accessible(row) else 0.0
    comp["tractable_size"] = WEIGHTS["tractable_size"] if _tractable_size(row) else 0.0

    if essential is None:
        comp["essential"] = 0.0
        missing.append("essentiality")
    else:
        comp["essential"] = WEIGHTS["essential"] if essential else 0.0
        if not essential:
            flags.append("measured as non-essential: knocking it out does nothing")

    if homology is None:
        comp["not_human_like"] = 0.0
        missing.append("human homology")
    elif not homology:
        comp["not_human_like"] = WEIGHTS["not_human_like"]
    else:
        ident = homology.get("identity", 0.0)
        if ident >= HOMOLOGY_STOP:
            comp["not_human_like"] = 0.0
            flags.append(
                f"{int(ident * 100)}% identical to human {homology['human_hit']}: "
                f"a drug against this will probably hit the human protein too"
            )
        elif ident >= HOMOLOGY_WARN:
            comp["not_human_like"] = WEIGHTS["not_human_like"] * 0.25
            flags.append(
                f"{int(ident * 100)}% identical to human {homology['human_hit']}: "
                f"selectivity must be designed in and then measured"
            )
        else:
            comp["not_human_like"] = WEIGHTS["not_human_like"] * 0.75

    return {
        **row,
        "components": {k: round(v, 3) for k, v in comp.items()},
        "score": round(sum(comp.values()), 3),
        "max_possible": round(sum(WEIGHTS.values()), 3),
        "flags": flags,
        "missing_evidence": missing,
        "human_homologue": homology or None,
        "essential": essential,
        "evidence": "C",
    }


def nominate(
    rows: list[dict],
    homology: dict | None = None,
    essential: set[str] | None = None,
    non_essential: set[str] | None = None,
) -> dict:
    """Rank every protein in a proteome as a drug target.

    Args:
        rows: parsed annotation rows, from sources.sequences.
        homology: the `best` map from human_homology(), or None if that
            search did not run.
        essential: accessions measured as essential, if the user has
            such data. Gene names are matched too.
        non_essential: accessions measured as dispensable.

    Returns:
        `targets`, every protein, best first; `summary`; and a `ceiling`
        that travels with the result.

    """
    essential = {e.upper() for e in (essential or set())}
    non_essential = {e.upper() for e in (non_essential or set())}

    scored = []
    for row in rows:
        keys = {row["accession"].upper()} | {
            g.upper() for g in (row.get("genes") or "").split()
        }
        known = None
        if keys & essential:
            known = True
        elif keys & non_essential:
            known = False
        hom = None
        if homology is not None:
            hom = homology.get(row["accession"], {})
        scored.append(score_one(row, homology=hom, essential=known))

    scored.sort(key=lambda t: (-t["score"], t["accession"]))
    for i, t in enumerate(scored, 1):
        t["rank"] = i

    with_hom = sum(1 for t in scored if t["human_homologue"])
    return {
        "ran": True,
        "n_proteins": len(scored),
        "targets": scored,
        "summary": {
            "n_proteins": len(scored),
            "n_enzymes": sum(1 for t in scored if t["components"]["enzyme"]),
            "n_with_structure": sum(
                1 for t in scored if t["components"]["has_structure"]
            ),
            "n_with_human_homologue": with_hom if homology is not None else None,
            "n_essentiality_known": sum(
                1 for t in scored if t["essential"] is not None
            ),
            "homology_searched": homology is not None,
        },
        "weights": WEIGHTS,
        "evidence": "C",
        "rank_meaning": (
            "Rank is this heuristic's opinion, not a probability and not a "
            "prediction of success. Every protein in the proteome is in "
            "this list; nothing has been filtered out. Re-sort on any "
            "single component if you trust it more than the total."
        ),
        "ceiling": (
            "Measured on the M. tuberculosis proteome against 14 validated "
            "drug-target genes: ROC-AUC 0.80, median rank 387 of 3997, 7 of "
            "14 in the top 10% where chance gives 1.4. But the enrichment "
            "factor in the top 1% is ZERO -- nothing validated lands there. "
            "This sorts a proteome into roughly-promising and "
            "roughly-not; it does not pick winners, and reading only the "
            "first forty rows gains you nothing over reading four hundred. "
            "Scores tie heavily (26 distinct values across 3997 proteins) "
            "and ties are broken alphabetically, which means nothing. "
            "Only two inputs are measurements: human homology (a real "
            "MMseqs2 search, when it ran) and essentiality (only when you "
            "supplied it); everything else is inferred from text UniProt "
            "curators wrote. A homology penalty is a question, not a veto "
            "-- it drops rpsL to rank 3687, and rpsL is the streptomycin "
            "target. Missing entirely: essentiality in the infecting "
            "state, expression level, resistance liability, and whether a "
            "druggable pocket exists -- for that last one, fetch the "
            "structure and run binding_site on it. A target ranked 400th "
            "is not a bad target; it is one this heuristic has nothing to "
            "say about."
        ),
    }
