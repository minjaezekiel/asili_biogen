# 10 — The bench loop (LIMS)

The platform's only compounding asset is **its own assay data**. Public models
are available to everyone; a model trained on African isolates assayed in
African labs is something nobody else can easily build.

That asset only exists if results come back in machine-readable form. The
default failure — and it is the default — is that results live in a postdoc's
spreadsheet, the postdoc graduates, and the loop never closes.

## Deliberately not a LIMS

Full laboratory information management systems are enormous, and every lab
that has tried to build one has regretted it. Asili Biogen builds the three
pieces that close the loop and nothing else:

| Build | Do not build |
|---|---|
| Protocol generation | Electronic lab notebook |
| Plate map + tracking | Reagent inventory |
| Result ingestion + QC | Instrument drivers / LIMS integration |

Use the plate reader's own CSV export. Every plate reader has one.

## 1 · Protocol generation

When a shortlist leaves W2, the platform writes the assay protocol with it —
not as a convenience, but because the controls are the part people omit.

A generated MIC protocol specifies: broth microdilution per CLSI/EUCAST,
concentration range and dilution series, inoculum density, the reference
antibiotic, the growth and sterility controls, DMSO tolerance limit, incubation
conditions, and the reading method.

**Counter-screens are written into the same document, not left optional:**

- **Cytotoxicity** (HepG2 or Vero) in parallel — a compound that kills
  everything is not an antibiotic, and selectivity index is the number that
  matters, not raw potency.
- **Detergent control** (0.01% Triton) to catch colloidal aggregators, which
  are the single most common false positive from natural-product libraries.
- **Compound purity** by LC-MS before believing any hit. A 70%-pure natural
  product's activity may belong entirely to the other 30%.

## 1b · Dosing arithmetic — `assay_plan()`

Implemented. The step that looks trivial and silently ruins plates.

Given a compound, its molecular weight and a top concentration, the node
computes the two-fold dilution series in both µg/mL and µM, the stock solution
to prepare, the volume of stock each plate consumes, the total mass to weigh
out, and the controls.

**The part that earns its place is the DMSO check.** Solvent concentration at
the top well is `top_µM / stock_µM`, and above ~1% the DMSO alone inhibits
bacterial growth — so the assay measures the solvent, not the compound. The
planner refuses quietly-wrong plans: it returns a `BLOCKER` naming the
minimum stock concentration or the maximum top concentration that would work.

This fires more often than people expect. A 384 Da compound at 128 µg/mL from
a 10 mM stock needs **3.3% DMSO** — a plate that looks like a broad-spectrum
hit and is nothing of the kind.

The same call reports `compound_needed_mg`, which closes the loop with W3b's
mass balance: it is how a team learns *before* fieldwork that the plate needs
more material than the extraction will yield.

## 2 · Plate maps

Generated, barcoded, and printable on an ordinary printer.

- **Controls on every plate**, never on a separate "control plate."
- **Randomised well positions.** Edge wells evaporate and read differently;
  a compound that sits in column 12 all month will acquire a reputation it has
  not earned.
- **Blinded codes.** The person reading the plate does not see which compound
  the AI was excited about.

## 3 · Ingestion and QC

```
plate reader CSV  →  parse  →  QC gate  →  curve fit  →  assertions
```

The QC gate rejects plates; it does not salvage them.

| Check | Fail condition |
|---|---|
| Z′-factor | < 0.5 → plate rejected |
| Control variance | positive/negative controls overlap → rejected |
| Edge effect | systematic row/column trend → flagged, repeat advised |
| DMSO control | solvent alone shows activity → rejected |

Surviving data becomes assertions at tier **E1**
([01-scope.md](01-scope.md)) — `MIC`, `IC50`, `selectivity_index` — each
linked back to the computational `C`-tier assertion that proposed the
compound. That link is what makes the next section possible.

### Implemented — `asili/bench.py`

`asili ingest <csv> --positive A1,... --negative A12,...` runs the whole
path, and exits non-zero on a rejected plate so a loop over many plates
stops rather than quietly recording nothing. Four decisions worth stating:

- **Both export shapes are accepted.** Instruments emit either a grid or
  one row per well, with preamble lines above it. A lab should not have to
  reshape a file by hand before this tool will look at it. Cells that
  cannot be read as numbers are reported, never dropped — a half-parsed
  file must not pass as a whole one.
- **The fit refuses to extrapolate an IC50.** The commonest way to publish
  a wrong IC50 is to fit a curve to points that never reached 50%
  inhibition and quote the number anyway. When the tested range does not
  bracket the midpoint, a bound is returned instead and the advice is to
  widen the range. The Hill slope comes back with it, because a slope far
  from 1.0 usually means aggregation rather than a wonderful inhibitor.
- **The edge check excludes the controls, and must beat the plate's own
  scatter.** Found the hard way: controls sit in the outer columns by
  convention, so comparing every edge well against every interior well
  compared controls with samples and reported a 30% "edge effect" on a
  clean plate. A warning that cries wolf is one people switch off, so it
  now needs the difference to be both larger than 15% and larger than
  about two standard errors.
- **No numpy, no scipy.** The four-parameter logistic is fitted with a
  deterministic Nelder-Mead in that file. Adding scipy for twelve data
  points would break the one-dependency promise that makes the node
  installable anywhere. Two fits of the same data give identical answers,
  so two people reading one plate do not get two IC50s.

`record_result` is the only tool in the `record` policy tier, which exists
precisely so that the one write of a *measured fact* is the most visible
one in the catalogue rather than hidden among the reads.

## 4 · Learning

Once a few hundred results exist, two things become available that were not
before:

**Retraining.** A Chemprop model on your own assay data, benchmarked honestly
against the public model on held-out in-house results. This is the Phase 7
asset.

**Calibration.** Because every E1 result points back at the C-tier prediction
that proposed it, the platform can state its *own* hit rate per workflow, per
target class, per library. "W2 against Gram-negative targets using ANPDB
returns a confirmed hit in 3% of compounds assayed" is a far more useful number
than any docking score, and no amount of literature reading substitutes for it.

**Negative results are first-class.** 0/40 is stored with the same care as a
hit, and is the more informative outcome for training. Most labs never record
these anywhere; a platform that does accumulates an advantage quietly and
quickly.

## 5 · Calibration — turning a score into a probability

A docking score is not a probability, and presenting it as one is the quiet
lie at the centre of most computational drug-discovery tools. "−9.2 kcal/mol"
tells a bench scientist nothing they can act on. **"12% chance of confirming
at ≤10 µM, interval 5–22%"** tells them whether to spend a well on it.

Getting from the first to the second is the platform's hardest and most
valuable work, and it has two regimes.

**Cold start (no in-house data).** Map scores onto hit rates observed in
public benchmarks and the literature for comparable target classes. The
resulting probabilities are weak and the intervals are wide — *say so*. A
displayed interval of 0.5–15% is honest and still useful; a point estimate of
"7%" at this stage is not.

**Warm (in-house outcomes exist).** Fit a calibration map from model score to
observed confirmation rate — **isotonic regression** or **Venn-ABERS**, which
give probabilities with validity guarantees rather than a softmax pretending
to be one. Wrap predictions in **conformal prediction** intervals for
distribution-free coverage. A few hundred outcomes is enough to start; this is
why the bench loop is a Phase 4 dependency.

**Calibrate per target class and per library, never globally.** A single
platform-wide number averages over regimes that behave nothing alike, and the
average is wrong everywhere.

**Publish the platform's own reliability.** Reliability diagram, Brier score,
expected calibration error, visible in the UI:

> *When Asili Biogen says 10%, how often does it hit? Last 400 assays: 11.2%.*

That sentence is the product. A scientist who can check the platform's
honesty against its own record will use it; one who is asked to trust a score
will not, and should not.

## 6 · Choosing the next batch — spending 200 wells well

Given the whole library in view, the obvious move is to test the top 200. It
is the wrong move, and the faster path is counter-intuitive.

**Iterate rather than commit.** Four rounds of 50 beat one round of 200,
because rounds two through four are chosen by a model that has seen rounds one
onward. The cost is calendar time; the gain is usually a generation of model
quality.

**Split explore and exploit.** Roughly 70% of wells on highest predicted
probability, 30% on highest *uncertainty* — batch Bayesian optimisation /
active learning. The exploit wells find hits now; the explore wells make every
future round better. A team that spends 100% on exploitation gets a few hits
and a model that never improves.

**Pool when the assay allows it.** Group testing — 8–10 compounds per well,
deconvolute the positives in a second round — screens roughly an order of
magnitude more compounds for the same well count when hit rates are low, which
is exactly our regime. Honest limits: it needs a robust binary readout, it
fails where compounds antagonise each other or where one dominates the signal,
and it costs a confirmation round. Suited to antimicrobial growth inhibition;
not to subtle phenotypic assays.

**Always include a random control arm.** A handful of wells per round on
compounds drawn at random from the library. This is the only way to measure
whether the platform beats chance *on your bench, this month* — and it is
cheap insurance against a pipeline that has quietly drifted into producing
confident noise.

## 7 · Does the machine actually beat intuition?

Every ordered compound records **why it was selected**:

| Mode | Meaning |
|---|---|
| `model` | Taken from the proposed ranking |
| `human` | Chosen by a researcher against or outside the ranking |
| `traditional` | Prioritised on ethnobotanical evidence (E0–E1) |
| `explore` | Picked for uncertainty reduction |
| `random` | Control arm |

Hit rate is tracked per mode and shown openly. Three reasons this matters more
than it looks:

- It makes the platform's central claim **falsifiable**. If `human` beats
  `model` after 500 assays, the honest response is to say so and fix the
  model — not to quietly stop reporting it.
- A `human` pick that succeeds where the model ranked it 4,000th is the single
  most informative row in the database. It marks precisely where the model is
  wrong, and it is worth more for training than ten confirmations of what the
  model already believed.
- It preserves the thing worth preserving. **Intuition is not the enemy of this
  platform; blindness is.** A researcher with thirty years on a pathogen knows
  things no model has been trained on, and the system should capture that
  judgement as a signal rather than route around it.

## Built for the actual lab

- **Offline by default.** Drop a CSV in a watched folder, or fill a short web
  form. The node does not need internet to ingest, QC and store a plate.
- **Paper survives.** The plate map prints; results can be keyed in later from
  a printed sheet. A workflow that assumes a tablet at the bench will be
  abandoned in a week.
- **Shared equipment is normal.** A plate reader booked across four research
  groups means ingestion must tolerate results arriving days late, out of
  order, and occasionally from the wrong study. Every plate carries its run id
  in its barcode.
