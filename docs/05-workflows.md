# 05 — Workflows

Workflow IDs are stable and do not imply order. Grouped by what they serve:

| Group | Workflows |
|---|---|
| **Pathogen → molecule** | W1 targets · W2 screening |
| **Trees and herbs** | W3 herb-to-lead · W3b extraction · W3c improvement · W8 herb–drug interaction |
| **Beyond small molecules** | W4 phage · W5 CRISPR · W6 epitopes |

Each is a workflow under `workflows/` — Nextflow where nf-core already solves
it, Snakemake for our own glue ([03-stack.md](03-stack.md)) — every step a
container, every output an assertion with provenance.

A shared principle runs through all of them: **the funnel narrows by
orthogonal evidence, not by one score.** A compound survives a stage only if
methods that fail differently agree. That is the only defence against the
weakness of any individual scorer ([01-scope.md](01-scope.md), hard truth #1).

---

## W1 — Pathogen to target

**In:** a genome (FASTA or an accession). **Out:** ranked protein targets with
structures.

```
genome
  → Bakta                    annotate: genes, products, CDS
  → DIAMOND vs UniProt       assign orthologues, transfer function
  → CARD/RGI + AMRFinderPlus flag resistance genes
  → DEG/OGEE orthology       essentiality: is it required for growth?
  → COBRApy FBA              in-silico knockout on a metabolic model
  → human proteome BLAST     SELECTIVITY GATE: drop close human homologues
  → AlphaFold DB lookup      structure (fold with ESMFold only on a miss)
  → fpocket / P2Rank         is there a pocket worth binding?
  → rank
```

**Ranking** combines essentiality, pocket druggability, human-homology
distance, conservation across clinical isolates (a target that varies is a
target that escapes), and existing chemical matter in ChEMBL.

Decisions worth knowing:
- **Human-homology filtering is a gate, not a score.** A toxic drug is not a
  drug. Reject, don't penalise.
- **AlphaFold DB lookup before folding.** Most targets are already predicted.
  Folding what exists is the most common way to waste a GPU-week.
- **FBA needs a metabolic model**, which exists for maybe 50 organisms. When
  there isn't one, essentiality falls back to orthology transfer and the
  confidence field says so.

---

## W2 — Target to hits (virtual screening)

**In:** a target structure + a compound library. **Out:** *every* compound in
the library, ranked, with a calibrated probability and the depth it was
assessed to — plus a proposed order sized to the lab's capacity, which the
scientist is free to change.

The funnel below narrows **compute**, not the **view**. Running GNINA on 10⁸
compounds is impossible; hiding those 10⁸ from the scientist is a choice, and
the wrong one.

```
library (10⁴ – 10⁸)
  → RDKit filters            drug-likeness, PAINS, aggregators, reactive groups
  → pharmacophore / 2D sim   cheap prefilter against known actives
  ── 10³ – 10⁵ ──
  → QuickVina-W / Vina       fast docking   [IMPLEMENTED: asili/screen.py]
  ── 10³ ──
  → GNINA 1.3 CNN rescore    orthogonal scoring function
  → Boltz-2 affinity         orthogonal again (triage only — see below)
  ── 10² ──
  → ADMET-AI                 absorption, toxicity, hERG, with domain flag
  → AiZynthFinder            can a chemist make or buy it?
  → Butina clustering        DIVERSITY: don't buy 40 copies of one scaffold
  ── proposed order, sized to the lab ──

every compound keeps its row, at whatever depth it reached:
  depth=0 filtered   "PAINS match: catechol"      — no score, reason given
  depth=1 2D-screen  P(hit) 0.4% [0.1–2%]         wide interval, cheap estimate
  depth=2 docked     P(hit) 3%   [1–8%]
  depth=3 rescored   P(hit) 12%  [5–22%]          full funnel
```

**Implemented so far:** receptor fetch from AlphaFold DB or the PDB with
caching and confidence (`get_structure`), docking-box selection
(`binding_site`), ligand preparation, and Vina invocation through the
container runner (`dock_compound`). Three honest limits are built into the
output rather than left to a reader:

- A box defined by a **bound ligand** is trustworthy — the crystallographer
  showed you the site. With no ligand the box covers the whole protein, and
  the result carries a `BLIND DOCKING` warning saying the scores are far less
  reliable and the pocket should be found properly first.
- Solvent, ions and crystallisation additives are excluded before choosing a
  ligand to centre on. Centring a box on a sulfate because it was the first
  HETATM is a silent, plausible-looking error.
- Every docking result repeats that **a score is not an affinity**, and is
  tagged evidence tier `C`.

Decisions worth knowing:

- **Nothing is deleted, only de-prioritised.** A compound dropped at the PAINS
  filter keeps a row saying *why*. The UI must distinguish **"scored low"**
  from **"never assessed"** — collapsing those two is how a platform silently
  buries the thing that would have worked. A scientist who disagrees with a
  filter can promote a compound back into the funnel, and that override is
  recorded.
- **Deeper assessment on demand.** Any compound, at any depth, can be pushed
  through the full funnel on a click. Depth is a budget decision, not a verdict,
  and the scientist is allowed to spend the budget differently than the
  pipeline did.
- **The proposed order is a default, not an output.** The platform sizes a
  selection to the lab's monthly capacity and pre-ticks it. Every tick is
  editable. A shortlist of 500 that nobody tests is a failed run; a shortlist
  of 40 that the scientist could not argue with is a worse one.
- **Diversity clustering is non-negotiable.** Score-ranked lists collapse onto
  one scaffold, so one bad assumption kills the whole batch. Pick the best
  member of each of the top *N* clusters.
- **Boltz-2 is triage, not lead-ranking.** It is fast and good at pose, and
  recent evaluation finds it lacks energetic resolution for lead
  identification. Use it to narrow; do not let it pick the winner. (The
  "Boltzina" approach — Vina poses scored by Boltz-2's affinity head — is the
  cost-effective middle, since Boltz-2 full inference runs ~20 s/compound/GPU.)
- **Always run a decoy control.** Spike known actives and property-matched
  decoys (DUD-E/DEKOIS style) into every screen and report enrichment. A
  pipeline that cannot recover known actives is not telling you anything about
  unknown ones. **This single check separates real work from expensive noise.**

---

## W3 — Herb to lead

> *"...the fruit thereof shall be for meat, and the leaf thereof for
> medicine."* — Ezekiel 47:12, echoed in Revelation 22:2, *"the leaves of the
> tree were for the healing of the nations."*

Taken seriously, that means treating the continent's flora as what it
empirically is: **the most field-tested chemical library on Earth, curated by
generations of healers.** Artemisinin from *Artemisia annua* and quinine from
*Cinchona* are the proof that the curation works.

This pipeline honours the conviction and the science at once. It starts from
the traditional use, identifies the molecules responsible, makes them stronger
and safer and reproducible — and insists on credit and benefit returning to the
communities who kept the knowledge alive
([08-governance.md](08-governance.md)).

It takes an ethnobotanical claim and turns it into a testable molecular
hypothesis — or honestly reports that it cannot.

```
plant + traditional use
  → WFO/POWO name resolution       the species is probably recorded under 3 names
  → Dr. Duke / LOTUS / ANPDB       known constituent compounds
  → literature + ChEMBL            any measured activity already?
  ↓
  → RDKit NP-likeness + PAINS      drop tannins, quinones, assay artefacts
  → target prediction              SEA / SwissTargetPrediction-style, +
                                   similarity to ChEMBL actives
  → dock against W1 targets        does the mechanism hold up?
  ↓   [a plausible active compound]
  → REINVENT4                      generate analogues: keep the pharmacophore,
                                   fix the liabilities
  → AiZynthFinder                  semi-synthesis from the natural scaffold
  → W2 funnel                      score the analogues
  ↓
  → W3b sourcing + extraction      GBIF range, part used, season, solvent
                                   cascade, yield estimate, IUCN status
```

Why the last step matters as much as the chemistry: a lead from a plant that
grows in one threatened forest patch is not a medicine, it is a conservation
problem. **IUCN Red List status is a hard gate** — if a hit comes from a
threatened species, the output must be a synthesis route or a cultivation plan,
never a harvest plan.

Decisions worth knowing:

- **Compounds, not extracts.** An extract is a hundred compounds and a
  publication bias. The pipeline works on isolated, structure-known molecules.
  Where only extract data exists, the output is "candidate for
  bioassay-guided fractionation" — a wet-lab task, correctly named.
- **PAINS filtering is strict here**, because plant chemistry is full of
  promiscuous binders that light up every assay and have killed years of
  effort in well-funded labs. *Implemented:* `compound_properties(smiles)`
  runs RDKit's 480-entry PAINS catalogue. A clean result is reported as weak
  evidence, never as a clearance — the detergent control runs regardless.
- **ADMET carries an applicability-domain flag.** Natural products sit outside
  most ADMET training distributions. Reporting a confident number there is
  lying with a decimal point.
- **Traditional use is a prior, not a conclusion.** A strong, independently
  repeated ethnobotanical record across unrelated communities is real Bayesian
  evidence and should raise a compound's rank. It is not proof, and the system
  records which communities the record came from — attribution is both a
  scientific and a legal requirement
  ([08-governance.md](08-governance.md)).

---

## W3b — Extraction and fractionation planning

A molecule you cannot obtain is not a lead. W3 ends by answering *how do we get
this compound in hand*, which for a plant is a wet-lab design problem with a
literature-shaped answer.

```
plant part + target compound class
  → polarity / logP / pKa from RDKit    what solvent system can hold it
  → literature precedent (same genus,
    same compound class)                what has worked before
  → solvent cascade proposal            hexane → DCM → EtOAc → MeOH → water
  → fractionation plan                  VLC / column / prep-HPLC, with a
                                        bioassay-guided decision tree
  → analytical plan                     TLC Rf targets, HPLC-UV conditions,
                                        LC-MS adducts and expected m/z
  → yield + mass-balance estimate       how much dried plant material is
                                        needed for one assay plate
  → green-chemistry note                ethanol/water before chlorinated
                                        solvents, because what a lab can
                                        safely source and dispose of in
                                        Kisangani is not what Basel assumes
```

### The solvent-matching engine

Traditional preparations encode centuries of solvent selection. Water
decoctions pull sugars, tannins, saponins and alkaloid *salts*; palm-wine and
alcohol macerations pull free alkaloids and flavonoids; a chewing stick is a
slow aqueous extraction performed in the mouth. The engine predicts each known
constituent's logP and pKa, compares it against what the traditional
preparation would actually have extracted, and proposes a laboratory protocol
that **reproduces the healer's method and then improves on it**.

| Method | Best for | Why the engine picks it |
|---|---|---|
| Decoction / infusion (water) | Polar: hypoxoside, strictosamide, saponins, amino acids | Matches traditional use; cheap; safe; the route to a standardised herbal medicine |
| Maceration / percolation (ethanol–water) | Alkaloids, flavonoids, phenolics — cryptolepine, kolaviron | Broad-spectrum; alcohol recoverable; scales to GMP |
| Acid–base partition after acidified alcohol | Alkaloid enrichment — palmatine, voacangine, reserpine | **10–50× enrichment of the active class in a single step.** Highest value per unit of effort in the whole table. *Implemented:* proposed only when a structure shows a protonatable nitrogen, and it distinguishes an aliphatic amine (pKa ~9–11, the partition works) from a pyridine-type nitrogen (pKa possibly <1, it may not). Caffeine looks like an alkaloid by substructure and behaves like a neutral compound; presence of nitrogen is the wrong question, strength is |
| Soxhlet, ultrasound- (UAE) or microwave-assisted (MAE) | Lower-polarity: artemisinin, limonoids, paradols | Fast, and **low solvent consumption — which matters because solvents are imported and expensive** |
| Supercritical CO₂ | Lipophilic actives with no solvent residue | Clean label for pharmaceutical standardisation; equipment shared at hub nodes |
| Liquid–liquid partition (hexane → DCM → EtOAc → butanol → water) | Bioassay-guided fractionation | Splits crude extract into polarity bands so the assay can locate the activity |

The solvent-economics column is not a footnote. A protocol that assumes cheap
chlorinated solvent is a protocol that will not be run; UAE and MAE are chosen
partly because they are frugal.

Two things this must output, because they are what actually stop projects:

- **Mass balance.** "You need 4 kg of dried leaf for 10 mg of pure compound" is
  the single most useful sentence the platform can produce, and it is usually
  discovered after a year of fieldwork instead of before.
- **Standardisation route.** A reproducible extract — defined marker compound,
  defined assay, defined concentration — is what turns a traditional preparation
  into something a regulator and a clinical trial can accept. That, not
  novelty, is the realistic path for most plant medicines.

### Evidence tiers

Every plant-use claim in the graph carries a tier from the **canonical evidence
ladder** ([01-scope.md](01-scope.md)) — E0 through E4 for experimental
evidence, `C` for anything this platform predicted. Without it the knowledge
graph becomes a laundered rumour mill.

Most of the ethnobotanical corpus is **E0**. A strong, independently repeated
cross-cultural E0 record with no E1 behind it is the single best target for a
Phase 5 campaign.

---|---|
| **A** | Controlled clinical evidence in humans |
| **B** | Isolated compound, reproducible in-vitro/in-vivo activity, known mechanism |
| **C** | Isolated compound with in-vitro activity, mechanism unknown |
| **D** | Extract-level activity only, or a single unreplicated report |
| **E** | Traditional use documented, no chemical or pharmacological study |

Most of the corpus is **D** and **E**. That is not a flaw in the data, it is an
accurate description of the field, and the grade is what tells a researcher
where the unexplored ground is. A **D** claim with a strong independent
cross-cultural record is the highest-value target for a Phase 5 campaign — it
is where traditional evidence is strong and modern evidence is absent.

---

## W3c — Making a plant compound more capable

Six moves, in the order they should be attempted. Evolution already optimised
the natural scaffold for binding; the work is fixing everything *else* about it.

**1 · Dereplicate first.** LC-MS/MS with GNPS molecular networking, matched
against ANPDB, LOTUS and COCONUT. This stops a team "discovering" a known
compound for the fifth time and redirects effort to the genuinely unknown. It
is the cheapest step and the most frequently skipped, and skipping it is how a
year disappears.

**2 · Deconvolute the target.** Once a pure compound shows activity, find what
it actually binds — chemoproteomics at the bench, docking and similarity
in silico. Only then can analogues be screened *deliberately* rather than
hopefully.

**3 · Scaffold-preserving analogues.** REINVENT4 constrained to keep the
natural core while fixing ADME defects: add a basic amine for solubility,
remove the toxicophore, block the metabolic soft spot. Specific, boring,
effective medicinal chemistry.

*Implemented so far:* `derivatise(compound, problem)` returns the standard
medicinal-chemistry moves for a named defect — solubility, metabolism,
toxicity, potency or stability — with the reasoning for each. Its ceiling is
stated in the output: these are **suggestions a chemist applies by hand**, not
generated structures. Generative design and retrosynthesis need RDKit and
REINVENT4 and are not yet wired in.

**This path is not restricted to plant compounds.** `add_compound()` registers
any molecule — synthetic, semi-synthetic or an approved medicine — and every
downstream tool (dosing, derivatisation, production) treats it identically.
The natural-product route is a strong starting point, not a constraint.

**4 · Semi-synthesis from an abundant precursor.** The artemisinin route:
a plant-derived precursor plus two or three synthetic steps gives a *better*
drug (artesunate). Voacangine, the limonoids and the paradols are candidates
for the same strategy. This is usually faster and cheaper than total synthesis
and it is how most natural-product medicines actually reach patients.

**5 · Bioproduction.** Sequence the plant's biosynthetic gene clusters
(antiSMASH / plantiSMASH), move the pathway into yeast or plant cell culture.
Artemisinic acid in engineered yeast is the precedent. **This is the answer to
the bark problem** — it makes supply independent of harvest and takes the
pressure off *Prunus africana*, *Warburgia*, *Khaya* and every other
destructively-harvested species in the seed dataset.

**6 · Formulate for the real world.** Stability at 40 °C, not 25 °C.
Taste-masking for paediatric syrups. Fixed-dose combinations with existing
therapies. A compound that degrades in a district clinic's cupboard is not a
medicine there.

### "Natural" is not "safe" — the gates

Hard gates, enforced at the service layer, not advisory notes:

- **No ranking without a cytotoxicity counter-screen.** The engine refuses to
  rank a plant compound as a hit until a selectivity index exists.
- **Toxicity notes are mandatory fields**, not free text at the bottom:
  canavanine in pregnancy, neem oil in infants, lucidin genotoxicity,
  hypoxoside testicular effects. If a record has none, that is recorded as
  *unknown*, not as *safe*.
- **Herb–drug interaction prediction before any co-administration** with
  antiretrovirals, anti-TB therapy, chemotherapy or anticoagulants — see W8.
- **Contaminant panel before any extract becomes a medicine:** heavy metals,
  pesticides, **aflatoxins**, microbial load. Aflatoxin contamination of dried
  plant material is a serious and under-tested problem in exactly the climates
  this platform serves.

---

## W8 — Herb–drug interaction screening

The workflow with the shortest path to clinical value, and the one most
clearly missing from existing tools.

Concurrent use of herbal preparations with antiretrovirals and anti-TB therapy
is widespread, and a CYP3A4 or P-glycoprotein interaction can push a patient's
drug levels into failure or toxicity. *Sutherlandia frutescens* plus
antiretrovirals is the documented example; it is not the only one.

```
plant (or extract constituents) + co-administered drug
  → constituent list                    from the ethnobotany graph
  → CYP inhibition/induction prediction  3A4, 2D6, 2C9, 2C19, 1A2
  → transporter prediction               P-gp, BCRP, OATP
  → mechanism flag                       reversible / time-dependent / induction
  → clinical significance estimate       with the co-drug's own metabolism
  → literature cross-check               documented interactions
  → risk report                          for clinicians, in plain language
```

Why this is worth doing early:

- **It needs no new drug.** The output is guidance on medicines already in use.
- **The regulatory path is short** — this is pharmacovigilance and clinical
  guidance, not a new chemical entity.
- **It serves patients now**, which is the fastest way for the platform to earn
  standing with clinicians and health ministries.
- It inverts the usual framing productively: here the traditional medicine is
  the *risk* to be characterised, not the hope to be validated. A platform that
  can hold both honestly is more credible than one that only celebrates.

---

## W4 — Phage matching

The shortest realistic path from an untreatable infection to a treatment,
because the raw material is in local sewage and the regulatory route for
compassionate use already exists.

```
clinical isolate genome
  → Kraken2 / MLST / Kaptive     species, strain, capsule type
  → CARD/RGI                     resistance profile
  → PhageScope / INPHARED        candidate phages
  → receptor-binding protein     host-range prediction: model the tail-fibre
    modelling                    RBP against the strain's surface receptor
  → CRISPR spacer + anti-defence does this phage have a way in, and can the
    matching                     host already recognise it?
  → lifestyle classification     lytic only — temperate phages transduce
                                 resistance genes and are a hazard
  → cocktail design              non-overlapping receptors, so resistance to
                                 one doesn't confer resistance to all
```

Output is a ranked phage shortlist plus which local collections or isolation
protocols to use. Then: plaque assay. The computation saves weeks of blind
screening, nothing more, and that is plenty.

---

## W5 — CRISPR design

Three tracks, with a deliberate line between the computational work and the
clinical work.

### Track 1 — Resistance-gene and antimicrobial targeting

```
target sequence (resistance gene, or pathogen-specific marker)
  → CRISPOR / CHOPCHOP     guide candidates with on-target scores
  → Cas-OFFinder           off-targets, against host AND commensal genomes
  → conservation check     does the guide hold across clinical isolates?
  → delivery note          phagemid, conjugative plasmid, or LNP — and the
                           honest statement that delivery is the unsolved part
```

### Track 2 — CRISPR diagnostics (SHERLOCK / DETECTR)

Cas13a or Cas12a collateral cleavage with a lateral-flow readout, designed for
malaria, Lassa and tuberculosis at **district-hospital cost**. Guide design is
the same pipeline; the target is a diagnostic marker rather than a gene to
disable.

This is the highest value-per-effort track in the whole platform: no new
chemistry, short regulatory path, and it addresses a gap — diagnosis, not
treatment — that is often the actual binding constraint on care.

### Track 3 — Sickle-cell guide design

Sickle-cell disease is the archetypal African genetic condition: roughly
**515,000 affected births a year**, overwhelmingly in sub-Saharan Africa. The
first CRISPR medicine, Casgevy, switches fetal haemoglobin back on by editing
a patient's own stem cells — at around **US$2.2 million per patient**, which is
not a solution for the population that carries the disease.

The platform designs and specificity-checks guides against the BCL11A
erythroid enhancer and alternative sites, and evaluates **non-viral delivery**
options in silico to support in-country, lower-cost protocols.

**The line, stated precisely:** guide design and off-target analysis are
computational work with no special consent regime, and they belong here now.
Anything touching patient cells, trials or clinical protocols is a **separate
programme with its own ethics approval, consent framework and clinical
partnership** ([07-roadmap.md](07-roadmap.md)). The schema holds both; the
governance does not transfer from one to the other.

### Two honest statements the UI must carry:

- **Delivery is the hard part, and it is not solved.** Designing a perfect
  guide for a resistance gene is a weekend. Getting it into every bacterium in
  an infected human lung is an unsolved problem, and nothing here changes that.
  The output is a research reagent.
- **Human germline editing is out of scope, permanently.** Human somatic
  therapeutic editing is out of scope for this platform, and would require a
  different consent regime, ethics approval and clinical partnership entirely.

---

## W6 — Vaccine epitope design

Scoped to **prophylactic antigen selection** against the pathogens already in
the system. It reuses W1's annotation output, so it is cheap to add once W1
exists.

```
pathogen proteome (from W1)
  → surface/secreted prediction     SignalP, TMHMM — reachable by antibody?
  → conservation across isolates    AFRICAN isolates specifically: an epitope
                                    conserved in European strains and variable
                                    here is worse than useless
  → B-cell epitope prediction       BepiPred-style, linear + conformational
  → T-cell epitope prediction       MHCflurry / IEDB tools
  → HLA coverage check              AGAINST AFRICAN HLA ALLELE FREQUENCIES.
                                    Most epitope tools are tuned on European
                                    and East Asian allele distributions; using
                                    them unadjusted is how a vaccine
                                    under-protects the population it targets
  → host-similarity gate            drop anything resembling human protein
                                    (autoimmunity risk) — reject, don't score
  → construct design                multi-epitope assembly, linkers, adjuvant
                                    notes, expression-system suggestion
```

The HLA point is the reason this workflow belongs in an African platform
rather than being imported. Allele frequencies differ substantially across
African populations, and population-matched coverage analysis is a genuine
scientific contribution, not a localisation detail.

Out of scope, permanently: designing epitopes or mutations to *evade* immune
recognition. The inverse problem is a biosecurity boundary, enforced at the
service layer ([08-governance.md](08-governance.md)).

---

## Validation harness

Every workflow ships with a **known-answer test** and it is the single most
important piece of engineering in the repo:

| Workflow | Must recover |
|---|---|
| W1 | Known validated targets of *M. tuberculosis* (InhA, DprE1) from its genome, unprompted |
| W2 | Known actives spiked into decoys, reported as enrichment (ROC-AUC, EF1%, BEDROC) |
| W3 | Artemisinin from *Artemisia annua*; quinine from *Cinchona* — ranked highly from traditional-use input alone |
| W4 | Published phage–host pairs |
| W5 | Guides matching published, experimentally validated ones |
| W6 | Known protective epitopes from licensed vaccines, recovered from proteome alone |

These run in CI. **When a known-answer test regresses, the pipeline is broken
and its results are not reportable** — regardless of how good the new numbers
look. A discovery platform that cannot rediscover what is already known has no
claim on what isn't.

### What is implemented, and what the numbers currently mean

`asili/enrichment.py` computes ROC-AUC, enrichment factors at any cut-off,
BEDROC(α=20) and — importantly — a **decoy-bias check**. `screen.measure()`
joins a completed screen to that machinery. Both are covered by the offline
suite, so the metrics themselves are never the untested part.

Three decisions in there are worth stating, because each one exists to stop
a specific way of lying with a benchmark:

- **Ties cannot be mistaken for skill.** A docking run that fails and
  returns one identical score for every ligand once reported EF1% of 10.0,
  the maximum, purely because an active happened to be first in the input
  list. Actives tied at the cut-off are now counted as their expected
  share, so an all-tied ranking reports exactly chance. Regression test:
  `test_enrichment_factor_cannot_be_faked_by_input_order`.
- **Every EF carries its ceiling.** If a set is 5% actives, the best
  possible EF1% is 20. Quoting an EF of 12 without that is how a mediocre
  result is made to sound good, so `ceiling` and `fraction_of_ceiling` ship
  with every number.
- **Actives lost to docking failures are reported, never dropped
  silently.** A molecule RDKit could not parse is not a correctly rejected
  inactive, and excluding it quietly inflates every metric below it.

**The honest status of W2's own known-answer test.** The live suite
(`tests/known_answers.py`) screens a small InhA probe set and checks that
the three literature binders land in the better half of the ranking. It
proves the machinery turns: one receptor conversion, many ligands, failures
recorded rather than dropped, results ranked best-first. It is **not** a
benchmark, and the code says so where a reader will see it. The decoys in
it are small molecules and the actives are large chlorinated aromatics, so
molecular weight alone separates them at AUC ≈ 0.88 — the decoy-bias check
catches its own test set, which is the behaviour we want and a warning
against quoting the ROC-AUC beside it.

**So there is still no real enrichment figure for this platform.** Getting
one needs a property-matched decoy set (DUD-E, DEKOIS or LIT-PCBA) for a
target class that matters here, and that is the remaining work in Phase 3.
Until it exists, the screen is a correctly wired pipeline whose selectivity
is unmeasured, and the README says exactly that.
