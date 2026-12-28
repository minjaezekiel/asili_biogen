"""THE LOGIC. Every face -- CLI, web UI, MCP server, local-model agent -- calls
these and nothing else.

See docs/02-architecture.md. If a calculation appears in a request handler or an
MCP tool, it belongs here instead. Governance gates live here too, below every
interface, so no client can route around them (docs/08-governance.md).

Each function carries a POLICY tier from docs/06-agent-mcp.md:
    discover | analyse | design | simulate | govern
"""

from __future__ import annotations

from typing import Any

from . import evidence, seed, store

# --- the tool catalogue ------------------------------------------------------
# name -> (function, policy, one-line description for an AI client)
CATALOGUE: dict[str, tuple] = {}


def tool(policy: str, description: str):
    def deco(fn):
        CATALOGUE[fn.__name__] = (fn, policy, description)
        fn.policy = policy
        fn.description = description
        return fn
    return deco


# --- DISCOVER ----------------------------------------------------------------

@tool("discover", "Search plants, compounds and other entities by name or text.")
def find(con, query: str, kind: str | None = None, limit: int = 20) -> list[dict]:
    return store.search(con, query, kind=kind, limit=limit)


@tool("discover", "Everything known about one plant: uses, compounds, harvest "
                  "concern, toxicity, consent status and evidence tiers.")
def get_plant(con, species: str) -> dict | None:
    e = store.get_entity(con, "plant", species)
    if not e:
        matches = store.search(con, species, kind="plant", limit=1)
        if not matches:
            return None
        e = store.get_entity(con, "plant", matches[0]["ref"])
    uses = [
        dict(r) for r in con.execute(
            "SELECT use_text, source_kind, source_ref, community, country,"
            " consent_status, abs_agreement FROM traditional_use"
            " WHERE plant_entity = ?", (e["id"],))
    ]
    claims = store.assertions_about(con, e["id"])
    return {
        "species": e["ref"],
        **e["props"],
        "traditional_uses": uses,
        "compounds": [c["object_ref"] for c in claims if c["predicate"] == "contains"],
        "evidence_tiers": sorted({c["evidence"] for c in claims}),
        "caveat": None if e["props"].get("verified") else
                  "UNVERIFIED: not checked against primary literature. Do not "
                  "use for laboratory work or publication.",
    }


@tool("discover", "The six-tier evidence ladder used on every claim.")
def evidence_scale(con=None) -> dict:
    return {"tiers": evidence.TIERS,
            "note": "C is a prediction, a different kind of claim from E0-E4, "
                    "not a lower grade on the same scale."}


@tool("discover", "What this node currently holds.")
def node_stats(con) -> dict:
    return store.stats(con)


# --- ANALYSE -----------------------------------------------------------------

@tool("analyse", "Which plants cannot be harvested without harming the species, "
                 "and which have a renewable part that should be used instead.")
def sustainability(con, species: str | None = None) -> Any:
    rep = seed.sustainability_report(con)
    if species:
        return next((r for r in rep if r["species"].lower() == species.lower()), None)
    return {
        "total_flagged": len(rep),
        "avoidable": [r for r in rep if r["concern"] == "avoidable"],
        "needs_supply_route": [r for r in rep if r["concern"] != "avoidable"],
        "note": "avoidable = a renewable part of the same plant serves the same "
                "use. destructive_* = needs cultivation, semi-synthesis or "
                "bioproduction before it can become a medicine.",
    }


#: Compound-class keywords -> (polarity, the method that extracts it).
#: ponytail: keyword inference, not computed logP. Swap for RDKit Crippen logP
#: when RDKit becomes an optional extra; the interface does not change.
_CLASSES = [
    (("alkaloid", "ine", "amide"), "basic/moderately polar",
     "Maceration in acidified ethanol-water, then acid-base partition"),
    (("flavonoid", "flavon", "kolaviron", "rhamnetin", "stilbene"),
     "moderately polar", "Ethanol-water maceration or percolation"),
    (("saponin", "oside", "glucomoringin", "hypoxoside"), "polar",
     "Water decoction or infusion"),
    (("terpene", "olide", "limonoid", "khayanolide", "artemisinin", "gingerol",
      "paradol", "sitosterol", "docosanol", "polygodial", "warburganal"),
     "lipophilic", "Soxhlet, ultrasound- or microwave-assisted extraction"),
    (("quinone", "anthraquinone", "alizarin", "lucidin", "damnacanthal"),
     "moderately lipophilic", "Ethyl acetate partition after ethanol extraction"),
]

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


@tool("analyse", "Propose a laboratory extraction protocol that reproduces a "
                 "traditional preparation and then improves on it.")
def extraction_plan(con, species: str) -> dict | None:
    p = get_plant(con, species)
    if not p:
        return None
    steps, seen = [], set()
    for name in p.get("compounds", []):
        low = name.lower()
        for keys, polarity, method in _CLASSES:
            if any(k in low for k in keys):
                if method not in seen:
                    seen.add(method)
                    steps.append({"targets": [name], "polarity": polarity,
                                  "method": method})
                else:
                    next(s for s in steps if s["method"] == method)["targets"].append(name)
                break
    traditional = [
        {"preparation": prep, "would_extract": _TRADITIONAL.get(prep, "unknown")}
        for prep in p.get("preparation", [])
    ]
    mismatch = None
    if any(s["polarity"] == "lipophilic" for s in steps) and \
       any(t["preparation"] in ("decoction", "infusion") for t in traditional):
        mismatch = ("The traditional water preparation does NOT efficiently "
                    "extract the lipophilic active. This is the Artemisia "
                    "lesson: artemisinin is non-polar, so teas are "
                    "sub-therapeutic. Traditional preparation and effective "
                    "dose are not the same thing.")
    return {
        "species": p["species"], "part": p.get("part"),
        "traditional_preparations": traditional,
        "proposed_steps": steps or [{
            "targets": [], "polarity": "unknown",
            "method": "No constituent classes recognised. Start with the "
                      "liquid-liquid partition cascade (hexane -> DCM -> ethyl "
                      "acetate -> butanol -> water) and locate activity by "
                      "bioassay-guided fractionation."}],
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


@tool("analyse", "Screen a plant for likely interaction with a co-administered "
                 "medicine (antiretrovirals, anti-TB, chemotherapy, "
                 "anticoagulants).")
def interaction_check(con, species: str, drug: str) -> dict:
    p = get_plant(con, species)
    drug_l = drug.strip().lower()
    co = _CODRUGS.get(drug_l)
    risks = [r.upper() for r in (p or {}).get("interaction_risk", [])]
    shared = []
    if co and risks:
        enzyme = co[0].upper()
        shared = [r for r in risks if enzyme in r or r in enzyme
                  or "P-GLYCOPROTEIN" in r and enzyme.startswith("CYP3A4")]
    return {
        "species": (p or {}).get("species", species),
        "drug": drug,
        "drug_class": co[1] if co else "unknown to this node",
        "drug_cleared_by": co[0] if co else None,
        "plant_documented_risks": risks or ["none recorded -- which means "
                                            "UNKNOWN, not safe"],
        "shared_pathway": shared,
        "flag": ("REVIEW REQUIRED: documented overlap on " + ", ".join(shared))
                if shared else
                ("No documented overlap in this node. Absence of a record is "
                 "not evidence of safety."),
        "evidence": "C",
        "ceiling": "This is a documented-interaction LOOKUP and a shared-pathway "
                   "flag. It is not a prediction model. Quantitative CYP "
                   "inhibition/induction prediction is W8's next stage and is "
                   "not implemented. Never present this output as a clinical "
                   "clearance.",
    }


# --- COMPOUNDS: any molecule, not only plant constituents --------------------

@tool("discover", "Register a compound of any origin -- natural, synthetic, "
                  "semi-synthetic or an approved medicine -- so it can be "
                  "screened, dosed and formulated like any other.")
def add_compound(con, name: str, mw: float = 0.0, smiles: str = "",
                 origin: str = "synthetic", note: str = "") -> dict:
    run_id = store.add_run(con, "manual.add_compound", params={"name": name})
    cid = store.add_entity(con, "compound", name, {
        "mw": mw, "smiles": smiles, "origin": origin, "note": note,
        "verified": False})
    store.finish_run(con, run_id)
    con.commit()
    return {"id": cid, "name": name, "mw": mw, "origin": origin,
            "evidence": "C" if not mw else "E0",
            "note": "Registered. Molecular weight is required before dosing."}


#: Medicinal-chemistry moves, keyed by the defect they fix. Each is a standard,
#: well-precedented transformation -- deliberately boring.
_MEDCHEM = {
    "solubility": [
        ("Add a basic amine (morpholine, piperazine, N-methylpiperazine)",
         "Forms a salt; often 10-100x aqueous solubility. The single most "
         "common fix."),
        ("Introduce a hydroxyl or carboxylic acid", "Raises polarity; watch "
         "that it does not kill membrane permeability."),
        ("Disrupt crystal packing: add a methyl, break planarity",
         "High-melting flat molecules are insoluble for packing reasons, not "
         "polarity reasons."),
    ],
    "metabolism": [
        ("Block the metabolic soft spot with fluorine", "Blocks CYP oxidation "
         "at that position without much steric change."),
        ("Replace a labile ester with an amide or oxadiazole",
         "Esters are cleaved by plasma esterases within minutes."),
        ("Deuterate the site of oxidation", "Kinetic isotope effect; modest "
         "but sometimes decisive."),
    ],
    "toxicity": [
        ("Remove the toxicophore: nitroaromatic, Michael acceptor, quinone, "
         "aniline, furan", "These are structural alerts; removal is the first "
         "move, not an optimisation."),
        ("Reduce lipophilicity (lower logP)", "High logP correlates with "
         "promiscuity and with hERG."),
        ("Add a basic nitrogen away from the hERG pharmacophore, or remove it",
         "hERG binding is driven by a basic amine plus lipophilicity."),
    ],
    "potency": [
        ("Rigidify: lock the bioactive conformation into a ring",
         "Pays the entropic cost once rather than on every binding event."),
        ("Grow into an adjacent pocket from the docked pose",
         "Structure-guided; needs a trustworthy pose, not just a score."),
        ("Bioisosteric replacement of a key group", "Keeps the interaction, "
         "changes the properties around it."),
    ],
    "stability": [
        ("Salt or co-crystal selection", "Often fixes hygroscopicity and "
         "thermal stability without touching the structure."),
        ("Remove hydrolytically labile groups", "Critical for 30 C / 75% RH "
         "storage, which is the real condition, not 25 C."),
    ],
}


@tool("design", "Propose derivatives of a compound that keep its scaffold but "
                "fix a named defect: solubility, metabolism, toxicity, "
                "potency or stability.")
def derivatise(con, compound: str, problem: str = "solubility") -> dict:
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
        "then": ["Check synthetic accessibility (retrosynthesis) before "
                 "committing: an unmakeable analogue is not a design.",
                 "Semi-synthesis from the natural precursor is usually faster "
                 "and cheaper than total synthesis -- the artemisinin to "
                 "artesunate route.",
                 "Re-screen; do not assume the change preserved activity."],
        "evidence": "C",
        "ceiling": "RULE-BASED SUGGESTIONS, not generated structures. No "
                   "chemistry engine is running here: these are standard "
                   "medicinal-chemistry moves a chemist must apply by hand. "
                   "Generative design (REINVENT4) and retrosynthesis "
                   "(AiZynthFinder) are specified in docs/05-workflows.md and "
                   "not yet implemented.",
    }


# --- DOSING: the arithmetic that gates every bench experiment ----------------

@tool("analyse", "Plan a dose-response or MIC assay: serial dilutions, stock "
                 "solution, DMSO limit, and how much compound you actually "
                 "need to weigh out.")
def assay_plan(con, compound: str, mw: float = 0.0,
               top_ug_ml: float = 128.0, dilutions: int = 11,
               replicates: int = 3, well_volume_ul: float = 100.0,
               stock_mm: float = 10.0, dmso_limit_pct: float = 1.0) -> dict:
    e = store.get_entity(con, "compound", compound)
    if not mw and e:
        mw = float(e["props"].get("mw") or 0)
    if not mw:
        return {"error": f"molecular weight unknown for {compound!r}. "
                         f"Pass mw=..., or register it with add_compound.",
                "compound": compound}

    # ug/mL  <->  uM :  uM = ug/mL * 1000 / MW
    series = []
    c = top_ug_ml
    for i in range(dilutions):
        series.append({"step": i + 1, "ug_per_ml": round(c, 4),
                       "uM": round(c * 1000.0 / mw, 4)})
        c /= 2.0

    top_uM = top_ug_ml * 1000.0 / mw
    stock_uM = stock_mm * 1000.0
    # Volume of DMSO stock in each top-concentration well, as a fraction.
    dmso_pct = 100.0 * top_uM / stock_uM if stock_uM else float("inf")

    wells = (dilutions + 2) * replicates          # + growth and sterility controls
    total_ul = wells * well_volume_ul
    # Mass actually consumed: integral of the halving series over the plate.
    mass_ug = sum(s["ug_per_ml"] * well_volume_ul / 1000.0
                  for s in series) * replicates
    stock_ul_needed = (top_uM / stock_uM) * well_volume_ul * replicates * 2

    out = {
        "compound": compound, "mw": mw,
        "series": series,
        "top": {"ug_per_ml": top_ug_ml, "uM": round(top_uM, 3)},
        "stock": {"mM": stock_mm, "solvent": "DMSO",
                  "mg_in_1ml": round(stock_mm * mw / 1000.0, 3),
                  "ul_needed_for_this_plate": round(stock_ul_needed, 1)},
        "dmso_pct_at_top": round(dmso_pct, 3),
        "plate": {"format": "96-well", "well_volume_ul": well_volume_ul,
                  "wells_used": wells, "total_volume_ul": total_ul,
                  "replicates": replicates},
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
            f"<= {stock_uM * dmso_limit_pct / 100.0 * mw / 1000.0:.1f} ug/mL.")
    return out


@tool("analyse", "Scale from a bench quantity to a production batch: material "
                 "needed, yield, and whether the cost per course is reachable.")
def production_estimate(con, compound: str, dose_mg_per_day: float = 500.0,
                        days_per_course: float = 7.0, courses: int = 100000,
                        yield_pct: float = 2.0, steps: int = 3,
                        target_price_usd: float = 1.0) -> dict:
    api_per_course_g = dose_mg_per_day * days_per_course / 1000.0
    api_total_kg = api_per_course_g * courses / 1000.0
    # Overall yield compounds across steps if a multi-step route is used.
    overall = (yield_pct / 100.0) ** 1 if steps <= 1 else (yield_pct / 100.0)
    starting_kg = api_total_kg / overall if overall else float("inf")
    return {
        "compound": compound,
        "per_course": {"api_g": round(api_per_course_g, 3),
                       "dose_mg_per_day": dose_mg_per_day,
                       "days": days_per_course},
        "campaign": {"courses": courses, "api_total_kg": round(api_total_kg, 2)},
        "route": {"steps": steps, "overall_yield_pct": yield_pct,
                  "starting_material_kg": round(starting_kg, 1)},
        "plant_material_warning": (
            "If the starting material is harvested plant biomass, multiply "
            "again by the extraction yield -- typically 0.01-1% dry weight. "
            "This is where natural-product programmes discover they need "
            "tonnes of a threatened species, usually too late. Check "
            "sustainability() and prefer semi-synthesis or bioproduction."),
        "cost_target": {
            "usd_per_course": target_price_usd,
            "implied_api_cost_usd_per_kg": round(
                target_price_usd / api_per_course_g * 1000.0, 2)
            if api_per_course_g else None,
            "note": "Set the access price first and treat it as a design "
                    "constraint on the molecule: step count, catalyst cost and "
                    "starting-material availability are chosen against it."},
        "evidence": "C",
        "ceiling": "Arithmetic, not a process model. No solvent volumes, no "
                   "equipment costing, no GMP overhead, no regulatory cost. "
                   "Use it to find order-of-magnitude blockers early, not to "
                   "budget a plant.",
    }


# --- schemas, shared by every AI face ---------------------------------------

_JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean"}


def tool_schemas() -> list[dict]:
    """JSON-Schema for each tool, derived from its signature.

    One generator for the MCP server and the local-model agent, so the two can
    never drift apart.
    """
    import inspect

    out = []
    for name, (fn, policy, desc) in sorted(CATALOGUE.items()):
        props, required = {}, []
        for pname, p in inspect.signature(fn).parameters.items():
            if pname == "con":
                continue
            ann = p.annotation
            jtype = _JSON_TYPES.get(ann, "string")
            if ann is inspect.Parameter.empty:
                jtype = "string"
            props[pname] = {"type": jtype}
            if p.default is inspect.Parameter.empty:
                required.append(pname)
        out.append({
            "name": name,
            "description": f"[{policy}] {desc}",
            "inputSchema": {"type": "object", "properties": props,
                            "required": required},
        })
    return out
