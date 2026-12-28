"""One runnable check. Run: python tests/test_asili.py

ponytail: asserts in __main__, no pytest required. Add a framework when there
are enough tests to need fixtures.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from asili import evidence, seed, services, store  # noqa: E402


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


def test_dosing_arithmetic(con):
    # 384.4 Da at 128 ug/mL -> 332.99 uM. Check both directions.
    p = services.assay_plan(con, "x", mw=384.4, top_ug_ml=128.0, dilutions=4)
    assert abs(p["top"]["uM"] - 332.986) < 0.01, p["top"]
    assert [s["ug_per_ml"] for s in p["series"]] == [128.0, 64.0, 32.0, 16.0]
    # halving the series also halves uM (values are rounded to 4 dp)
    assert abs(p["series"][1]["uM"] - p["series"][0]["uM"] / 2) < 1e-3


def test_dmso_blocker_refuses_a_meaningless_plate(con):
    # 128 ug/mL of a 384 Da compound from a 10 mM stock needs 3.3% DMSO.
    bad = services.assay_plan(con, "x", mw=384.4, top_ug_ml=128.0, stock_mm=10)
    assert "BLOCKER" in bad, "a 3.3% DMSO plate was allowed through"
    assert bad["dmso_pct_at_top"] > 1.0
    # raising the stock fixes it
    ok = services.assay_plan(con, "x", mw=384.4, top_ug_ml=128.0, stock_mm=100)
    assert "BLOCKER" not in ok, ok.get("BLOCKER")


def test_dosing_refuses_without_molecular_weight(con):
    assert "error" in services.assay_plan(con, "mystery compound")


def test_any_compound_not_only_plants(con):
    services.add_compound(con, "ciprofloxacin", mw=331.3, origin="synthetic")
    plan = services.assay_plan(con, "ciprofloxacin", stock_mm=100)
    assert plan["mw"] == 331.3 and "series" in plan
    assert services.derivatise(con, "ciprofloxacin", "solubility")["known_to_node"]


def test_every_tool_declares_a_policy_and_schema():
    names = {t["name"] for t in services.tool_schemas()}
    assert names == set(services.CATALOGUE), "schema and catalogue disagree"
    for name, (_fn, policy, desc) in services.CATALOGUE.items():
        assert policy in ("discover", "analyse", "design", "simulate", "govern")
        assert desc and desc[0].isupper(), name


def test_predictions_are_labelled_C(con):
    seed.ingest(con)
    for out in (services.extraction_plan(con, "Artemisia annua"),
                services.interaction_check(con, "Sutherlandia frutescens", "efavirenz"),
                services.derivatise(con, "anything", "potency"),
                services.production_estimate(con, "anything")):
        assert out["evidence"] == "C", out


def test_agent_loop_executes_tools_and_stops(con):
    """The loop is verified without a model: stub the HTTP call."""
    from asili import agent
    seed.ingest(con)
    scripted = [
        {"message": {"role": "assistant", "tool_calls": [
            {"function": {"name": "get_plant",
                          "arguments": {"species": "Prunus africana"}}}]}},
        {"message": {"role": "assistant",
                     "content": "Prunus africana is CITES Appendix II."}},
    ]
    seen = []

    def fake_post(url, payload, timeout=300):
        seen.append(payload)
        return scripted[len(seen) - 1]

    real, agent._post = agent._post, fake_post
    real_avail, agent.available = agent.available, lambda host="": []
    try:
        out = agent.ask(con, "tell me about Prunus africana", verbose=False)
    finally:
        agent._post, agent.available = real, real_avail

    assert out["trace"][0]["tool"] == "get_plant"
    assert out["trace"][0]["result"]["species"] == "Prunus africana"
    assert "CITES" in out["answer"]
    # the model was handed real schemas, and the tool result went back to it
    assert seen[0]["tools"], "no tools offered to the model"
    assert any(m.get("role") == "tool" for m in seen[1]["messages"])


def test_agent_survives_a_bad_tool_call(con):
    from asili import agent
    scripted = [
        {"message": {"tool_calls": [
            {"function": {"name": "no_such_tool", "arguments": {}}}]}},
        {"message": {"content": "I could not do that."}},
    ]
    n = [0]

    def fake_post(url, payload, timeout=300):
        n[0] += 1
        return scripted[n[0] - 1]

    real, agent._post = agent._post, fake_post
    real_avail, agent.available = agent.available, lambda host="": []
    try:
        out = agent.ask(con, "break it", verbose=False)
    finally:
        agent._post, agent.available = real, real_avail
    # the error is reported to the model, never raised at the user
    assert "error" in out["trace"][0]["result"]
    assert out["answer"] == "I could not do that."


def test_timeout_becomes_advice_not_a_traceback(con):
    """A socket timeout is not wrapped in URLError. It used to escape raw."""
    from asili import agent

    def fake_post(url, payload, timeout=900):
        raise TimeoutError("timed out")

    real, agent._post = agent._post, fake_post
    real_avail, agent.available = agent.available, lambda host="": []
    try:
        agent.ask(con, "anything", verbose=False)
    except RuntimeError as exc:
        assert "did not answer within" in str(exc)
        assert "smaller model" in str(exc), "no actionable suggestion"
    except TimeoutError:
        raise AssertionError("raw TimeoutError reached the user")
    finally:
        agent._post, agent.available = real, real_avail


def test_unknown_model_fails_before_waiting(con):
    from asili import agent
    real = agent.available
    agent.available = lambda host="": ["llama3.2:3b"]
    try:
        agent.ask(con, "x", model="not-installed", verbose=False)
    except RuntimeError as exc:
        assert "not installed" in str(exc) and "llama3.2:3b" in str(exc)
    else:
        raise AssertionError("accepted a model that is not installed")
    finally:
        agent.available = real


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
