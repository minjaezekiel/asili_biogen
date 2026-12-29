# Asili Biogen

[![CI](https://github.com/minjaezekiel/asili_biogen/actions/workflows/ci.yml/badge.svg)](https://github.com/minjaezekiel/asili_biogen/actions/workflows/ci.yml)
[![Licence: Apache 2.0](https://img.shields.io/badge/licence-Apache%202.0-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Dependencies: 1](https://img.shields.io/badge/dependencies-1-brightgreen.svg)](pyproject.toml)

*From the DNA of every living thing to medicines from trees and herbs.*

An open, AI-driven drug-discovery platform for **any researcher, anywhere, on
any pathogen or any medicinal plant.** Public genomes at local-disk speed; DNA
and RNA you can read and analyse; an agent that designs candidate molecules and
scores them in simulation; and a pipeline that turns traditional plant medicine
into standardised, affordable treatment.

Nothing here is region-locked. The workflows take a genome, a protein, a
molecule or a plant — they neither know nor care where it came from. Point it
at *Klebsiella* in Nairobi, dengue in Jakarta, an Amazonian shrub, a Nordic
lichen, or a compound from your own screening library. It works the same way.

***Asili*** is Swahili for *origin* — the source, the root, what a thing comes
from. Joined to *bio*: the study of origins. The project began in Africa
because that is where the gap between disease burden and discovery capacity is
widest, and the first dataset shipped is African flora. **That is a starting
point, not a boundary.** Contributions of plants, pathogens and structures from
any part of the world are welcome and need no special case in the code.

[![CI](https://github.com/minjaezekiel/asili_biogen/actions/workflows/ci.yml/badge.svg)](https://github.com/minjaezekiel/asili_biogen/actions/workflows/ci.yml)
[![Licence](https://img.shields.io/badge/licence-Apache--2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%E2%80%933.13-blue.svg)](pyproject.toml)

> **Licence:** Apache-2.0 · **Package:** `asili` · **Status:** Phase 1 in progress —
> the store, the evidence ladder, the ethnobotany seed and the CLI run today;
> the science engines are specified and not yet built.

---

## Install

No Docker, no database server, no admin rights. Python 3.10+ on Windows, macOS
or Linux:

```bash
pip install asili          # (from a checkout for now: pip install .)
asili init
asili load
asili stats
```

The core is stdlib plus PyYAML. Heavy scientific tools arrive later as
containers that are *invoked*, never imported — so the thing you install to
read, search and reason over the data stays small enough to run anywhere.

**Optional extras**, each of which the node runs without:

```bash
pip install "asili[chem]"   # RDKit: real logP, PAINS filtering, synthesis difficulty
pip install "asili[dock]"   # the above plus ligand preparation for docking
pip install "asili[mcp]"    # expose the node to Claude, Cursor, Cline, Zed
pip install "asili[all]"
```

Without `chem`, extraction planning infers polarity from compound names and
says so in its output. With it, polarity comes from computed logP. Nothing
breaks either way — every structure-based result carries `available: false`
and an install hint when RDKit is missing.

### If you are not a programmer, use this one

```bash
asili serve
```

Opens a plain web page in your browser. Type a plant, a compound or an
ailment; read what the node knows; click **Open printable report** and press
Ctrl/Cmd-P to save a PDF. No terminal after the first line, no account, no
internet.

### Drive it with AI

```bash
asili ask "Which plants here cannot be harvested sustainably, and what should
           we do instead?"                       # your own local model
asili mcp                                        # for Claude, Cursor, Cline, Zed
```

`asili ask` talks to a model you run yourself through **Ollama** — nothing
leaves your machine and there is no API key. `asili models` lists what you
have installed. `asili mcp` exposes the same tools over MCP for any AI client;
that path needs `pip install "asili[mcp]"`.

Both faces call one catalogue of 24 tools, so neither can do something the
other cannot.

### Everything else

```bash
asili search Moringa --kind plant
asili show "Prunus africana"       # harvest + CITES + consent + evidence tiers
asili screen 4R9S library.txt      # dock a whole library, print every result
asili sustainability               # which plants need a non-harvest supply route
asili report "Sutherlandia frutescens"   # printable dossier -> PDF
asili evidence                     # the ladder
asili explain 7                    # full provenance for one claim
```

## A tour in eight pictures

Every picture below is a screenshot of this software running, taken from a
real node with the shipped seed data and a model running locally. Nothing
is a mock-up. Each one is reproducible: start the node and open the link
under the picture.

```bash
asili init && asili load && asili serve
```

### 1. Ask a question and watch the work

Type a question, press **Ask**. The model chooses tools, and every step
appears as it happens: which tool, what it passed, what came back, how
long it took. Open any step to read the raw arguments and the raw result.

![Asking a question, with the live tool trace](docs/images/0-ask.png)

The trace is the point. A model that drives scientific tools has to be
auditable by the person relying on it, and an answer with no visible
working is auditable by nobody. Here you can see the answer came from
`get_plant`, on this node's data, and not from the model's memory.

You can also see this model's limits: that answer is from `llama3.2:1b`,
a one-billion-parameter model, and it is muddled. The trace shows exactly
where it went wrong, which is the honest version of a demo. A larger
model (`qwen3:8b`) does noticeably better. Everything runs on your
machine — nothing you type is sent anywhere.

> `http://localhost:8787/#ask=What does this node know about Artemisia annua?`

### 2. Look up what is actually recorded

![A plant record showing its evidence tier and the unverified caveat](docs/images/1-plant.png)

Note the two things the interface will not let you miss: the record is
marked **UNVERIFIED**, and the extraction plan is tagged **C** —
a computational prediction, a different kind of claim from a measurement.
Note also what the plan says: the traditional water preparation does *not*
efficiently extract the active. Traditional preparation and effective dose
are not the same thing, and the software says so rather than flattering
the tradition.

> `http://localhost:8787/#plant=Artemisia annua`

### 3. A search that finds nothing says so

![A search for a typhoid cure, with a banner explaining nothing matched](docs/images/2-nothing.png)

This is the search that first broke the interface — it used to crash the
page. Now it returns the honest answer. Nothing in this node matches that
question, and the records shown below the banner share a single word with
it. They are **not** answers, and the node says so in those words rather
than presenting seven plants to someone asking about typhoid.

> `http://localhost:8787/#q=viral cure for bacteria typhoid`

### 4. Bring your own plate

![A plate-reader CSV checked for quality, showing Z-prime 0.9421](docs/images/3-plate.png)

A plate-reader CSV, read in the page and sent to the node on your own
machine. It goes through the same QC gate the command line uses and the
same one an AI agent must pass — Z′, control overlap, edge effect. A
plate below Z′ 0.5 is **rejected**, not reported with a caveat, because a
bad plate that reaches the model teaches the wrong thing and from then on
the error is invisible. From here you can ask the AI to interpret it, or
save a printable report with the plate map drawn in.

No plate reader? The link below loads an example one.

> `http://localhost:8787/#demo=plate`

### 5. Turn a pathogen into a ranked list of targets

![The M. tuberculosis proteome ranked, every score component shown](docs/images/7-targets.png)

Type a disease. Every protein the organism makes is ranked as a drug
target, with **each component of each score in its own column**, because
a total with no breakdown is an oracle and this is not meant to be one.
Disagree with the weighting and sort on whichever column you trust.

Measured against the 14 genes behind drugs in current clinical use for
TB — inhA, rpoB, katG, pncA, embB, gyrA, atpE and the rest, none of which
the scorer is told about:

| | |
|---|---|
| ROC-AUC | 0.80 |
| Median rank of known targets | 387 of 3,997 — random would be 1,998 |
| In the top 10% | 7 of 14, where chance gives 1.4 |
| **In the top 1%** | **0 of 14** |

That last row is why the grey box in the screenshot exists. This sorts a
proteome into roughly-promising and roughly-not; it does not pick
winners, and reading the first forty rows gains you nothing over reading
the first four hundred.

The screenshot also shows the thing most demos hide. The human-homology
search needs a container runtime, and on that run Docker was not
answering — so the node says **"Homology unknown … they are being treated
as unchecked, which is the safe direction"** rather than quietly scoring
every protein as though it had no human counterpart. Wrong in the safe
direction, and loud about it.

When it does run (a real MMseqs2 search against 20,414 human proteins,
~20 seconds, checked by CI) it finds enolase at 53% identity to human
enolase and thymidylate synthase at 50% — both textbook selectivity
hazards. It also drops `rpsL` to rank 3,687 for being 46% human-like.
`rpsL` is the streptomycin target. Streptomycin works anyway, because
aminoglycoside selectivity comes from 16S rRNA rather than the protein.
So the heuristic is confidently wrong about one of the fourteen, for a
reason no annotation could have told it — which is exactly why it reports
a homology hit as a question rather than a veto.

> `http://localhost:8787/#target=tuberculosis`

### 6. Read a sequence

![The inhA gene read in the browser, with three reading frames found](docs/images/6-sequence.png)

Paste or upload DNA, RNA or protein. The example is the first 480 bases
of *M. tuberculosis* `inhA` (Rv1484), the gene whose product the PDF
above docks against. GC content reads 63.98%, which is right for a
high-GC organism like *M. tuberculosis* — a quick sanity check you can
do by eye.

Press **Find reading frames** and the +1 frame translates to
`MTGLLDGKRILVSGIITDSSIAFHIARVAQEQ…`, the real InhA N-terminus. The other
two hits are on the reverse strand and are almost certainly spurious,
which is precisely what the grey box underneath warns about: an ORF is a
start codon with an in-frame stop and nothing between them, and GC-rich
DNA produces them by chance. The ceiling travels with the result, as it
does on every `C`-tier claim.

> `http://localhost:8787/#demo=orf`

### 7. Every tool, not the ones somebody made a button for

![The full tool list grouped by policy tier](docs/images/4-tools.png)

All 24 tools, grouped by what they do, each with a form built from its own
schema. This is the same list an AI agent receives over MCP — the browser
gets no extra tools and no private ones. Run any of them and read the
unedited result.

The list is generated, not hand-written, so a tool added to the node
tomorrow appears here on its own. An interface that shows whichever
features somebody remembered to expose is the same failure as a screen
that shows only its top ten hits.

### 8. A report you can print

![A printable dossier with a Print or save as PDF button](docs/images/5-report.png)

Any result becomes a self-contained HTML document: no network, no external
fonts, charts as vector SVG. Press **Print** and choose *Save as PDF* —
your browser already has the one PDF engine that works on every platform.
An AI agent produces exactly the same file through `write_report` over
MCP, and it is addressed by content hash, so the same report always has
the same URL and can be cited.

> `http://localhost:8787/report/Artemisia annua`

## A worked example: a bacterial target, start to PDF

**[docs/examples/inha-tb-virtual-screen.pdf](docs/examples/inha-tb-virtual-screen.pdf)**
— four pages, two vector charts, produced by this software and printed
from a browser. Not a mock-up and not a template: the structure was
fetched live, the molecules were really docked, and the numbers in it are
the numbers that came out.

The target is *Mycobacterium tuberculosis* InhA (enoyl-ACP reductase), the
enzyme isoniazid attacks. Tuberculosis killed about 1.25 million people in
2023. Thirteen molecules scored, one deliberately broken SMILES recorded
as a failure rather than dropped, 338 seconds on a laptop.

| | |
|---|---|
| Best scoring | genz-10850, −8.0 kcal/mol |
| Known binders in the top 3 | 3 of 3 |
| ROC-AUC | 0.8875 — *and the report says why that number is optimistic* |

The most useful thing in it is a result that looks wrong. **Isoniazid, the
actual drug for this target, ranks eighth** — below vanillin and
paracetamol. That is the correct answer. Isoniazid is a prodrug: it is
inert against InhA until KatG oxidises it, and what inhibits the enzyme is
the isoniazid–NAD adduct formed in the cell. Docking the parent molecule
asks "does this shape fit this pocket", and the honest answer is: poorly.
A ranking that had put it first would have been right by accident. The
report says so, in a section of its own, instead of quietly omitting the
row.

Reproduce it, both steps, about five minutes and a container runtime:

```bash
python docs/examples/run_inha_screen.py     # fetch InhA, dock 14 molecules
python docs/examples/make_inha_report.py    # compose the report
# open inha_report.html, press Print, choose Save as PDF
```

That is the entire PDF path. No WeasyPrint, no wkhtmltopdf, no Cairo and
Pango to install on Windows — every machine already has a browser, and a
browser is a better print engine than anything this project could ship. An
AI agent produces the identical file by calling `write_report` over MCP;
the script above is the same call with the prose written by hand so you
can read it.

## The thesis in one paragraph

Drug discovery is concentrated in a handful of well-funded institutions, while
most of the world's disease burden sits elsewhere. The knowledge needed to
change that — every public genome, 200M+ predicted protein structures, millions
of bioactive compounds, two decades of open AI models — already exists and is
mostly free. What is missing is infrastructure that puts it in the hands of any
lab with a modest budget, under its own governance, connected to its own bench.

That describes an under-resourced university anywhere: Nairobi, Dhaka, Lima,
Hanoi, or a small department in a wealthy country that cannot buy commercial
pipeline licences. The design target was African institutions because the gap
is starkest there, and every constraint that follows from it — runs offline,
installs without admin rights, no licence an institution cannot afford, works
on one machine — makes the tool better for everyone else too.

Asili Biogen does not discover drugs, and it is not a button that turns a
pathogen's genome into a cure. **It shows a scientist all 4,000,000 molecules
with a calibrated probability on each, so the 40 they test are chosen with
sight instead of guesswork.** That multiplier on wet-lab capacity which already
exists is the entire product.

The platform ranks; the scientist decides. It proposes a default selection and
it never hides the rest — overriding the ranking on a hunch is a supported
action, and the most informative one in the system.

The honest promise: compress the first three to five years of discovery —
finding the target, finding a molecule that hits it, choosing what to
synthesise — into months, at a fraction of the cost. Median cost to market is
~US$985M and under 1 in 10 phase I entrants are approved; most of that is spent
in the clinic. We attack the early 20–30% where a scientist with a good
question and a modest lab can lead, without a billion-dollar facility.

## The five verbs

*This is the shape of the finished platform, not a feature list. Verb 1 is built for proteins and not for sequences; verbs 2 and 3 are largely unbuilt. See [what it does not do yet](#what-it-does-not-do-yet).*

| | | |
|---|---|---|
| **1 · See** | Genome browsers for every organism, gene maps to the base, RNA secondary structure, 3D viewers for DNA, RNA, proteins and drug complexes — in a browser, on a bad connection | [03-stack.md](docs/03-stack.md) |
| **2 · Analyse** | Annotation, variant effects, phylogenetics, essentiality, druggability, RNA folding, structure prediction — answering *where can this pathogen be attacked?* from its own sequence | [05-workflows.md](docs/05-workflows.md) |
| **3 · Design** | Small molecules (including analogues of plant compounds), therapeutic phages, CRISPR guides and vaccine epitopes — designed by AI, constrained by chemistry **and by policy** | [05-workflows.md](docs/05-workflows.md) |
| **4 · Test** | Simulation first: docking, affinity models, MD, ADMET, metabolic models. Then the laboratory: the platform writes the protocol, tracks the plate, ingests the result, and learns | [10-bench-loop.md](docs/10-bench-loop.md) |
| **5 · Prove** | Nothing becomes a medicine without trials. The regulatory path, the manufacturing route and the access price are planned from the day a programme opens | [08-governance.md](docs/08-governance.md) |

## The four pillars

| | |
|---|---|
| **1 · A Library of Life** | National nodes mirroring GenBank/RefSeq, UniProt, PDB, AlphaFold DB, ChEMBL and the natural-product databases (LOTUS, COCONUT, ANPDB), so a researcher in Kigali, Kisangani, Kathmandu or any campus on a metered connection works at local-disk speed with the internet down. → [09-nodes.md](docs/09-nodes.md) |
| **2 · Science engines** | Open, GPU-accelerated pipelines: pathogen genomics and target nomination, structure prediction, docking, generative medicinal chemistry, ADMET, phage discovery, CRISPR guide design, and a natural-products engine that plans extraction and fractionation. → [05-workflows.md](docs/05-workflows.md) |
| **3 · An agent you can trust** | The whole platform is an MCP server, so any AI assistant can run a discovery campaign — every step logged, every computation an auditable job, and nothing moves toward a laboratory without a named human approving it. → [06-agent-mcp.md](docs/06-agent-mcp.md) |
| **4 · From tree to trial** | A graph of medicinal plants — traditional use, chemistry, extraction, evidence grade, consent provenance — feeding the same engines. The shipped seed set is African; the schema is not, and takes an Ayurvedic, Amazonian, Chinese or European *materia medica* unchanged. Artemisinin, from a Chinese fever remedy, proved a traditional plant can become a first-line therapy. → [05-workflows.md](docs/05-workflows.md) |

## The one rule that prevents the characteristic failure

Every target, compound, plant and claim carries an **evidence tier**. The AI
must cite it; the interface must display it; no export may strip it.

| | |
|---|---|
| **E0** | Traditional use reported only |
| **E1** | In-vitro activity published |
| **E2** | Animal data published |
| **E3** | Human trial data published |
| **E4** | Approved medicine derived |
| **C** | Computational prediction — **always labelled as such** |

`C` is not a low grade on the E-scale, it is a different kind of claim, and it
lives in its own `NOT NULL` column so it can never be silently promoted to a
fact. Most of what this platform generates is `C`. Saying so plainly is what
makes the rest credible. → [01-scope.md](docs/01-scope.md)

## What it actually does today

Every row here is a tool you can run right now, from the browser, the
command line, or an AI agent over MCP. There are 24 of them and the web
interface lists all 24 with their arguments — see
[the tour](#a-tour-in-eight-pictures).

| | Input | Output |
|---|---|---|
| **Herb to lead** | A plant + a traditional use | Constituents, likely targets, improved analogues, an extraction plan |
| **Dosing** | A compound + molecular weight | A dilution series, stock solution, DMSO check, and the mass to weigh out |
| **Derivatives** | A compound + its defect | Scaffold-preserving medicinal-chemistry moves |
| **Mass production** | A dose and a target price | Campaign tonnage, starting material, implied cost per kg |
| **Structure analysis** | A SMILES string | logP, drug-likeness, **PAINS alerts**, synthetic difficulty *(needs `[chem]`)* |
| **Receptors** | A UniProt accession or PDB id | A cached structure from AlphaFold DB or the PDB, with its confidence |
| **Docking** | A receptor + a molecule | Ranked poses *(needs Docker, Apptainer, or native Vina)* |
| **Library screening** | A receptor + many molecules | **Every** molecule ranked, failures included, never a shortlist *(needs a docking engine)* |
| **Enrichment** | A ranking + known actives | ROC-AUC, enrichment factors with their ceilings, BEDROC, and a decoy-bias check |
| **Bench results in** | A plate-reader CSV | QC verdict (Z′, control overlap, solvent activity, edge effect) — bad plates **rejected**, not caveated |
| **Dose response** | Concentrations + readings | IC50 with Hill slope and fit quality, or a bound when the data don't reach 50% |
| **Calibration** | The node's own results | Its measured hit rate, stated with *n* and what it does not cover |
| **Target finding** | A pathogen name, or a disease name | **Every** protein ranked as a drug target, each score component shown, human look-alikes flagged |
| **Sequence** | DNA, RNA or protein, FASTA or raw | Kind, length, GC content, reading frames in six frames, translation |
| **Proteome mirror** | An organism | UniProt's reference proteome, cached by content hash and then usable offline |
| **Reports** | Anything above | A printable document with **vector charts** — dose–response curves, rankings, ROC, plate heatmaps — that an AI writes and you print to PDF |

Run `asili ask "what can this node run?"` — `node_capability` reports which
heavy tools are actually available here, so nothing promises what it cannot
do.

## What it does not do yet

The sections above this one describe where the project is going. This is
the part that is not written. It is listed here, next to what is built,
because a plan printed in the present tense is how open-source projects
start lying to the people who rely on them.

Sequence is now partly built — reading, translating, finding reading
frames, mirroring a proteome, and ranking every protein in it as a
target. What is still absent:

| | What it would take | Status |
|---|---|---|
| **See a DNA or RNA strand** | A sequence store, a FASTA/GenBank reader, and a browser view that draws bases, genes and reading frames | **not started** |
| **RNA secondary structure** | A folding engine (ViennaRNA) invoked as a container, like Vina is | **not started** |
| **Essentiality evidence** | TnSeq or knockout data per organism, to replace the strongest missing component of target nomination | **not started** — you can supply your own |
| **Alignment and homology beyond human** | Orthology across pathogens, annotation transfer, phylogenetics | **not started** |
| **Phage matching** | A phage genome mirror and host-range matching against a clinical isolate | **not started** |
| **CRISPR design** | Guide scoring and off-target search against a reference genome | **not started** |
| **Epitope design** | Proteome scanning against population HLA frequencies | **not started** |
| **Genome mirrors** | GenBank/RefSeq at local-disk speed on a national node | **not started** |

The largest single gap is **essentiality**. It is the heaviest-weighted
component in target nomination and the only one with no default source:
knowing a gene cannot be deleted is the strongest evidence that hitting
it will kill the organism. You can pass your own data to
`nominate_targets`; there is no public mirror behind it yet. That is the
most valuable thing a contributor could add.

Plants are the richest starting point, not a restriction: `add_compound`
registers any molecule — synthetic, semi-synthetic, or an approved medicine —
and every tool downstream treats it the same way.

## What is actually verified

A screening tool with no published numbers gets starred and never used, so
here is what CI checks on a machine nobody on this project controls. Every
line is a command you can run yourself.

| Claim | How it is checked | Where |
|---|---|---|
| Installs and runs anywhere | Ubuntu, macOS and Windows × Python 3.10 and 3.13, installed from the wheel with **no optional extras**, then driven through the CLI from outside the source tree | `test` job |
| Useful with one dependency | The whole unit suite runs with PyYAML and the standard library, nothing else | `test` job |
| Missing extras degrade, never crash | Without RDKit, the chemistry tools return `available: False` and an install hint instead of raising | `test` job |
| Chemistry is real when RDKit is there | Aspirin's molecular weight, catechol caught by the PAINS filter | `extras` job |
| Docking works end to end | InhA (`4R9S`) fetched live from RCSB, box auto-centred on the bound **NAD** cofactor, triclosan docked in a pinned container, 9 ranked poses, best **−7.4 kcal/mol**, returned at evidence tier **C** with its ceiling text attached | `known-answers` job |
| Screening ranks, and loses nothing | A library screened against InhA: receptor converted once, every molecule accounted for, a deliberately broken SMILES recorded as a failure rather than dropped, results ranked best-first, literature binders in the better half | `known-answers` job |
| Target nomination beats chance | The live *M. tuberculosis* proteome (3,997 proteins) ranked against the 14 genes behind drugs in clinical use, which the scorer never sees: **ROC-AUC 0.80**, median rank 387, 5–7 of 14 in the top 10% where chance gives 1.4 | `known-answers` job |
| Human homology is a real search | MMseqs2 against 20,414 reviewed human proteins finds *M. tuberculosis* enolase at **53%** identity to human enolase and thymidylate synthase at **50%** — both known selectivity hazards | `known-answers` job |
| Genetic code is correct | `inhA` translates to `MTGLLDGKRILVSGIITDSSIAFHIARVAQEQ…`, the real InhA N-terminus; a planted reverse-strand gene is found with coordinates that index back into the original sequence; 3 kb of random DNA yields no 200-residue ORF | `test` job, offline |
| The metrics are not the untested part | ROC-AUC exactly 1.0 / 0.0 / 0.5 on perfect, inverted and all-tied rankings; EF with its ceiling; a weight-separable decoy set correctly flagged | `test` job, offline |

```bash
python3 tests/test_asili.py        # 87 checks, offline, under a second
python3 tests/known_answers.py     # the live ones: network + a container runtime
```

The known-answer suite **skips rather than fails** when you have no container
runtime, so a contributor on a locked-down laptop still gets a useful result.

What this does *not* yet claim, stated plainly because the gap is the whole
point. The machinery for measuring enrichment now exists and is tested, but
**there is still no real enrichment figure for this platform.** The live
suite screens a small InhA probe set and checks the known binders rank
well; that proves the pipeline is wired correctly and nothing more. Its
decoys are small molecules and its actives are large chlorinated aromatics,
so molecular weight alone separates them at AUC ≈ 0.88 — our own decoy-bias
check flags our own test set, which is the behaviour we want and a reason
not to quote the ROC-AUC beside it.

A real number needs a property-matched decoy set (DUD-E, DEKOIS, LIT-PCBA)
for a target class that matters here. Until that is run, **the screen is a
correctly wired pipeline whose selectivity is unmeasured.** That is Phase 3
in [07-roadmap.md](docs/07-roadmap.md), and this section will carry the
figure when it exists rather than a promise that it will.

## Reports and PDF export

An AI can write a finished, exportable document. It calls the analysis
tools, decides what the findings are, then calls `write_report` with its own
prose and whichever figures it wants:

```python
write_report(
  title="Artemisinin against P. falciparum",
  question="What concentration inhibits the parasite?",
  sections=[
    {"heading": "Finding", "body": "IC50 2 uM, Hill 1.0, R-squared 1.00."},
    {"figure": "dose_response", "fit": fit,
     "concentrations": [...], "responses": [...]},
    {"heading": "Numbers", "table": {"headers": [...], "rows": [[...]]}},
    {"note": "Evidence tier E1: measured, not predicted.", "kind": "warn"},
  ])
```

It returns a file path, a `sha256`, and a URL. Open it and press **Print →
Save as PDF**. Saved reports also appear in the web UI, so nobody has to
remember a hash.

Four figure types, all inline SVG: `dose_response` (measured points with the
fitted curve through them), `ranking` (a screen, best first, actives
marked), `roc`, and `plate` (the plate in its physical orientation, which
is the fastest way to see a dried edge or a row the dispenser missed).

Decisions worth knowing:

- **No PDF library.** No WeasyPrint, no wkhtmltopdf, no reportlab, no
  LaTeX. Each needs system libraries — Cairo and Pango on Windows are a
  support burden on their own — and that breaks "installs anywhere". Every
  machine that can open the file already has a PDF writer. The `@page`
  rules handle margins, pagination and page numbers.
- **No charting library either.** SVG is in every browser, prints as
  vector rather than blurry raster, and needs no JavaScript. Colours are
  literal and every series is distinguishable by shape *and* label, so a
  figure still reads on a monochrome laser printer — which is what a
  university department actually owns.
- **Self-contained.** No network, no external fonts, no script. A report
  opens on a laptop with the Wi-Fi off, years later. A test asserts it.
- **Addressed by content hash,** like every other artefact, so the same
  report always has the same URL and can be cited.
- **A figure never draws an IC50 the data do not support.** When the
  tested range never crossed 50% inhibition, the marker is omitted — a
  dashed line at a concentration nobody tested is a figure contradicting
  its own caption.
- **A section it cannot render is reported, never dropped.** A section an
  agent meant to include and that silently vanished is worse than an error.

## Read in this order

| Doc | What it settles |
|---|---|
| [00-principles.md](docs/00-principles.md) | Six principles, each with an enforcement point — incl. why Boltz-2 is the default and AlphaFold 3 is not |
| [01-scope.md](docs/01-scope.md) | What it is, what it is not, and six hard truths about what computation cannot do |
| [02-architecture.md](docs/02-architecture.md) | Six layers, four tables, one rule |
| [03-stack.md](docs/03-stack.md) | Python/TypeScript/Rust/Java verdict, and what we never build |
| [04-data.md](docs/04-data.md) | Every upstream source, its licence, how it is mirrored |
| [05-workflows.md](docs/05-workflows.md) | The five pipelines, step by step, with their validation tests |
| [06-agent-mcp.md](docs/06-agent-mcp.md) | The MCP tool surface, and the bounds on the loop |
| [07-roadmap.md](docs/07-roadmap.md) | Eight phases, each with a demo and a kill criterion |
| [08-governance.md](docs/08-governance.md) | Benefit sharing, data sovereignty, dual-use screening |
| [09-nodes.md](docs/09-nodes.md) | National nodes, offline operation, federation |
| [10-bench-loop.md](docs/10-bench-loop.md) | Protocols, plates, QC, and the loop that makes the platform learn |

Contributing: [CONTRIBUTING.md](CONTRIBUTING.md) ·
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)

## The one rule

All logic lives in `asili/services.py`. The web UI, the MCP server, the CLI
and the local-model agent are each a thin adapter over it — 75 lines for the
MCP server, 314 for the CLI, and none of them holding logic of their own. A
test reads the source files and fails if dispatch drifts back out into a face.

This is why "an AI can drive the whole platform" costs nothing extra — the
agent gets the same functions a human gets, because there is only one set — and
why losing the agent offline costs convenience and no capability.

## First three decisions

1. **Ship code publicly before securing partners.** This is infrastructure,
   not a drug programme, and infrastructure earns collaborators by existing.
   The trade-off is accepted with eyes open: calibration needs bench results,
   so the LIMS ingestion path ships early and any lab can opt into a shared
   calibration set. A hundred labs contributing forty results each beats one
   partner contributing two hundred.
2. **Build the validation harness before the screening pipeline.** A screen
   whose enrichment you have never measured is a random number generator with
   a progress bar — and when your users are strangers rather than colleagues,
   published enrichment numbers are the only credential you have.
3. **Put governance in the schema, not in a policy document.** Consent status
   and dual-use screening are `NOT NULL` constraints and service-layer gates.
   Retrofitting them after a funder asks costs the project.

## Licence

**Code: Apache-2.0.** Permissive — use it, fork it, sell what you build with
it. Chosen over MIT for the **express patent grant**: every contributor grants
a patent licence to every user, and anyone who sues over a patent in this code
loses their own licence to it. In a field whose endgame is patents, that
protection is worth the longer licence file, and it is what institutional
legal teams want to see before they adopt.

**Docs and curated data: CC BY-SA 4.0.** Share-alike here, not on the code: a
derived *dataset* of plant and pathogen knowledge should stay open, and
attribution through to the source communities — wherever they are — is a
governance requirement
([08-governance.md](docs/08-governance.md)), not a preference.

One known trade-off, recorded rather than hidden: Apache-2.0 is incompatible
with **GPLv2-only** code. It is fine with GPLv3, and largely moot here because
scientific tools are *invoked* as containers rather than linked
([docs/03-stack.md](docs/03-stack.md)) — it would only bite if a GPLv2-only
library had to be linked into Asili itself.
