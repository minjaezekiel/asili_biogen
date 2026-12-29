"""Known-answer tests: the ones that need the network and a container runtime.

Separate from `test_asili.py` on purpose. That suite is pure, offline and
runs in under a second, so it can gate every commit. This one fetches real
structures from RCSB and runs real docking in a real container, which takes
minutes and needs Docker. Mixing the two would make the fast suite slow and
flaky, and a slow suite is a suite people stop running.

These exist because of a line in docs/07-roadmap.md: a partner lab might
take your word for it, a stranger on the internet will not. A screening tool
with no published known-answer numbers gets starred and never used.

What makes an answer "known" here is weaker than it sounds, and the
assertions are deliberately loose because of it. A docking score is evidence
tier C -- see docs/01-scope.md. We are not asserting that Vina predicts
affinity; we are asserting that the pipeline is wired correctly end to end:
the right structure arrives, the box lands on the real pocket rather than a
sulfate ion, the ligand is prepared, the container runs, and the numbers
that come back are in the range a working docking run produces. A pipeline
that silently docks into empty solvent returns plausible-looking numbers
too, which is why the box assertions matter more than the affinities.

Run it directly:

    python3 tests/known_answers.py

Skips rather than fails when Docker is absent, so a contributor without a
container runtime still gets a useful result from the rest of the suite.
"""

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from asili import dock, runner, screen, store  # noqa: E402
from asili.sources import structures  # noqa: E402

#: 4R9S is InhA from Mycobacterium tuberculosis, the enoyl-ACP reductase that
#: isoniazid hits. It is used here because it ships a bound NAD cofactor,
#: which gives binding_site() something real to centre on -- a structure with
#: no ligand would exercise the blind-box path instead.
INHA = "4R9S"

#: Triclosan, a documented InhA inhibitor. Not a drug candidate; a molecule
#: whose binding to this protein is in the literature, which is all a
#: known-answer test needs.
TRICLOSAN = "Oc1cc(Cl)ccc1Oc1ccc(Cl)cc1Cl"

#: The range a correctly wired Vina run returns for this pair. Wide on
#: purpose: scoring functions differ between versions and the point is to
#: catch a broken pipeline, not to pin a number. Anything weaker than -4
#: suggests the box missed the pocket; anything stronger than -12 suggests
#: the receptor still has its ligand in it and the two are overlapping.
AFFINITY_RANGE = (-12.0, -4.0)

#: A screening probe set for InhA. Three literature binders and a handful
#: of molecules with no business in a fatty-acid synthase pocket. Small on
#: purpose: this checks that screening is wired correctly end to end, and it
#: is NOT a benchmark -- see the note in screen_ranks_known_binders_first.
SCREEN_ACTIVES = {
    "triclosan": "Oc1cc(Cl)ccc1Oc1ccc(Cl)cc1Cl",
    "hexachlorophene": "Oc1c(Cl)cc(Cl)c(Cl)c1Cc1c(O)c(Cl)cc(Cl)c1Cl",
    "diclofenac": "OC(=O)Cc1ccccc1Nc1c(Cl)cccc1Cl",
}
SCREEN_DECOYS = {
    "caffeine": "Cn1c(=O)c2c(ncn2C)n(C)c1=O",
    "glycine": "NCC(=O)O",
    "urea": "NC(=O)N",
    "ethanol": "CCO",
    "acetone": "CC(=O)C",
}

_failures: list[str] = []
_skipped: list[str] = []
_ran = 0


def check(name, fn):
    """Run one known-answer test and record what happened.

    Collects failures instead of raising, so one broken case still lets the
    others report. A single assertion error would hide the rest.
    """
    global _ran
    _ran += 1
    print(f"-- {name}")
    started = time.monotonic()
    try:
        note = fn()
    except SkipTest as exc:
        _skipped.append(f"{name}: {exc}")
        print(f"   skip  {exc}\n")
        return
    except Exception as exc:  # noqa: BLE001 -- a harness reports, it does not crash
        _failures.append(f"{name}: {type(exc).__name__}: {exc}")
        print(f"   FAIL  {type(exc).__name__}: {exc}\n")
        return
    print(f"   ok    {note}  [{time.monotonic() - started:.0f}s]\n")


class SkipTest(Exception):
    """Raised when a prerequisite is missing, which is not a failure."""


def _require_containers():
    """Skip rather than fail when there is nothing to run containers with."""
    cap = runner.capability()
    if not cap.get("can_run_containers"):
        raise SkipTest(
            "no container runtime; install Docker, Podman or Apptainer, "
            "and if Docker is installed check that its daemon is running"
        )
    return cap["container_runtime"]


def known_structure_fetches_and_caches():
    """RCSB returns InhA, and the second call does not hit the network."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "node.db"
        con = store.connect(db)
        store.init(con)

        first = structures.fetch(con, INHA, db_path=db)
        assert "error" not in first, first
        assert first["source"] == "RCSB PDB", first["source"]
        assert not first.get("cached"), "a first fetch cannot be a cache hit"

        second = structures.fetch(con, INHA, db_path=db)
        assert second["cached"], "second fetch should come from the node"
        assert second["sha256"] == first["sha256"], "same input, same hash"

        text = store.get_blob(con, first["sha256"]).decode()
        assert "InhA" in text or "ENOYL" in text.upper(), "that is not InhA"
        return f"{first['sha256'][:12]} cached on second call"


def box_lands_on_the_cofactor_not_a_salt():
    """The box must centre on NAD, not on the first HETATM it trips over.

    This is the assertion that catches the quiet catastrophe. Docking into a
    box centred on a sulfate ion runs fine, finishes fast, and returns
    numbers that look exactly like a real result.
    """
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "node.db"
        con = store.connect(db)
        store.init(con)
        info = structures.fetch(con, INHA, db_path=db)
        text = store.get_blob(con, info["sha256"]).decode()

        box = dock.binding_site(text)
        assert box["mode"] == "ligand", f"should have found a ligand: {box}"
        assert box["centred_on"]["resname"] == "NAD", box["centred_on"]
        assert box["centred_on"]["atoms"] > 30, "NAD has 44 atoms; that is too few"
        return f"centred on {box['centred_on']['resname']} at {box['center']}"


def receptor_is_stripped_before_docking():
    """Leaving the cofactor in means the ligand has nowhere to go."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "node.db"
        con = store.connect(db)
        store.init(con)
        info = structures.fetch(con, INHA, db_path=db)
        text = store.get_blob(con, info["sha256"]).decode()

        stripped = dock.strip_to_protein(text)
        assert "HETATM" not in stripped, "HETATM survived the strip"
        before, after = text.count("\n"), stripped.count("\n")
        assert after < before, "stripping removed nothing"
        return f"{before} -> {after} lines"


def triclosan_docks_into_inha():
    """The whole pipeline, in one call, against real containers.

    Fetch, strip, prepare the ligand, convert the receptor, dock, parse.
    Any broken link in that chain shows up here and nowhere else.
    """
    rt = _require_containers()
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "node.db"
        con = store.connect(db)
        store.init(con)
        info = structures.fetch(con, INHA, db_path=db)
        text = store.get_blob(con, info["sha256"]).decode()

        result = dock.dock(text, TRICLOSAN)
        if not result.get("ran"):
            raise SkipTest(result.get("reason", "docking did not run"))
        assert result.get("ok"), result.get("reason")

        poses = result["poses"]
        assert poses, "docking reported success and returned no poses"
        assert len(poses) >= 3, f"expected several poses, got {len(poses)}"

        best = result["best_affinity_kcal_mol"]
        low, high = AFFINITY_RANGE
        assert low <= best <= high, (
            f"{best} kcal/mol is outside {AFFINITY_RANGE}. Either the box "
            f"missed the pocket or the receptor was not stripped."
        )

        # Poses must come back ranked. An unsorted list means the log parser
        # is reading the table wrong, which would silently corrupt every
        # ranking the platform produces.
        order = [p["affinity_kcal_mol"] for p in poses]
        assert order == sorted(order), f"poses are not ranked best-first: {order}"
        assert poses[0]["rmsd_lb"] == 0.0, "mode 1 is the reference; its RMSD is 0"

        # The claim must arrive labelled. A docking score that escapes
        # without its tier is the failure docs/01-scope.md exists to prevent.
        assert result["evidence"] == "C", result.get("evidence")
        assert "NOT AN AFFINITY" in result["ceiling"].upper(), "ceiling text lost"

        return f"{best} kcal/mol, {len(poses)} poses, via {rt}"


def screen_ranks_known_binders_first():
    """A library screen must put the known binders near the top.

    The weakest-looking assertion in this file and the most important one:
    it is the only check that the *ranking*, not just a single number, is
    produced correctly end to end -- one receptor conversion, many ligands,
    failures recorded rather than dropped, results sorted best-first.

    The threshold is deliberately loose (mean rank of the actives in the
    better half). This set is far too small and too easy to be a benchmark,
    and treating it as one would be the exact dishonesty asili.enrichment
    exists to prevent: the decoys here are tiny molecules and the actives
    are large chlorinated aromatics, so molecular weight alone separates
    them at AUC ~0.88. Real enrichment numbers need a proper decoy set;
    this only proves the machinery turns.
    """
    _require_containers()
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "node.db"
        con = store.connect(db)
        store.init(con)
        info = structures.fetch(con, INHA, db_path=db)
        text = store.get_blob(con, info["sha256"]).decode()

        ligands = list({**SCREEN_ACTIVES, **SCREEN_DECOYS}.items())
        # An unparseable SMILES is included on purpose: a screen's whole
        # value is that one bad input does not end the run.
        ligands.append(("deliberately broken", "this-is-not-a-smiles"))

        # Sampling depth is tunable so a two-core CI runner can finish.
        # It changes how hard Vina searches, not whether the pipeline is
        # wired correctly, which is all this test claims.
        depth = int(os.environ.get("ASILI_EXHAUSTIVENESS", "8"))
        result = screen.screen(text, ligands, exhaustiveness=depth)
        if not result.get("ran"):
            raise SkipTest(result.get("reason", "screen did not run"))

        assert result["summary"]["n_scored"] == len(ligands) - 1, result["summary"]
        assert result["summary"]["n_failed"] == 1, (
            "the broken SMILES should have failed"
        )
        assert result["failures"][0]["name"] == "deliberately broken"

        # Every molecule accounted for: nothing silently dropped.
        seen = {r["name"] for r in result["results"]} | {
            f["name"] for f in result["failures"]
        }
        assert seen == {name for name, _ in ligands}, "a ligand went missing"

        scores = [r["affinity_kcal_mol"] for r in result["results"]]
        assert scores == sorted(scores), f"results are not ranked best-first: {scores}"
        assert all(r["rank"] == i for i, r in enumerate(result["results"], start=1))

        ranks = [r["rank"] for r in result["results"] if r["name"] in SCREEN_ACTIVES]
        assert len(ranks) == len(SCREEN_ACTIVES), "an active was lost"
        mean_rank = sum(ranks) / len(ranks)
        midpoint = len(result["results"]) / 2
        assert mean_rank < midpoint, (
            f"known binders averaged rank {mean_rank:.1f} of "
            f"{len(result['results'])}; the ranking carries no signal at all"
        )

        # The caveats must survive into the output, every time.
        assert result["evidence"] == "C"
        assert "NOT AN AFFINITY" in result["ceiling"].upper()
        assert "not calibrated" in result["rank_meaning"]

        measured = screen.measure(result, SCREEN_ACTIVES)
        assert measured["actives_lost_to_failures"] == []
        return (
            f"actives at ranks {ranks} of {len(result['results'])}, "
            f"ROC-AUC {measured['roc_auc']}"
        )


#: The genes behind validated TB drugs. The nominator never sees this
#: list -- it is the answer key, and it is what makes the check a
#: known-answer test rather than a smoke test.
TB_DRUG_TARGET_GENES = {
    "inhA",  # isoniazid, ethionamide
    "rpoB",  # rifampicin
    "embB",  # ethambutol
    "katG",  # activates isoniazid
    "pncA",  # activates pyrazinamide
    "gyrA",  # fluoroquinolones
    "atpE",  # bedaquiline
    "ddn",  # activates delamanid
    "alr",  # D-cycloserine
    "ethA",  # activates ethionamide
    "rpsL",  # streptomycin
    "folP1",  # sulfonamides
    "dfrA",  # antifolates
    "murA",  # fosfomycin class
}


def target_nomination_finds_known_tb_drug_targets():
    """Rank the real TB proteome and check where the real drug targets land.

    The honest test of a nominator is whether the targets the world
    already drugged come out near the top when the nominator is told
    nothing about them. This fetches the live M. tuberculosis H37Rv
    reference proteome -- about four thousand proteins -- scores every
    one of them, and measures the ranking against fourteen genes behind
    drugs in current clinical use.

    The thresholds are set below the measured values, not at them, so
    that ordinary drift in UniProt annotation does not turn this red.
    What it is really guarding is a change that breaks the scorer badly
    enough to lose the signal altogether.
    """
    from asili import enrichment, store, targets
    from asili.sources import sequences

    with tempfile.TemporaryDirectory() as tmp:
        con = store.connect(Path(tmp) / "node.db")
        store.init(con)

        got = sequences.fetch_proteome(con, "tuberculosis", fmt="tsv", db_path=tmp)
        if not got.get("fetched"):
            raise SkipTest(got.get("reason", "could not fetch the proteome"))
        rows = sequences.read_annotation(store.get_blob(con, got["sha256"]).decode())
        assert len(rows) > 3500, f"only {len(rows)} proteins; UniProt returned a stub?"

        out = targets.nominate(rows)
        assert out["n_proteins"] == len(rows), "the nominator dropped proteins"
        assert len(out["targets"]) == len(rows), "the view was truncated"

        labels, ranks = [], []
        for t in out["targets"]:
            hit = bool(set(t["genes"].split()) & TB_DRUG_TARGET_GENES)
            labels.append(1 if hit else 0)
            if hit:
                ranks.append(t["rank"])
        assert len(ranks) >= 12, f"only {len(ranks)} of the answer key was found"

        # enrichment.roc_auc follows the docking convention: lower ranks
        # better, so the score is negated.
        auc = enrichment.roc_auc([-t["score"] for t in out["targets"]], labels)
        median = sorted(ranks)[len(ranks) // 2]
        in_top_10 = sum(1 for r in ranks if r <= len(rows) * 0.10)

        assert auc > 0.70, f"ROC-AUC {auc} -- the ranking lost its signal"
        assert median < len(rows) * 0.25, f"median rank {median} of {len(rows)}"
        assert in_top_10 >= 4, f"only {in_top_10} of {len(ranks)} in the top 10%"

        con.close()
        return (
            f"{len(rows)} proteins, ROC-AUC {auc}, median rank {median}, "
            f"{in_top_10}/{len(ranks)} known targets in the top 10%"
        )


def human_homology_search_runs_and_finds_conserved_enzymes():
    """MMseqs2 against the human proteome, on proteins with known answers.

    Enolase and thymidylate synthase are textbook cases: both are ~50%
    identical between M. tuberculosis and human, and thymidylate
    synthase is the target of human chemotherapy drugs, so a bacterial
    inhibitor of it has an obvious selectivity problem. A homology
    search that misses those is not working.

    Deliberately small -- a handful of query sequences against the real
    human proteome -- because the point is that the search works, not
    that it scales, and a four-thousand-protein search in CI costs
    minutes for no extra information.
    """
    _require_containers()
    from asili import store, targets
    from asili.sources import sequences

    with tempfile.TemporaryDirectory() as tmp:
        con = store.connect(Path(tmp) / "node.db")
        store.init(con)

        tb = sequences.fetch_proteome(con, "tuberculosis", fmt="fasta", db_path=tmp)
        hs = sequences.fetch_proteome(
            con, "human", fmt="fasta", reviewed=True, db_path=tmp
        )
        if not (tb.get("fetched") and hs.get("fetched")):
            raise SkipTest("could not fetch the sequences")

        # Pull out the two conserved enzymes and one that should be clean.
        want = {"P9WNL1": "eno", "P9WFR9": "thyA", "P9WGR1": "inhA"}
        wanted, keep = [], False
        for line in store.get_blob(con, tb["sha256"]).decode().splitlines():
            if line.startswith(">"):
                keep = any(acc in line for acc in want)
            if keep:
                wanted.append(line)
        query = "\n".join(wanted)
        assert query.count(">") == len(want), f"found {query.count('>')} of the probes"

        found = targets.human_homology(
            query, store.get_blob(con, hs["sha256"]).decode()
        )
        if not found.get("available"):
            raise SkipTest(found.get("reason", "mmseqs2 unavailable"))

        best = found["best"]
        for acc, gene in (("P9WNL1", "enolase"), ("P9WFR9", "thymidylate synthase")):
            assert acc in best, f"{gene} has an obvious human homologue and was missed"
            assert best[acc]["identity"] >= 0.40, (
                f"{gene} came back at {best[acc]['identity']}, expected ~0.5"
            )
        con.close()
        return (
            f"enolase {int(best['P9WNL1']['identity'] * 100)}%, "
            f"thymidylate synthase {int(best['P9WFR9']['identity'] * 100)}% "
            f"identical to human, in {found.get('seconds')}s"
        )


def main():
    """Run every known-answer test and exit non-zero if any failed."""
    print("Known-answer tests -- network and containers required\n")
    check("structure fetch and cache", known_structure_fetches_and_caches)
    check("binding site is the cofactor", box_lands_on_the_cofactor_not_a_salt)
    check("receptor stripping", receptor_is_stripped_before_docking)
    check("triclosan docks into InhA", triclosan_docks_into_inha)
    check("screen ranks known binders first", screen_ranks_known_binders_first)
    check(
        "nomination finds TB drug targets",
        target_nomination_finds_known_tb_drug_targets,
    )
    check(
        "human homology search", human_homology_search_runs_and_finds_conserved_enzymes
    )

    for line in _skipped:
        print(f"skipped: {line}")
    for line in _failures:
        print(f"FAILED:  {line}")
    print(
        f"\n{_ran - len(_failures) - len(_skipped)} passed, "
        f"{len(_skipped)} skipped, {len(_failures)} failed"
    )
    return 1 if _failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
