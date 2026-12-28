"""One runnable check. Run: python tests/test_asili.py

ponytail: asserts in __main__, no pytest required. Add a framework when there
are enough tests to need fixtures.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from asili import evidence, seed, store  # noqa: E402


def test_evidence_ladder():
    assert evidence.is_prediction("C")
    assert not evidence.is_prediction("E0")
    assert evidence.label("C") == "predicted"
    for bad in ("E9", "c", "", "A"):
        try:
            evidence.validate(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted invalid tier {bad!r}")


def test_assertion_requires_a_tier(con):
    run = store.add_run(con, "t")
    e = store.add_entity(con, "plant", "Test plant")
    # the tier is a positional argument with no default, by design
    try:
        store.add_assertion(con, e, "treats", "nonsense", run)
    except ValueError:
        pass
    else:
        raise AssertionError("an invalid evidence tier was accepted")
    assert store.add_assertion(con, e, "treats", "E1", run) > 0


def test_harvest_concern_is_derived_not_trusted():
    # a plant with only bark is destructive
    assert seed.harvest_concern({"part": "bark"}) == "destructive_bark"
    # a plant with bark AND leaves is avoidable -- use the leaves
    assert seed.harvest_concern({"part": ["bark", "leaves"]}) == "avoidable"
    assert seed.harvest_concern({"part": ["leaves"]}) == "none"
    # a record lying about itself does not change the derivation
    assert seed.harvest_concern({"part": "roots", "harvest_concern": "none"}) \
        == "destructive_roots"


def test_seed_loads_and_stays_unverified(con):
    counts = seed.ingest(con)
    assert counts["plants"] == 20, counts
    assert counts["compounds"] > 40, counts
    for e in store.entities(con, "plant"):
        assert e["props"]["verified"] is False, f"{e['ref']} claims to be verified"
    # Prunus africana is the sustainability case; it must be flagged
    prunus = store.get_entity(con, "plant", "Prunus africana")
    assert prunus["props"]["harvest_concern"].startswith("destructive")
    assert prunus["props"]["cites"] == "Appendix_II"


def test_provenance_chain_reaches_the_community(con):
    seed.ingest(con)
    e = store.get_entity(con, "plant", "Artemisia annua")
    claims = store.assertions_about(con, e["id"])
    assert claims, "no claims recorded"
    out = store.explain(con, claims[0]["id"])
    # attribution must be a query result, not a promise
    assert out["traditional_sources"], "provenance did not reach a source record"
    assert out["traditional_sources"][0]["consent_status"]
    assert out["evidence_meaning"]


def test_search_finds_a_plant(con):
    seed.ingest(con)
    assert any(h["ref"] == "Moringa oleifera"
               for h in store.search(con, "Moringa", kind="plant"))


if __name__ == "__main__":
    passed = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        con = store.connect(":memory:")
        store.init(con)
        fn(con) if fn.__code__.co_argcount else fn()
        print(f"  ok  {name}")
        passed += 1
    print(f"\n{passed} checks passed")
