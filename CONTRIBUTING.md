# Contributing

MIT licensed. No copyright assignment, no CLA. Sign off your commits
(`git commit -s`) to certify the [DCO](https://developercertificate.org/).

## Run it

```bash
git clone <repo> && cd asili_biogen
pip install -e .
python tests/test_asili.py      # must pass before you open a PR
```

No pytest, no tox, no fixtures. When the tests outgrow asserts in `__main__`,
we will add a framework — not before.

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

## What we will not merge

Reimplementations of tools that already exist (aligners, docking engines,
folding models, viewers), a second database server, a workflow engine beyond
the two we have, or anything in the exclusions list in
[docs/08-governance.md](docs/08-governance.md).
