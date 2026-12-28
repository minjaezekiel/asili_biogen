# 01 — Scope

## The problem, stated precisely

The bottleneck in African drug discovery is **not** a shortage of molecules and
not a shortage of compute. It is that the small amount of wet-lab capacity that
exists is spent on badly-chosen experiments.

A typical African university microbiology lab can run perhaps 50–200 compound
assays a month. Deciding *which* 200 is currently done by literature reading,
supervisor intuition, and whatever compounds a collaborator happened to ship —
not because intuition is bad, but because **nobody can see the alternatives.**
A scientist choosing from the 30 compounds they know about is not making a
weak decision; they are making the only decision available.

The fix is not to replace their judgement with the machine's. It is to put the
whole searchable space in front of them, each candidate carrying an estimated
probability of working and an honest interval around it, and let them choose.
Hit rate moves from ~0.1% (random library) toward 1–10% (informed selection):
a 10–100× multiplier on capacity that already exists, with no new building.

**Three consequences, and they are binding on every design decision
downstream:**

1. **Never truncate the view.** The lab's assay budget decides what gets
   *ordered*, never what gets *displayed*. A ranked, filterable list over the
   full library, always.
2. **A score is not a probability.** "−9.2 kcal/mol" tells a bench scientist
   nothing actionable. "12% ± 7 chance of confirming at ≤10 µM" does. Producing
   the second from the first is a calibration problem, and it is the platform's
   hardest and most valuable piece of work
   ([10-bench-loop.md](10-bench-loop.md)).
3. **Human overrides are data, not noise.** When a researcher picks something
   the model ranked 4,000th and it works, that is the single most informative
   result the platform can receive — it marks exactly where the model is
   wrong. Every selection records *why* it was made, and hit rates are tracked
   per selection mode.

**That multiplier is the entire product thesis.** Everything in this repo
either serves it or should be deleted.

## What Asili Biogen is

A pipeline orchestrator, an evidence database, and an agent control plane, over
existing open-source scientific tools.

1. **Orchestrator** — Snakemake workflows in containers. Same inputs, same
   outputs, on a laptop or a cluster.
2. **Evidence store** — every claim ("compound X binds target Y with score Z")
   is a row with provenance: which tool, which version, which parameters, which
   input hash. Reproducibility is the feature that makes the output publishable
   and therefore fundable.
3. **Agent control plane** — an MCP server exposing the pipelines as tools, so
   an LLM can run design→score→refine loops without a human in each cycle.
4. **A UI** for people who do not write code, because most of the domain
   experts who matter here do not.

## What Asili Biogen is not

- **Not a new folding model, docking engine, or aligner.** Those exist, they are
  open, and they are better than anything we would write. We orchestrate them.
- **Not a replacement for a wet lab.** Every output is a hypothesis with a
  confidence, routed to a bench.
- **Not a clinical tool.** Nothing here touches patient care or diagnosis.
- **Not a pathogen engineering platform.** See [08-governance.md](08-governance.md).

## The hard truths (read before you build)

These are not caveats, they are design constraints. The architecture is shaped
by them.

**1. Docking scores are weak predictors.** Enrichment is real but modest; a
docking score of −11 kcal/mol does not mean the compound works. Consequence:
*never* rank on one score. Every workflow ends in a **consensus funnel**
(multiple orthogonal scorers, agreement required) and reports a hit *set*, not
a winner.

**2. Co-folding models predict structure better than affinity.** Boltz-2 and
AF3-like models are strong at pose and useful for triage, but recent evaluations
find they lack the energetic resolution for lead optimisation. Consequence: they
go in the **early funnel** only; lead-stage ranking needs free-energy methods or
a bench assay. Design for that boundary, do not pretend it isn't there.

**3. Nothing simulates "does this cure the disease."** Whole-cell simulation is
not a solved problem. What we *can* simulate is narrower and still useful:
whether knocking out a metabolic enzyme kills the organism (flux balance
analysis), and whether a molecule plausibly binds its protein. Consequence:
the product promises *target prioritisation and hit prioritisation*. It does not
promise efficacy prediction, and the UI must not imply it does.

**4. ADMET models fail outside their training distribution** — which includes
most plant natural products, because they are larger, more polar, and more
stereochemically complex than the drug-like sets these models were trained on.
Consequence: natural-product workflows report ADMET with an explicit
applicability-domain flag, and we prioritise building our *own* assay dataset
(Phase 5) over trusting imported models.

**5. Most plant extract activity is already published, weak, and not
reproducible.** Thousands of papers report "ethanolic extract of X shows
antibacterial activity." Nearly none isolate the active compound or control for
assay artefacts (pan-assay interference, tannins, DMSO). Consequence: the
ethnobotany pipeline is built around **isolated, structure-known compounds**,
not extracts, and carries a PAINS/aggregator filter as a hard gate.

**6. The regulatory path, not the molecule, is the long pole.** A hit found in
2027 reaches a human trial in the 2030s if everything goes well. Consequence:
the realistic near-term wins are repurposing (already-approved drugs against new
targets), diagnostics-adjacent work, and AMR surveillance — all of which the
same infrastructure supports and which the roadmap deliberately front-loads.

## Where computation helps, stage by stage

| Stage | Computation does well | Cannot do (yet) | Our answer |
|---|---|---|---|
| **Target finding** | Genome mining for essential genes with no human homologue; conservation across African clinical isolates; variant-impact prediction | Prove a target matters in a real infection | Nominate 5–10 targets with evidence dossiers; hand to partners for CRISPR knockdown validation |
| **Hit finding** | Dock millions of compounds in hours; affinity models rank plausible binders; natural-product libraries bring unmatched chemical diversity | Guarantee a docked compound binds — docking scores correlate weakly with real affinity | Funnel: docking → affinity model → short MD → assay. Every hit carries a confidence tier |
| **Lead optimisation** | Relative binding free energies to ~1 kcal/mol *in favourable cases*; generative analogues that keep the natural scaffold; ADMET flags hERG, CYP and permeability early | Predict idiosyncratic toxicity, immunogenicity, long-term safety | ADMET gate before synthesis; counter-screens written into every wet-lab protocol |
| **Cell and animal** | Genome-scale metabolic models suggest which target actually kills the pathogen; coarse host-toxicity prediction | Replace the experiment | The LIMS closes the loop: results train the models ([10-bench-loop.md](10-bench-loop.md)) |
| **Clinical** | Trial simulation; pharmacovigilance signal detection | Predict efficacy in patients | Plan the AMA and national regulatory path from programme start ([08-governance.md](08-governance.md)) |

Note the caveat inside the lead-optimisation cell. "~1 kcal/mol" is a real
result for well-behaved systems with good starting structures and adequate
sampling — it is not a general guarantee, and quoting it as one is how
computational chemistry loses the room.

## The numbers that set expectations

The median out-of-pocket cost of bringing one approved drug to market was
estimated at about **US$985 million** (Wouters et al., *JAMA* 2020), and fewer
than **one in ten** drugs entering phase I reach approval.

Most of that money is spent in the clinic, not in front of a computer. Asili
Biogen attacks the early **20–30%** of cost where African scientists can lead
without a billion-dollar laboratory — and makes the expensive later stages more
likely to succeed by sending better candidates into them.

This is the honest framing of the promise: **compress the first three to five
years of discovery — finding the target, finding a molecule that hits it,
choosing what to synthesise — into months, at a fraction of the cost, with
African biodiversity and African patients in the search from day one.** Not a
button that turns a pathogen's genome into a cure.

## The evidence ladder

**The single most important rule in the system.** Every target, compound,
plant, protocol and claim carries one of six tiers. The AI must cite it; the
interface must display it; no export may strip it.

| Tier | Meaning | Example |
|---|---|---|
| **E0** | Traditional or ethnobotanical use reported only | "Bitter leaf is used for fever in Nigeria" |
| **E1** | In-vitro or biochemical activity published | Cryptolepine kills *P. falciparum* in culture at low micromolar |
| **E2** | Animal data published | Artemisinin cures malaria in infected mice |
| **E3** | Human clinical trial data published | *Prunus africana* bark extract in benign prostatic hyperplasia |
| **E4** | Approved or marketed medicine derived | Artesunate, artemether (ACTs); reserpine |
| **C** | Computational prediction, no experimental evidence — **always labelled** | "Compound X is predicted to bind DprE1" |

This prevents the characteristic failure of AI-driven discovery: **a prediction
presented as a fact.** `C` is not a low grade on the same scale as E0–E4 — it
is a different kind of claim altogether, and the schema keeps it in its own
field so it can never be silently promoted
([02-architecture.md](02-architecture.md)).

Most of the ethnobotanical corpus is E0, and most of what this platform
generates is C. That is not a weakness in the data — it is an accurate map of
where the unexplored ground lies. **An E0 claim with a strong, independent,
cross-cultural record is the highest-value starting point on the whole
platform**: traditional evidence strong, modern evidence absent.

## Non-goals, explicitly

| Not doing | Why | Revisit when |
|---|---|---|
| Training foundation models from scratch | No data advantage, no compute budget | We have 10k+ in-house assay results |
| Molecular dynamics at scale | Expensive, slow, rarely changes the decision | A specific lead needs binding-mode confirmation |
| Human genomics, incl. sickle-cell | Different consent regime, ethics board and data-protection duty — not lower importance | Phases 0–4 proven; then a **separate programme with its own node and ethics approval** ([07-roadmap.md](07-roadmap.md)) |
| Mobile app | Users are at desks with a cluster | Field sample collection becomes a workflow |
| Kubernetes | One GPU box runs everything until it doesn't | Three institutions share one deployment |
| Our own auth system | A liability, not a feature | Never — use an IdP |
