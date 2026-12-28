# 04 — Data sources

All of these are free and public. **Verify each URL and licence before you
mirror it** — this list is a starting map, not a guarantee of current state.

## Rule: pinned snapshots, never live calls

A workflow never reaches out to the internet. It reads a **dated local
snapshot**, recorded in `run.inputs` by hash. Upstream outages cannot break a
run, and a result from 2027 can still be reproduced in 2030 when NCBI has
reorganised its FTP layout for the third time.

`asili/sources/*.py` holds one module per upstream, each with the same two
functions: `fetch(version)` and `normalise()`. Refresh is a scheduled job, not
a side effect of science.

## Pathogen genomics

| Source | Holds | Notes |
|---|---|---|
| **NCBI RefSeq / GenBank / SRA** | Everything, mostly | The baseline. Mirror selectively — full RefSeq is multi-TB; take the taxa you work on. |
| **ENA** (EMBL-EBI) | Mirror of the above | Often faster from Africa. Prefer it. |
| **BV-BRC** | Curated bacterial + viral pathogens, with AMR phenotypes | The single best starting point for pathogen work. Replaced PATRIC. |
| **Pathogenwatch** | Genomic epidemiology, lineage calls | Strong *Salmonella typhi*, *N. gonorrhoeae*, *S. pneumoniae* coverage. |
| **CARD** + **AMRFinderPlus DB** | Antimicrobial resistance genes | CARD has licence terms for commercial use — read them. |
| **MGnify** | Metagenome assemblies | Where undersampled African environmental and gut organisms actually live. |
| **NCBI Virus** | Viral surveillance sequences with geography and date | Finding what is actually circulating in Africa, and which targets are conserved across it |
| **GISAID** | Influenza, SARS-CoV-2, RSV | Registration + strict terms. Supported but never bundled. |
| **VEuPathDB** (PlasmoDB, TriTrypDB, ToxoDB…) | Curated parasite genomics: malaria, trypanosomiasis, leishmaniasis, toxoplasmosis — genes, essentiality, expression | **A major gap if omitted.** The parasitic diseases carry an enormous African burden and are commercially neglected, which is precisely where an African platform has room to lead |

**The sampling-bias problem is real and is the thing worth fixing.** African
isolates are a small fraction of these databases. The platform should make
*depositing* new African genomes as easy as consuming existing ones — that is
how Asili Biogen becomes a source and not just a sink, and it is the most defensible
long-term asset in the whole design.

## Proteins and structures

| Source | Holds |
|---|---|
| **UniProt / UniRef** | Sequences, functional annotation, the identifier spine of the whole system |
| **AlphaFold DB** | 200M+ predicted structures — **always look here before folding anything** |
| **PDB / PDBe** | Experimental structures, and the ligand poses worth trusting |
| **InterPro, Pfam** | Domain architecture, used for druggability heuristics |
| **STRING** | Protein–protein interaction, for pathway context |
| **DEG / OGEE** | Essential genes — the core of target selection |
| **TDR Targets** | Druggability for neglected-disease pathogens specifically. Purpose-built for exactly this work. |

## Compounds

| Source | Holds | Why |
|---|---|---|
| **ChEMBL** | ~2.4M bioactive compounds with measured activities | The training set for every scorer we build |
| **PubChem** | ~120M compounds | Breadth, and cross-references everywhere |
| **ZINC22** | Billions, purchasable, docking-ready | Virtual screening at scale; filter hard before use |
| **DrugBank** | Approved drugs | **Repurposing** — the fastest realistic path to clinic |
| **COCONUT** | ~700k natural products, aggregated | The global natural-product baseline |
| **BindingDB** | Measured binding affinities | Benchmarking our own scorers honestly |

### African natural products — the strategic set

| Source | Holds |
|---|---|
| **ANPDB** (african-compounds.org) | The umbrella African NP database: ~11,000 compounds from ~1,750 species, literature 1962–2024, with a 2026 *Nucleic Acids Research* paper. Open access, full dataset downloadable. **Start here.** |
| **NANPDB / EANPDB** | Northern and East African sets, now folded into ANPDB |
| **SANCDB** (sancdb.rubi.ru.ac.za) | South African natural compounds, fully referenced, actively maintained |
| **AfroDb** | African medicinal plant compounds with 3D structures prepared for docking |
| **NPASS** | Natural products with *quantitative* activity data — rare and valuable |

Expect to do real curation work: name collisions, missing stereochemistry,
structures drawn only in a 1987 paper's figure. Budget for it. This curation is
itself a contribution worth publishing.

## Plant genomics

| Source | Holds |
|---|---|
| **Ensembl Plants** | Plant reference genomes |
| **Plant Metabolic Network** | Plant metabolic pathways |
| **MIBiG** | Characterised biosynthetic gene clusters |

These three exist for one reason: **finding the genes that make a medicinal
compound.** A plant genome plus plantiSMASH gives the biosynthetic gene
cluster, and the cluster gives a route to producing the compound in yeast or
cell culture instead of stripping bark (W3c, step 5). It is the difference
between a lead that threatens a species and one that does not.

## Writing the library, not only reading it

Most species on Earth have never been sequenced, and that includes many African
pathogens' wild relatives and the great majority of African medicinal plants.
Mirroring alone makes Africa a consumer of a library written elsewhere.

A sequencing programme with African genomics centres — following the **African
BioGenome Project**'s model — is therefore part of the data layer, not an
adjunct to it. Two returns, and the second is the one that pays:

1. The Library of Life gets written *by* Africa, not only *about* Africa.
2. **Medicinal plant genomes reveal the biosynthetic gene clusters behind their
   compounds** — which is the supply solution for every destructively-harvested
   species in `data/seed/plants.yaml`.

## Plants and traditional knowledge

| Source | Holds |
|---|---|
| **World Flora Online**, **POWO** (Kew) | Accepted species names — the taxonomic backbone. Resolve every plant name through these before anything else; synonymy chaos is the #1 data-quality problem in ethnobotany. |
| **GBIF** | Occurrence records — where a species actually grows, which decides whether a lead is sourceable |
| **PROTA**, **Prelude Medicinal Plants** (Africa Museum, Tervuren) | Documented African ethnomedicinal use |
| **Dr. Duke's Phytochemical and Ethnobotanical Databases** (USDA) | Plant → constituent compound mappings |
| **LOTUS** (~276,500 compounds) / **COCONUT** | Structure ↔ organism links, open and machine-readable — the chemical library of the plant kingdom |
| **National pharmacopoeias** | e.g. Nigerian, Ghanaian, Tanzanian herbal pharmacopoeias — often the best regional source, often print-only |

**Traditional knowledge is not public-domain data.** Even where a record sits
in an open database, the Nagoya Protocol and national ABS law may govern its
use. Every traditional-use record in Asili Biogen carries a provenance and
consent-status field, and the field is mandatory. See
[08-governance.md](08-governance.md).

## Phage

**PhageScope**, **INPHARED**, **Actinobacteriophage DB** (PhagesDB), and the
Milk/Mycobacteriophage collections. Phage therapy is one of the few
interventions where the path from discovery to a treated patient is short
enough to matter this decade, and the raw material — bacteriophage in local
sewage and water — is free and locally abundant.

## Licensing, honestly

Most of the above are CC0, CC BY, or public domain. Several are not: CARD has
commercial terms, GISAID has strict redistribution rules, DrugBank's full data
requires a licence, and some natural-product sets are academic-use only.

`asili/sources/<name>.py` declares `LICENCE` and `REDISTRIBUTABLE` as module
constants, and the packaging step refuses to bundle anything where
`REDISTRIBUTABLE is False`. Make the licence a property of the code, not a note
in a wiki nobody reads.

## Screening at ingest — scoped honestly

The proposal to screen every sequence against sequences of concern (IBBIS
Common Mechanism / Commec) at ingest, and tag an access tier before it becomes
searchable, is right in intent and needs a threat model to be affordable.

GenBank release 273 holds **60.07 trillion bases in 6.68 billion records**.
Screening all of it per-record is neither cheap nor useful: it is already
public, and re-screening public data protects nobody. So:

| Path | Screening |
|---|---|
| **Mirrored public archives** (RefSeq, UniProt, PDB) | Taxonomy-level tagging only. Records of controlled organisms get an access tier; no per-record sequence screen |
| **User-uploaded sequences** | Full Commec-style screen at ingest. This is the path where novel or deliberately-constructed material can enter |
| **Anything formatted for a synthesis order** | Full screen before export, every time ([08-governance.md](08-governance.md)) |

The same reasoning applies to embeddings. Vector-indexing every sequence is the
stated ambition and it does not survive arithmetic at 6.68 billion records.
**Embed selectively**: proteins of organisms a node actually works on, all
natural-product structures, and plant records — which is a few million vectors,
comfortably inside pgvector, and covers essentially every query the agent will
ask. Expanding coverage later is a reindex, not a redesign.
