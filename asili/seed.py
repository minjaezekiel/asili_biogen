"""Load the reviewed ethnobotany seed records into a node.

Every record arrives with verified=false. See data/seed/plants.yaml.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from . import store

#: Parts whose harvest kills or maims the plant. The rule from
#: docs/05-workflows.md: never bark or roots where leaves or seeds suffice.
DESTRUCTIVE_PARTS = {"bark", "stem_bark", "roots", "root", "corm", "tuber", "whole"}

#: Parts that regrow.
RENEWABLE_PARTS = {"leaves", "leaf", "seeds", "seed", "fruit", "flower", "aerial"}


def seed_file() -> Path:
    """Works from a source checkout and from an installed wheel."""
    here = Path(__file__).parent
    for candidate in (
        here / "_seed" / "plants.yaml",
        here.parent / "data" / "seed" / "plants.yaml",
    ):
        if candidate.exists():
            return candidate
    raise FileNotFoundError("plants.yaml not found")


def load_records(path: Path | None = None) -> list[dict]:
    """Parse the seed YAML and return its records, unmodified.

    No validation happens here on purpose: ingest() is where records are
    interpreted, so a reviewer can read the raw file and the loader side by
    side without one hiding the other.
    """
    doc = yaml.safe_load((path or seed_file()).read_text())
    return doc["records"]


def harvest_concern(record: dict) -> str:
    """Derive, never trust. A record's own claim is not evidence about itself."""
    parts = _as_list(record.get("part"))
    destructive = [p for p in parts if p in DESTRUCTIVE_PARTS]
    if not destructive:
        return "none"
    if any(p in RENEWABLE_PARTS for p in parts):
        return "avoidable"  # a renewable part exists -- prefer it
    return f"destructive_{destructive[0]}"


def ingest(con, path: Path | None = None) -> dict:
    """Load seed records. Returns a summary."""
    records = load_records(path)
    run_id = store.add_run(
        con, "seed.plants", params={"source": str(path or seed_file())}
    )
    counts = {"plants": 0, "compounds": 0, "uses": 0, "assertions": 0}

    for rec in records:
        species = rec["species"]
        derived = harvest_concern(rec)
        claimed = rec.get("harvest_concern")

        plant_id = store.add_entity(
            con,
            "plant",
            species,
            {
                "common": _as_list(rec.get("common")),
                "part": _as_list(rec.get("part")),
                "preparation": _as_list(rec.get("preparation")),
                "harvest_concern": derived,
                "harvest_concern_claimed": claimed,
                "cites": rec.get("cites"),
                "cultivated": rec.get("cultivated", False),
                "toxicity_flag": rec.get("toxicity_flag"),
                "interaction_risk": _as_list(rec.get("interaction_risk")),
                "teaches": (rec.get("teaches") or "").strip(),
                "verified": rec.get("verified", False),
            },
        )
        counts["plants"] += 1

        tier = rec["evidence"]
        for name in _as_list(rec.get("compounds")):
            cid = store.add_entity(con, "compound", name, {"source_species": species})
            counts["compounds"] += 1
            store.add_assertion(con, plant_id, "contains", tier, run_id, object=cid)
            counts["assertions"] += 1

        for use in _as_list(rec.get("uses")):
            store.add_traditional_use(
                con,
                plant_id,
                use,
                source_kind="published",
                source_ref="data/seed/plants.yaml",
                consent_status=rec["consent_status"],
            )
            counts["uses"] += 1

    store.finish_run(con, run_id)
    con.commit()
    counts["run_id"] = run_id
    return counts


def sustainability_report(con) -> list[dict]:
    """Which seed plants cannot be harvested without harming the species."""
    out = []
    for e in store.entities(con, "plant"):
        p = e["props"]
        if p.get("harvest_concern") != "none":
            out.append(
                {
                    "species": e["ref"],
                    "part": p.get("part"),
                    "concern": p.get("harvest_concern"),
                    "cites": p.get("cites"),
                    "cultivated": p.get("cultivated"),
                }
            )
    return out


def _as_list(v) -> list:
    """Normalise a YAML field that may be a scalar, a list, or absent.

    The seed file lets a reviewer write `part: leaves` or
    `part: [leaves, seeds]`, because forcing list syntax everywhere makes the
    file harder for a non-programmer to edit correctly.
    """
    if v is None:
        return []
    return v if isinstance(v, list) else [v]
