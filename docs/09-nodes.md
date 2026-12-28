# 09 — National nodes and working offline

> *"A researcher in Kigali or Kisangani works at local-disk speed even when the
> internet is down."*

This is the single strongest idea in the vision, and it is the one that makes
Asili Biogen infrastructure rather than a website. It is also the constraint that
most shapes the engineering, so it gets its own document.

## Why it is load-bearing

A virtual screen reads a compound library a thousand times. Over a congested
10 Mbit academic link with an 80 ms RTT and a monthly cap, that workflow does
not run slowly — it does not run. Meanwhile the same work on a local NVMe
array is routine.

Three consequences follow, and they were already baked into
[02-architecture.md](02-architecture.md) for exactly this reason:

1. **Workflows never make network calls.** They read dated local snapshots.
2. **Content addressing by sha256.** Sync is a hash diff; a partial transfer
   resumes; an interrupted copy is detectable rather than silently truncated.
3. **Every job is idempotent and resumable.** Power cuts are normal operating
   conditions, not incidents.

## The honest disk conversation

"Every genome of every organism" is a true statement about what is *reachable*
and a false one about what fits on a node. SRA alone is tens of petabytes and
nobody mirrors it. Say so, and tier instead.

| Tier | Hardware | Holds | Rough size |
|---|---|---|---|
| **T0 — Seed** | A laptop or a 2 TB SSD | All African natural-product data (ANPDB, SANCDB, COCONUT), Swiss-Prot, all of PDB, ChEMBL, AlphaFold structures for your chosen proteomes, RefSeq genomes for your chosen taxa | **~0.3–1 TB** |
| **T1 — Institutional** | One server, 20–50 TB, 1 GPU | All bacterial + viral RefSeq, full UniProtKB, AlphaFold bacterial proteomes, PubChem, a ZINC drug-like subset, Kraken2 standard DB | **~10–30 TB** |
| **T2 — National** | A small rack, 200 TB+ | The above plus metagenomes, selected SRA, the full AlphaFold DB, and acts as the in-country upstream for every T0 and T1 node | **~100–300 TB** |

The point worth making loudly: **a T0 seed node runs real drug discovery.** The
entire African natural-products corpus is under a gigabyte — it fits on a
phone. A researcher with a laptop and the seed snapshot can do W2 and W3
([05-workflows.md](05-workflows.md)) with no internet at all. Everything above
T0 is about breadth, not capability.

## Releases, not streams

A node does not continuously sync. It installs a **dataset release**:

```
asili-release-2027.03/
├── MANIFEST.json      # {logical_name: {sha256, bytes, licence, upstream_version}}
├── MANIFEST.sig       # signed by the publishing node
└── blobs/             # content-addressed
```

- **Immutable and citable.** A paper cites `asili-release-2027.03`, and
  anyone, anywhere, can reproduce the run against the identical bytes. This is
  worth more to a publishing scientist than any feature in the UI.
- **Licence-aware.** The manifest carries each source's licence, and the
  packager refuses to include anything whose source module declares
  `REDISTRIBUTABLE = False` ([04-data.md](04-data.md)). Non-redistributable
  sources are fetched per-node under that node's own licence.
- **Diffable.** Upgrading from `2027.03` to `2027.06` transfers only the blobs
  whose hashes changed — typically a small fraction, because reference genomes
  and solved structures do not churn.

### Transport, in order of preference

1. **rsync / zsync** against the manifest. Resumable, delta-aware, universally
   available, zero new code.
2. **BitTorrent** between peer nodes. Several institutions pulling the same
   release is precisely the case torrents were built for, and it takes load off
   whichever node has the best link.
3. **A courier and a 20 TB drive.** Not a joke, and not a fallback — for a full
   T1 seed, a disk in a bag has higher effective bandwidth than most African
   academic links, by a wide margin. The release format is designed to be
   handed over on a disk, verified by hash, and installed offline. Design for
   sneakernet as a first-class path and the slow-link problem mostly
   disappears.

Deliberately skipped: a custom sync protocol, IPFS, a bespoke P2P layer. rsync
and torrents solved this decades ago.

## Federation: share queries, not data

When a second node exists ([07-roadmap.md](07-roadmap.md), Phase 8):

- Each node exposes a **read-only query API** over its own assertions.
- A cross-node search fans out, merges, and tags every result with its origin
  node. No data leaves home unless its governance body says it may.
- Every `assertion` carries a `node_id`. Two nodes disagreeing is representable
  and normal — the schema was built for contradiction already
  ([02-architecture.md](02-architecture.md)).
- **No global coordinator, no consensus protocol, no shared write path.** A
  node that goes offline degrades the federation's recall and nothing else.

This is federation as a Phase 8 feature precisely because building it earlier
means building a distributed system for one user.

## Running the agent offline

The uncomfortable part: the pipelines run offline, but a frontier model does
not.

Degrade in three steps, and be explicit in the UI about which one is active:

| Connectivity | Mode |
|---|---|
| Online | Frontier model drives the MCP loop ([06-agent-mcp.md](06-agent-mcp.md)) |
| Offline, node has a GPU | A local open-weights model handles search, summarisation and simple tool chains. Honest limitation: local models are markedly weaker at long-horizon tool use, so cap campaign length and raise the human-review frequency. |
| Offline, no GPU to spare | **Pipelines only** — the UI and CLI drive the same workflows directly. |

The third row is the one that matters: because the agent is a thin adapter over
the service layer, losing it costs convenience and loses no capability. That is
the payoff for the one rule in the architecture. **Never build a workflow that
only an agent can invoke.**

## Designing for the grid

Operational requirements, stated as requirements because they will otherwise
be discovered at 2 a.m.:

- **Power loss mid-run is routine.** Postgres journaling plus Snakemake's
  file-based resumption means a 40-hour screen resumes at the last completed
  step, not from zero. Verify this with a real test: `kill -9` the worker
  mid-screen, restart, confirm it continues. Put that test in CI.
- **UPS sized for clean shutdown**, not for continued operation. Five minutes
  is enough; an hour is a waste of money that should have gone into disks.
- **Thermals before teraflops.** A GPU in an unairconditioned room throttles.
  Budget cooling as part of the node spec, not as a facilities afterthought.
- **Disks fail and backups are often absent.** The content-addressed store
  makes a peer node a usable backup: re-fetch by hash from any node holding the
  same release. Replication falls out of the design for free.
