# 00 — Design principles

Six principles. Each one is enforced somewhere in the code or the schema,
because a principle with no enforcement point is decoration.

| Principle | Enforcement point |
|---|---|
| **Offline-first** | Workflows make no network calls; they read pinned local snapshots ([09-nodes.md](09-nodes.md)) |
| **Open by default, gated where it matters** | Gates exist only for dual-use design actions and the transition to lab work ([08-governance.md](08-governance.md)) |
| **Reproducible to the byte** | `run` pins container digest, parameters, seed, input hashes, model version ([02-architecture.md](02-architecture.md)) |
| **Agent-driven, human-governed** | AI proposes, ranks, explains; a named human signs anything physical ([06-agent-mcp.md](06-agent-mcp.md)) |
| **Sovereign and shared** | Federation shares queries and results, not raw data ([09-nodes.md](09-nodes.md)) |
| **Built to be owned** | No proprietary dependency an African institution cannot afford after the donors leave — see below |

The first five are already load-bearing elsewhere in these docs. The sixth is
the one with teeth that have not yet been shown, so it gets the rest of this
page.

---

## Built to be owned

> *No proprietary dependency that an African institution cannot afford after
> the donors leave. Training African engineers is part of the architecture.*

This is the principle that quietly kills popular choices, and it has to be
checked at dependency-selection time or it is worthless. Two tests:

**Test 1 — the donor test.** If the grant ends tomorrow, does this component
keep working? A cloud API with a per-call price fails. A model served only
behind someone's inference endpoint fails. A commercial licence renewed
annually fails.

**Test 2 — the commercialisation test.** This is the one people miss. If an
African institution develops a medicine using this platform and wants to
license or sell it, does any dependency's terms forbid that? **A non-commercial
licence anywhere in the chain means the platform cannot deliver the thing it
exists to deliver.**

### Licences as architecture

| Component | Licence | Verdict |
|---|---|---|
| **Boltz-2** | MIT — code, weights **and** training data; explicitly free for academic *and commercial* use | **Default** structure/affinity model |
| **AlphaFold 3** | Code Apache-2.0; **weights CC-BY-NC-SA, non-commercial only, and the restriction extends to outputs** | **Optional extra, never a dependency.** Academic nodes only, flagged in the UI, and any assertion derived from it is tagged so a commercialisation review can find it |
| **AlphaFold DB** (the 200M predicted structures) | CC-BY-4.0 | Fine — mirror freely. Distinct from AF3 the model |
| **ESMFold / ESM-2** | MIT | Fine — fast fallback |
| RDKit, AutoDock Vina, REINVENT4, GROMACS, OpenMM, Nextflow, nf-core, Snakemake | BSD / Apache-2.0 / LGPL / MIT | Fine |
| **Asili Biogen itself** | Apache-2.0 | Anyone may use, fork and commercialise it, including African institutions after the donors leave — which is the point of this principle. The patent grant protects them specifically: a contributor cannot later assert a patent against the users of code they contributed |
| **CARD** | Free academic; separate commercial licence | Flagged — usable, not bundled |
| **DrugBank** | Open subset; full data paid | Open subset only |
| **GISAID** | Access agreement, no redistribution | Supported, never bundled |

The AlphaFold 3 line is the important one and it is counter-intuitive, because
AF3 is the better-known model and its code *is* Apache-2.0. The weights are
not, and the terms reach the **outputs** — meaning a structure predicted with
AF3 carries a licence cloud onto every lead derived from it. For a platform
whose stated purpose is African-owned medicines, that is disqualifying as a
default. **Boltz-2 is the default precisely because MIT covers code, weights
and training data.**

Verify every one of these before depending on it. Licence terms change, and
this table will go stale.

### Hardware and operations

- **Commodity hardware.** One GPU workstation, not a vendor appliance.
- **No cloud lock-in.** S3-compatible storage means MinIO on a local disk;
  Postgres means Postgres, not a managed-only variant.
- **Runs degraded.** If the GPU dies, the CPU paths still work slower. If the
  internet dies, everything works ([09-nodes.md](09-nodes.md)).

### Training as architecture

"Training African engineers is part of the architecture" has concrete
consequences for how the code is written, not just for who is hired:

- **One language for the scientific layer** (Python). A polyglot codebase
  triples the onboarding cost, which is a maintainer problem before it is a
  learning problem.
- **Boring over clever.** The code will be maintained by people who did not
  write it, on a different continent, after the original authors have moved
  on. Every clever abstraction is a tax on that person.
- **Docs are a deliverable, not a chore** — including the hard truths in
  [01-scope.md](01-scope.md). A new engineer who learns the field's real limits
  from the repo is more valuable than one who learns to run the pipeline.
- **The known-answer tests are the teaching tool.** They state what good output
  looks like, executably.
