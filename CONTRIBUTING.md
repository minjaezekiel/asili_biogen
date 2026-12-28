# Contributing

Apache-2.0 licensed. No copyright assignment, no CLA. Sign off your commits
(`git commit -s`) to certify the [DCO](https://developercertificate.org/).

By taking part you agree to the [Code of Conduct](CODE_OF_CONDUCT.md). It is
short, and it exists because this project needs botanists, pharmacists and
community representatives as much as it needs programmers.

Contributing under Apache-2.0 means you grant a patent licence covering your
contribution, alongside the copyright licence. That is the point of the
licence and the reason it was chosen over MIT: it protects everyone
downstream, including you.

## Run it

```bash
git clone https://github.com/minjaezekiel/asili_biogen && cd asili_biogen
pip install -e .
python tests/test_asili.py            # must pass before you open a PR
ruff check asili/ tests/ && ruff format asili/ tests/
```

That suite is offline, needs nothing but PyYAML, and finishes in under a
second. There is no excuse for opening a PR without having run it.

```bash
pip install -e ".[dock]"
python tests/known_answers.py         # live: RCSB + a container runtime
```

The known-answer suite is separate because it is slow and needs the network
and Docker. It **skips rather than fails** when there is no container
runtime, so you can run it on a locked-down machine and still learn
something. CI runs it on every pull request, so you do not have to — but if
you touch `dock.py`, `runner.py` or `sources/`, run it yourself first.

No pytest, no tox, no fixtures. When the tests outgrow asserts in `__main__`,
we will add a framework — not before. Formatting is `ruff format`, so there is
nothing to discuss in review about style.

### What CI will check

Pull requests are gated on: the unit suite across **Ubuntu, macOS and
Windows** on Python 3.10 and 3.13; a CLI smoke test run from *outside* the
source tree against the installed wheel, which is what catches a data file
missing from the package; `ruff check` and `ruff format --check`; the
optional extras installing and working; and the live known-answer tests.
If you cannot reproduce a CI failure locally, say so in the PR rather than
pushing blind retries — a failure only CI sees is usually a packaging bug
and is worth understanding.

## What a test is for here

Tests are not coverage theatre. Write one when a mistake would be **silent**
— wrong numbers, a missing safety flag, a governance gate that stopped
firing. Skip it for a one-line passthrough.

Three kinds earn their place in this repo:

| Kind | Example |
|---|---|
| **Arithmetic a human would trust blindly** | `test_dosing_arithmetic`, `test_dmso_blocker_refuses_a_meaningless_plate` |
| **A rule that must hold everywhere** | `test_predictions_are_labelled_C`, `test_seed_loads_and_stays_unverified` |
| **An architectural boundary** | `test_dispatch_lives_in_services_not_in_a_face` — it reads the source and fails if a face imports another face |

**A regression test names the incident in its docstring.** Example: a live
model read `"destructive_bark"` and advised harvesting roots instead, which
this node classifies as destructive. The fix made the tool output carry its
own vocabulary, and `test_sustainability_answer_carries_its_own_meaning`
records why. Someone deleting that field a year from now will learn what it
was for.

## Docstrings

Every public function has one, and it explains **why**, not what — the
signature already says what. Current coverage is 100% of public API.

- State the **ceiling** of anything approximate. `assay_plan` says what its
  DMSO check is for; `derivatise` says it returns suggestions, not generated
  structures. A reader must not have to run the code to learn its limits.
- Mark deliberate simplifications with a `ponytail:` comment naming the
  ceiling *and* the upgrade path, e.g. SQLite instead of Postgres, keyword
  polarity inference instead of RDKit logP.
- Write for someone who will maintain this after you have moved on, on
  another continent. Boring and explicit beats clever.

## Where things go

| Change | Where |
|---|---|
| Scientific logic | `asili/services/` — **the project**. Never in a CLI or MCP handler |
| A new upstream data source | `asili/sources/<name>.py`, declaring `LICENCE` and `REDISTRIBUTABLE` |
| A pipeline | `workflows/` — Nextflow if nf-core already solves it, else Snakemake |
| A plant record | `data/seed/plants.yaml` — see below |

If `asili/api/`, `asili/mcp/` or `asili/cli.py` grows past a few hundred lines,
logic has leaked upward. Push it back down. See
[docs/02-architecture.md](docs/02-architecture.md).

## Three rules that are not style preferences

**1. Every claim carries an evidence tier.** `store.add_assertion()` takes the
tier as a required positional argument with no default, deliberately. `C` means
computational prediction and is a different kind of claim from E0–E4, not a
lower grade. See [docs/01-scope.md](docs/01-scope.md).

**2. Derive, do not trust.** A record's claim about itself is not evidence
about itself. `seed.harvest_concern()` computes destructiveness from the plant
part, ignoring any `harvest_concern` the record asserts. Prefer this pattern.

**3. Governance lives in `services/`, below every interface.** A consent check
or dual-use gate in a CLI or MCP handler can be bypassed by calling the layer
underneath. See [docs/08-governance.md](docs/08-governance.md).

## Contributing plant records

The most valuable contribution, and the one with real obligations.

- Records land with `verified: false`. Promoting one to `true` requires a
  **named reviewer** who has checked it against primary literature.
- `consent_status` is mandatory. Published-literature records are
  `published_literature`. **Field records collected with healers or
  communities require `pic_obtained` and an `abs_agreement` reference**, and
  the community named as a contributor — this is Nagoya Protocol and national
  ABS law, not etiquette.
- Toxicity and interaction fields absent means *unknown*, never *safe*.
- Prefer a renewable plant part. If a record uses bark or root where leaves or
  seeds would serve, say so in `teaches`.

## The most valuable thing you can contribute

**A verified SMILES string for a seed compound.**

Most records in `data/seed/plants.yaml` have no structure, so extraction
planning falls back to guessing polarity from the compound's *name*. With a
structure it uses computed logP, and PAINS screening and synthetic
accessibility become available for that molecule.

We deliberately did **not** fill these in from memory. A plausible-but-wrong
SMILES produces a confidently wrong logP, which is worse than no logP: the
fallback announces that it is guessing, while a bad structure does not.

To add one: cite the primary literature or a database entry (PubChem CID,
ChEMBL ID) in the record, and leave `verified: false` until a named reviewer
has checked it.

## What we will not merge

Reimplementations of tools that already exist (aligners, docking engines,
folding models, viewers), a second database server, a workflow engine beyond
the two we have, or anything in the exclusions list in
[docs/08-governance.md](docs/08-governance.md).
