"""One runnable check. Run: python tests/test_asili.py

ponytail: asserts in __main__, no pytest required. Add a framework when there
are enough tests to need fixtures.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from asili import chem, evidence, seed, services, store  # noqa: E402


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
    assert (
        seed.harvest_concern({"part": "roots", "harvest_concern": "none"})
        == "destructive_roots"
    )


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
    assert any(
        h["ref"] == "Moringa oleifera"
        for h in store.search(con, "Moringa", kind="plant")
    )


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
    for out in (
        services.extraction_plan(con, "Artemisia annua"),
        services.interaction_check(con, "Sutherlandia frutescens", "efavirenz"),
        services.derivatise(con, "anything", "potency"),
        services.production_estimate(con, "anything"),
    ):
        assert out["evidence"] == "C", out


def test_agent_loop_executes_tools_and_stops(con):
    """The loop is verified without a model: stub the HTTP call."""
    from asili import agent

    seed.ingest(con)
    scripted = [
        {
            "message": {
                "role": "assistant",
                "tool_calls": [
                    {
                        "function": {
                            "name": "get_plant",
                            "arguments": {"species": "Prunus africana"},
                        }
                    }
                ],
            }
        },
        {
            "message": {
                "role": "assistant",
                "content": "Prunus africana is CITES Appendix II.",
            }
        },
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
        {
            "message": {
                "tool_calls": [{"function": {"name": "no_such_tool", "arguments": {}}}]
            }
        },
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
    except TimeoutError as exc:
        raise AssertionError("raw TimeoutError reached the user") from exc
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


def test_dispatch_lives_in_services_not_in_a_face(con):
    """Every face must reach tools through one dispatcher.

    Guards the layering rule in docs/02-architecture.md: the agent and the MCP
    server used to import call_tool from the web face, which made a CLI
    feature depend on the HTTP layer.
    """
    import asili.agent as agent_mod
    import asili.mcp_server as mcp_mod
    import asili.web as web_mod

    assert not hasattr(web_mod, "call_tool"), "dispatch leaked back into web"
    for mod in (agent_mod, mcp_mod, web_mod):
        src = Path(mod.__file__).read_text()
        assert "from .web import" not in src, f"{mod.__name__} imports the web face"

    seed.ingest(con)
    assert services.call(con, "node_stats")["entities"] > 0
    try:
        services.call(con, "nope")
    except ValueError as exc:
        assert "unknown tool" in str(exc) and "node_stats" in str(exc)
    else:
        raise AssertionError("unknown tool accepted")


def test_one_dossier_builder_for_every_face(con):
    """CLI and web must not assemble reports differently."""
    from asili import report

    seed.ingest(con)
    html = report.dossier_for(con, "Sutherlandia frutescens")
    assert html and "CYP3A4" in html and "@page" in html
    assert report.dossier_for(con, "no such plant") is None


def test_report_escapes_injected_markup(con):
    """Plant names and notes reach the report from YAML a stranger may edit."""
    from asili import report

    run = store.add_run(con, "t")
    store.add_entity(
        con,
        "plant",
        "<script>alert(1)</script>",
        {"verified": False, "part": ["leaves"]},
    )
    store.finish_run(con, run)
    html = report.dossier_for(con, "<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_shared_pathway_logic():
    """P-gp counts against a CYP3A4 drug; an unrelated enzyme does not."""
    f = services._shared_pathways
    assert f(["CYP3A4", "P-GLYCOPROTEIN"], "CYP3A4") == ["CYP3A4", "P-GLYCOPROTEIN"]
    assert f(["P-GLYCOPROTEIN"], "CYP3A4") == ["P-GLYCOPROTEIN"]
    assert f(["P-GLYCOPROTEIN"], "CYP2D6") == []
    assert f(["CYP2D6"], "CYP3A4") == []
    assert f(["CYP3A4"], None) == [], "unknown drug must not imply a match"


def test_sustainability_answer_carries_its_own_meaning(con):
    """Regression: a live model read "destructive_bark" and advised roots.

    A bare label let the model invent that roots are renewable. Every answer
    now ships the vocabulary, so the mistake is contradicted in the same
    payload the model reads.
    """
    seed.ingest(con)
    out = services.sustainability(con, "Prunus africana")
    assert out["concern"] == "destructive_bark"
    assert "cultivation" in out["meaning"]
    assert "roots" in out["destructive_parts"]
    assert "roots" not in out["renewable_parts"]
    assert "never" in out["warning"].lower()
    # an unknown plant must not look like a clean bill of health by accident
    unknown = services.sustainability(con, "Nonexistent plant")
    assert unknown["destructive_parts"]


def test_harvest_vocabulary_matches_the_deriver(con):
    """The vocabulary and the classifier must never disagree."""
    for part in services._HARVEST_VOCABULARY["destructive_parts"]:
        assert seed.harvest_concern({"part": part}) != "none", part
    for part in services._HARVEST_VOCABULARY["renewable_parts"]:
        assert seed.harvest_concern({"part": part}) == "none", part


# --- chemistry: every test below must pass with AND without RDKit ----------


class _NoRDKit:
    """Pretend RDKit is absent, to exercise the degraded path."""

    def __enter__(self):
        self._saved = chem.HAVE_RDKIT
        chem.HAVE_RDKIT = False
        return self

    def __exit__(self, *exc):
        chem.HAVE_RDKIT = self._saved
        return False


def test_node_works_without_rdkit(con):
    """Absent RDKit must degrade, never raise. This is the install promise."""
    seed.ingest(con)
    with _NoRDKit():
        assert chem.available() is False
        for out in (
            chem.descriptors("CCO"),
            chem.pains("CCO"),
            chem.synthetic_accessibility("CCO"),
            chem.similarity("CCO", "CCO"),
        ):
            assert out["available"] is False
            assert "asili[chem]" in out["reason"]
        props = services.compound_properties(con, "CCO")
        assert props["available"] is False and "asili[chem]" in props["reason"]
        # the plant pipeline still works, by inferring polarity from names
        plan = services.extraction_plan(con, "Artemisia annua")
        assert plan["proposed_steps"]
        assert "inferred from compound names" in plan["polarity_source"]


def test_computed_logp_replaces_the_name_guess(con):
    """With a structure, the method comes from logP, not from the name."""
    if not chem.available():
        return
    seed.ingest(con)
    before = services.extraction_plan(con, "Artemisia annua")
    assert all(s["source"] == "inferred from name" for s in before["proposed_steps"])

    services.add_compound(
        con, "artemisinin", smiles="CC1=CCC2C(C)C(=O)OC3OC4(C)CCC1C32OO4"
    )
    after = services.extraction_plan(con, "Artemisia annua")
    sources = [s["source"] for s in after["proposed_steps"]]
    assert any(x.startswith("computed logP") for x in sources), sources


def test_polarity_bands_are_ordered_and_total():
    """Every logP maps to exactly one band, with no gap at a boundary."""
    if not chem.available():
        return
    seen = [
        chem.polarity_from_logp(x)[0]
        for x in (-3.0, -0.01, 0.0, 1.9, 2.0, 3.9, 4.0, 12.0)
    ]
    assert seen == [
        "polar",
        "polar",
        "moderately polar",
        "moderately polar",
        "moderately lipophilic",
        "moderately lipophilic",
        "lipophilic",
        "lipophilic",
    ], seen


def test_basic_nitrogen_strength_not_just_presence():
    """Caffeine has a pyridine-type N but will not survive acid-base partition.

    Reporting presence alone would send a lab down a route that cannot work.
    Quinine (aliphatic amine, pKa ~9) must be distinguished from caffeine
    (imidazole N, pKa ~0.6).
    """
    if not chem.available():
        return
    kinds = {
        "quinine": "COc1ccc2nccc(C(O)C3CC4CCN3CC4C=C)c2c1",
        "caffeine": "Cn1cnc2c1c(=O)n(C)c(=O)n2C",
        "artemisinin": "CC1=CCC2C(C)C(=O)OC3OC4(C)CCC1C32OO4",
    }
    got = {k: chem.descriptors(v)["basic_nitrogen_type"] for k, v in kinds.items()}
    assert got == {
        "quinine": "aliphatic_amine",
        "caffeine": "aromatic_only",
        "artemisinin": "none",
    }, got
    assert "pKa" in chem.PARTITION_ADVICE["aromatic_only"]


def test_pains_catches_a_known_interferer():
    """Catechol is the textbook PAINS motif and must be flagged."""
    if not chem.available():
        return
    bad = chem.pains("Oc1ccccc1O")
    assert bad["flagged"] and bad["alerts"]
    clean = chem.pains("CC1=CCC2C(C)C(=O)OC3OC4(C)CCC1C32OO4")
    assert not clean["flagged"]
    # a clean result must never read as a guarantee
    assert "not a clean bill of health" in clean["verdict"]


def test_invalid_smiles_is_reported_not_raised():
    """Models and users both send malformed SMILES. It must not crash."""
    if not chem.available():
        return
    for fn in (chem.descriptors, chem.pains, chem.synthetic_accessibility):
        out = fn("this is not a molecule")
        assert "error" in out, fn.__name__
    assert "error" in chem.similarity("bad", "CCO")


def test_molecular_weight_can_come_from_a_structure(con):
    """A compound nobody has weighed can still be dosed."""
    if not chem.available():
        return
    services.add_compound(
        con, "artemisinin", smiles="CC1=CCC2C(C)C(=O)OC3OC4(C)CCC1C32OO4"
    )
    plan = services.assay_plan(con, "artemisinin", stock_mm=100)
    assert abs(plan["mw"] - 280.32) < 0.1, plan["mw"]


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
