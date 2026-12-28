"""Molecular docking with AutoDock Vina.

The first workflow built on the container pattern in asili/runner.py. Read
that module first: nothing here imports a docking engine, it invokes one.

What docking is for, and what it is not:
    It ranks. It does not prove. docs/01-scope.md, hard truth #1 -- docking
    scores correlate weakly with measured affinity, so a score of -11 kcal/mol
    does not mean the compound works. Never rank on one score; the funnel in
    docs/05-workflows.md requires orthogonal methods to agree, and every
    result here is evidence tier C.

The pipeline:
    1. fetch a receptor            sources/structures.py
    2. choose a box                binding_site(), below
    3. prepare receptor and ligand strip waters, add charges, write PDBQT
    4. run Vina                    runner.run()
    5. parse the poses             parse_vina_log()
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from . import chem, runner

#: BioContainers images, pinned by digest. A tag can be re-pushed; a digest
#: cannot, and docs/00-principles.md calls reproducibility a principle rather
#: than an aspiration. The human-readable tag each digest resolved from is in
#: the comment beside it, because a bare sha256 tells a reader nothing.
#:
#: These digests were verified by pulling them. Do not edit them from a
#: catalogue listing without pulling first: BioContainers tags are generated,
#: and a plausible-looking tag that was never built fails only at run time,
#: deep inside a workflow, long after the user asked for a docking run.
#:
#: 1.1.2 is the newest AutoDock Vina on BioContainers. Upstream is at 1.2.x;
#: if a 1.2 image appears, the flags used in dock() are unchanged between the
#: two, so only these constants need to move.
VINA_IMAGE = (  # autodock-vina:1.1.2--h9ee0642_3
    "quay.io/biocontainers/autodock-vina"
    "@sha256:a60cdd1216f989f42741917855a29fc95f025373c261b8569c95d727631a5a19"
)
OBABEL_IMAGE = (  # openbabel:3.1.1
    "quay.io/biocontainers/openbabel"
    "@sha256:16ef13f4e58b426cea910004b827933640bd05722b45cfe44c173cf9a3315564"
)

#: HETATM residues that are never the ligand of interest: solvent, buffer and
#: common crystallisation additives. Centring a box on a sulfate ion because
#: it happened to be the first HETATM is a silent, plausible-looking error.
NOT_LIGANDS = {
    "HOH",
    "WAT",
    "DOD",
    "SO4",
    "PO4",
    "GOL",
    "EDO",
    "PEG",
    "MPD",
    "ACT",
    "CL",
    "NA",
    "K",
    "MG",
    "CA",
    "ZN",
    "MN",
    "FE",
    "CU",
    "NI",
    "CD",
    "IOD",
    "BR",
    "NO3",
    "TRS",
    "EPE",
    "DMS",
    "FMT",
    "ACY",
    "CIT",
    "TLA",
    "BME",
}


def ligands_in(pdb_text: str) -> list[dict]:
    """Find candidate bound ligands in an experimental structure.

    Solvent, ions and crystallisation additives are excluded by NOT_LIGANDS,
    and anything with fewer than six atoms is dropped: a box centred on a
    stray fragment looks exactly like a box centred on a real ligand.

    Returns:
        One dict per candidate, largest first, each with resname, chain,
        atom count and centre.

    """
    groups: dict[tuple, list] = {}
    for line in pdb_text.splitlines():
        if not line.startswith("HETATM"):
            continue
        resname = line[17:20].strip().upper()
        if resname in NOT_LIGANDS:
            continue
        key = (resname, line[21], line[22:26].strip())
        try:
            xyz = (float(line[30:38]), float(line[38:46]), float(line[46:54]))
        except ValueError:
            continue
        groups.setdefault(key, []).append(xyz)

    out = []
    for (resname, chain, resnum), coords in groups.items():
        if len(coords) < 6:
            continue
        out.append(
            {
                "resname": resname,
                "chain": chain,
                "resnum": resnum,
                "atoms": len(coords),
                "center": [
                    round(sum(c[i] for c in coords) / len(coords), 3) for i in range(3)
                ],
            }
        )
    return sorted(out, key=lambda d: -d["atoms"])


def binding_site(
    pdb_text: str, resname: str | None = None, padding: float = 5.0
) -> dict:
    """Choose a docking box.

    Three modes, in descending order of trustworthiness:

        ligand  a ligand is already bound, so the box goes around it. By far
                the best case: the crystallographer has told you where the
                site is.
        named   the caller named a residue to centre on.
        blind   no ligand found, so the box covers the whole protein. This
                works and is much less accurate -- the search space is large,
                exhaustiveness must rise, and false positives follow. The
                result says so in `warning`.

    Args:
        pdb_text: the structure.
        resname: centre on this HETATM residue instead of the largest.
        padding: angstroms added around the chosen ligand.

    Returns:
        center and size in angstroms, the mode used, and a warning when the
        box is blind.

    """
    candidates = ligands_in(pdb_text)
    chosen = None
    if resname:
        chosen = next((c for c in candidates if c["resname"] == resname.upper()), None)
        if chosen is None:
            return {
                "error": f"no ligand {resname!r} in this structure",
                "available": [c["resname"] for c in candidates],
            }
    elif candidates:
        chosen = candidates[0]

    if chosen:
        coords = _ligand_coords(pdb_text, chosen)
        lo = [min(c[i] for c in coords) for i in range(3)]
        hi = [max(c[i] for c in coords) for i in range(3)]
        return {
            "mode": "named" if resname else "ligand",
            "center": [round((lo[i] + hi[i]) / 2, 3) for i in range(3)],
            "size": [round(hi[i] - lo[i] + 2 * padding, 1) for i in range(3)],
            "centred_on": chosen,
        }

    coords = _protein_coords(pdb_text)
    if not coords:
        return {"error": "no atoms found in this structure"}
    lo = [min(c[i] for c in coords) for i in range(3)]
    hi = [max(c[i] for c in coords) for i in range(3)]
    return {
        "mode": "blind",
        "center": [round((lo[i] + hi[i]) / 2, 3) for i in range(3)],
        "size": [round(hi[i] - lo[i] + 2, 1) for i in range(3)],
        "warning": (
            "BLIND DOCKING: no bound ligand was found, so the box covers the "
            "whole protein. Scores from a blind run are much less reliable "
            "than from a defined site -- raise exhaustiveness, and treat the "
            "output as a shortlist of places to look rather than as a "
            "ranking. Identify the pocket properly (fpocket, P2Rank, or a "
            "homologous structure with a ligand) before believing a number."
        ),
    }


def _ligand_coords(pdb_text: str, chosen: dict) -> list[tuple]:
    """Coordinates of one HETATM residue."""
    out = []
    for line in pdb_text.splitlines():
        if (
            line.startswith("HETATM")
            and line[17:20].strip().upper() == chosen["resname"]
            and line[21] == chosen["chain"]
            and line[22:26].strip() == chosen["resnum"]
        ):
            out.append((float(line[30:38]), float(line[38:46]), float(line[46:54])))
    return out


def _protein_coords(pdb_text: str) -> list[tuple]:
    """Coordinates of every protein atom."""
    out = []
    for line in pdb_text.splitlines():
        if line.startswith("ATOM"):
            try:
                out.append((float(line[30:38]), float(line[38:46]), float(line[46:54])))
            except ValueError:
                continue
    return out


def strip_to_protein(pdb_text: str) -> str:
    """Remove waters, ions and ligands, leaving the protein to dock into.

    Leaving a bound ligand in place would have Vina dock against an occupied
    pocket and report that nothing fits -- a confusing, entirely avoidable
    result. Done in plain text so it needs no dependency.
    """
    keep = []
    for line in pdb_text.splitlines():
        if line.startswith("ATOM") or line.startswith("TER"):
            keep.append(line)
        elif line.startswith("HETATM"):
            continue
        elif line.startswith("END"):
            break
    keep.append("END")
    return "\n".join(keep) + "\n"


def prepare_ligand(smiles: str, seed: int = 42) -> dict:
    """Turn a SMILES string into a 3D PDBQT ligand for Vina.

    Embeds a conformer, optimises it with MMFF, then writes PDBQT with Meeko,
    which assigns atom types, charges and rotatable bonds.

    The conformer seed is fixed so that two runs of the same workflow give
    the same answer. Docking is stochastic enough without the input moving
    as well.
    """
    if not chem.available():
        return {
            "ok": False,
            "reason": 'ligand preparation needs: pip install "asili[dock]"',
        }
    try:
        from meeko import MoleculePreparation, PDBQTWriterLegacy
        from rdkit import Chem as _Chem
        from rdkit.Chem import AllChem
    except ImportError:
        return {
            "ok": False,
            "reason": 'ligand preparation needs: pip install "asili[dock]"',
        }

    # chem.py silences RDKit at import, but importing meeko turns its
    # logger back on, so a bad SMILES in a screen printed five lines of
    # RDKit stack noise ahead of our own one-line reason. Most users of
    # this tool are not programmers; they should see the reason, not the
    # library's internals. Silenced here, after the meeko import, which is
    # the only place that is reliably too late to be undone.
    from rdkit import RDLogger

    RDLogger.DisableLog("rdApp.*")

    mol = _Chem.MolFromSmiles(smiles)
    if mol is None:
        return {"ok": False, "reason": f"not a valid SMILES: {smiles!r}"}
    mol = _Chem.AddHs(mol)
    if AllChem.EmbedMolecule(mol, randomSeed=seed) != 0:
        return {
            "ok": False,
            "reason": "could not generate a 3D conformer. Highly "
            "constrained or macrocyclic molecules sometimes "
            "need ETKDG with more attempts.",
        }
    AllChem.MMFFOptimizeMolecule(mol)
    setups = MoleculePreparation().prepare(mol)
    pdbqt, ok, err = PDBQTWriterLegacy.write_string(setups[0])
    if not ok:
        return {"ok": False, "reason": f"Meeko could not write PDBQT: {err}"}
    return {"ok": True, "pdbqt": pdbqt, "rotatable_bonds": pdbqt.count("BRANCH") // 2}


def parse_vina_log(text: str) -> list[dict]:
    """Extract the pose table from Vina's stdout.

    Vina prints a fixed-width table of mode, affinity in kcal/mol, and RMSD
    from the best pose. Anything that is not a numbered row is ignored, so
    banner text and warnings do not confuse it.
    """
    poses = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 4:
            continue
        try:
            mode = int(parts[0])
            affinity, lb, ub = (float(p) for p in parts[1:])
        except ValueError:
            continue
        poses.append(
            {"mode": mode, "affinity_kcal_mol": affinity, "rmsd_lb": lb, "rmsd_ub": ub}
        )
    return poses


def prepare_receptor(receptor_pdb: str, work: Path) -> dict:
    """Convert a PDB receptor to the PDBQT that Vina requires, once.

    Split out of dock() so a screen of many ligands against one receptor
    pays for this conversion a single time instead of once per ligand.
    With a few thousand ligands that is the difference between a usable
    run and an afternoon spent launching Open Babel containers.

    Writes `receptor.pdb` and `receptor.pdbqt` into *work*, which must
    already exist and will be mounted into the container as /work.

    Args:
        receptor_pdb: the receptor as PDB text. Stripped to protein here,
            so callers must not strip it first.
        work: a directory to write into and mount.

    Returns:
        `{"ok": True}`, or `ok: False` with the reason and the runner's
        capability report when there is nothing to run containers with.

    """
    (work / "receptor.pdb").write_text(strip_to_protein(receptor_pdb))
    conv = runner.run(
        [
            "obabel",
            "-ipdb",
            "/work/receptor.pdb",
            "-opdbqt",
            "-O",
            "/work/receptor.pdbqt",
            "-xr",
        ],
        image=OBABEL_IMAGE,
        mounts={work: "/work"},
        timeout=600,
    )
    if not conv.get("ran"):
        return {
            "ok": False,
            "reason": conv["reason"],
            "capability": conv.get("capability"),
        }
    if not conv.get("ok"):
        return {
            "ok": False,
            "reason": "Open Babel could not convert the receptor",
            "stderr": conv.get("stderr", "")[-1500:],
        }
    return {"ok": True}


def run_vina(
    work: Path,
    box: dict,
    exhaustiveness: int = 8,
    num_modes: int = 9,
    timeout: int = 1800,
) -> dict:
    """Run Vina on a receptor and ligand already prepared in *work*.

    Expects `receptor.pdbqt` and `ligand.pdbqt` to exist in *work*. The
    seed is fixed so a rerun of the same inputs gives the same poses;
    without it two identical screens would disagree and neither could be
    called reproducible.

    Args:
        work: directory holding the prepared inputs, mounted as /work.
        box: from binding_site().
        exhaustiveness: Vina's search effort. Raise it for a blind box.
        num_modes: how many poses to return.
        timeout: seconds before the job is killed.

    Returns:
        The runner's result dict, unmodified -- callers decide how to
        present a failure, because a single dock and a screen of ten
        thousand report it very differently.

    """
    return runner.run(
        [
            "vina",
            "--receptor",
            "/work/receptor.pdbqt",
            "--ligand",
            "/work/ligand.pdbqt",
            "--center_x",
            str(box["center"][0]),
            "--center_y",
            str(box["center"][1]),
            "--center_z",
            str(box["center"][2]),
            "--size_x",
            str(box["size"][0]),
            "--size_y",
            str(box["size"][1]),
            "--size_z",
            str(box["size"][2]),
            "--exhaustiveness",
            str(exhaustiveness),
            "--num_modes",
            str(num_modes),
            "--out",
            "/work/out.pdbqt",
            "--seed",
            "42",
        ],
        image=VINA_IMAGE,
        mounts={work: "/work"},
        timeout=timeout,
    )


def dock(
    receptor_pdb: str,
    smiles: str,
    box: dict | None = None,
    exhaustiveness: int = 8,
    num_modes: int = 9,
    timeout: int = 1800,
) -> dict:
    """Dock one ligand into one receptor and return ranked poses.

    Args:
        receptor_pdb: the receptor as PDB text.
        smiles: the ligand.
        box: from binding_site(). Computed automatically when omitted.
        exhaustiveness: Vina's search effort. Raise it for a blind box.
        num_modes: how many poses to return.
        timeout: seconds before the job is killed.

    Returns:
        Ranked poses with affinities at evidence tier C, plus the box used
        and its mode. When no docking engine is available, `ran: False` and
        instructions -- an unrunnable job is a result, not an exception.

    """
    box = box or binding_site(receptor_pdb)
    if "error" in box:
        return {"ran": False, "reason": box["error"]}

    ligand = prepare_ligand(smiles)
    if not ligand["ok"]:
        return {"ran": False, "reason": ligand["reason"]}

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "ligand.pdbqt").write_text(ligand["pdbqt"])

        # Vina needs a PDBQT receptor; Open Babel does the conversion.
        # Shared with screen.screen(), which does this once for the whole
        # library instead of once per ligand.
        conv = prepare_receptor(receptor_pdb, work)
        if not conv["ok"]:
            return {
                "ran": False,
                "reason": conv["reason"],
                "capability": conv.get("capability"),
                "box": box,
                "ligand_ready": True,
                "note": "The ligand was prepared successfully. Only the "
                "receptor conversion and the docking itself need "
                "a container runtime or native binaries.",
            }

        result = run_vina(work, box, exhaustiveness, num_modes, timeout)

        if not result.get("ran"):
            return {
                "ran": False,
                "reason": result["reason"],
                "capability": result.get("capability"),
                "box": box,
            }
        if not result.get("ok"):
            return {
                "ran": True,
                "ok": False,
                "box": box,
                "reason": "Vina exited non-zero",
                "stderr": result.get("stderr", "")[-1500:],
            }

        poses = parse_vina_log(result["stdout"])
        return {
            "ran": True,
            "ok": True,
            "box": box,
            "poses": poses,
            "best_affinity_kcal_mol": poses[0]["affinity_kcal_mol"] if poses else None,
            "via": result["via"],
            "seconds": result["seconds"],
            "exhaustiveness": exhaustiveness,
            "evidence": "C",
            "ceiling": (
                "A DOCKING SCORE IS NOT AN AFFINITY. Vina scores correlate "
                "weakly with measured binding and cannot be read as a "
                "prediction of activity. Use it to rank and to triage, never "
                "to conclude. Confirm with an orthogonal method and then a "
                "bench assay before believing any of it."
            ),
        }
