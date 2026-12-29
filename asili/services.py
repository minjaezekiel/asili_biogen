"""THE LOGIC. The one layer every face calls.

The CLI, web UI, MCP server and local-model agent call these functions and
nothing else. Each takes an open SQLite connection as its first argument,
`con`, which is why no individual docstring repeats that.

See docs/02-architecture.md. If a calculation appears in a request handler or an
MCP tool, it belongs here instead. Governance gates live here too, below every
interface, so no client can route around them (docs/08-governance.md).

Each function carries a POLICY tier from docs/06-agent-mcp.md:
    discover | analyse | design | simulate | govern
"""

from __future__ import annotations

from typing import Any

from . import bench as _bench
from . import chem, evidence, runner, seed, store
from . import dock as _dock
from . import enrichment as _enrichment
from . import genome as _genome
from . import report as _report
from . import screen as _screen
from . import targets as _targets
from .sources import sequences as _sequences

# --- the tool catalogue ------------------------------------------------------
# name -> (function, policy, one-line description for an AI client)
CATALOGUE: dict[str, tuple] = {}


def tool(policy: str, description: str):
    """Register a function in the tool catalogue.

    Decorating a function is the ONLY step needed to expose it to the web API,
    the MCP server and the local-model agent at once -- their schemas are
    generated from the signature by tool_schemas(), so the three faces cannot
    drift apart.

    Args:
        policy: one of discover, analyse, design, simulate, record,
            govern. `record` is the only tier that writes a measured fact
            at tier E1 rather than a prediction, which is why it is not
            folded into discover. See
            docs/06-agent-mcp.md. design-tier tools are the gated ones.
        description: one line, written for an AI client to read when it is
            choosing a tool. The docstring is for developers; this is not.

    Every parameter after `con` must be a plain JSON type (str, int, float,
    bool) with a type hint, or the generated schema will be wrong.

    """

    def deco(fn):
        """Register fn and hand it back unchanged."""
        CATALOGUE[fn.__name__] = (fn, policy, description)
        fn.policy = policy
        fn.description = description
        return fn

    return deco


# --- DISCOVER ----------------------------------------------------------------


@tool("discover", "Search plants, compounds and other entities by name or text.")
def find(con, query: str, kind: str | None = None, limit: int = 20) -> list[dict]:
    """Full-text search across everything the node holds.

    Args:
        query: free text -- a species name, a common name, an ailment.
        kind: narrow to "plant", "compound", etc. None searches all kinds.
        limit: maximum hits.

    """
    return store.search(con, query, kind=kind, limit=limit)


@tool(
    "discover",
    "Everything known about one plant: uses, compounds, harvest "
    "concern, toxicity, consent status and evidence tiers.",
)
def get_plant(con, species: str) -> dict | None:
    """Assemble everything known about one plant.

    Falls back to a search when the exact name misses, so a user typing
    "Moringa" still gets Moringa oleifera. Plant names are a genuine mess --
    most species carry several synonyms -- so never require an exact match
    from a human.

    Returns:
        A dict of the plant's properties plus its traditional uses,
        constituents and evidence tiers, or None if nothing matches. The
        `caveat` key is non-None whenever the record is unverified, and
        callers must display it.

    """
    e = store.get_entity(con, "plant", species)
    if not e:
        # The search box is deliberately forgiving -- it falls back to
        # matching any word so a half-remembered query still shows
        # something. Here that is wrong: "no such plant" would match
        # every plant through the word "plant", and this function would
        # confidently return the first one. So the hit has to be about
        # the name that was asked for, not merely to contain one of its
        # words. "Moringa" still finds Moringa oleifera; a phrase that
        # happens to share a word with the database does not.
        wanted = species.strip().lower()
        for m in store.search(con, species, kind="plant", limit=5):
            if m.get("match") != "all":
                continue  # a single shared word is not a name match
            found = m["ref"].lower()
            if wanted in found or found in wanted:
                e = store.get_entity(con, "plant", m["ref"])
                break
        if not e:
            return None
    uses = [
        dict(r)
        for r in con.execute(
            "SELECT use_text, source_kind, source_ref, community, country,"
            " consent_status, abs_agreement FROM traditional_use"
            " WHERE plant_entity = ?",
            (e["id"],),
        )
    ]
    claims = store.assertions_about(con, e["id"])
    return {
        "species": e["ref"],
        **e["props"],
        "traditional_uses": uses,
        "compounds": [c["object_ref"] for c in claims if c["predicate"] == "contains"],
        "evidence_tiers": sorted({c["evidence"] for c in claims}),
        "caveat": None
        if e["props"].get("verified")
        else "UNVERIFIED: not checked against primary literature. Do not "
        "use for laboratory work or publication.",
    }


@tool("discover", "The six-tier evidence ladder used on every claim.")
def evidence_scale(con=None) -> dict:
    """Return the evidence ladder, for a client that needs to render tiers.

    Takes an unused `con` so that every catalogue entry has one signature
    shape and services.call() can dispatch without special cases.
    """
    return {
        "tiers": evidence.TIERS,
        "note": "C is a prediction, a different kind of claim from E0-E4, "
        "not a lower grade on the same scale.",
    }


@tool("discover", "What this node currently holds.")
def node_stats(con) -> dict:
    """Summarise the node's contents. See store.stats()."""
    return store.stats(con)


# --- ANALYSE -----------------------------------------------------------------


@tool(
    "analyse",
    "Which plants cannot be harvested without harming the species, "
    "and which have a renewable part that should be used instead.",
)
def sustainability(con, species: str | None = None) -> Any:
    """Report which plants cannot be harvested without harming the species.

    Args:
        species: one plant, or None for the whole node.

    Returns:
        For one species, its record or None. For the whole node, a dict
        splitting "avoidable" (a renewable part of the same plant serves the
        same use -- the cheapest fix available) from "needs_supply_route"
        (cultivation, semi-synthesis or bioproduction required before this
        can become a medicine).

    """
    rep = seed.sustainability_report(con)
    if species:
        found = next((r for r in rep if r["species"].lower() == species.lower()), None)
        if not found:
            return {
                "species": species,
                "concern": "none",
                "meaning": "No harvest concern recorded for this plant.",
                **_HARVEST_VOCABULARY,
            }
        # Carry the vocabulary with the record. A bare label like
        # "destructive_bark" invites a reader -- human or model -- to guess
        # what else is renewable, and a live test showed exactly that: a model
        # told a user to harvest roots instead, which this node classifies as
        # destructive. A tool result must carry its own meaning.
        return {
            **found,
            "meaning": _concern_meaning(found["concern"]),
            **_HARVEST_VOCABULARY,
        }
    return {
        "total_flagged": len(rep),
        "avoidable": [r for r in rep if r["concern"] == "avoidable"],
        "needs_supply_route": [r for r in rep if r["concern"] != "avoidable"],
        "note": "avoidable = a renewable part of the same plant serves the same "
        "use. destructive_* = needs cultivation, semi-synthesis or "
        "bioproduction before it can become a medicine.",
    }


#: Shipped with every sustainability answer so no caller has to infer which
#: plant parts regrow. Derived from seed.py so the two cannot disagree.
_HARVEST_VOCABULARY = {
    "renewable_parts": sorted(seed.RENEWABLE_PARTS),
    "destructive_parts": sorted(seed.DESTRUCTIVE_PARTS),
    "warning": "Only the parts listed in renewable_parts regrow. Roots, bark, "
    "corms and whole-plant harvest kill or maim the plant -- never "
    "recommend them as a substitute.",
}


def _concern_meaning(concern: str) -> str:
    """Plain-English meaning of a harvest-concern label."""
    if concern == "none":
        return "This part regrows. Harvesting is sustainable."
    if concern == "avoidable":
        return (
            "A renewable part of THIS SAME plant is already recorded and "
            "serves the same use. Switch to it."
        )
    part = concern.replace("destructive_", "")
    return (
        f"Harvesting the {part} kills or maims the plant, and no "
        f"renewable part is recorded for it. Do NOT substitute another "
        f"destructive part. The supply route must be cultivation, "
        f"semi-synthesis, or bioproduction from the biosynthetic gene "
        f"cluster."
    )


#: Compound-class keywords -> (polarity, the method that extracts it).
#: ponytail: keyword inference, not computed logP. Swap for RDKit Crippen logP
#: when RDKit becomes an optional extra; the interface does not change.
_CLASSES = [
    (
        ("alkaloid", "ine", "amide"),
        "basic/moderately polar",
        "Maceration in acidified ethanol-water, then acid-base partition",
    ),
    (
        ("flavonoid", "flavon", "kolaviron", "rhamnetin", "stilbene"),
        "moderately polar",
        "Ethanol-water maceration or percolation",
    ),
    (
        ("saponin", "oside", "glucomoringin", "hypoxoside"),
        "polar",
        "Water decoction or infusion",
    ),
    (
        (
            "terpene",
            "olide",
            "limonoid",
            "khayanolide",
            "artemisinin",
            "gingerol",
            "paradol",
            "sitosterol",
            "docosanol",
            "polygodial",
            "warburganal",
        ),
        "lipophilic",
        "Soxhlet, ultrasound- or microwave-assisted extraction",
    ),
    (
        ("quinone", "anthraquinone", "alizarin", "lucidin", "damnacanthal"),
        "moderately lipophilic",
        "Ethyl acetate partition after ethanol extraction",
    ),
]


def _compound_smiles(con, name: str) -> str:
    """Return the stored SMILES for a compound, or "" if the node has none.

    Most seed records carry no structure yet. Fabricating SMILES from memory
    would silently produce wrong logP, which is worse than no logP at all, so
    the fallback is an honest guess from the name instead. Contributing
    verified structures is the most useful addition to the dataset.
    """
    e = store.get_entity(con, "compound", name)
    return (e or {}).get("props", {}).get("smiles", "") or ""


def _extraction_steps(con, compounds: list[str]) -> list[dict]:
    """Group constituents by polarity and choose a method for each group.

    Prefers logP computed from a stored structure; falls back to inferring a
    compound class from its name. Which one was used is recorded in every
    step's `source`, so a reader can tell a measurement from a guess.
    """
    groups: dict[str, dict] = {}
    for name in compounds:
        polarity = method = source = None

        smiles = _compound_smiles(con, name)
        if smiles and chem.available():
            d = chem.descriptors(smiles)
            if "logp" in d:
                polarity, method = chem.polarity_from_logp(d["logp"])
                source = f"computed logP {d['logp']}"

        if method is None:
            low = name.lower()
            for keys, klass, how in _CLASSES:
                if any(k in low for k in keys):
                    polarity, method, source = klass, how, "inferred from name"
                    break

        if method is None:
            continue
        step = groups.setdefault(
            method,
            {"method": method, "polarity": polarity, "targets": [], "source": source},
        )
        step["targets"].append(name)
    return list(groups.values())


def _alkaloid_enrichment(con, compounds: list[str]) -> dict | None:
    """Propose an acid-base partition when a protonatable nitrogen is present.

    The highest-yield single operation in alkaloid work -- 10-50x enrichment
    in one step -- so it goes first when it applies. Requires a structure;
    returns None without one rather than guessing from a name ending in -ine.
    """
    if not chem.available():
        return None
    strong, weak = [], []
    for name in compounds:
        smiles = _compound_smiles(con, name)
        if not smiles:
            continue
        kind = chem.descriptors(smiles).get("basic_nitrogen_type")
        if kind == "aliphatic_amine":
            strong.append(name)
        elif kind == "aromatic_only":
            weak.append(name)
    if not strong and not weak:
        return None
    kind = "aliphatic_amine" if strong else "aromatic_only"
    return {
        "method": "Acid-base partition after acidified alcohol",
        "polarity": "basic (protonatable)",
        "targets": strong + weak,
        "source": f"computed: basic nitrogen ({kind})",
        "caveat": chem.PARTITION_ADVICE[kind],
    }


#: Traditional preparation -> what it would actually have pulled out.
_TRADITIONAL = {
    "decoction": "polar compounds: sugars, tannins, saponins, alkaloid salts",
    "infusion": "polar compounds, gently -- heat-labile actives survive",
    "maceration": "free alkaloids and flavonoids, if alcohol was used",
    "chewing stick": "slow aqueous extraction performed in the mouth",
    "oil": "lipophilic actives only",
    "powder": "nothing is extracted -- the whole matrix is consumed",
    "poultice": "topical, direct contact, no solvent selection",
    "vegetable": "dietary, cooked -- water-soluble and heat-stable only",
    "extract": "depends entirely on the solvent used",
    "chewed": "saliva-mediated, aqueous",
}


@tool(
    "analyse",
    "Propose a laboratory extraction protocol that reproduces a "
    "traditional preparation and then improves on it.",
)
def extraction_plan(con, species: str) -> dict | None:
    """Propose a laboratory extraction that reproduces a traditional method.

    Works by inferring each constituent's polarity class from its name, then
    picking the method that pulls that class. Where the traditional
    preparation is water but an active is lipophilic, it raises
    `mismatch_warning` -- the Artemisia lesson, where artemisinin is non-polar
    so traditional teas are sub-therapeutic.

    Returns:
        A plan at evidence tier C, or None if the plant is unknown. Read the
        `note` and `mandatory_before_any_hit_is_ranked` keys: the gates there
        are not optional.

    """
    p = get_plant(con, species)
    if not p:
        return None
    steps = _extraction_steps(con, p.get("compounds", []))
    enrichment = _alkaloid_enrichment(con, p.get("compounds", []))
    if enrichment:
        steps.insert(0, enrichment)
    traditional = [
        {"preparation": prep, "would_extract": _TRADITIONAL.get(prep, "unknown")}
        for prep in p.get("preparation", [])
    ]
    mismatch = None
    if any(s["polarity"] == "lipophilic" for s in steps) and any(
        t["preparation"] in ("decoction", "infusion") for t in traditional
    ):
        mismatch = (
            "The traditional water preparation does NOT efficiently "
            "extract the lipophilic active. This is the Artemisia "
            "lesson: artemisinin is non-polar, so teas are "
            "sub-therapeutic. Traditional preparation and effective "
            "dose are not the same thing."
        )
    return {
        "species": p["species"],
        "part": p.get("part"),
        "traditional_preparations": traditional,
        "proposed_steps": steps
        or [
            {
                "targets": [],
                "polarity": "unknown",
                "method": "No constituent classes recognised. Start with the "
                "liquid-liquid partition cascade (hexane -> DCM -> ethyl "
                "acetate -> butanol -> water) and locate activity by "
                "bioassay-guided fractionation.",
            }
        ],
        "polarity_source": (
            "computed logP (RDKit)"
            if chem.available()
            else "inferred from compound names -- install RDKit for real "
            'values: pip install "asili[chem]"'
        ),
        "fractionation": "hexane -> DCM -> ethyl acetate -> butanol -> water, "
        "assaying each band",
        "mismatch_warning": mismatch,
        "harvest_concern": p.get("harvest_concern"),
        "mandatory_before_any_hit_is_ranked": [
            "cytotoxicity counter-screen (selectivity index, not raw potency)",
            "detergent control for colloidal aggregation",
            "LC-MS purity -- a 70%-pure natural product's activity may belong "
            "to the other 30%",
            "contaminant panel: heavy metals, pesticides, aflatoxins, microbes",
        ],
        "evidence": "C",
        "note": "A proposed protocol, not a validated one. Dereplicate first "
        "(LC-MS/MS + GNPS against ANPDB/LOTUS/COCONUT) so you do not "
        "re-isolate a known compound.",
    }


#: Drugs whose levels are commonly moved by CYP/transporter interference.
#: Deliberately small and explicit rather than a model: see the note below.
_CODRUGS = {
    "efavirenz": ("CYP3A4", "antiretroviral"),
    "nevirapine": ("CYP3A4", "antiretroviral"),
    "dolutegravir": ("UGT1A1", "antiretroviral"),
    "lopinavir": ("CYP3A4", "antiretroviral"),
    "ritonavir": ("CYP3A4", "antiretroviral"),
    "rifampicin": ("CYP3A4", "anti-tuberculosis"),
    "isoniazid": ("CYP2E1", "anti-tuberculosis"),
    "warfarin": ("CYP2C9", "anticoagulant"),
    "cyclophosphamide": ("CYP2B6", "chemotherapy"),
    "tamoxifen": ("CYP2D6", "chemotherapy"),
    "artemether": ("CYP3A4", "antimalarial"),
}


def _shared_pathways(plant_risks: list[str], drug_enzyme: str | None) -> list[str]:
    """Which of a plant's documented risks touch the drug's clearance route.

    Two ways a risk counts as shared:

    1. The names overlap, e.g. the plant inhibits "CYP3A4" and the drug is
       cleared by "CYP3A4".
    2. The plant affects P-glycoprotein and the drug is a CYP3A4 substrate.
       These two are co-expressed in gut and liver and share many substrates,
       so a P-gp effect commonly moves a CYP3A4 drug's exposure.

    Args:
        plant_risks: documented risks, upper-cased, e.g. ["CYP3A4", "P-GLYCOPROTEIN"].
        drug_enzyme: the drug's clearance route, or None if unknown.

    Returns:
        The subset of plant_risks that overlap. Empty does NOT mean safe --
        it means nothing is recorded. The caller must say so.

    """
    if not drug_enzyme:
        return []
    enzyme = drug_enzyme.upper()
    shared = []
    for risk in plant_risks:
        names_overlap = enzyme in risk or risk in enzyme
        pgp_with_3a4 = "P-GLYCOPROTEIN" in risk and enzyme.startswith("CYP3A4")
        if names_overlap or pgp_with_3a4:
            shared.append(risk)
    return shared


@tool(
    "analyse",
    "Screen a plant for likely interaction with a co-administered "
    "medicine (antiretrovirals, anti-TB, chemotherapy, "
    "anticoagulants).",
)
def interaction_check(con, species: str, drug: str) -> dict:
    """Flag a possible interaction between a plant and a co-administered drug.

    This matters in Africa specifically: concurrent use of herbal preparations
    with antiretrovirals and anti-TB therapy is widespread, and a CYP3A4 or
    P-glycoprotein effect can push drug levels into failure or toxicity.

    Read `ceiling` before using the output. This is a documented-interaction
    lookup and a shared-pathway flag -- NOT a prediction model, and never a
    clinical clearance. An empty result means nothing is recorded, which is
    not the same as safe.
    """
    p = get_plant(con, species)
    drug_l = drug.strip().lower()
    co = _CODRUGS.get(drug_l)
    risks = [r.upper() for r in (p or {}).get("interaction_risk", [])]
    shared = _shared_pathways(risks, co[0] if co else None)
    return {
        "species": (p or {}).get("species", species),
        "drug": drug,
        "drug_class": co[1] if co else "unknown to this node",
        "drug_cleared_by": co[0] if co else None,
        "plant_documented_risks": risks
        or ["none recorded -- which means UNKNOWN, not safe"],
        "shared_pathway": shared,
        "flag": ("REVIEW REQUIRED: documented overlap on " + ", ".join(shared))
        if shared
        else (
            "No documented overlap in this node. Absence of a record is "
            "not evidence of safety."
        ),
        "evidence": "C",
        "ceiling": "This is a documented-interaction LOOKUP and a shared-pathway "
        "flag. It is not a prediction model. Quantitative CYP "
        "inhibition/induction prediction is W8's next stage and is "
        "not implemented. Never present this output as a clinical "
        "clearance.",
    }


# --- COMPOUNDS: any molecule, not only plant constituents --------------------


@tool(
    "discover",
    "Register a compound of any origin -- natural, synthetic, "
    "semi-synthetic or an approved medicine -- so it can be "
    "screened, dosed and formulated like any other.",
)
def add_compound(
    con,
    name: str,
    mw: float = 0.0,
    smiles: str = "",
    origin: str = "synthetic",
    note: str = "",
) -> dict:
    """Register any molecule so the node can work with it.

    This is what makes the platform more than a plant database: a synthetic
    lead, a semi-synthetic derivative or an approved medicine goes in here and
    every downstream tool treats it identically to a plant constituent.

    Args:
        mw: molecular weight. Zero is allowed so a compound can be registered
            before it is characterised, but assay_plan() will refuse to dose
            it until this is set.
        origin: natural, semi-synthetic, synthetic, or approved.

    """
    run_id = store.add_run(con, "manual.add_compound", params={"name": name})
    cid = store.add_entity(
        con,
        "compound",
        name,
        {"mw": mw, "smiles": smiles, "origin": origin, "note": note, "verified": False},
    )
    store.finish_run(con, run_id)
    con.commit()
    return {
        "id": cid,
        "name": name,
        "mw": mw,
        "origin": origin,
        "evidence": "C" if not mw else "E0",
        "note": "Registered. Molecular weight is required before dosing.",
    }


#: Medicinal-chemistry moves, keyed by the defect they fix. Each is a standard,
#: well-precedented transformation -- deliberately boring.
_MEDCHEM = {
    "solubility": [
        (
            "Add a basic amine (morpholine, piperazine, N-methylpiperazine)",
            "Forms a salt; often 10-100x aqueous solubility. The single most "
            "common fix.",
        ),
        (
            "Introduce a hydroxyl or carboxylic acid",
            "Raises polarity; watch that it does not kill membrane permeability.",
        ),
        (
            "Disrupt crystal packing: add a methyl, break planarity",
            "High-melting flat molecules are insoluble for packing reasons, not "
            "polarity reasons.",
        ),
    ],
    "metabolism": [
        (
            "Block the metabolic soft spot with fluorine",
            "Blocks CYP oxidation at that position without much steric change.",
        ),
        (
            "Replace a labile ester with an amide or oxadiazole",
            "Esters are cleaved by plasma esterases within minutes.",
        ),
        (
            "Deuterate the site of oxidation",
            "Kinetic isotope effect; modest but sometimes decisive.",
        ),
    ],
    "toxicity": [
        (
            "Remove the toxicophore: nitroaromatic, Michael acceptor, quinone, "
            "aniline, furan",
            "These are structural alerts; removal is the first "
            "move, not an optimisation.",
        ),
        (
            "Reduce lipophilicity (lower logP)",
            "High logP correlates with promiscuity and with hERG.",
        ),
        (
            "Add a basic nitrogen away from the hERG pharmacophore, or remove it",
            "hERG binding is driven by a basic amine plus lipophilicity.",
        ),
    ],
    "potency": [
        (
            "Rigidify: lock the bioactive conformation into a ring",
            "Pays the entropic cost once rather than on every binding event.",
        ),
        (
            "Grow into an adjacent pocket from the docked pose",
            "Structure-guided; needs a trustworthy pose, not just a score.",
        ),
        (
            "Bioisosteric replacement of a key group",
            "Keeps the interaction, changes the properties around it.",
        ),
    ],
    "stability": [
        (
            "Salt or co-crystal selection",
            "Often fixes hygroscopicity and "
            "thermal stability without touching the structure.",
        ),
        (
            "Remove hydrolytically labile groups",
            "Critical for 30 C / 75% RH "
            "storage, which is the real condition, not 25 C.",
        ),
    ],
}


@tool(
    "design",
    "Propose derivatives of a compound that keep its scaffold but "
    "fix a named defect: solubility, metabolism, toxicity, "
    "potency or stability.",
)
def derivatise(con, compound: str, problem: str = "solubility") -> dict:
    """Suggest scaffold-preserving changes that fix a named defect.

    The scaffold is kept deliberately. For a natural product, evolution
    already optimised the core for binding -- the work is fixing solubility,
    metabolism and toxicity around it, not redesigning it.

    Args:
        problem: solubility, metabolism, toxicity, potency or stability. The
            returned `valid_problems` lists them.

    Returns:
        Standard medicinal-chemistry moves at tier C. Read `ceiling`: these
        are suggestions for a chemist to apply by hand, NOT generated
        structures. Generative design needs RDKit and REINVENT4, not yet
        wired in.

    """
    key = problem.strip().lower()
    moves = _MEDCHEM.get(key)
    e = store.get_entity(con, "compound", compound)
    return {
        "compound": compound,
        "known_to_node": bool(e),
        "origin": (e or {}).get("props", {}).get("origin", "unknown"),
        "problem": key,
        "valid_problems": sorted(_MEDCHEM),
        "proposed_moves": [{"change": c, "why": w} for c, w in (moves or [])],
        "keep": "Preserve the scaffold. For a natural product, evolution "
        "already optimised the core for binding -- change what is "
        "around it, not the core itself.",
        "then": [
            "Check synthetic accessibility (retrosynthesis) before "
            "committing: an unmakeable analogue is not a design.",
            "Semi-synthesis from the natural precursor is usually faster "
            "and cheaper than total synthesis -- the artemisinin to "
            "artesunate route.",
            "Re-screen; do not assume the change preserved activity.",
        ],
        "evidence": "C",
        "ceiling": "RULE-BASED SUGGESTIONS, not generated structures. No "
        "chemistry engine is running here: these are standard "
        "medicinal-chemistry moves a chemist must apply by hand. "
        "Generative design (REINVENT4) and retrosynthesis "
        "(AiZynthFinder) are specified in docs/05-workflows.md and "
        "not yet implemented.",
    }


@tool(
    "analyse",
    "Compute a molecule's properties from its structure: weight, logP, "
    "drug-likeness, PAINS alerts and synthetic difficulty. Needs the optional "
    "chemistry extra.",
)
def compound_properties(con, smiles: str) -> dict:
    """Return everything structure-derived about one molecule, in one call.

    Combines descriptors, the PAINS screen and synthetic accessibility,
    because a caller asking about a structure almost always wants all three,
    and three round trips waste a model's context.

    Returns `available: False` with an install hint when RDKit is absent. The
    node still runs; it simply cannot answer this.
    """
    if not chem.available():
        return {
            "available": False,
            "reason": 'structure analysis needs: pip install "asili[chem]"',
            "smiles": smiles,
        }
    out = {
        "smiles": smiles,
        "descriptors": chem.descriptors(smiles),
        "pains": chem.pains(smiles),
        "synthesis": chem.synthetic_accessibility(smiles),
        "evidence": "C",
    }
    d = out["descriptors"]
    if "logp" in d:
        polarity, method = chem.polarity_from_logp(d["logp"])
        out["extraction"] = {"polarity": polarity, "method": method}
        out["partition"] = chem.PARTITION_ADVICE[d["basic_nitrogen_type"]]
    return out


@tool(
    "analyse",
    "Compare two molecules: does a proposed analogue still belong to the same "
    "chemical series as its parent?",
)
def compare_compounds(con, smiles_a: str, smiles_b: str) -> dict:
    """Report Tanimoto similarity, to check an analogue kept its scaffold.

    docs/05-workflows.md requires analogue generation to be
    scaffold-preserving: evolution optimised a natural product's core for
    binding, so the work is fixing what surrounds it. This checks that
    requirement instead of assuming it.
    """
    return chem.similarity(smiles_a, smiles_b)


@tool(
    "discover",
    "Fetch a protein structure by UniProt accession (AlphaFold) or PDB id, "
    "and cache it on this node.",
)
def get_structure(con, accession: str) -> dict:
    """Fetch and cache a receptor structure.

    Always looks in AlphaFold DB before anyone considers folding anything:
    200 million structures are already predicted, and folding one that
    exists is the commonest way to waste a GPU-week.

    Predicted models carry mean_plddt. Report it with any score derived from
    the structure -- below 70 the pocket geometry may not be real, and a
    docking score computed in a bad pocket looks exactly like a good one.
    """
    from .sources import structures

    return structures.fetch(con, accession)


@tool(
    "simulate",
    "Dock a molecule into a protein structure and return ranked poses. Needs "
    "a container runtime or native AutoDock Vina.",
)
def dock_compound(con, accession: str, smiles: str, exhaustiveness: int = 8) -> dict:
    """Dock one ligand into a cached or freshly fetched receptor.

    A DOCKING SCORE IS NOT AN AFFINITY. It ranks; it does not prove. See
    docs/01-scope.md hard truth #1: scores correlate weakly with measured
    binding, so this output triages a library and never concludes anything.
    Every result is evidence tier C.

    Returns `ran: False` with instructions when no docking engine is present,
    rather than failing: the node is designed to be useful without one.
    """
    struct = structure_text(con, accession)
    if "error" in struct:
        return struct
    out = _dock.dock(struct["pdb"], smiles, exhaustiveness=exhaustiveness)
    out["receptor"] = accession
    out["receptor_confidence"] = struct.get("mean_plddt")
    if struct.get("kind") == "predicted":
        out["receptor_caveat"] = struct.get("confidence_note")
    return out


@tool(
    "simulate",
    "Dock a whole library against one structure and return the COMPLETE "
    "ranking, every candidate with its score. Long-running. Needs a container "
    "runtime or native AutoDock Vina.",
)
def screen_library(
    con,
    accession: str,
    smiles: list[str],
    names: list[str] = None,
    exhaustiveness: int = 8,
) -> dict:
    """Screen many molecules against one receptor and keep every result.

    The tool behind the platform's central claim: a scientist sees all the
    candidates with an estimate on each, and chooses. It returns a result
    for every molecule including the failures, in rank order, and never a
    shortlist -- truncating the list would remove the scientist's ability
    to disagree with the ranking (docs/01-scope.md).

    The receptor is converted once for the whole library, so this is far
    cheaper than calling dock_compound in a loop.

    Every score is evidence tier C and `rank` is a position in this run,
    not a probability of activity. Before trusting the order, measure it
    with measure_enrichment on a set with known actives.

    Args:
        accession: a PDB id or UniProt accession for the receptor.
        smiles: the molecules to dock.
        names: optional labels, same order and length as smiles. Without
            them results are labelled by position.
        exhaustiveness: Vina's search effort per ligand.

    """
    struct = structure_text(con, accession)
    if "error" in struct:
        return struct
    if not smiles:
        return {"ran": False, "reason": "no molecules given"}
    if names and len(names) != len(smiles):
        return {
            "ran": False,
            "reason": f"{len(names)} names for {len(smiles)} molecules; "
            f"they must correspond one to one",
        }

    ligands = list(zip(names, smiles, strict=True)) if names else list(smiles)
    out = _screen.screen(struct["pdb"], ligands, exhaustiveness=exhaustiveness)
    out["receptor"] = accession
    out["receptor_confidence"] = struct.get("mean_plddt")
    if struct.get("kind") == "predicted":
        out["receptor_caveat"] = struct.get("confidence_note")
    return out


@tool(
    "record",
    "Write a printable report (HTML with vector charts) and store it. "
    "Returns a file path and a URL; open it and use Print to save a PDF. "
    "This is how an AI delivers a finished, exportable document.",
)
def write_report(
    con,
    title: str,
    question: str,
    sections: list[dict],
    author: str = "",
    db_path: str = "",
) -> dict:
    """Compose a report from sections an AI has written, and store it.

    The export path for an agent-driven campaign. A model calls the
    analysis tools, decides what the findings are, then calls this with its
    own prose and whichever figures it wants. The result is a
    self-contained HTML file -- no network, no fonts to fetch, charts as
    inline SVG -- stored by content hash like every other artefact, so the
    same report always has the same address and can be cited.

    PDF comes from the browser's own print-to-PDF, which every machine
    already has. Shipping WeasyPrint or wkhtmltopdf would mean Cairo and
    Pango on Windows, and that breaks the promise that this installs
    anywhere; see the note at the top of asili/report.py.

    Each entry in `sections` is a dict:

        {"heading": "...", "body": "a paragraph of prose"}
        {"heading": "...", "table": {"headers": [...], "rows": [[...]]}}
        {"heading": "...", "note": "...", "kind": "warn" | "stop"}
        {"figure": "dose_response", "fit": {...},
         "concentrations": [...], "responses": [...], "caption": "..."}
        {"figure": "ranking", "results": [...], "highlight": [...]}
        {"figure": "roc", "scores": [...], "labels": [...]}
        {"figure": "plate", "wells": {...}}

    Unknown keys are reported rather than ignored, because a section an
    agent meant to include and that silently vanished is worse than an
    error.

    Args:
        title: the report's title.
        question: what the report set out to answer, printed at the top.
        sections: the content, in order.
        author: who or what produced it.
        db_path: where the node lives, for locating the blob directory.

    Returns:
        The stored path, the sha256 that addresses it, a URL to open on a
        running node, and `unknown_sections` naming anything skipped.

    """
    from . import charts as _charts

    blocks, unknown = [], []
    for i, spec in enumerate(sections or [], start=1):
        if not isinstance(spec, dict):
            unknown.append(f"section {i} is not an object")
            continue
        heading = spec.get("heading", "")
        kind = spec.get("figure")
        if kind == "dose_response":
            svg = _charts.dose_response(
                spec.get("fit", {}),
                spec.get("concentrations", []),
                spec.get("responses", []),
                title=heading or "Dose-response",
            )
            blocks.append(_report.figure(svg, spec.get("caption", "")))
        elif kind == "ranking":
            svg = _charts.ranking(
                spec.get("results", []),
                highlight=spec.get("highlight", ()),
                title=heading or "Ranking",
            )
            blocks.append(_report.figure(svg, spec.get("caption", "")))
        elif kind == "roc":
            svg = _charts.roc(
                spec.get("scores", []),
                spec.get("labels", []),
                title=heading or "ROC curve",
            )
            blocks.append(_report.figure(svg, spec.get("caption", "")))
        elif kind == "plate":
            svg = _charts.plate_heatmap(
                spec.get("wells", {}), title=heading or "Plate readings"
            )
            blocks.append(_report.figure(svg, spec.get("caption", "")))
        elif kind:
            unknown.append(f"section {i}: unknown figure type {kind!r}")
        elif spec.get("table"):
            spec_table = spec["table"]
            blocks.append(
                _report.section(
                    heading,
                    _report.table(
                        [_report.escape(h) for h in spec_table.get("headers", [])],
                        [
                            [_report.escape(c) for c in row]
                            for row in spec_table.get("rows", [])
                        ],
                    ),
                )
            )
        elif spec.get("note"):
            blocks.append(_report.note(spec["note"], spec.get("kind", "")))
        elif spec.get("body"):
            paragraphs = "".join(
                f"<p>{_report.escape(p)}</p>"
                for p in str(spec["body"]).split("\n\n")
                if p.strip()
            )
            blocks.append(
                _report.section(heading, paragraphs) if heading else paragraphs
            )
        else:
            unknown.append(f"section {i}: nothing to render (no body, table or figure)")

    html_text = _report.render(
        title=title,
        question=question,
        blocks=blocks,
        author=author or "Asili Biogen agent",
    )

    run_id = store.add_run(con, "report.write", params={"title": title})
    sha = store.put_blob(
        con,
        html_text.encode("utf-8"),
        media_type="text/html",
        db_path=db_path or None,
    )
    path = store.blob_path(con, sha)

    # Registered as an entity so the UI can list past reports without
    # anyone having to remember a 64-character hash. The hash stays the
    # address; this is the index.
    store.add_entity(
        con,
        "report",
        sha,
        {
            "title": title,
            "question": question,
            "author": author or "Asili Biogen agent",
            "sections": len(blocks),
            "bytes": len(html_text.encode("utf-8")),
        },
    )
    store.finish_run(con, run_id)

    out = {
        "written": True,
        "title": title,
        "sha256": sha,
        "path": str(path) if path else None,
        "bytes": len(html_text.encode("utf-8")),
        "sections_rendered": len(blocks),
        "open_with": (
            "Open the path in any browser, then Print and choose Save as PDF. "
            "The file is self-contained: no network, no external fonts, and "
            "charts are vector SVG so they stay sharp at any size."
        ),
        "url_on_a_running_node": f"/report/blob/{sha}",
    }
    if unknown:
        out["unknown_sections"] = unknown
        out["warning"] = (
            f"{len(unknown)} section(s) could not be rendered and were left "
            f"out. They are listed so nothing vanishes silently."
        )
    return out


@tool(
    "analyse",
    "Gate a plate-reader CSV on QC (Z-prime, control overlap, solvent "
    "activity, edge effect) and fit dose-response curves. Rejects bad "
    "plates; it does not salvage them.",
)
def ingest_plate(
    con,
    csv_text: str,
    positive_controls: list[str],
    negative_controls: list[str],
    solvent_controls: list[str] = None,
) -> dict:
    """Parse and QC one plate, the only door a measurement enters through.

    The QC gate rejects; it does not negotiate. A plate that fails Z' is
    repeated, not reported with a caveat, because a bad plate that reaches
    the model teaches the wrong thing and the error is invisible from then
    on (docs/10-bench-loop.md section 3).

    Controls belong on every plate, never on a separate control plate, and
    this refuses to grade a plate that does not carry them.

    Args:
        csv_text: the plate reader's own CSV export. Grid or one-row-per-
            well; instrument preamble is skipped.
        positive_controls: wells expected to show full signal.
        negative_controls: wells expected to show none.
        solvent_controls: DMSO-only wells. Supply them -- solvent activity
            is the failure most often mistaken for a hit.

    """
    plate = _bench.parse_plate(csv_text)
    if plate.get("error"):
        return {"passed": False, "error": plate["error"]}
    if not plate["wells"]:
        return {"passed": False, "error": "no wells could be read from this file"}

    verdict = _bench.qc(
        plate["wells"], positive_controls, negative_controls, solvent_controls
    )
    verdict["layout"] = plate["layout"]
    verdict["unreadable_cells"] = plate.get("skipped", [])
    # The readings themselves come back too. Without them a caller holds
    # a verdict about data it cannot see: the web UI cannot draw the
    # plate, a model cannot reason about which wells look wrong, and
    # nobody can check the QC call. The whole point of the gate is that
    # its evidence is visible.
    verdict["wells"] = plate["wells"]
    return verdict


@tool(
    "analyse",
    "Fit a dose-response curve and report IC50 with its Hill slope, fit "
    "quality, and a refusal to extrapolate past the tested range.",
)
def fit_curve(
    con, concentrations: list[float], responses: list[float], unit: str = "uM"
) -> dict:
    """Fit a four-parameter logistic to one dose-response series.

    Refuses to report an IC50 the data do not support. The commonest way to
    publish a wrong IC50 is to fit a curve to points that never reached 50%
    inhibition and quote the extrapolated number; this returns a bound
    instead and says to widen the range.

    The Hill slope is reported because it is a diagnostic in its own right:
    far from 1.0 usually means something other than one-to-one binding,
    often aggregation.

    Args:
        concentrations: dose of each point, in `unit`, all greater than zero.
        responses: measured signal, same order.
        unit: concentration unit, carried into the result so an IC50 is
            never quoted without it.

    """
    try:
        return _bench.fit_dose_response(concentrations, responses, unit)
    except ValueError as exc:
        return {"ok": False, "reason": str(exc)}


@tool(
    "record",
    "Record a bench measurement as an E1 assertion, linked to the "
    "computational run that proposed the compound. Negative results count.",
)
def record_result(
    con,
    compound: str,
    target: str,
    value: float = None,
    predicate: str = "ic50",
    unit: str = "uM",
    plate_id: str = "",
    proposed_by_run: int = None,
) -> dict:
    """Write one measurement into the node at evidence tier E1.

    The hinge of the platform: everything else produces tier C guesses, and
    this is where a measured fact arrives. Pass `proposed_by_run` whenever
    it is known -- without that link the result is still valid but cannot
    feed calibration, and calibration is the entire point of the loop.

    A `value` of None records a negative result with its bound, which is
    stored with the same weight as a hit. 0 of 40 active is a real finding
    and trains a model better than a hit does.

    Args:
        compound: the compound's name. Registered automatically if unknown.
        target: the organism or protein assayed against.
        value: the measured number, or None for an inactive result.
        predicate: ic50, mic, or selectivity_index.
        unit: the concentration unit of `value`.
        plate_id: which plate this came from, for traceability.
        proposed_by_run: run id of the screen or docking job that put this
            compound on the bench.

    """
    measurement = {"ok": True, predicate: value}
    if value is None:
        measurement[f"{predicate}_bound"] = "inactive at the tested range"
    return _bench.ingest_result(
        con,
        compound,
        target,
        measurement,
        predicate=predicate,
        unit=unit,
        plate_id=plate_id,
        proposed_by_run=proposed_by_run,
    )


@tool(
    "analyse",
    "This node's own confirmed-hit rate, computed from its own bench "
    "results. More useful than any docking score, and honest about n.",
)
def node_hit_rate(con, workflow: str = "") -> dict:
    """Report what fraction of assayed compounds returned a measurable value.

    docs/10-bench-loop.md: "W2 against Gram-negative targets using ANPDB
    returns a confirmed hit in 3% of compounds assayed" is a far more
    useful number than any docking score. This is that number, for this
    node, or an honest statement that there is not enough data for one.
    """
    return _bench.hit_rate(con, workflow)


@tool(
    "analyse",
    "Measure whether a ranking beat chance: ROC-AUC, enrichment factors and "
    "a decoy-bias check. The number that makes a screen believable.",
)
def measure_enrichment(
    con,
    scores: list[float],
    labels: list[int],
    properties: list[float] = None,
) -> dict:
    """Report whether a ranking would have found known actives faster than chance.

    docs/07-roadmap.md Phase 3: a screening pipeline whose enrichment you
    have never measured is a random number generator with a progress bar.
    This is how that gets measured.

    Always runs the decoy-bias check when a property is supplied, because a
    benchmark whose decoys are separable by molecular weight alone can
    produce a beautiful ROC-AUC while the model has learned nothing about
    binding. Report that number beside the headline one.

    Args:
        scores: one score per compound, lower is better, as docking returns.
        labels: 1 for a known active, 0 for a known inactive or decoy.
        properties: optional single physicochemical property per compound
            (molecular weight, logP) for the decoy-bias check.

    """
    try:
        return _enrichment.report(scores, labels, properties=properties)
    except ValueError as exc:
        # A mismatched label vector is a caller error, not a node
        # limitation, so say which rather than returning a bare failure.
        return {
            "error": str(exc),
            "hint": "scores and labels must correspond one to one",
        }


@tool(
    "analyse",
    "Choose a docking box for a structure, and report whether a bound ligand "
    "defined it or the search is blind.",
)
def binding_site(con, accession: str, resname: str = "") -> dict:
    """Report where to dock, and how much to trust it.

    A box defined by a bound ligand is trustworthy -- the crystallographer
    has shown you the site. A blind box over the whole protein works and is
    far less accurate, and says so.
    """
    struct = structure_text(con, accession)
    if "error" in struct:
        return struct
    site = _dock.binding_site(struct["pdb"], resname or None)
    site["ligands_present"] = _dock.ligands_in(struct["pdb"])[:5]
    site["evidence"] = "C"
    return site


def structure_text(con, accession: str) -> dict:
    """Fetch a structure and return its PDB text with its metadata.

    Shared by every structure-consuming tool so none of them re-implements
    the fetch-then-read-blob dance.
    """
    from .sources import structures

    meta = structures.fetch(con, accession)
    if "error" in meta:
        return meta
    data = store.get_blob(con, meta["sha256"])
    if data is None:
        return {
            "error": f"structure {accession} is recorded but its file is "
            f"missing from this node's blob store"
        }
    return {**meta, "pdb": data.decode()}


@tool(
    "discover",
    "Report which heavy scientific tools this node can actually run.",
)
def node_capability(con) -> dict:
    """What this machine can do, so a caller need not discover it by failing.

    An agent should check this before promising a user a docking run.
    """
    return {
        "chemistry": chem.available(),
        "docking": runner.capability(),
        "note": "Everything else works regardless. Missing capabilities "
        "degrade features; they never break the node.",
    }


# --- DOSING: the arithmetic that gates every bench experiment ----------------


@tool(
    "analyse",
    "Plan a dose-response or MIC assay: serial dilutions, stock "
    "solution, DMSO limit, and how much compound you actually "
    "need to weigh out.",
)
def assay_plan(
    con,
    compound: str,
    mw: float = 0.0,
    top_ug_ml: float = 128.0,
    dilutions: int = 11,
    replicates: int = 3,
    well_volume_ul: float = 100.0,
    stock_mm: float = 10.0,
    dmso_limit_pct: float = 1.0,
) -> dict:
    """Plan a broth-microdilution MIC assay, and refuse plans that cannot work.

    Arithmetic that looks trivial and quietly ruins plates. The conversion is
    `uM = ug/mL * 1000 / MW`, and the series halves at each step.

    The reason this function exists is `BLOCKER`. Solvent fraction at the top
    well is `top_uM / stock_uM`; above about 1% the DMSO alone inhibits
    bacterial growth, so the plate measures the solvent rather than the
    compound and looks like a broad-spectrum hit. When that would happen, the
    result carries a BLOCKER key naming the minimum stock concentration or the
    maximum top concentration that would work. This fires more often than
    people expect.

    Args:
        mw: molecular weight. Taken from the node if the compound is
            registered; required either way.
        top_ug_ml: highest concentration tested, halved `dilutions` times.
        stock_mm: concentration of the DMSO stock you will prepare.
        dmso_limit_pct: tolerance of the organism. Lower it to ~0.1 for
            mammalian cells.

    Returns:
        The dilution series in both units, the stock to prepare, the controls,
        and `compound_needed_mg` -- how much to weigh out, which is how a team
        learns before fieldwork that the plate needs more material than the
        extraction will yield.

    """
    e = store.get_entity(con, "compound", compound)
    if not mw and e:
        mw = float(e["props"].get("mw") or 0)
        # A stored structure is enough; nobody needs to have weighed it.
        if not mw and chem.available():
            mw = chem.descriptors(e["props"].get("smiles", "")).get("mw") or 0
    if not mw:
        return {
            "error": f"molecular weight unknown for {compound!r}. "
            f"Pass mw=..., or register it with add_compound.",
            "compound": compound,
        }

    # ug/mL  <->  uM :  uM = ug/mL * 1000 / MW
    series = []
    c = top_ug_ml
    for i in range(dilutions):
        series.append(
            {"step": i + 1, "ug_per_ml": round(c, 4), "uM": round(c * 1000.0 / mw, 4)}
        )
        c /= 2.0

    top_uM = top_ug_ml * 1000.0 / mw
    stock_uM = stock_mm * 1000.0
    # Volume of DMSO stock in each top-concentration well, as a fraction.
    dmso_pct = 100.0 * top_uM / stock_uM if stock_uM else float("inf")

    wells = (dilutions + 2) * replicates  # + growth and sterility controls
    total_ul = wells * well_volume_ul
    # Mass actually consumed: integral of the halving series over the plate.
    mass_ug = sum(s["ug_per_ml"] * well_volume_ul / 1000.0 for s in series) * replicates
    stock_ul_needed = (top_uM / stock_uM) * well_volume_ul * replicates * 2

    out = {
        "compound": compound,
        "mw": mw,
        "series": series,
        "top": {"ug_per_ml": top_ug_ml, "uM": round(top_uM, 3)},
        "stock": {
            "mM": stock_mm,
            "solvent": "DMSO",
            "mg_in_1ml": round(stock_mm * mw / 1000.0, 3),
            "ul_needed_for_this_plate": round(stock_ul_needed, 1),
        },
        "dmso_pct_at_top": round(dmso_pct, 3),
        "plate": {
            "format": "96-well",
            "well_volume_ul": well_volume_ul,
            "wells_used": wells,
            "total_volume_ul": total_ul,
            "replicates": replicates,
        },
        "compound_needed_mg": round(mass_ug / 1000.0, 4),
        "controls_required": [
            "growth control: inoculum, no compound",
            "sterility control: broth only",
            "reference antibiotic on the same plate",
            f"solvent control: DMSO at {round(dmso_pct, 2)}%, no compound",
            "detergent control (0.01% Triton) to catch colloidal aggregation",
        ],
        "method": "Broth microdilution, CLSI/EUCAST. Prepare compound at 2x in "
        "50 uL, add 50 uL of 2x inoculum.",
        "evidence": "C",
    }
    if dmso_pct > dmso_limit_pct:
        out["BLOCKER"] = (
            f"DMSO would be {dmso_pct:.2f}% at the top concentration, above "
            f"the {dmso_limit_pct}% limit -- the solvent alone will inhibit "
            f"growth and the result will be meaningless. Fix by raising the "
            f"stock to >= {top_uM / (dmso_limit_pct / 100.0) / 1000.0:.1f} mM, "
            f"or lowering the top concentration to "
            f"<= {stock_uM * dmso_limit_pct / 100.0 * mw / 1000.0:.1f} ug/mL."
        )
    return out


@tool(
    "analyse",
    "Scale from a bench quantity to a production batch: material "
    "needed, yield, and whether the cost per course is reachable.",
)
def production_estimate(
    con,
    compound: str,
    dose_mg_per_day: float = 500.0,
    days_per_course: float = 7.0,
    courses: int = 100000,
    yield_pct: float = 2.0,
    steps: int = 3,
    target_price_usd: float = 1.0,
) -> dict:
    """Scale a dose to a production campaign and test it against a price.

    Its value is finding order-of-magnitude blockers in a second rather than
    in year three. A programme that needs hundreds of tonnes of bark should
    discover that before the fieldwork, not after.

    Set `target_price_usd` first and treat it as a design constraint on the
    molecule: step count, catalyst cost and starting-material availability
    are chosen against it, not discovered afterwards.

    Returns:
        Tonnage, starting material and implied API cost per kg, at tier C.
        Read `ceiling`: this is arithmetic, not a process model -- no solvent
        volumes, no equipment, no GMP overhead.

    """
    api_per_course_g = dose_mg_per_day * days_per_course / 1000.0
    api_total_kg = api_per_course_g * courses / 1000.0
    # Overall yield compounds across steps if a multi-step route is used.
    overall = (yield_pct / 100.0) ** 1 if steps <= 1 else (yield_pct / 100.0)
    starting_kg = api_total_kg / overall if overall else float("inf")
    return {
        "compound": compound,
        "per_course": {
            "api_g": round(api_per_course_g, 3),
            "dose_mg_per_day": dose_mg_per_day,
            "days": days_per_course,
        },
        "campaign": {"courses": courses, "api_total_kg": round(api_total_kg, 2)},
        "route": {
            "steps": steps,
            "overall_yield_pct": yield_pct,
            "starting_material_kg": round(starting_kg, 1),
        },
        "plant_material_warning": (
            "If the starting material is harvested plant biomass, multiply "
            "again by the extraction yield -- typically 0.01-1% dry weight. "
            "This is where natural-product programmes discover they need "
            "tonnes of a threatened species, usually too late. Check "
            "sustainability() and prefer semi-synthesis or bioproduction."
        ),
        "cost_target": {
            "usd_per_course": target_price_usd,
            "implied_api_cost_usd_per_kg": round(
                target_price_usd / api_per_course_g * 1000.0, 2
            )
            if api_per_course_g
            else None,
            "note": "Set the access price first and treat it as a design "
            "constraint on the molecule: step count, catalyst cost and "
            "starting-material availability are chosen against it.",
        },
        "evidence": "C",
        "ceiling": "Arithmetic, not a process model. No solvent volumes, no "
        "equipment costing, no GMP overhead, no regulatory cost. "
        "Use it to find order-of-magnitude blockers early, not to "
        "budget a plant.",
    }


# --- schemas, shared by every AI face ---------------------------------------

#: Python annotation -> JSON Schema type. Keyed by *name*, not by the type
#: object, because this module uses `from __future__ import annotations`:
#: every annotation arrives as the string "int", not the class int. Keying
#: by the class silently matched nothing and typed all 19 tools' parameters
#: as "string", so an MCP client was told to send a string where a list or
#: an integer was required. inspect.signature(eval_str=True) resolves them
#: properly; this map is the fallback for when it cannot.
_JSON_TYPES = {
    "str": "string",
    "int": "integer",
    "float": "number",
    "bool": "boolean",
    "list": "array",
    "dict": "object",
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    list: "array",
    dict: "object",
}


def call(con, name: str, args: dict | None = None):
    """The single dispatch point. Every face -- web, MCP, agent -- goes here.

    Nothing a tool does escapes as a traceback. The callers are a browser,
    a language model and a scientist at a terminal, and none of the three
    is helped by a stack trace: a model cannot act on one, and a user reads
    it as the software having broken. Every failure therefore comes back as
    a sentence saying what went wrong and what to do instead.

    Two kinds of problem are separated, because they need different
    answers:

    * **The call itself is wrong** -- unknown tool, unknown argument,
      missing argument. These raise ValueError naming what *is* accepted,
      so a model can correct itself on the next turn instead of guessing.
      Every face catches it and shows the sentence.
    * **The tool ran and failed** -- a network timeout, an unreadable
      file, a bug. These return a dict with `error`, which is the
      degrade-never-fail rule in docs/00-principles.md: a node that cannot
      do one thing stays useful for everything else.

    Args:
        con: an open connection.
        name: the tool to run.
        args: its arguments.

    Returns:
        Whatever the tool returns, or a dict with `error` and `tool` when
        the tool itself failed.

    """
    import inspect

    if name not in CATALOGUE:
        raise ValueError(f"unknown tool {name!r}; have: {', '.join(sorted(CATALOGUE))}")
    fn, _policy, _desc = CATALOGUE[name]
    args = args or {}

    # Check the arguments before calling, so a model gets "that argument
    # does not exist, here are the ones that do" rather than a TypeError
    # it cannot parse. Models misname arguments constantly; this turns a
    # dead end into a correctable mistake.
    accepted = [p for p in inspect.signature(fn).parameters if p != "con"]
    unknown = [k for k in args if k not in accepted]
    if unknown:
        raise ValueError(
            f"{name} has no argument {', '.join(repr(u) for u in unknown)}; "
            f"it accepts: {', '.join(accepted) or 'none'}"
        )

    try:
        return fn(con, **args)
    except TypeError as exc:
        # Almost always a missing required argument. Distinguish it from a
        # TypeError raised inside the tool, which is a real bug.
        if "required" in str(exc) or "argument" in str(exc):
            raise ValueError(
                f"{name}: {exc}. It accepts: {', '.join(accepted)}"
            ) from exc
        return _tool_failed(name, exc)
    except (ValueError, KeyError) as exc:
        # A tool raising ValueError is reporting bad data, not a bad call.
        return _tool_failed(name, exc)
    except Exception as exc:  # noqa: BLE001 -- the boundary; nothing escapes
        return _tool_failed(name, exc)


def _tool_failed(name: str, exc: Exception) -> dict:
    """Turn an exception from a tool into a result a caller can act on.

    Keeps the exception type, because "TimeoutError" tells a reader to try
    again and "FileNotFoundError" tells them to check a path, while a bare
    message tells them nothing. Does not keep the traceback: it would be
    the longest thing in a model's context window and the least useful.
    """
    return {
        "error": f"{type(exc).__name__}: {exc}",
        "tool": name,
        "ran": False,
        "hint": (
            "The node is still working; only this tool failed. If this "
            "looks like a bug rather than bad input, it is worth an issue "
            "at https://github.com/minjaezekiel/asili_biogen/issues"
        ),
    }


@tool(
    "discover",
    "Read a DNA, RNA or protein sequence: what it is, how long, base "
    "composition and GC content. Accepts FASTA or raw sequence.",
)
def read_sequence(con, sequence: str) -> dict:
    """Describe a sequence a user has pasted or uploaded.

    The first thing anyone does with a sequence is look at it, and until
    now this node had no way to. Deliberately forgiving about input:
    sequence arrives wrapped, numbered and mixed-case out of papers and
    flat files, and refusing that would make the tool useless to the
    person it is for.

    Args:
        con: an open connection (unused; kept for the uniform signature).
        sequence: FASTA or raw sequence.

    Returns:
        A record per FASTA entry with its kind, length, composition and
        GC content, plus the first 240 residues so a caller can show
        something without holding a whole chromosome in a browser.

    """
    text = sequence or ""
    records = (
        _genome.read_fasta(text)
        if ">" in text
        else [{"id": "", "description": "", "sequence": _genome.clean(text)}]
    )
    if not any(r["sequence"] for r in records):
        return {"read": False, "reason": "no sequence found in that text"}
    out = []
    for r in records:
        comp = _genome.composition(r["sequence"])
        out.append(
            {
                "id": r["id"],
                "description": r["description"],
                **comp,
                "preview": r["sequence"][:240],
                "truncated_preview": len(r["sequence"]) > 240,
            }
        )
    return {"read": True, "n_records": len(out), "records": out}


@tool(
    "analyse",
    "Find open reading frames in all six frames of a DNA or RNA sequence "
    "and translate them. An ORF is a candidate gene, not a gene.",
)
def find_orfs(con, sequence: str, min_aa: int = 100) -> dict:
    """Find candidate coding regions in a nucleotide sequence.

    The honest framing is in the result, not only in this docstring: a
    long ORF is somewhere to look. Calling genes properly needs a trained
    model, ribosome-binding sites and homology, none of which this node
    has. Saying that beside the numbers is the same discipline as
    labelling a docking score `C`.

    Args:
        con: an open connection (unused).
        sequence: FASTA or raw DNA/RNA.
        min_aa: shortest ORF to report, in amino acids.

    Returns:
        ORFs longest first, with forward-strand coordinates, and a
        `ceiling` naming what this method cannot tell you.

    """
    recs = (
        _genome.read_fasta(sequence)
        if ">" in (sequence or "")
        else [{"id": "", "sequence": _genome.clean(sequence or "")}]
    )
    seq = recs[0]["sequence"] if recs else ""
    kind = _genome.kind_of(seq)
    if kind not in ("dna", "rna"):
        return {
            "ran": False,
            "reason": f"this looks like {kind}, and ORF finding needs "
            f"nucleotide sequence",
        }
    found = _genome.orfs(seq, min_aa=max(1, int(min_aa)))
    return {
        "ran": True,
        "sequence_length": len(seq),
        "min_aa": min_aa,
        "n_orfs": len(found),
        "orfs": found,
        "evidence": "C",
        "ceiling": (
            "An ORF is a start codon with an in-frame stop and nothing "
            "between them. That is a hypothesis about a gene. Real gene "
            "calling uses a trained model (Prodigal, GeneMark), "
            "ribosome-binding sites and homology to known proteins, none "
            "of which this node has. Treat a long ORF as somewhere to "
            "look, and expect false positives in GC-rich sequence."
        ),
    }


@tool(
    "analyse",
    "Translate a nucleotide sequence to protein, or report codon usage, "
    "so a gene can be expressed and its product docked.",
)
def translate_sequence(con, sequence: str, codon_usage: bool = False) -> dict:
    """Turn a coding sequence into the protein this platform can dock.

    This is the join between the sequence half of the platform and the
    structural half: a translated ORF is a protein sequence, and a
    protein sequence is what AlphaFold DB is keyed on.

    Args:
        con: an open connection (unused).
        sequence: FASTA or raw DNA/RNA.
        codon_usage: also report codon frequencies, which is how a rare-codon
            problem is spotted before anyone orders a construct.

    Returns:
        The protein, its length, and optionally codon usage.

    """
    recs = (
        _genome.read_fasta(sequence)
        if ">" in (sequence or "")
        else [{"id": "", "sequence": _genome.clean(sequence or "")}]
    )
    seq = recs[0]["sequence"] if recs else ""
    kind = _genome.kind_of(seq)
    if kind not in ("dna", "rna"):
        return {"ran": False, "reason": f"this looks like {kind}, not nucleotide"}
    protein = _genome.translate(seq)
    out = {
        "ran": True,
        "nucleotide_length": len(seq),
        "protein": protein,
        "protein_length": len(protein.rstrip("*")),
        "has_internal_stop": "*" in protein.rstrip("*"),
        "note": (
            "An internal stop means this is not a single coding sequence "
            "in this frame -- check the frame, or the strand."
        )
        if "*" in protein.rstrip("*")
        else "",
    }
    if codon_usage:
        out["codon_usage"] = _genome.codon_usage(seq)
    return out


@tool(
    "discover",
    "Download an organism's reference proteome from UniProt and cache it. "
    "Accepts a proteome id, an organism name, or a disease name.",
)
def fetch_proteome(con, organism: str, fmt: str = "tsv", limit: int = 0) -> dict:
    """Mirror a proteome onto this node.

    The first step of target nomination, and the step that makes the rest
    work offline: once a proteome is here it is addressed by content hash
    and never fetched again.

    Args:
        con: an open connection.
        organism: "typhoid", "M. tuberculosis", "UP000001584" -- all work.
        fmt: "tsv" for annotation, "fasta" for sequence.
        limit: stop after this many entries, 0 for all.

    Returns:
        What was fetched, how many entries, and the content hash.

    """
    return _sequences.fetch_proteome(con, organism, fmt=fmt, limit=limit)


@tool(
    "analyse",
    "Rank EVERY protein in a pathogen's proteome as a drug target, with "
    "each component of the score shown. Never returns a shortlist.",
)
def nominate_targets(
    con,
    organism: str,
    check_human_homology: bool = True,
    essential_genes: list[str] = None,
    top: int = 0,
) -> dict:
    """Proteome in, every protein ranked as a target, nothing filtered out.

    The missing join in this platform: downstream of here, docking and
    screening already work on any organism; upstream, genome.py can read
    sequence. This is the question in between.

    Human homology is the component worth having. It is a real MMseqs2
    search against the human reference proteome, not an annotation
    lookup, and a close human homologue is the most reliable early
    predictor that a drug will be toxic. It needs a container runtime and
    a 12 MB download; without one, homology is reported as **unknown**
    rather than assumed absent, because assuming absent is the dangerous
    direction to be wrong in.

    Args:
        con: an open connection.
        organism: proteome id, organism name, or disease name.
        check_human_homology: run the MMseqs2 search.
        essential_genes: accessions or gene names your own experiments
            found essential. This is the strongest component in the
            score and the only other one that is real data.
        top: return only this many rows. 0, the default, returns every
            protein -- which is the point. Use it only when a client
            genuinely cannot hold the whole proteome, and note that the
            summary still describes all of them.

    Returns:
        Every protein, ranked, with components, flags, and a ceiling.

    """
    tsv = _sequences.fetch_proteome(con, organism, fmt="tsv")
    if not tsv.get("fetched"):
        return tsv
    rows = _sequences.read_annotation(store.get_blob(con, tsv["sha256"]).decode())
    if not rows:
        return {"ran": False, "reason": "the proteome came back empty"}

    homology = None
    homology_note = None
    if check_human_homology:
        pf = _sequences.fetch_proteome(con, organism, fmt="fasta")
        # Reviewed only: 20,000 canonical human proteins instead of the
        # 263,000 entries the unfiltered proteome returns, which are
        # mostly isoforms and predictions. Thirteen times smaller and a
        # better comparison set.
        hf = _sequences.fetch_proteome(con, "human", fmt="fasta", reviewed=True)
        if pf.get("fetched") and hf.get("fetched"):
            found = _targets.human_homology(
                store.get_blob(con, pf["sha256"]).decode(),
                store.get_blob(con, hf["sha256"]).decode(),
            )
            if found.get("available"):
                homology = found["best"]
            else:
                homology_note = found.get("reason") or found.get("hint")
        else:
            homology_note = "could not fetch the sequences the search needs"

    out = _targets.nominate(
        rows, homology=homology, essential=set(essential_genes or [])
    )
    out["organism"] = tsv.get("organism")
    out["proteome"] = tsv.get("proteome")
    if homology_note:
        out["human_homology_unavailable"] = homology_note
    if top:
        out["targets"] = out["targets"][: int(top)]
        out["truncated_to"] = int(top)
        out["truncation_warning"] = (
            f"You asked for {top} of {out['n_proteins']} proteins. The rest "
            f"were not filtered on quality -- they are simply not in this "
            f"response. Call again with top=0 for all of them."
        )
    return out


def tool_schemas() -> list[dict]:
    """JSON-Schema for each tool, derived from its signature.

    One generator for the MCP server and the local-model agent, so the two can
    never drift apart.
    """
    import inspect
    import typing

    out = []
    for name, (fn, policy, desc) in sorted(CATALOGUE.items()):
        props, required = {}, []
        # eval_str resolves the lazy string annotations this module's
        # `from __future__ import annotations` creates. It can raise on an
        # annotation that does not resolve, so fall back to the unresolved
        # signature and let the name-keyed map handle it.
        try:
            sig = inspect.signature(fn, eval_str=True)
        except Exception:
            sig = inspect.signature(fn)
        for pname, p in sig.parameters.items():
            if pname == "con":
                continue
            ann = p.annotation
            if ann is inspect.Parameter.empty:
                jtype = "string"
            elif typing.get_origin(ann) is list:
                jtype = "array"
            else:
                jtype = _JSON_TYPES.get(ann, "string")
            props[pname] = {"type": jtype}
            # A bare "array" tells a client nothing about what goes in it,
            # so read the element type off list[str] / list[int] when the
            # annotation carries one.
            if typing.get_origin(ann) is list:
                args = typing.get_args(ann)
                item = _JSON_TYPES.get(args[0], "string") if args else "string"
                props[pname] = {"type": "array", "items": {"type": item}}
            if p.default is inspect.Parameter.empty:
                required.append(pname)
        out.append(
            {
                "name": name,
                "description": f"[{policy}] {desc}",
                "inputSchema": {
                    "type": "object",
                    "properties": props,
                    "required": required,
                },
            }
        )
    return out
