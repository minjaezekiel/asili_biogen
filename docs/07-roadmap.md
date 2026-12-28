# 07 — Roadmap

Eight phases. Each has **one demo that proves it** and **one kill criterion**
that says when to stop. A roadmap without kill criteria is a wish list.

Estimates assume one to two competent developers, not a team.

---

## Phase 0 — Ship something a stranger can run (code-first)

**Decision: build and publish first, find partners through the artefact.**

The alternative — secure a lab and a disease before writing code — is the
standard advice for a *drug programme*. This is not a drug programme, it is
**infrastructure**, and the two sequence differently. Infrastructure earns
collaborators by existing. A working offline genomics node that a researcher in
Kisangani can `docker compose up` is a more persuasive argument to a lab than
any proposal document, and it is useful to that researcher whether or not a
partnership ever happens.

The risk being accepted, stated honestly so it can be watched: without a bench
feedback loop, the platform cannot calibrate, cannot learn, and cannot prove it
beats chance. Phases 1–3 are unaffected — they are data and tooling, and they
stand alone. Phases 4 and 7 are where the absence bites, because
[10-bench-loop.md](10-bench-loop.md) needs real assay results to exist at all.

**Mitigation: make the loop easy to join rather than mandatory.** Ship the LIMS
ingestion path with the rest of the code. Any lab anywhere can drop a plate
reader CSV into their own node, and — if they opt in — contribute outcomes back
to a shared, consent-governed calibration set. **Done:** `asili/bench.py` and
`asili ingest`, with the QC gate, curve fitting and E1 assertions described in
[10-bench-loop.md](10-bench-loop.md). A lab needs no partnership, no account
and no network to use it. A hundred labs each contributing
forty results is a better dataset than one partner contributing two hundred,
and open source is the only way to reach a hundred labs.

> **Demo:** a public repo under Apache-2.0 that a stranger clones, runs, and
> gets a real answer from in under thirty minutes.
> **Kill:** none. Shipped code that works is not a failure mode.

### What open-sourcing changes

- **The validation harness stops being optional and becomes the credential.**
  This is the one argument from before that gets *stronger* here. A partner lab
  might take your word for it; a stranger on the internet will not. Published
  enrichment numbers — ROC-AUC, EF1%, reproducible from a one-line command —
  are how an unknown project earns an unknown user. Put the badge in the
  README. A screening tool with unmeasured enrichment gets starred and never
  used.
- **Reproducibility becomes the headline feature.** Pinned container digests
  and citable dataset releases ([09-nodes.md](09-nodes.md)) matter far more
  when users are strangers who cannot ask you what version you ran.
- **Governance can no longer rely on the licence.** Apache-2.0 has no
  field-of-use restriction, by design, and adding one would make it non-free
  and kill adoption. So the dual-use gates in
  [08-governance.md](08-governance.md) must be **technical defaults in the
  code** and **norms in the community**, not terms in a file. Ship them on by
  default, document why, and make disabling them a deliberate, logged act.
- **Apache-2.0 is the pick.** Permissive, so a stranger can use and
  commercialise it freely, but with an **express patent grant** and patent
  retaliation, which MIT lacks. That matters in a domain whose endgame is
  patents, and it is what institutional legal teams look for. Relicensed from
  MIT early and deliberately: with effectively one copyright holder the change
  costs nothing, whereas after a year of outside contributions it needs every
  contributor's agreement and often never happens. GPL was never a candidate —
  it would deter the institutional and pharmaceutical users who need to link
  this into private pipelines.

### Repo hygiene that decides whether strangers stay

Cheap, and the difference between a repo people use and one they bookmark:

`LICENSE` (Apache-2.0) · `NOTICE` · `CONTRIBUTING.md` · `CODE_OF_CONDUCT.md` ·
DCO sign-off rather than a CLA (lower friction, no copyright assignment) ·
a `good-first-issue` label with five real ones · CI that runs the known-answer
tests on every PR · and a `CITATION.cff`, because your users are academics and
citation is how they pay you.

### Partners, in parallel rather than first

Keep the outreach running alongside the build, not ahead of it — now with
something to show. KEMRI (Kenya), Noguchi (Ghana), NICD (South Africa), MRC
Unit The Gambia, Ifakara (Tanzania), Makerere, H3ABioNet nodes.

When a lab does arrive, the disease choice still matters and the same logic
applies: pick for **assay tractability**, not burden. Drug-resistant
*Klebsiella* and *Acinetobacter* give fast, cheap MIC assays and urgent need;
*M. tuberculosis* is slow-growing and harder; schistosomiasis and leishmaniasis
are neglected, under-competed, and have usable phenotypic screens.

---

## Phase 1 — Library of Life node (4–6 weeks)

The first thing worth having on its own, independent of any AI: **a national
mirror that works when the internet does not.**

- **SQLite + content-addressed blob store** — shipped. Not Postgres: see
  "What actually ships: SQLite first" in
  [02-architecture.md](02-architecture.md). Postgres remains right for a
  shared national node (T2) and is what `compose.yaml` will provide, but
  requiring it up front would mean requiring Docker, and that contradicts
  Phase 0's demo of a stranger running this in under thirty minutes.
- Mirror modules for the Phase 0 pathogen's genomes, UniProt, AlphaFold DB
  subset, ChEMBL, ANPDB/SANCDB — **structures done**
  (`asili/sources/structures.py`, AlphaFold DB + RCSB, content-addressed and
  cached); genome and compound mirrors not started
- Full-text search — shipped, SQLite FTS5. **Sequence search (MMseqs2 index)
  not started**, and it is the gap that blocks W1 and therefore Phase 2.
- A web page with a search box — shipped (`asili/web.py`, stdlib only)

> **Demo:** pull the plug on the internet. Search 10,000 pathogen genomes and
> fetch a structure, at local-disk speed. This demo is why institutions sign
> up.
> **Kill:** none. Even if everything else fails, a working offline mirror is a
> real contribution to every institution that hosts one.

---

## Phase 2 — Target nomination (6–8 weeks)

Workflow W1. Genome in, ranked druggable targets out.

> **Demo:** feed *M. tuberculosis* H37Rv and have InhA and DprE1 appear in the
> top 20 without being told. Known-answer test in CI.
> **Kill:** cannot recover known targets after a month of tuning → the
> essentiality/druggability signal is too weak; drop to curated target lists
> (TDR Targets) and skip to Phase 3.

---

## Phase 3 — Screening funnel + validation harness (8–10 weeks)

Workflow W2, and the decoy-enrichment harness that makes any of this
believable.

Build the harness **first**. A screening pipeline whose enrichment you have
never measured is a random number generator with a progress bar.

> **Demo:** on a DUD-E-style benchmark, report ROC-AUC and EF1% that beat
> random by a stated margin, for a target class relevant to the Phase 0
> disease.
> **Kill:** enrichment indistinguishable from random after tuning → the funnel
> is wrong. Narrow to repurposing only (DrugBank, ~4,000 approved drugs), where
> hit rates are far higher and a hit is immediately actionable.

---

## Phase 4 — First real shortlist (ongoing from here)

Run Phases 2–3 against the Phase 0 disease. Hand the partner lab 40 compounds.
Wait. This takes months and it is not optional.

> **Demo:** assay results — *any* results — written back as assertions. Even
> 0/40 hits is a success here: it is the first closed loop, and a negative
> result you trust is worth more than a positive you don't.
> **Kill:** no lab anywhere has ingested results after a year of the code being
> public → the loop is not going to close by itself. Either commit to securing
> one partner directly, or accept the platform as a prioritisation and
> surveillance tool and stop promising calibration it cannot deliver.

---

## Phase 5 — Herb to lead (8–12 weeks)

Workflow W3, plus the extraction and fractionation planner, plus the plant
knowledge graph with evidence grading and consent provenance.

Do this *after* Phase 4, not before. The natural-products pipeline reuses the
entire screening funnel; building it first means debugging two unvalidated
systems at once.

> **Demo:** given *Artemisia annua* and "fever," rank artemisinin highly from
> traditional-use input alone, with its mechanism and extraction route. Then
> run it on a plant whose chemistry is *not* in the training literature and
> see if the output survives a pharmacognosist's review.
> **Kill:** a domain expert reads ten outputs and finds them uninformative →
> the ethnobotanical prior is too noisy; retreat to the curated compound
> screening in Phase 3 using ANPDB as just another library.

---

## Phase 6 — The agent (4 weeks)

The MCP server and the bounded loop. Short, because
[02-architecture.md](02-architecture.md)'s one rule means this is an adapter,
not a system.

> **Demo:** an agent runs an overnight campaign — target → screen → analogue
> design → rescore → shortlist — and produces a report a scientist agrees with
> after checking the provenance chain.
> **Kill:** outputs are fluent and wrong → tighten bounds, reduce the tool
> surface, or drop the agent and keep the pipelines. The pipelines are the
> product; the agent is leverage on it.

---

## Phase 7 — Learn from the bench (continuous, and the whole point)

Built on the LIMS loop in [10-bench-loop.md](10-bench-loop.md) — which is a
Phase 4 dependency, not a Phase 7 one: the ingestion path must exist before the
first shortlist goes out, or the first results will not come back.

Every assay result returns as an assertion. Once there are a few hundred,
retrain a Chemprop model on **your own data**. This is the only step that
compounds: public models are available to everyone, but a model trained on
African isolates assayed in African labs is an asset nobody else has and
nobody else can easily build.

> **Demo:** an in-house model beats the public one on your own held-out assay
> data.
> **Kill:** none. If you reach here, the platform works.

---

## Phase 8 — Federation (when a second institution asks)

Second national node, cross-node query, shared assertions under a governance
agreement. See [09-nodes.md](09-nodes.md).

Do not build federation before someone asks for it. Distributed systems built
on speculation are the most expensive kind of wrong.

---

## What is deliberately late

**Sickle-cell disease and human genetics.** The burden is enormous (~515,000
affected births a year, overwhelmingly in sub-Saharan Africa) and the case for
African-led work is overwhelming — gene therapies that cost millions per
patient are not a solution for the population that carries the disease.

It is still phased late, for a reason that is about feasibility and not
importance: human genomic data carries a completely different consent regime,
ethics-board requirement, data-protection obligation and clinical-partnership
structure from pathogen work. Mixing the two in one system before either is
proven risks the governance failure sinking the science.

The architecture does not preclude it — `entity` and `assertion` hold human
targets as readily as bacterial ones, and sickle-cell has unusually
well-defined molecular targets (HbF induction, polymerisation inhibition) that
suit this exact pipeline. Open it as a **separate programme with its own ethics
approval and its own node**, once Phases 0–4 have shown the machinery works.

## Sequencing summary

| Phase | Weeks | Output |
|---|---|---|
| 0 Ship it | — | Public Apache-2.0 repo, runnable by a stranger |
| 1 Library node | 4–6 | Offline mirror + search |
| 2 Targets | 6–8 | W1, known-answer tested |
| 3 Screening | 8–10 | W2 + enrichment harness |
| 4 First shortlist | months | Assay results in the DB |
| 5 Herbs | 8–12 | W3 + extraction planner |
| 6 Agent | 4 | Bounded MCP loop |
| 7 In-house models | continuous | The compounding asset |
| 8 Federation | on demand | Second node |

Roughly a year to Phase 6 for one or two developers, with Phase 4's duration
set by biology rather than by you.
