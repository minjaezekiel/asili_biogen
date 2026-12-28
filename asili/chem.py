"""Cheminformatics, optional.

Install with:  pip install "asili[chem]"

The node runs fully without RDKit -- it is a large binary wheel and the core
promise is that `pip install asili` works on any machine. Everything here
therefore degrades rather than fails: each function returns a dict with
`available: False` and a reason when RDKit is absent, and callers branch on
that instead of catching ImportError.

What RDKit buys, in order of value:

1. Real logP instead of guessing polarity from a compound's name, which is
   what decides the extraction solvent (see services.extraction_plan).
2. The PAINS filter -- pan-assay interference compounds. docs/05-workflows.md
   calls this a hard gate for natural products, and it cannot be implemented
   without a substructure engine. Plant extracts are full of promiscuous
   binders that light up every assay; this is what catches them.
3. Molecular weight from a structure, so assay_plan() can dose a compound
   nobody has weighed yet.
"""

from __future__ import annotations

try:
    from rdkit import Chem, RDLogger
    from rdkit.Chem import QED, Crippen, Descriptors
    from rdkit.Chem.FilterCatalog import FilterCatalog, FilterCatalogParams

    RDLogger.DisableLog("rdApp.*")  # RDKit warns on stderr; we report in-band
    HAVE_RDKIT = True
except ImportError:  # pragma: no cover
    HAVE_RDKIT = False

_UNAVAILABLE = {
    "available": False,
    "reason": 'RDKit is not installed. Install it with: pip install "asili[chem]"',
}

#: A basic (protonatable) nitrogen, so the molecule can be pulled into acid and
#: pushed back into base -- the acid-base partition that enriches alkaloids
#: 10-50x in one step.
#:
#: Two alternatives, because both matter in plant chemistry:
#:   1. aliphatic amines, excluding amides, nitro, nitrile and anionic N,
#:      none of which are basic;
#:   2. pyridine-type aromatic N (two-connected, no hydrogen), which IS basic.
#:      Pyrrole-type N-H is excluded because its lone pair is in the ring's
#:      aromatic system and is not available to a proton. Missing this class
#:      would silently skip the acid-base step for most alkaloid scaffolds --
#:      quinoline, isoquinoline, indoloquinoline, protoberberine.
#: Aliphatic amine: pKa typically 9-11, so it protonates cleanly at pH 2 and
#: the partition works. This is the "strong" case.
_BASIC_N_ALIPHATIC = "[NX3;H0,H1,H2;!$(N[C,S]=[O,S,N]);!$(N#*);!$([N-]);!$(N=*)]"

#: Pyridine-type aromatic N: two-connected, no hydrogen, lone pair in the
#: plane and available to a proton. Pyrrole-type N-H is excluded, its lone
#: pair being part of the aromatic sextet.
#:
#: Strength varies enormously here and SMARTS cannot tell them apart: pyridine
#: is pKa ~5 and partitions, while the imidazole N of caffeine is pKa ~0.6 and
#: does not. So a match of this alone is reported as "aromatic_only" and the
#: caller is told the partition may fail. Measure the pKa; do not guess it.
_BASIC_N_AROMATIC = "[nX2;H0;!$([n+])]"

_pains_catalog = None


def available() -> bool:
    """Whether structure-based features can run in this process."""
    return HAVE_RDKIT


def _mol(smiles: str):
    """Parse SMILES, or None if it is not valid."""
    return Chem.MolFromSmiles(smiles) if smiles else None


def descriptors(smiles: str) -> dict:
    """Compute the properties that decide how a molecule behaves.

    Args:
        smiles: a SMILES string.

    Returns:
        Molecular weight, logP, TPSA, hydrogen-bond counts, rotatable bonds,
        QED drug-likeness, Lipinski and Veber violations, and whether a basic
        nitrogen is present. `available: False` if RDKit is missing, or
        `error` if the SMILES does not parse.

    """
    if not HAVE_RDKIT:
        return dict(_UNAVAILABLE)
    mol = _mol(smiles)
    if mol is None:
        return {"available": True, "error": f"not a valid SMILES: {smiles!r}"}

    mw = Descriptors.MolWt(mol)
    logp = Crippen.MolLogP(mol)
    hbd = Descriptors.NumHDonors(mol)
    hba = Descriptors.NumHAcceptors(mol)
    tpsa = Descriptors.TPSA(mol)
    rot = Descriptors.NumRotatableBonds(mol)

    lipinski = sum([mw > 500, logp > 5, hbd > 5, hba > 10])
    basic_n = _basic_nitrogen_type(mol)
    return {
        "available": True,
        "smiles": Chem.MolToSmiles(mol),
        "inchikey": Chem.MolToInchiKey(mol),
        "mw": round(mw, 2),
        "logp": round(logp, 2),
        "tpsa": round(tpsa, 1),
        "hbd": hbd,
        "hba": hba,
        "rotatable_bonds": rot,
        "aromatic_rings": Descriptors.NumAromaticRings(mol),
        "heavy_atoms": mol.GetNumHeavyAtoms(),
        "qed": round(QED.qed(mol), 3),
        "has_basic_nitrogen": basic_n != "none",
        "basic_nitrogen_type": basic_n,
        "lipinski_violations": lipinski,
        "veber_pass": rot <= 10 and tpsa <= 140,
        "note": (
            "Natural products routinely break Lipinski and are still oral "
            "drugs -- the rules were derived from synthetic libraries. Treat "
            "violations as a flag to investigate, not a reason to discard."
        ),
    }


def _basic_nitrogen_type(mol) -> str:
    """Classify a molecule's most basic nitrogen, for acid-base partition.

    Returns:
        "aliphatic_amine" -- pKa ~9-11, the partition will work;
        "aromatic_only"   -- pyridine-type N, pKa anywhere from <1 to ~5, so
                             the partition may fail and the pKa should be
                             measured;
        "none"            -- no protonatable nitrogen.

    """
    if mol.HasSubstructMatch(Chem.MolFromSmarts(_BASIC_N_ALIPHATIC)):
        return "aliphatic_amine"
    if mol.HasSubstructMatch(Chem.MolFromSmarts(_BASIC_N_AROMATIC)):
        return "aromatic_only"
    return "none"


#: What an acid-base partition will actually do, by nitrogen type.
PARTITION_ADVICE = {
    "aliphatic_amine": (
        "Acid-base partition after acidified alcohol: 10-50x enrichment of "
        "the alkaloid fraction in one step. The highest value per unit of "
        "effort available in natural-product extraction."
    ),
    "aromatic_only": (
        "Only a pyridine-type nitrogen is present. Its pKa may be too low to "
        "protonate at pH 2, in which case acid-base partition will not "
        "enrich this compound. Measure the pKa before committing to the "
        "route -- caffeine looks like an alkaloid by substructure and "
        "behaves like a neutral one."
    ),
    "none": "No protonatable nitrogen. Acid-base partition does not apply.",
}


def pains(smiles: str) -> dict:
    """Screen for pan-assay interference compounds.

    PAINS substructures hit in almost every assay through aggregation, redox
    cycling, chelation or covalent reaction, rather than by binding the
    target. Plant extracts are rich in them, and they have consumed years of
    well-funded effort. docs/05-workflows.md treats this as a hard gate for
    the natural-product route.

    Returns:
        `flagged` plus the matching filter names. A clean result is weak
        evidence of innocence: the catalogue has 480 entries and the space of
        ways to fool an assay is larger. Always run the detergent control.

    """
    global _pains_catalog
    if not HAVE_RDKIT:
        return dict(_UNAVAILABLE)
    mol = _mol(smiles)
    if mol is None:
        return {"available": True, "error": f"not a valid SMILES: {smiles!r}"}

    if _pains_catalog is None:
        params = FilterCatalogParams()
        params.AddCatalog(FilterCatalogParams.FilterCatalogs.PAINS)
        _pains_catalog = FilterCatalog(params)

    matches = _pains_catalog.GetMatches(mol)
    names = [m.GetDescription() for m in matches]
    return {
        "available": True,
        "flagged": bool(names),
        "alerts": names,
        "verdict": (
            "FLAGGED: likely to be active in every assay you run. Confirm with "
            "a detergent control and an orthogonal readout before believing "
            "any hit."
            if names
            else "No PAINS substructure matched. This is not a clean bill of "
            "health -- run the detergent control anyway."
        ),
        "evidence": "C",
    }


def synthetic_accessibility(smiles: str) -> dict:
    """Estimate how hard a molecule is to make, 1 (easy) to 10 (hard).

    A design nobody can synthesise is not a design. Natural products score
    high because they are stereochemically dense -- which is an argument for
    semi-synthesis from the natural precursor rather than against the target.
    """
    if not HAVE_RDKIT:
        return dict(_UNAVAILABLE)
    mol = _mol(smiles)
    if mol is None:
        return {"available": True, "error": f"not a valid SMILES: {smiles!r}"}
    try:
        import os
        import sys

        from rdkit.Chem import RDConfig

        path = os.path.join(RDConfig.RDContribDir, "SA_Score")
        if path not in sys.path:
            sys.path.append(path)
        import sascorer
    except Exception as exc:  # pragma: no cover
        return {"available": True, "error": f"SA scorer unavailable: {exc}"}

    score = sascorer.calculateScore(mol)
    return {
        "available": True,
        "score": round(score, 2),
        "scale": "1 = easy, 10 = very hard",
        "reading": (
            "routine synthesis"
            if score < 3
            else "tractable"
            if score < 5
            else "demanding -- consider semi-synthesis from a natural precursor"
            if score < 7
            else "very hard; total synthesis is unlikely to be economic"
        ),
        "evidence": "C",
    }


def similarity(smiles_a: str, smiles_b: str) -> dict:
    """Tanimoto similarity over Morgan fingerprints, 0 to 1.

    Used to tell whether a proposed analogue still resembles its parent
    scaffold. Above ~0.7 is usually the same chemical series; below ~0.4 is a
    different molecule wearing the same name.
    """
    if not HAVE_RDKIT:
        return dict(_UNAVAILABLE)
    a, b = _mol(smiles_a), _mol(smiles_b)
    if a is None or b is None:
        return {"available": True, "error": "one or both SMILES are invalid"}
    from rdkit.Chem import rdFingerprintGenerator
    from rdkit.DataStructs import TanimotoSimilarity

    gen = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
    t = TanimotoSimilarity(gen.GetFingerprint(a), gen.GetFingerprint(b))
    return {
        "available": True,
        "tanimoto": round(t, 3),
        "same_series": t >= 0.7,
        "evidence": "C",
    }


#: logP bands mapped to the extraction method that recovers that band.
#: Replaces the keyword guessing in services.extraction_plan whenever a
#: structure is known. Boundaries follow standard partition practice.
_POLARITY_BANDS = (
    (0.0, "polar", "Water decoction or infusion"),
    (2.0, "moderately polar", "Ethanol-water maceration or percolation"),
    (4.0, "moderately lipophilic", "Ethyl acetate partition after ethanol extraction"),
    (
        float("inf"),
        "lipophilic",
        "Soxhlet, ultrasound- or microwave-assisted extraction",
    ),
)


def polarity_from_logp(logp: float) -> tuple[str, str]:
    """Map a computed logP onto a polarity class and an extraction method.

    Returns:
        (polarity_class, method).

    """
    for ceiling, name, method in _POLARITY_BANDS:
        if logp < ceiling:
            return name, method
    return _POLARITY_BANDS[-1][1], _POLARITY_BANDS[-1][2]
