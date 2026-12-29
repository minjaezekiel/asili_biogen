"""One runnable check. Run: python tests/test_asili.py

ponytail: asserts in __main__, no pytest required. Add a framework when there
are enough tests to need fixtures.
"""

import pathlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from asili import agent, chem, dock, evidence, runner, seed, services, store, web  # noqa: E402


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
        # "record" is its own tier on purpose: it is the only one that
        # writes a measured fact at E1 rather than a prediction. Adding a
        # tier here is a deliberate act, not a formality -- see
        # docs/06-agent-mcp.md before extending this tuple.
        assert policy in (
            "discover",
            "analyse",
            "design",
            "simulate",
            "record",
            "govern",
        ), f"{name} declares an undocumented policy tier {policy!r}"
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


# --- blobs, runner, docking -------------------------------------------------

# A minimal PDB: two protein atoms, a water, a sulfate ion, and an eight-atom
# ligand. Enough to exercise every branch without touching the network.
_PDB = """\
ATOM      1  N   ALA A   1      10.000  10.000  10.000  1.00 95.00           N
ATOM      2  CA  ALA A   1      11.000  10.000  10.000  1.00 85.00           C
ATOM      3  CA  GLY A   2      12.000  11.000  10.000  1.00 45.00           C
HETATM    4  O   HOH A 101      50.000  50.000  50.000  1.00  0.00           O
HETATM    5  S   SO4 A 102      60.000  60.000  60.000  1.00  0.00           S
HETATM    6  C1  LIG A 201      20.000  20.000  20.000  1.00  0.00           C
HETATM    7  C2  LIG A 201      21.000  20.000  20.000  1.00  0.00           C
HETATM    8  C3  LIG A 201      22.000  20.000  20.000  1.00  0.00           C
HETATM    9  C4  LIG A 201      22.000  21.000  20.000  1.00  0.00           C
HETATM   10  C5  LIG A 201      22.000  22.000  20.000  1.00  0.00           C
HETATM   11  C6  LIG A 201      21.000  22.000  20.000  1.00  0.00           C
HETATM   12  C7  LIG A 201      20.000  22.000  20.000  1.00  0.00           C
HETATM   13  C8  LIG A 201      20.000  21.000  20.000  1.00  0.00           C
END
"""


def test_blobs_are_content_addressed_and_idempotent(con, tmp="/tmp/asili-blobtest.db"):
    """Identical bytes stored twice cost one hash and no second copy."""
    a = store.put_blob(con, b"hello", "text/plain", tmp)
    b = store.put_blob(con, b"hello", "text/plain", tmp)
    assert a == b, "same bytes produced different keys"
    assert a != store.put_blob(con, b"goodbye", "text/plain", tmp)
    assert store.get_blob(con, a) == b"hello"
    assert store.get_blob(con, "0" * 64) is None
    assert store.blob_path(con, a).exists()


def test_runner_builds_the_right_command_for_each_runtime():
    """Verified without any runtime installed -- which is most machines."""
    from pathlib import Path as _P

    args = ["vina", "--help"]
    host = _P("/host/work")
    mounts = {host: "/work"}

    # Built from the same Path, not written out as "/host/work:/work": on
    # Windows that Path stringifies as \host\work, and a test that asserts
    # the POSIX spelling fails there while the command it built was correct.
    # The contract is "host path, colon, container path", whatever the host
    # platform spells the first half as.
    expected_mount = f"{host}:/work"

    d = runner._command("docker", "img@sha256:abc", args, mounts, "/work")
    assert d[:3] == ["docker", "run", "--rm"]
    assert "-v" in d and expected_mount in d
    assert d[-2:] == args

    # Regression, cost: ten minutes of a container that looked busy and was
    # not. The autodock-vina image runs the binary from a shell wrapper. With
    # no init process the wrapper is PID 1, never reaps the finished binary,
    # and the container sits on a zombie child until the timeout. With --init
    # the same docking returned in 22 seconds. Do not drop this flag.
    assert "--init" in d, "containers need an init process to reap children"

    pod = runner._command("podman", "img@sha256:abc", args, mounts, "/work")
    assert "--init" in pod, "podman inherits the same wrapper problem"

    a = runner._command("apptainer", "img@sha256:abc", args, mounts, "/work")
    assert a[:2] == ["apptainer", "exec"]
    assert "--bind" in a and expected_mount in a
    assert "docker://img@sha256:abc" in a, "apptainer needs a docker:// URI"
    assert a[-2:] == args


def test_runner_reports_missing_tools_instead_of_raising():
    """An unrunnable job is a result. docs/00-principles.md: degrade, never fail."""
    out = runner.run(["definitely-not-a-real-tool-xyz"])
    assert out["ran"] is False and "reason" in out
    cap = runner.capability()
    assert set(cap) >= {"container_runtime", "can_run_containers"}
    if not cap["can_run_containers"]:
        assert cap["hint"] and "rest of the node works" in cap["hint"]


def test_runner_runs_a_native_tool():
    out = runner.run(["echo", "asili"])
    assert out["ran"] and out["ok"] and out["stdout"].strip() == "asili"
    assert out["via"].startswith("native:")


def test_solvent_and_ions_are_not_mistaken_for_ligands():
    """Centring a box on a sulfate is a silent, plausible-looking error."""
    found = dock.ligands_in(_PDB)
    assert [x["resname"] for x in found] == ["LIG"], found
    assert found[0]["atoms"] == 8
    assert found[0]["center"] == [21.0, 21.0, 20.0]


def test_box_prefers_a_bound_ligand_and_warns_when_blind():
    site = dock.binding_site(_PDB, padding=5.0)
    assert site["mode"] == "ligand"
    assert site["center"] == [21.0, 21.0, 20.0]
    # ligand spans 2 A in x and y, plus 2 x 5 A padding
    assert site["size"][0] == 12.0 and site["size"][2] == 10.0

    protein_only = "\n".join(x for x in _PDB.splitlines() if not x.startswith("HETATM"))
    blind = dock.binding_site(protein_only)
    assert blind["mode"] == "blind"
    assert "BLIND DOCKING" in blind["warning"]

    missing = dock.binding_site(_PDB, resname="XYZ")
    assert "error" in missing and missing["available"] == ["LIG"]


def test_receptor_is_stripped_of_everything_but_protein():
    """A ligand left in place makes Vina report that nothing fits."""
    out = dock.strip_to_protein(_PDB)
    assert "HETATM" not in out
    assert out.count("ATOM") == 3
    assert out.rstrip().endswith("END")


def test_vina_log_parsing():
    """Banner text and warnings must not be mistaken for poses."""
    log = """\
AutoDock Vina v1.2.5
WARNING: something you can ignore
mode |   affinity | dist from best mode
-----+------------+----------+----------
   1       -9.2        0.000      0.000
   2       -8.7        1.234      2.456
"""
    poses = dock.parse_vina_log(log)
    assert len(poses) == 2, poses
    assert poses[0]["affinity_kcal_mol"] == -9.2
    assert poses[1]["mode"] == 2


def test_plddt_read_from_b_factors():
    """AlphaFold stores per-residue confidence in the B-factor column."""
    from asili.sources import structures

    # CA atoms only: 85 and 45, mean 65
    assert structures.mean_plddt(_PDB) == 65.0
    assert structures.mean_plddt("no atoms here") is None


def test_pdb_ids_distinguished_from_uniprot_accessions():
    """Routing to RCSB versus AlphaFold depends on getting this right."""
    from asili.sources import structures

    for pdb_id in ("4R9S", "1abc", "7XYZ"):
        assert structures.looks_like_pdb_id(pdb_id), pdb_id
    for acc in ("P9WPE5", "Q8NBP7", "A0A023GPI8", "ABCD"):
        assert not structures.looks_like_pdb_id(acc), acc


def test_docking_degrades_without_an_engine(con):
    """The ligand still prepares; only the engine is missing."""
    if runner.detect_runtime() or __import__("shutil").which("vina"):
        return  # a real engine is present; this path is not the one to test
    out = dock.dock(_PDB, "CCO")
    assert out["ran"] is False
    assert "reason" in out
    if chem.available():
        assert out.get("ligand_ready") is True


def test_docking_output_always_states_its_ceiling(con):
    """A score must never travel without the warning that it is not affinity."""
    import inspect

    src = inspect.getsource(dock.dock)
    assert "NOT AN AFFINITY" in src
    assert '"evidence": "C"' in src


def test_roc_auc_on_rankings_with_known_answers():
    """Perfect, inverted and tied rankings must give 1.0, 0.0 and exactly 0.5."""
    from asili import enrichment

    labels = [1] * 10 + [0] * 90
    assert enrichment.roc_auc(list(range(100)), labels) == 1.0
    assert enrichment.roc_auc(list(range(100)), [0] * 90 + [1] * 10) == 0.0

    # Ties must give exactly chance, whatever order the list arrived in.
    # Without average ranks this lands somewhere else entirely and looks
    # like signal from a scoring function that separated nothing.
    assert enrichment.roc_auc([5.0] * 100, labels) == 0.5
    assert enrichment.roc_auc([5.0] * 100, [1, 0] * 50) == 0.5

    # Hand-checkable: actives at ranks 1 and 3 of four. Of the four
    # active/inactive pairs, three have the active scoring better.
    assert enrichment.roc_auc([1, 2, 3, 4], [1, 0, 1, 0]) == 0.75


def test_enrichment_factor_cannot_be_faked_by_input_order():
    """Regression: an all-tied screen once reported a perfect EF1%.

    A docking run that failed and returned one identical score for every
    ligand scored EF1% = 10.0 -- the maximum -- purely because an active
    happened to be first in the input. Ties at the cut-off are now counted
    as their expected share, so the honest answer, chance, comes back.
    """
    from asili import enrichment

    labels = [1] * 10 + [0] * 90
    tied = enrichment.enrichment_factor([0.0] * 100, labels, 0.01)
    assert tied["enrichment_factor"] == 1.0, tied
    assert tied["tied_at_cutoff"] == 100

    perfect = enrichment.enrichment_factor(list(range(100)), labels, 0.01)
    assert perfect["enrichment_factor"] == 10.0
    # The ceiling must travel with the number: EF 10 here is perfect, and
    # quoting it without that is how a mediocre result sounds good.
    assert perfect["ceiling"] == 10.0
    assert perfect["fraction_of_ceiling"] == 1.0

    worst = enrichment.enrichment_factor(list(range(100)), [0] * 90 + [1] * 10, 0.01)
    assert worst["enrichment_factor"] == 0.0


def test_decoy_bias_catches_a_benchmark_that_proves_nothing():
    """A set separable by molecular weight alone must be flagged, not scored."""
    from asili import enrichment

    labels = [1] * 10 + [0] * 90
    heavy_actives = [400 + i for i in range(10)] + [250 + i * 0.1 for i in range(90)]
    bias = enrichment.decoy_bias(heavy_actives, labels)
    assert bias["confounded"], bias
    assert bias["property_auc"] > 0.9
    assert "SEPARABLE" in bias["verdict"]

    flat = enrichment.decoy_bias([300.0] * 100, labels)
    assert not flat["confounded"]
    assert flat["property_auc"] == 0.5


def test_enrichment_refuses_meaningless_input():
    """Unlike a missing dependency, a bad label vector is a programming error."""
    from asili import enrichment

    for bad in (
        ([1, 2, 3], [1, 0]),  # length mismatch
        ([], []),  # empty
        ([1, 2], [0, 0]),  # no actives to enrich for
        ([1, 2], [1, 1]),  # nothing to rank against
        ([1, 2], [1, 2]),  # labels that are not 0/1
    ):
        try:
            enrichment.roc_auc(*bad)
        except ValueError:
            continue
        raise AssertionError(f"should have raised on {bad}")


def test_report_carries_its_ceiling_and_a_plain_reading():
    """A benchmark number must never travel without its qualification."""
    from asili import enrichment

    labels = [1] * 10 + [0] * 90
    out = enrichment.report(list(range(100)), labels)
    assert out["evidence"] == "C"
    assert "tier C" in out["ceiling"]
    assert "ROC-AUC 1.000" in out["reading"]

    chance = enrichment.report([5.0] * 100, labels)
    assert "chance" in chance["reading"].lower()


def test_screen_returns_every_ligand_not_a_shortlist(con):
    """Never truncate the view -- the one rule from docs/01-scope.md."""
    import inspect

    from asili import screen

    src = inspect.getsource(screen.screen)
    # The ranking must be built from all results, with no slice of the list
    # anywhere in the function. A [:20] here would quietly remove the
    # scientist's ability to disagree with the ranking.
    assert "[:2" not in src and "[:1" not in src, "screen() must not truncate"
    assert "results.sort" in src


def test_screen_degrades_without_a_docking_engine(monkeypatched=None):
    """No container runtime is an ordinary outcome, not an exception."""
    from asili import dock, screen

    original = dock.prepare_receptor
    dock.prepare_receptor = lambda pdb, work: {
        "ok": False,
        "reason": "no container runtime",
        "capability": {"can_run_containers": False},
    }
    try:
        out = screen.screen(
            "ATOM      1  N   ALA A   1       0.0   0.0   0.0",
            ["CCO"],
            box={"center": [0, 0, 0], "size": [20, 20, 20]},
        )
    finally:
        dock.prepare_receptor = original

    assert out["ran"] is False
    assert "runtime" in out["reason"]
    assert out["n_ligands"] == 1
    assert "Nothing was docked" in out["note"]


def test_measure_reports_actives_lost_to_failures():
    """Losing an active to a crash inflates every metric below it."""
    from asili import screen

    fake = {
        "ran": True,
        "results": [
            {"name": "act1", "affinity_kcal_mol": -9.0},
            {"name": "dec1", "affinity_kcal_mol": -5.0},
            {"name": "dec2", "affinity_kcal_mol": -4.0},
        ],
        "failures": [{"name": "act2", "reason": "unparseable SMILES"}],
    }
    out = screen.measure(fake, ["act1", "act2"])
    assert out["actives_lost_to_failures"] == ["act2"]
    assert "flatters the method" in out["warning"]
    # The surviving active ranks first, so the measured AUC is perfect --
    # which is exactly why the warning has to be there.
    assert out["roc_auc"] == 1.0


def test_tool_schemas_report_real_types_not_everything_as_string():
    """Regression: every parameter of all 19 tools was advertised as a string.

    `asili/services.py` uses `from __future__ import annotations`, so an
    annotation arrives as the string "int", never the class int. The type
    map was keyed by the class, matched nothing, and fell through to
    "string" for every parameter of every tool. An MCP client reading that
    schema would be told to send a string where a list or an integer was
    required, and the only symptom is a model that keeps calling the tool
    wrongly for reasons nobody can see.
    """
    from asili import services

    schemas = {
        s["name"]: s["inputSchema"]["properties"] for s in services.tool_schemas()
    }

    assert schemas["dock_compound"]["exhaustiveness"]["type"] == "integer"
    assert schemas["find"]["limit"]["type"] == "integer"
    assert schemas["find"]["query"]["type"] == "string"

    # Lists must say what they hold; a bare "array" tells a client nothing.
    smiles = schemas["screen_library"]["smiles"]
    assert smiles["type"] == "array" and smiles["items"]["type"] == "string"
    scores = schemas["measure_enrichment"]["scores"]
    assert scores["type"] == "array" and scores["items"]["type"] == "number"
    labels = schemas["measure_enrichment"]["labels"]
    assert labels["type"] == "array" and labels["items"]["type"] == "integer"

    # The broad version of the same check: if a tool takes an int or a list,
    # it must not be described as a string, whichever tool it is.
    import inspect

    for name, (fn, _policy, _desc) in services.CATALOGUE.items():
        hints = inspect.signature(fn, eval_str=True).parameters
        for pname, param in hints.items():
            if pname == "con" or param.annotation is inspect.Parameter.empty:
                continue
            declared = schemas[name][pname]["type"]
            if param.annotation is int:
                assert declared == "integer", (
                    f"{name}.{pname} is int, schema says {declared}"
                )
            elif getattr(param.annotation, "__origin__", None) is list:
                assert declared == "array", (
                    f"{name}.{pname} is a list, schema says {declared}"
                )


def test_dose_response_fit_recovers_a_known_ic50():
    """Generate a curve with a known IC50 and check the fit finds it."""
    from asili import bench

    xs = [0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0]
    # bottom 5, top 100, log10(IC50) = 0.3010 so IC50 = 2.0 uM, Hill 1.0
    ys = [bench.four_pl(x, 5.0, 100.0, 0.3010, 1.0) for x in xs]

    fit = bench.fit_dose_response(xs, ys)
    assert fit["ok"], fit
    assert abs(fit["ic50"] - 2.0) < 0.01, fit["ic50"]
    assert abs(fit["hill_slope"] - 1.0) < 0.05
    assert fit["r_squared"] > 0.999
    assert fit["evidence"] == "E1"
    assert not fit["extrapolated"]

    # Deterministic: the fit must not wander between runs, or two people
    # reading the same plate get two IC50s.
    assert bench.fit_dose_response(xs, ys)["ic50"] == fit["ic50"]


def test_fit_refuses_to_extrapolate_an_ic50():
    """The commonest way to publish a wrong IC50 is to extrapolate one."""
    from asili import bench

    xs = [0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0]
    # True IC50 around 3000 uM: nothing tested comes near 50% inhibition.
    ys = [bench.four_pl(x, 5.0, 100.0, 3.5, 1.0) for x in xs]

    fit = bench.fit_dose_response(xs, ys)
    assert fit["ok"]
    assert fit["ic50"] is None, "an IC50 was invented beyond the tested range"
    assert fit["ic50_bound"] == "> 100.0 uM"
    assert "extrapolated" in fit["reason"]


def test_fit_flags_an_implausible_hill_slope():
    """A steep slope usually means aggregation, not a wonderful inhibitor."""
    from asili import bench

    xs = [0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0]
    ys = [bench.four_pl(x, 5.0, 100.0, 0.3, 4.0) for x in xs]

    fit = bench.fit_dose_response(xs, ys)
    assert not fit["hill_plausible"], fit["hill_slope"]
    assert "aggregating" in fit["hill_warning"]


def test_fit_refuses_data_it_cannot_fit():
    """Flat or too-short series return a reason, not a meaningless number."""
    from asili import bench

    assert not bench.fit_dose_response([1, 2, 3], [1, 2, 3])["ok"]
    flat = bench.fit_dose_response([1, 2, 3, 4], [50, 50, 50, 50])
    assert not flat["ok"]
    assert "identical" in flat["reason"]


def test_qc_rejects_a_plate_whose_controls_do_not_separate():
    """The gate rejects; it does not salvage. A bad plate is repeated."""
    from asili import bench

    wells = {f"{r}{c}": 0.5 for r in "ABCDEFGH" for c in range(1, 13)}
    # Controls that are noisy enough to overlap. The spread matters, not
    # just the means: eight identical 0.6s and eight identical 0.4s have
    # zero variance and sail through Z' at exactly 1.0, which is how this
    # test was wrong the first time it was written.
    for i, r in enumerate("ABCDEFGH"):
        wells[f"{r}1"] = 0.6 + (i % 4) * 0.08  # 0.60 .. 0.84
        wells[f"{r}12"] = 0.4 + (i % 4) * 0.08  # 0.40 .. 0.64, overlapping

    verdict = bench.qc(
        wells, [f"{r}1" for r in "ABCDEFGH"], [f"{r}12" for r in "ABCDEFGH"]
    )
    assert verdict["passed"] is False
    assert "REJECTED" in verdict["verdict"]
    assert any("Z'" in f for f in verdict["failures"])


def test_qc_demands_controls_on_every_plate():
    """Controls belong on every plate, never on a separate control plate."""
    from asili import bench

    wells = {f"A{c}": 0.5 for c in range(1, 13)}
    verdict = bench.qc(wells, ["A1"], ["A12"])
    assert not verdict["passed"]
    assert "separate control plate" in verdict["failures"][0]


def test_qc_rejects_an_active_solvent():
    """If the DMSO is doing the work, every result on the plate is confounded."""
    from asili import bench

    wells = {}
    for r in "ABCDEFGH":
        wells[f"{r}1"] = 1.0 + (ord(r) % 3) * 0.01  # untreated
        wells[f"{r}12"] = 0.05 + (ord(r) % 3) * 0.01  # inhibited
        wells[f"{r}2"] = 0.3 + (ord(r) % 3) * 0.01  # solvent only: too low
    verdict = bench.qc(
        wells,
        [f"{r}1" for r in "ABCDEFGH"],
        [f"{r}12" for r in "ABCDEFGH"],
        [f"{r}2" for r in "ABCDEFGH"],
    )
    assert not verdict["passed"]
    assert any("vehicle is" in f for f in verdict["failures"])


def test_edge_check_ignores_controls_and_plate_noise():
    """Regression: a clean plate reported a 30% edge effect from its controls.

    Controls sit in the outer columns by convention, so comparing every
    edge well against every interior well compared controls with samples
    and fired on a perfectly good plate. A warning that cries wolf is a
    warning people switch off, so this now excludes the controls and
    requires the difference to exceed the plate's own scatter.
    """
    from asili import bench

    wells = {}
    for r in "ABCDEFGH":
        for c in range(1, 13):
            if c == 1:
                wells[f"{r}{c}"] = 1.0
            elif c == 12:
                wells[f"{r}{c}"] = 0.05
            else:
                wells[f"{r}{c}"] = 0.50

    controls = [f"{r}1" for r in "ABCDEFGH"] + [f"{r}12" for r in "ABCDEFGH"]
    clean = bench.edge_effect(wells, exclude=controls)
    assert clean["checked"]
    assert not clean["flagged"], clean

    # Including the controls is what used to happen, and it reports an
    # effect that is entirely the controls.
    confounded = bench.edge_effect(wells)
    assert confounded["ratio"] != clean["ratio"]

    # A genuine effect in the sample wells must still be caught.
    for r in ("A", "H"):
        for c in range(2, 12):
            wells[f"{r}{c}"] = 0.90
    real = bench.edge_effect(wells, exclude=controls)
    assert real["flagged"] and real["above_noise"], real


def test_plate_parsing_accepts_both_export_shapes():
    """Instruments export a grid or a long table; a lab reshapes neither."""
    from asili import bench

    grid = bench.parse_plate(
        "Softmax Pro\nPlate: 1\n\n,1,2,3\nA,0.1,0.2,0.3\nB,0.4,0.5,0.6\n"
    )
    assert grid["layout"] == "grid"
    assert grid["wells"] == {
        "A1": 0.1,
        "A2": 0.2,
        "A3": 0.3,
        "B1": 0.4,
        "B2": 0.5,
        "B3": 0.6,
    }

    long = bench.parse_plate("Well,Value\nA1,1.02\nA2,0.51\n")
    assert long["layout"] == "long"
    assert long["wells"] == {"A1": 1.02, "A2": 0.51}

    # Unreadable cells are reported, never silently dropped: a half-parsed
    # file must not be able to pass as a whole one.
    messy = bench.parse_plate("Well,Value\nA1,1.0\nA2,OVERFLOW\n")
    assert messy["wells"] == {"A1": 1.0}
    assert messy["skipped"], "an unreadable cell vanished without a trace"


def test_a_measurement_lands_at_e1_and_a_negative_result_is_kept(con):
    """Everything else produces tier C. This is the only door for a fact."""
    from asili import bench

    xs = [0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0]
    hit = bench.fit_dose_response(
        xs, [bench.four_pl(x, 5.0, 100.0, 0.3010, 1.0) for x in xs]
    )
    recorded = bench.ingest_result(con, "artemisinin", "P. falciparum", hit)
    assert recorded["recorded"] and recorded["evidence"] == "E1"
    assert abs(recorded["value"] - 2.0) < 0.01
    assert recorded["unit"] == "uM"
    # Without a link to the proposing run, the result cannot calibrate, and
    # it must say so rather than look complete.
    assert "calibration" in recorded["calibration_note"]

    dud = bench.fit_dose_response(
        xs, [bench.four_pl(x, 5.0, 100.0, 3.5, 1.0) for x in xs]
    )
    neg = bench.ingest_result(con, "a dud", "P. falciparum", dud)
    assert neg["recorded"], "a negative result must still be stored"
    assert neg["value"] is None and neg["negative_result"]
    assert "same weight as a hit" in neg["note"]

    rows = con.execute(
        "SELECT predicate, value, evidence FROM assertion WHERE evidence = 'E1'"
    ).fetchall()
    assert len(rows) == 2, "the negative result was dropped"


def test_hit_rate_is_honest_about_how_little_it_knows(con):
    """A rate from four compounds is not a rate; it must say so."""
    from asili import bench

    empty = bench.hit_rate(con)
    assert empty["hit_rate"] is None
    assert "uncalibrated" in empty["note"]

    bench.ingest_result(con, "a", "bug", {"ok": True, "ic50": 2.0})
    bench.ingest_result(con, "b", "bug", {"ok": True, "ic50": None})
    rate = bench.hit_rate(con)
    assert rate["n_assayed"] == 2 and rate["n_confirmed"] == 1
    assert rate["hit_rate"] == 0.5
    assert "dominated by which compounds" in rate["ceiling"]


def test_selectivity_index_calls_a_poison_a_poison():
    """A compound that kills host and pathogen alike is not a lead."""
    from asili import bench

    assert "TOXIC" in bench.selectivity_index(10.0, 5.0)["reading"]
    assert "narrow" in bench.selectivity_index(1.0, 5.0)["reading"]
    assert bench.selectivity_index(0.1, 50.0)["selectivity_index"] == 500.0
    assert not bench.selectivity_index(0, 5.0)["ok"]


def test_a_wrong_argument_name_is_correctable(con):
    """A model that misnames an argument must be told the real names.

    Models get argument names wrong constantly. A raw TypeError gives them
    nothing to act on; naming what the tool accepts lets them fix it on the
    next turn without a human in the loop.
    """
    try:
        services.call(con, "find", {"quer": "moringa"})
    except ValueError as exc:
        assert "quer" in str(exc) and "query" in str(exc)
    else:
        raise AssertionError("a misnamed argument was accepted")


def test_a_missing_argument_names_what_is_needed(con):
    """Same for a required argument left out."""
    try:
        services.call(con, "get_plant", {})
    except ValueError as exc:
        assert "species" in str(exc)
    else:
        raise AssertionError("a missing argument was accepted")


def test_a_tool_that_fails_does_not_take_the_node_with_it(con):
    """A failing tool returns an error dict; the node stays usable.

    This is degrade-never-fail at the dispatch layer. A tool that raises
    must not become a traceback in a browser or a dead MCP session.
    """
    broken = lambda con: 1 / 0  # noqa: E731
    broken.__doc__ = "Always fails."
    services.CATALOGUE["_broken"] = (broken, "discover", "always fails")
    try:
        out = services.call(con, "_broken")
        assert out["ran"] is False
        assert "ZeroDivisionError" in out["error"]
        assert out["tool"] == "_broken"
        # and the node still works afterwards
        assert services.call(con, "node_stats")["entities"] >= 0
    finally:
        del services.CATALOGUE["_broken"]


def test_the_cli_never_shows_a_traceback():
    """Its docstring promises a sentence, not a stack trace. Hold it to that."""
    import io
    from contextlib import redirect_stderr

    from asili import cli

    err = io.StringIO()
    with redirect_stderr(err):
        # A NUL byte is rejected by the OS on every platform. "/dev/null/x"
        # is not: on Windows there is no /dev/null, so that path is just a
        # directory nobody has created yet, init succeeds, and this test
        # passed everywhere except where it mattered.
        code = cli.main(["--db", "bad\x00path.db", "init"])
    assert code == 1
    text = err.getvalue()
    assert text.startswith("error:")
    assert "Traceback" not in text


def test_the_page_reads_keys_the_tools_actually_return(con):
    """The UI and the tools must agree on the shape of a result.

    The page read `z_prime` and `edge_ratio` off the top level of an
    ingest_plate verdict for a while. Both live under `checks`, so a
    plate that passed displayed no Z-prime at all and the report caption
    came out blank -- silently, because JavaScript is happy to read
    undefined. Nothing in the test suite noticed. This does.
    """
    rows = "ABCDEFGH"
    lines = ["well,value"]
    for ri, row in enumerate(rows):
        for col in range(1, 13):
            if col == 1:
                v = 1.00 + (ri % 3) * 0.012
            elif col == 12:
                v = 0.05 + (ri % 3) * 0.010
            else:
                dose = 10 ** ((col - 2) / 2.5 - 1)
                v = 0.05 + 0.95 / (1 + dose / 2.0) + (ri % 3) * 0.008
            lines.append(f"{row}{col},{v:.4f}")

    verdict = services.call(
        con,
        "ingest_plate",
        {
            "csv_text": "\n".join(lines),
            "positive_controls": [c + "1" for c in rows],
            "negative_controls": [c + "12" for c in rows],
        },
    )
    assert verdict["passed"], verdict
    # exactly the paths renderPlate() walks
    assert verdict["checks"]["z_prime"] > 0.5
    assert verdict["checks"]["edge"]["ratio"] > 0
    assert "advice" in verdict["checks"]["edge"]
    assert verdict["n_wells"] == 96
    assert verdict["verdict"] and isinstance(verdict["failures"], list)
    # and the wells, without which the page cannot draw the plate
    assert len(verdict["wells"]) == 96

    # the two report shapes the page submits, with the real key names
    rep = services.call(
        con,
        "write_report",
        {
            "title": "Plate QC report",
            "question": "Does this plate pass?",
            "sections": [
                {"heading": "Verdict", "body": "passed"},
                {"figure": "plate", "wells": verdict["wells"], "heading": "Plate"},
            ],
        },
    )
    assert rep["written"] and not rep.get("unknown_sections"), rep
    assert rep["sections_rendered"] == 2, "a section the page sends was dropped"
    # Every read must go through `checks`; these are the shapes that
    # silently return undefined in a browser.
    for wrong in ("r.z_prime", "lastPlate.z_prime", "r.edge_ratio", "r.reasons"):
        assert wrong not in web.PAGE, f"the page reads {wrong}, which is never set"


def _tb_rows():
    """Two real M. tuberculosis proteins: a good target and a poor one."""
    return [
        {
            "accession": "P9WGR1",
            "name": "INHA_MYCTU",
            "protein": "Enoyl-[acyl-carrier-protein] reductase [NADH]",
            "genes": "inhA Rv1484",
            "length": 269,
            "ec": "1.3.1.9",
            "location": "",
            "transmem": "",
            "function": "FUNCTION: Catalyzes the NADH-dependent reduction...",
            "existence": "Evidence at protein level",
            "pdb": "4R9S;",
            "alphafold": "P9WGR1;",
        },
        {
            "accession": "P9WZZZ",
            "name": "Y9999_MYCTU",
            "protein": "Uncharacterized protein",
            "genes": "Rv9999",
            "length": 58,
            "ec": "",
            "location": "",
            "transmem": "",
            "function": "",
            "existence": "Predicted",
            "pdb": "",
            "alphafold": "",
        },
    ]


def test_target_nomination_ranks_and_shows_its_working():
    """A score with no breakdown is an oracle, and this must not be one."""
    from asili import targets

    out = targets.nominate(_tb_rows())
    assert out["n_proteins"] == 2
    best, worst = out["targets"]
    assert best["accession"] == "P9WGR1" and best["rank"] == 1
    assert worst["accession"] == "P9WZZZ" and worst["rank"] == 2

    # The total must be reproducible by hand from the components.
    assert abs(sum(best["components"].values()) - best["score"]) < 1e-9
    assert best["components"]["enzyme"] > 0
    assert best["components"]["has_structure"] > 0
    assert worst["components"]["characterised"] == 0
    assert worst["components"]["tractable_size"] == 0, "58 residues is not tractable"

    # Predictions are predictions, and the ceiling travels with them.
    assert best["evidence"] == "C" and out["evidence"] == "C"
    assert "heuristic" in out["ceiling"] and "not a probability" in out["rank_meaning"]


def test_unmeasured_homology_is_unknown_not_absent():
    """The dangerous default is scoring an unsearched protein as human-free.

    A target with a close human homologue is the commonest way an
    antibacterial becomes a toxicity finding. If the search did not run,
    the honest score is "we do not know", and the result must say which
    evidence is missing rather than quietly award the points.
    """
    from asili import targets

    unsearched = targets.nominate(_tb_rows())
    assert unsearched["summary"]["homology_searched"] is False
    for t in unsearched["targets"]:
        assert t["components"]["not_human_like"] == 0.0
        assert "human homology" in t["missing_evidence"]
        assert "essentiality" in t["missing_evidence"]

    # Searched and clean: the protein earns the points.
    clean = targets.nominate(_tb_rows(), homology={})
    assert clean["targets"][0]["components"]["not_human_like"] > 0
    assert "human homology" not in clean["targets"][0]["missing_evidence"]

    # Searched and close to a human protein: points withheld and flagged.
    close = targets.nominate(
        _tb_rows(),
        homology={
            "P9WGR1": {
                "human_hit": "Q9NWU1",
                "identity": 0.62,
                "alignment_length": 240,
                "evalue": 1e-40,
            }
        },
    )
    hit = next(t for t in close["targets"] if t["accession"] == "P9WGR1")
    assert hit["components"]["not_human_like"] == 0.0
    assert any("identical to human" in f for f in hit["flags"]), hit["flags"]


def test_essentiality_is_used_when_supplied_and_by_gene_name():
    """Real experimental data outweighs every inferred component."""
    from asili import targets

    out = targets.nominate(_tb_rows(), essential={"inhA"})
    hit = next(t for t in out["targets"] if t["accession"] == "P9WGR1")
    assert hit["essential"] is True
    assert hit["components"]["essential"] == targets.WEIGHTS["essential"]
    assert "essentiality" not in hit["missing_evidence"]

    # And a protein measured as dispensable is flagged, not merely scored.
    out = targets.nominate(_tb_rows(), non_essential={"P9WGR1"})
    hit = next(t for t in out["targets"] if t["accession"] == "P9WGR1")
    assert hit["essential"] is False
    assert any("non-essential" in f for f in hit["flags"])


def test_nomination_returns_the_whole_proteome():
    """The one rule: never hand back a shortlist.

    A shortlist of ten discards the rest on a heuristic nobody validated,
    and the discarded ones are exactly where a surprising drug comes from.
    """
    from asili import targets

    rows = _tb_rows() * 60
    for i, r in enumerate(rows):
        r = dict(r)
        r["accession"] = f"ACC{i:04d}"
        rows[i] = r
    out = targets.nominate(rows)
    assert out["n_proteins"] == 120
    assert len(out["targets"]) == 120, "the view was truncated"
    assert [t["rank"] for t in out["targets"]] == list(range(1, 121))


def test_disease_names_resolve_to_proteomes():
    """A clinician names the disease, not the organism.

    "typhoid" returning nothing is the bug that started this: a tool that
    only answers to a binomial is a tool for people who already know the
    answer.
    """
    from asili.sources import sequences

    for query, expect in [
        ("typhoid", "UP000000541"),
        ("TB", "UP000001584"),
        ("M. tuberculosis", "UP000001584"),
        ("tuberculosis", "UP000001584"),
        ("malaria", "UP000001450"),
        ("cholera", "UP000000584"),
        ("staph aureus", "UP000008816"),
        ("UP000001584", "UP000001584"),
    ]:
        pid, _label = sequences.resolve(query)
        assert pid == expect, f"{query!r} resolved to {pid}"

    assert sequences.resolve("not an organism")[0] is None
    assert sequences.resolve("")[0] is None


def test_container_scratch_never_lands_on_the_mounted_directory():
    """MMseqs2 runs as root; its scratch must not touch the host.

    Real failure, found in CI and invisible on macOS. Scratch was
    /work/tmp, inside the bind mount, so the container created
    root-owned subdirectories the host user could not open. The search
    succeeded and then the temporary-directory cleanup raised
    PermissionError, failing a run whose science was already finished.
    Docker Desktop remaps ownership, so it only ever broke on Linux.

    Two defences, both checked here: scratch lives inside the container,
    and cleanup is told not to raise if something is left behind anyway.
    """
    import inspect

    from asili import targets

    src = inspect.getsource(targets.human_homology)
    assert "/work/tmp" not in src, "mmseqs scratch is back on the bind mount"
    assert "/tmp/mmseqs" in src, "mmseqs was not given a scratch directory"
    assert "ignore_cleanup_errors=True" in src, (
        "a finished search can still fail on tidying up"
    )


def test_translation_and_strands_are_right():
    """Known answers. Everything downstream inherits an error here."""
    from asili import genome as g

    assert g.translate("ATGGCTTAA") == "MA*"
    assert g.translate("ATGGCTTAA", stop_at_stop=True) == "MA"
    assert g.reverse_complement("ATGC") == "GCAT"
    assert g.reverse_complement("AANNTT") == "AANNTT"
    assert g.transcribe("ATGC") == "AUGC"
    assert g.back_transcribe("AUGC") == "ATGC"
    assert g.kind_of("AUGGCUUAA") == "rna"
    assert g.kind_of("ATGGCTTAA") == "dna"
    assert g.kind_of("MEEPQSDPSV") == "protein"
    assert g.kind_of("") == "unknown"
    # An unreadable codon must become X, never be dropped: dropping it
    # shifts every residue after it and the result still looks valid.
    assert g.translate("ATGNNNTAA") == "MX*"
    comp = g.composition("GGCCATAT")
    assert comp["gc_percent"] == 50.0 and comp["length"] == 8


def test_an_orf_is_found_on_the_reverse_strand_with_usable_coordinates():
    """Half a bacterial genome's genes are on the other strand.

    The coordinates are the part that silently goes wrong: a reverse-strand
    hit reported in its own reading direction cannot be found again in the
    sequence the user holds. So this plants a gene, finds it, and slices
    the original sequence with the reported coordinates to prove they
    point at it.
    """
    import random

    from asili import genome as g

    random.seed(7)
    coding = [c for c, a in g.CODONS.items() if a != "*"]
    inner = "".join(random.choice(coding) for _ in range(120))
    gene = "ATG" + inner + "TAA"
    scaffold = "CCCCCCCCCC" + g.reverse_complement(gene) + "CCCCCCCCCC"

    found = g.orfs(scaffold, min_aa=100)
    assert found, "the planted gene was not found"
    o = found[0]
    assert o["strand"] == "-" and o["length_aa"] == 121
    assert scaffold[o["start"] - 1 : o["end"]] == g.reverse_complement(gene)
    assert o["protein"].startswith("M")

    # Noise must not produce ORFs: a stop appears every ~21 random codons.
    random.seed(1)
    noise = "".join(random.choice("ACGT") for _ in range(3000))
    assert not g.orfs(noise, min_aa=200), "found a 200aa ORF in random DNA"


def test_fasta_survives_the_state_real_files_arrive_in():
    """Wrapped, numbered, blank-lined and mixed-case, because that is real."""
    from asili import genome as g

    messy = ">gene1 a test\nATG GCT\n  123 TAA\n\n>gene2\nAAATTT\n"
    recs = g.read_fasta(messy)
    assert [r["id"] for r in recs] == ["gene1", "gene2"]
    assert recs[0]["sequence"] == "ATGGCTTAA"
    assert recs[0]["description"] == "a test"
    assert g.read_fasta(g.write_fasta(recs)) == recs, "round trip lost something"
    assert g.read_fasta("") == []


def test_a_live_server_refuses_abuse_without_falling_over():
    """Start the real server and send it the things that broke it.

    These are regressions from a stress test against a running node, so
    they are checked against a running node rather than against the
    handler in isolation -- the bugs were in how the socket and the
    header interact, which a unit test of the method would have missed.

    The thread-exhaustion case is the one that mattered: a client that
    announces a large Content-Length and sends nothing held a worker
    thread for ever. That is not reproduced here because waiting out the
    60-second timeout would make the suite useless; the size cap below
    is the half that can be checked quickly, and the timeout is asserted
    as a value.
    """
    import socket
    import threading
    from http.server import ThreadingHTTPServer

    from asili import web

    assert web.Handler.timeout and web.Handler.timeout <= 120, (
        "a request with no timeout can hold a worker thread for ever"
    )

    web.Handler.db = ":memory:"
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:

        def raw(payload, timeout=10):
            s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
            try:
                s.sendall(payload)
                return s.recv(200).split(b"\r\n")[0].decode(errors="replace")
            finally:
                s.close()

        # A body larger than the cap is refused at once, without the
        # server trying to allocate it.
        huge = web.Handler.MAX_BODY + 1
        line = raw(
            f"POST /api/call HTTP/1.1\r\nHost: x\r\n"
            f"Content-Length: {huge}\r\n\r\n".encode()
        )
        assert "413" in line, line

        # Malformed and hostile requests are answered, never dropped.
        for payload, expect in [
            (
                b"POST /api/call HTTP/1.1\r\nHost: x\r\nContent-Length: abc\r\n\r\n",
                "400",
            ),
            (b"GET /report/blob/" + b"z" * 64 + b" HTTP/1.1\r\nHost: x\r\n\r\n", "400"),
            (b"GET /../../../etc/passwd HTTP/1.1\r\nHost: x\r\n\r\n", "404"),
            (b"GET /" + b"a" * 9000 + b" HTTP/1.1\r\nHost: x\r\n\r\n", "404"),
        ]:
            line = raw(payload)
            assert expect in line, (payload[:40], line)

        # And it is still serving afterwards.
        line = raw(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        assert "200" in line, line
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_the_page_script_survives_being_a_python_string():
    """PAGE is a plain string, so Python eats single backslashes in it.

    Writing /\n/g in the JavaScript gives the browser a literal newline
    inside a regex, which is a syntax error that silently disables the
    entire script -- the page then renders and does nothing at all. Every
    backslash in PAGE must therefore be doubled in the source.
    """
    src = pathlib.Path(web.__file__).read_text()
    literal = src.split('PAGE = """', 1)[1].split('"""', 1)[0]
    i, bad = 0, []
    while i < len(literal):
        if literal[i] == "\\":
            if i + 1 < len(literal) and literal[i + 1] == "\\":
                i += 2  # a properly doubled backslash
                continue
            bad.append(literal[max(0, i - 40) : i + 10])
        i += 1
    assert not bad, "single backslash in PAGE, Python will eat it: " + repr(bad)


def test_the_live_trace_cannot_be_quietly_dropped(con):
    """Watching the model work is the point of the ask view.

    If the stream stops reporting steps, the page falls back to a
    spinner and the run becomes unauditable. These are the event names
    the agent emits and the page listens for; they must not drift apart.
    """
    import inspect

    emitted = inspect.getsource(agent.ask)
    for name in ("ask", "thinking", "tool", "result", "answer"):
        assert f'type="{name}"' in emitted, f"agent stopped emitting {name}"
        assert f"'{name}'" in web.PAGE, f"the page stopped listening for {name}"


def test_a_heading_badge_renders_but_a_heading_name_cannot(con):
    """The tier badge must be markup; a plant's name must never be.

    These pull in opposite directions in the same heading, which is how
    the badge came to be printed as literal <span ...> text on screen.
    One escaped argument, one trusted argument, both checked here.
    """
    from asili import report

    seed.ingest(con)
    html = report.dossier_for(con, "Artemisia annua")
    assert '<span class="tier C"' in html, "the badge should be rendered markup"
    assert "&lt;span" not in html, "the badge is being escaped into view"

    # and the escaped half still holds
    evil = report.section("<script>alert(1)</script>", "<p>body</p>")
    assert "&lt;script&gt;" in evil and "<script>" not in evil


def test_a_loose_match_is_labelled_as_one(con):
    """A record sharing one word with a question is not an answer to it.

    "viral cure for bacteria typhoid" matches several plants through a
    single word. Unlabelled, that list reads as a list of typhoid
    treatments, which the node knows nothing about. The tag is what lets
    every face say so.
    """
    seed.ingest(con)
    exact = store.search(con, "Artemisia annua")
    assert exact and all(h["match"] == "all" for h in exact)

    loose = store.search(con, "viral cure for bacteria typhoid")
    assert loose, "the fallback should still find something"
    assert all(h["match"] == "any" for h in loose)
    # and the UI must be showing the distinction, not quietly dropping it
    assert "not</b> answers" in web.PAGE


def test_a_search_phrase_cannot_conjure_a_plant(con):
    """The forgiving search must not make get_plant invent a match.

    Search falls back to matching any single word, so "no such plant"
    would otherwise match every plant through the word "plant" and
    get_plant would return the first one as though it were asked for.
    """
    seed.ingest(con)
    assert services.get_plant(con, "no such plant") is None
    assert services.get_plant(con, "plant") is None
    # but a partial genus still resolves, which is the point of the fallback
    assert services.get_plant(con, "Moringa")["species"].startswith("Moringa")


def test_the_web_server_answers_even_when_a_handler_breaks():
    """An exception in a request must become a 500, not a dropped connection.

    A dropped connection is what the browser showed as the page restarting
    itself when FTS5 raised on an ordinary search.
    """
    from asili import web

    sent = {}

    class Fake:
        _send = lambda self, body, ctype, code=200: sent.update(  # noqa: E731
            body=body, code=code
        )
        _guarded = web.Handler._guarded
        command, path = "GET", "/boom"

    Fake()._guarded(lambda: 1 / 0)
    assert sent["code"] == 500
    assert b"ZeroDivisionError" in sent["body"]

    sent.clear()
    Fake()._guarded(lambda: (_ for _ in ()).throw(BrokenPipeError()))
    assert not sent  # the browser left; no response attempted


def test_writes_survive_closing_the_connection():
    """Regression: an ingested bench result was gone on the next open.

    Python's sqlite3 opens an implicit transaction on the first write and
    commits only when asked. Commits here were manual and scattered, so
    every new write path had to remember one -- and two did not. A plate
    result recorded at tier E1 reported success, was visible on the same
    connection, and had vanished when the node was reopened. Losing a
    prediction is an annoyance; losing a lab's measurement loses something
    nobody can recompute.

    Connections are autocommit now. This test opens a real file, writes,
    closes, and reopens, because an in-memory database cannot show the bug
    at all -- which is why the offline suite missed it for so long.
    """
    import tempfile
    from pathlib import Path as _P

    from asili import bench

    with tempfile.TemporaryDirectory() as tmp:
        db = _P(tmp) / "node.db"

        con = store.connect(db)
        store.init(con)
        bench.ingest_result(
            con, "artemisinin", "P. falciparum", {"ok": True, "ic50": 2.0}
        )
        services.add_compound(con, "ciprofloxacin", mw=331.3)
        con.close()

        reopened = store.connect(db)
        assertions = reopened.execute(
            "SELECT predicate, value, evidence FROM assertion"
        ).fetchall()
        assert len(assertions) == 1, "the bench result did not survive a reopen"
        assert assertions[0]["evidence"] == "E1"
        assert assertions[0]["value"] == 2.0
        assert store.get_entity(reopened, "compound", "ciprofloxacin") is not None
        # Windows will not delete a file SQLite still holds, so the
        # temporary directory cannot be cleaned up and the test fails
        # there and only there. Close it.
        reopened.close()


def test_a_written_report_is_stored_and_addressable():
    """A report an agent writes must still be there after the node restarts."""
    import tempfile
    from pathlib import Path as _P

    with tempfile.TemporaryDirectory() as tmp:
        db = _P(tmp) / "node.db"
        con = store.connect(db)
        store.init(con)

        out = services.call(
            con,
            "write_report",
            {
                "title": "Test report",
                "question": "Does this render?",
                "db_path": str(db),
                "sections": [
                    {"heading": "Prose", "body": "One paragraph.\n\nAnother."},
                    {
                        "heading": "Numbers",
                        "table": {"headers": ["a", "b"], "rows": [[1, 2]]},
                    },
                    {"note": "A caveat.", "kind": "warn"},
                    {"figure": "roc", "scores": [1, 2, 3, 4], "labels": [1, 0, 1, 0]},
                    {"heading": "nonsense", "unrecognised_key": True},
                ],
            },
        )
        assert out["written"] and len(out["sha256"]) == 64
        assert out["sections_rendered"] == 4
        # A section the agent meant to include must never vanish quietly.
        assert out["unknown_sections"], "an unrenderable section was swallowed"
        con.close()

        reopened = store.connect(db)
        data = store.get_blob(reopened, out["sha256"])
        assert data is not None, "the report did not survive a reopen"
        text = data.decode()
        assert "<svg" in text, "the ROC figure is missing"
        assert "@page" in text, "print stylesheet missing: this cannot become a PDF"
        assert "window.print()" in text, "no print button"
        # Self-contained: a report that fetches a font or a script is one
        # that breaks offline, which is where this node is meant to work.
        assert 'src="http' not in text and 'href="http' not in text
        reopened.close()  # Windows cannot delete a file SQLite still holds


def test_charts_are_well_formed_xml_and_self_contained():
    """A malformed SVG is dropped silently by the browser, printing a blank."""
    import xml.etree.ElementTree as ET

    from asili import bench, charts

    xs = [0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0]
    ys = [bench.four_pl(x, 5.0, 100.0, 0.3010, 1.0) for x in xs]
    fit = bench.fit_dose_response(xs, ys)

    figures = {
        "dose_response": charts.dose_response(fit, xs, ys),
        "ranking": charts.ranking(
            [
                {"name": "a", "affinity_kcal_mol": -9.1},
                {"name": "b<script>", "affinity_kcal_mol": -7.0},
            ],
            highlight=["a"],
        ),
        "roc": charts.roc([1, 2, 3, 4], [1, 0, 1, 0]),
        "plate": charts.plate_heatmap({"A1": 1.0, "A2": 0.5, "B1": 0.2, "B2": 0.9}),
    }
    for name, svg in figures.items():
        assert svg, f"{name} produced nothing"
        ET.fromstring(svg)  # raises if the browser would reject it
        assert "http://" not in svg.replace('xmlns="http://www.w3.org/2000/svg"', ""), (
            f"{name} references something external"
        )
        assert "<script" not in svg, f"{name} contains script"

    # A compound name is user data and reaches the SVG: it must be escaped,
    # or one angle bracket breaks the whole figure.
    assert "&lt;script&gt;" in figures["ranking"]

    # Nothing to plot returns empty rather than a broken figure, so callers
    # do not each have to guard.
    assert charts.dose_response({}, [], []) == ""
    assert charts.ranking([]) == ""
    assert charts.roc([1, 2], [1, 1]) == ""
    assert charts.plate_heatmap({}) == ""


def test_dose_response_figure_hides_an_ic50_it_cannot_support():
    """A dashed line at an untested concentration is a figure telling a lie."""
    from asili import bench, charts

    xs = [0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0]
    weak = [bench.four_pl(x, 5.0, 100.0, 3.5, 1.0) for x in xs]
    fit = bench.fit_dose_response(xs, weak)
    assert fit["extrapolated"]

    svg = charts.dose_response(fit, xs, weak)
    assert svg
    assert "IC50" not in svg, "an extrapolated IC50 was drawn on the chart"

    good = [bench.four_pl(x, 5.0, 100.0, 0.3010, 1.0) for x in xs]
    assert "IC50" in charts.dose_response(bench.fit_dose_response(xs, good), xs, good)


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
