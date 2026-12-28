# 03 — Stack and language choices

You know Python, JavaScript, Java and Rust. Here is where each goes, and where
it doesn't.

## Verdict

| Language | Role | Share of codebase |
|---|---|---|
| **Python 3.12+** | Everything scientific, the service layer, the API, the MCP server, the workflows | ~85% |
| **TypeScript** | Web UI only | ~15% |
| **Rust** | Nothing yet. One crate later, if a profiler demands it | 0% |
| **Java** | Nothing. | 0% |

### Python — not a preference, a constraint

Every tool in this domain is Python or has a Python binding: Biopython, RDKit,
OpenMM, COBRApy, Chemprop, scikit-learn, PyTorch, Snakemake, FastMCP. Writing
the orchestration layer in anything else means writing an FFI bridge to Python
anyway. The scientific cost of leaving Python exceeds any engineering benefit.

The performance objection does not apply: the heavy numerical work is already
in C++/CUDA inside those libraries. Python is the glue, and glue is not the
bottleneck.

Use `uv` for environments and `ruff` for lint/format. Type hints on the service
layer, not everywhere.

### TypeScript — later, and only for the UI

**Revised.** The shipped UI is a single HTML page served by Python's stdlib
`http.server`, with vanilla `fetch`. No Node, no npm, no build step — because
the users are non-technical researchers on university machines, and
`pip install asili && asili serve` has to be the whole story.

Known ceiling, named: no component model, no bundler, one page. Revisit
SvelteKit when the UI genuinely outgrows that — with a reason, not a guess.
What follows applies at that point.

**SvelteKit.** Less ceremony than React for a data-heavy internal tool, and the
UI is mostly tables, forms and embedded viewers. React is a defensible
alternative if you want the larger hiring pool; it is not worth re-litigating
after you start.

### "See" — every viewer is a solved problem

Embed, do not build:

| Need | Use |
|---|---|
| 3D protein, DNA/RNA, ligand pose | **Mol\*** (`molstar`) |
| 2D molecule depiction, SMILES editing | **RDKit-JS** |
| Genome / alignment tracks, base-level | **IGV.js** |
| RNA secondary structure | **forna** / **R2DT** |
| Multiple sequence alignment | **MSAViewer** |
| Entity–assertion network | **Cytoscape.js** |

Charts: whatever you already know. This is not where the value is.

### PDF: the browser prints it

No ReportLab, no WeasyPrint, no wkhtmltopdf, no LaTeX. Each needs system
libraries (Cairo, Pango, Qt) that break the install-anywhere promise, and on
Windows they are a support burden of their own.

Reports are **self-contained HTML with `@page` print rules**. Every computer
that can open the file already has a PDF writer: Ctrl/Cmd-P, Save as PDF.
Pagination, margins, page numbers and link expansion are CSS.

Upgrade path, if a headless server ever needs PDFs with no human present: add
Playwright as an optional extra and call `page.pdf()` on the same HTML. The
HTML does not change.

**Render server-side when the link is bad.** A structure viewer that downloads
a 40 MB mmCIF is unusable on a shared campus connection. The node holds the
file locally already, so give the UI a server-rendered image by default with
an "open interactive" button — and strip waters, cap at the biological
assembly, and send mmCIF-binary rather than PDB text when the user does open
it. Low bandwidth is a first-class requirement
([09-nodes.md](09-nodes.md)), and it is a UI concern as much as a mirroring
one.

### Rust — deferred, with a named trigger

Rust is the right tool for exactly one class of problem here: scanning tens of
gigabytes of sequence with a custom algorithm that has no existing
implementation. We do not have that problem yet, and probably never will,
because `minimap2`, `DIAMOND` and `bowtie2` already own it in C.

**Write Rust when, and only when:** a profiler shows a pure-Python hot loop
over sequence or structure data costing >10 minutes per run, and no existing C
library covers it. Then it is one PyO3 crate (`maturin`, the `bio` and
`needletail` crates), called from Python, not a rewrite.

A `asili-mcp` daemon in Rust for single-binary deployment is a real
temptation. Resist it: the MCP server must call the same Python service
functions the API calls, and a Rust process would have to re-implement or
subprocess them. One language for one layer.

### Java — no

Nothing in the pipeline needs it. Nextflow runs on the JVM, but we use
Snakemake (below), and even with Nextflow you write Groovy DSL, not Java. Your
Java experience is useful for reading Cytoscape and Nextflow internals and for
nothing else here. This is a feature: one less runtime to install on a cluster.

## Dependency choices, decided

| Decision | Choice | Rejected | Why |
|---|---|---|---|
| Workflow engine | **Both: Nextflow for nf-core, Snakemake for our own** | Snakemake only; Nextflow only; Airflow/Prefect | **Revised.** See below — this was Snakemake-only in an earlier draft and that was wrong. |
| Database | **SQLite shipped, Postgres optional** | Neo4j, Mongo, Elasticsearch, DuckDB | **Revised** — see [02-architecture.md](02-architecture.md). SQLite ships inside Python, so `pip install` is the entire install. Postgres when a node has concurrent writers or needs pgvector. One database either way. JSONB for flexible props, recursive CTEs for graph traversal, pgvector for similarity, `SKIP LOCKED` for the queue, full-text search built in. Four services collapsed into one. |
| Queue | **Postgres `SKIP LOCKED`** | Celery, RQ, Redis, SQS | ~20 lines, transactional with the data it describes, one less thing to run. Add a real broker above ~1k jobs/sec, which is far past GPU-bound reality. |
| Vectors | **pgvector** | Pinecone, Qdrant, Chroma | Same database, same backup, same transaction. Our corpora are 10⁵–10⁷ vectors — well inside pgvector's range. |
| API | **FastAPI** | Django, Flask | Async, OpenAPI for free, Pydantic models reused by the MCP layer. |
| MCP server | **FastMCP** (Python) | Hand-rolled JSON-RPC | Thin wrapper over the service layer. See [06-agent-mcp.md](06-agent-mcp.md). |
| Containers | **Docker** + **Apptainer** | Conda-only environments | Scientific tools have brutal, conflicting dependencies. Conda alone is not reproducible across years; a pinned image digest is. Apptainer because university clusters forbid Docker. Use **BioContainers** images — they already exist for nearly every tool here. |
| Auth | **An IdP** (institutional SSO / OIDC) | Rolling our own | Health-adjacent data, multiple institutions. Never write this. |
| Python deps | **uv** for dev, plain `pip` must always work | poetry, conda-for-python | uv is fast and has lockfiles, but the install instructions a stranger follows must be `pip install asili` with no extra tool. |
| CLI | **argparse** | Typer, Click | Stdlib. Seven subcommands do not need a framework. |
| Runtime deps | **PyYAML, and nothing else** | — | The seed data is YAML because ethnobotanists review it by pull request. Every other core dependency is stdlib — that is what makes the install work everywhere. Scientific tools are containers, invoked, never imported. |

### Two workflow engines, reluctantly

An earlier draft of this document chose Snakemake alone, on the reasoning that
it is Python-native and matches the rest of the stack. That reasoning was
sound and the conclusion was still wrong, because it ignored **nf-core**.

nf-core is a curated, community-maintained, version-pinned collection of
bioinformatics pipelines — `bacass` for bacterial assembly and annotation,
`viralrecon` for viral surveillance, `mag` for metagenomes, `funcscan` for AMR
and BGC screening. They are tested against real data by hundreds of labs and
they are the single largest body of reusable work in this entire domain. They
are also Nextflow, and that is not negotiable from our side.

The three options were: reimplement them in Snakemake (weeks of work to produce
something worse, and a permanent maintenance burden — the exact failure this
project cannot afford); use Nextflow for everything (gives up Python-native
glue and a `conda`-free local dev loop for the 80% of our work that is not
genomics); or run both.

**Run both.** Nextflow executes nf-core pipelines unmodified, pinned by
revision. Snakemake handles our own chemistry, screening and natural-product
glue. They meet at the file system — the content-addressed blob store is the
interface, so neither engine knows the other exists.

The honest cost: two engines, two sets of configuration, a JVM on every node,
and a new contributor has to learn whichever one their change touches. That is
a real tax, and it is still much cheaper than maintaining a fork of nf-core.
`ponytail:` the lazy move here is *not* the smaller dependency list — it is
not writing the pipelines.

### The container pattern — `asili/runner.py`

Implemented, and the template for every heavy tool that follows. Nothing
imports a scientific engine; it is **invoked**.

Runtime order, and the reason for it:

1. **A native binary on PATH.** University clusters install tools as modules,
   and a researcher who already has `vina` should not have to install Docker
   to use it.
2. **Apptainer or Singularity.** What HPC centres actually permit, because
   they need no root daemon.
3. **Docker or Podman.** What a laptop has. Presence on PATH is not enough —
   Docker is commonly installed with its daemon stopped, so the runner asks
   the daemon and falls through if it does not answer.

When none is available the job is not attempted: the caller gets
`ran: False`, the reason, and what to install. A stack trace helps nobody,
and the node is explicitly useful without any of this.

**Containers always run with `--init`.** This is not a tuning flag. Many
BioContainers images start the tool through a shell wrapper that forks the
real binary and waits for it. With no init process that wrapper becomes PID 1
inside the container, and PID 1 does not reap orphaned children: the binary
finishes, becomes a zombie, and the container sits there until the timeout
fires. Measured with `autodock-vina`: **ten minutes of a container that looked
busy and had already finished, against 22 seconds with `--init`.** The failure
mode is indistinguishable from a slow calculation, which is exactly why it is
written down here and asserted in the test suite.

**Pin images by digest, and pull before you trust a tag.** BioContainers tags
are generated and look guessable; they are not. `autodock-vina:1.2.5--h4ac6f70_1`
is a perfectly plausible tag that was never built. A wrong tag fails at run
time, deep inside a workflow, long after the researcher asked for a result.
Query `https://quay.io/api/v1/repository/biocontainers/<tool>/tag/`, pull it,
then record the digest. The newest Vina on BioContainers is 1.1.2, not 1.2.x.

## Scientific tools we orchestrate and never reimplement

Writing any of these yourself is the single easiest way to kill this project.

**Sequence** — BLAST+, DIAMOND, MMseqs2, minimap2, BWA-MEM2, SPAdes/Flye,
Bakta (faster, better-licensed than Prokka), HMMER, MAFFT, IQ-TREE 2, Biopython.

**Pipelines (nf-core, run as-is)** — `bacass` (bacterial assembly + annotation),
`viralrecon` (viral surveillance), `mag` (metagenome assembly), `funcscan`
(AMR and biosynthetic gene cluster screening).

**Pangenomics** — Panaroo or PPanGGOLiN, to find the genes *every* African
clinical isolate carries. A target present in the reference genome but absent
from a third of circulating strains is a target that fails in the field.

**Pathogen-specific** — AMRFinderPlus and CARD/RGI (resistance genes), Kraken2
(metagenomic classification), Pathogenwatch and BV-BRC (genomic epidemiology),
Kaptive (capsule typing).

**RNA** — ViennaRNA (secondary structure, folding energies), LinearFold (long
sequences), Infernal + Rfam (structural families), R2DT (standard layouts).
Needed for riboswitch and UTR targets, and for any RNA-directed design.

**Immunoinformatics** — SignalP and TMHMM (surface exposure), BepiPred-style
B-cell epitope prediction, MHCflurry and IEDB tools for T-cell epitopes, and
**African HLA allele frequency data** (Allele Frequency Net Database) — the
part that makes W6 worth doing here rather than importing.

**Structure** — AlphaFold DB (look it up before folding — 200M+ structures are
already predicted, CC-BY-4.0), **Boltz-2** as the default predictor for
complexes with ligands and nucleic acids (MIT, commercial use allowed), ESMFold
(fast, when the lookup misses), RhoFold+ for RNA 3D structure, OpenMM +
GROMACS with Open Force Field parameters (dynamics, sparingly). AlphaFold 3 is
an optional academic-only extra, not a dependency
([00-principles.md](00-principles.md)).

Every structure carries its confidence block — pLDDT, PAE, Boltz confidence —
and the agent is required to report it, never to quote a pose as if it were
experimental.

**Free energy** — OpenFE for relative binding free energies on the final dozens
of candidates, with the caveat from [01-scope.md](01-scope.md) attached: ~1
kcal/mol is achievable for well-behaved systems, not guaranteed generally.

**Natural-product biosynthesis** — antiSMASH and plantiSMASH (biosynthetic gene
clusters), MIBiG (characterised clusters). The route to making a plant compound
in yeast instead of stripping bark — see W7 in
[05-workflows.md](05-workflows.md).

**Chemistry** — RDKit (the foundation; everything touches it). *Shipped as the
optional `[chem]` extra, not a core dependency: it is a large binary wheel, and
`pip install asili` has to work on any machine. `asili/chem.py` wraps it so
every structure-based function degrades with `available: false` and an install
hint rather than raising ImportError. This is the pattern to copy for every
heavyweight scientific dependency that follows.*, Open Babel,
AutoDock Vina / QuickVina-W, **GNINA 1.3** (CNN rescoring, covalent docking),
DiffDock-L (pose diversity), ADMET-AI (ADMET prediction), Chemprop (train on
*your own* assay data — this is what produced halicin and abaucin),
**REINVENT4** (generative design, scaffold hopping), AiZynthFinder
(retrosynthesis, i.e. "can a chemist actually make this").

**Systems biology** — COBRApy + BiGG/AGORA models (flux balance analysis, which
is the honest answer to "will knocking this out kill the bug").

**CRISPR** — CRISPOR / CHOPCHOP (guide design), Cas-OFFinder (off-targets).

## Repo layout

```
asili_biogen/           # the repo
├── docs/
├── asili/              # the Python package
│   ├── store/        # postgres + blob access, the only SQL in the project
│   ├── sources/      # one mirror module per upstream (ncbi.py, anpdb.py, …)
│   ├── services/     # THE LOGIC. targets.py, screening.py, herbs.py, …
│   ├── api/          # FastAPI adapter      (~150 lines)
│   ├── mcp/          # FastMCP adapter      (~150 lines)
│   └── cli.py        # Typer adapter        (~100 lines)
├── workflows/        # Snakemake: one directory per pipeline
├── containers/       # Dockerfiles for anything BioContainers lacks
├── ui/               # SvelteKit
└── compose.yaml
```

`asili/services.py` is the project. The three adapters are interchangeable skins over
it. If `api/`, `mcp/` or `cli.py` grows past a few hundred lines, logic has
leaked upward — push it back down.
