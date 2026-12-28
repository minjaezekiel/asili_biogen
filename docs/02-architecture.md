# 02 — Architecture

## Shape

Six layers. The only stateful services are **Postgres** and an **object store**.
Everything else is a process that can be killed and restarted.

```
┌──────────────────────────────────────────────────────────────┐
│  FACES                                                       │
│  Web UI (SvelteKit)      MCP server (agents)      CLI        │
└───────────────┬──────────────┬────────────────────┬──────────┘
                │              │                    │
┌───────────────▼──────────────▼────────────────────▼──────────┐
│  SERVICE LAYER  — plain Python functions, no framework       │
│  find_targets() · screen_library() · herb_to_leads() · ...   │
│  Every face calls these. No logic lives above this line.     │
└───────────────┬──────────────────────────────────────────────┘
                │ enqueue
┌───────────────▼──────────────────────────────────────────────┐
│  RUN LAYER  — Snakemake workflows, each step a container     │
│  annotate · fold · dock · admet · generate · retrosynth      │
└───────────────┬──────────────────────────────────────────────┘
                │ writes
┌───────────────▼──────────────────────────────────────────────┐
│  EVIDENCE STORE  (Postgres)                                  │
│  entities · assertions · runs · provenance                   │
└───────────────┬──────────────────────────────────────────────┘
                │ references
┌───────────────▼──────────────────────────────────────────────┐
│  BLOB STORE  — content-addressed by sha256                   │
│  FASTA · PDB/mmCIF · SDF · alignments · model weights        │
└───────────────┬──────────────────────────────────────────────┘
                │ mirrored from
┌───────────────▼──────────────────────────────────────────────┐
│  UPSTREAM  NCBI · UniProt · AlphaFold DB · ANPDB · CARD · …  │
└──────────────────────────────────────────────────────────────┘

   GOVERNANCE is a vertical spine, not a layer: consent status and
   dual-use gates are schema constraints and service-layer checks, so
   they apply to every face at once and none can route around them.
```

### The one rule

**All logic lives in the service layer.** The UI, the MCP server and the CLI are
each under ~200 lines of adapter. This is what makes "an AI can drive it" cost
nothing extra — the agent gets the same functions a human gets, because there is
only one set.

If you find yourself writing a calculation inside an HTTP handler or an MCP
tool, stop. It belongs one layer down.

## What actually ships: SQLite first

**Revised, after the requirement that the tool install easily on any
platform.** The design below specifies Postgres, and for a shared national node
that is still right. But a Postgres requirement means Docker, which means a
researcher on Windows without admin rights, or on a laptop with a bad link,
cannot run the thing at all. That contradicts
[00-principles.md](00-principles.md) before a line of science happens.

So the shipped core is **SQLite**, which is inside Python already:

| | SQLite (shipped) | Postgres (shared node) |
|---|---|---|
| Install | `pip install asili` | Docker or a DBA |
| JSON props | `json_extract` | JSONB |
| Graph traversal | recursive CTEs | recursive CTEs |
| Full-text | FTS5 | built-in |
| Vectors | none | pgvector |
| Writers | one at a time | many |

**Known ceiling, named: one writer, no vector search.** Both are fine for a
single institution for years. The upgrade path is a Postgres backend behind
the *same* `asili/store.py` functions, added when a node genuinely has
concurrent writers or needs similarity search — not before.

Everything below describes the data model, which is identical on both.

## Evidence store: the data model

Four tables carry almost everything. Resist adding more.

```sql
-- A thing. Genome, protein, compound, plant, phage, guide RNA.
entity(
  id          bigserial primary key,
  kind        text not null,              -- 'protein' | 'compound' | 'plant' | ...
  ref         text not null,              -- canonical external id: UniProt acc, InChIKey, ...
  props       jsonb not null default '{}',-- kind-specific fields
  unique (kind, ref)
);

-- A claim about one or two entities, produced by a run.
assertion(
  id          bigserial primary key,
  subject     bigint not null references entity,
  predicate   text   not null,            -- 'binds' | 'inhibits' | 'is_essential_in' | 'occurs_in'
  object      bigint references entity,   -- null for unary facts
  value       double precision,           -- score, affinity, MIC
  unit        text,
  confidence  double precision,
  evidence    text not null,              -- 'E0'|'E1'|'E2'|'E3'|'E4'|'C'
  check (evidence in ('E0','E1','E2','E3','E4','C')),
  run_id      bigint not null references run,
  created_at  timestamptz default now()
);

-- One execution of one workflow. This is the provenance record.
run(
  id            bigserial primary key,
  workflow      text not null,
  workflow_hash text not null,   -- git sha of the workflow definition
  params        jsonb not null,
  inputs        jsonb not null,  -- {name: sha256}
  image_digests jsonb not null,  -- {step: container digest}
  status        text not null,   -- queued|running|ok|failed
  started_at    timestamptz,
  finished_at   timestamptz
);

-- What a human actually chose to put on a plate, and why.
-- This is what makes "does the model beat intuition?" answerable.
selection(
  id          bigserial primary key,
  campaign    bigint not null,
  entity_id   bigint not null references entity,
  mode        text   not null,  -- 'model'|'human'|'traditional'|'explore'|'random'
  rank_shown  int,              -- where the ranking had put it, null if unranked
  p_hit       double precision, -- calibrated probability AT SELECTION TIME
  chosen_by   text   not null,
  note        text,             -- the researcher's reason, in their words
  chosen_at   timestamptz default now()
);

-- Big files live outside the DB.
blob(
  sha256      text primary key,
  uri         text not null,
  bytes       bigint,
  media_type  text
);
```

`selection.p_hit` is frozen at selection time on purpose. Re-calibration later
must not rewrite history, or the platform's own accuracy record becomes
unfalsifiable.

Three properties fall out of this for free:

- **Reproducibility.** `run` pins workflow git sha + container digests + input
  hashes. Re-running is literal, not approximate.
- **A knowledge graph without a graph database.** `assertion` *is* the graph.
  Recursive CTEs handle multi-hop queries ("plants whose compounds hit targets
  essential in *M. tuberculosis*"). A dedicated graph DB buys nothing at the
  10⁷-edge scale we will actually reach.
- **A prediction can never be silently promoted to a fact.** `evidence` is
  `NOT NULL` and constrained. A computational claim is `C` forever unless a
  *new* assertion, from a run that ingested experimental data, says otherwise
  — the old row is never edited. See the evidence ladder in
  [01-scope.md](01-scope.md).
- **Contradiction is representable.** Two runs can assert opposite things about
  the same pair. Science does this constantly. A schema that cannot hold
  disagreement will be fought by its users within a month.

### Jobs

`run` is also the queue. `SELECT ... FOR UPDATE SKIP LOCKED` on
`status='queued'`. No Redis, no Celery, no RabbitMQ.

```sql
-- the entire job broker
UPDATE run SET status='running', started_at=now()
WHERE id = (SELECT id FROM run WHERE status='queued'
            ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING *;
```

This holds to roughly thousands of jobs/second, which is several orders of
magnitude past what a GPU-bound scientific workload produces.

## Blob store

Content-addressed: the key *is* the sha256 of the content. Local filesystem in
dev, MinIO or S3 in production — same interface either way (`s3fs` or boto3).

Why content addressing: the same reference genome gets downloaded by four
workflows and stored once; a cache hit is a hash comparison; and the
reproducibility claim in `run.inputs` is verifiable rather than asserted.

## Compute

Three tiers. A workflow step declares which it needs; the scheduler places it.

| Tier | For | Typical |
|---|---|---|
| **CPU** | annotation, alignment, docking, cheminformatics | Embarrassingly parallel, scales across cores |
| **GPU** | folding, co-folding, CNN rescoring, generative chemistry | 1 × 24–80 GB card covers Phases 1–4 |
| **Burst** | large screens | Spot/preemptible cloud or a partner HPC via Apptainer |

Start on **one GPU workstation**. A single RTX 4090/A6000 class box runs the
entire platform through Phase 4. Do not provision a cluster for a user base of
one.

## Deployment

```
docker compose up     # postgres + minio + api + worker + ui
```

That is production for the first year. HPC steps run the same containers under
Apptainer because that is what university clusters allow.

Skipped: Kubernetes, service mesh, autoscaling, multi-region. Add when a second
institution runs its own instance and needs federation — which is a Phase 6
concern and also the point at which these choices should be re-made with real
numbers.

## Failure posture

Scientific jobs fail constantly and normally: a structure won't fold, a ligand
won't parameterise, an upstream FTP times out. This is not exceptional, it is
the steady state.

- Every workflow step is **idempotent and resumable** — Snakemake's model, used
  as intended.
- A failed *compound* never fails a *screen*. Per-item failures are recorded as
  assertions with `confidence = null` and a reason, and the screen continues.
- Upstream mirrors are **pinned snapshots**, not live calls. NCBI being down
  must not break a run, and more importantly, a run from last March must still
  be reproducible in two years.
