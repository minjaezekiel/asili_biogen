# 06 — The agent layer (MCP)

Your instinct here is right and it is the most interesting part of the design:
sequence data, structures and chemical space are machine-readable, scoring is
automatable, so the design→score→refine loop can run without a human in each
cycle. The human moves from *doing* each cycle to *setting the objective and
judging the output*.

The architectural cost of this is near zero, because of the one rule in
[02-architecture.md](02-architecture.md): the MCP server is a 75-line adapter
over the same service functions the UI calls. An agent is just another client.

## The tool surface

Keep it small. Agents reason badly over 60 tools and well over 15. Each maps to
one service function.

```python
# asili/mcp/server.py — the whole shape of it
from fastmcp import FastMCP
from asili import services

mcp = FastMCP("asili")

# --- search: cheap, synchronous, read-only
@mcp.tool()
def find_organism(query: str) -> list[dict]: ...
@mcp.tool()
def find_compound(query: str) -> list[dict]: ...       # name, SMILES, InChIKey
@mcp.tool()
def find_plant(query: str) -> list[dict]: ...          # resolves synonyms via WFO
@mcp.tool()
def get_structure(uniprot_or_pdb: str) -> dict: ...

# --- evidence: query the assertion graph
@mcp.tool()
def query_evidence(subject: str, predicate: str | None = None) -> list[dict]: ...
@mcp.tool()
def explain(assertion_id: int) -> dict: ...            # full provenance chain

# --- long jobs: return a run_id immediately, never block
@mcp.tool()
def run_target_discovery(genome_ref: str, **opts) -> RunHandle: ...
@mcp.tool()
def run_screen(target: str, library: str, budget: int) -> RunHandle: ...
@mcp.tool()
def run_herb_analysis(plant: str, use: str | None = None) -> RunHandle: ...
@mcp.tool()
def run_phage_match(isolate_genome: str) -> RunHandle: ...
@mcp.tool()
def design_analogues(seed_smiles: str, objective: dict, n: int = 100) -> RunHandle: ...

# --- job control
@mcp.tool()
def run_status(run_id: int) -> dict: ...
@mcp.tool()
def run_results(run_id: int, top: int = 50) -> list[dict]: ...

# --- cheap synchronous chemistry, for in-loop reasoning
@mcp.tool()
def score_compound(smiles: str, target: str) -> dict: ...   # single dock+ADMET
@mcp.tool()
def compound_properties(smiles: str) -> dict: ...           # RDKit, instant
```

Three design rules, each learned the hard way:

**1. Long jobs return a handle, never block.** A screen takes hours. The tool
returns `{run_id, status, eta}` immediately and the agent polls. An MCP tool
that blocks for four hours times out and poisons the conversation.

**2. Results are summaries with handles, never dumps.** `run_results` returns
the top 50 with a URL to the full set. An agent that pulls 10,000 docking rows
into its context has destroyed its own ability to reason.

**3. Every tool output carries an evidence tier, provenance and uncertainty.**
Not `{"score": -9.2}` but `{"score": -9.2, "evidence": "C", "method":
"gnina-1.3", "run_id": 4412, "confidence": "low", "caveat": "ligand outside
ADMET applicability domain"}`.

`evidence` is mandatory on every returned record, and the system prompt
instructs the agent to carry the tier into any prose it writes — "predicted to
bind (tier C)" rather than "binds". An agent that drops the tier is producing
the exact failure the ladder exists to prevent.
This is what stops the agent producing fluent, confident, wrong narratives — the
specific failure mode that would discredit the whole platform on first contact
with a real scientist.

## What exists today

24 tools, generated from one catalogue in `asili/services.py`.
Adding a function there exposes it over MCP, the web API and the local-model
agent at once — the schemas come from the signature, so the faces cannot
drift apart.

| Policy | Tools |
|---|---|
| discover | `add_compound` · `evidence_scale` · `find` · `get_plant` · `get_structure` · `node_capability` · `node_stats` |
| analyse | `assay_plan` · `binding_site` · `compare_compounds` · `compound_properties` · `extraction_plan` · `fit_curve` · `ingest_plate` · `interaction_check` · `measure_enrichment` · `node_hit_rate` · `production_estimate` · `sustainability` |
| design | `derivatise` |
| simulate | `dock_compound` · `screen_library` |
| record | `record_result` · `write_report` |

### Delivering a finished document

`write_report` is the export path for an agent-driven campaign, and the
reason the `record` tier is not read-only. A model runs the analysis tools,
decides what the findings are, and calls it with its own prose plus whichever
figures it wants — `dose_response`, `ranking`, `roc`, `plate`. The result is
self-contained HTML with inline SVG charts, stored by content hash, with a
path and a URL returned. PDF is the browser's own print-to-PDF; see
`asili/report.py` for why no PDF library ships.

Two behaviours matter for an agent in particular. A section it cannot render
comes back in `unknown_sections` rather than disappearing, because a model
cannot see that its figure was dropped. And a dose–response figure omits the
IC50 marker when the fit was extrapolated, so a model cannot produce a chart
that contradicts the caveat in its own caption.

**`record` is a tier of its own, and deliberately so.** Every other tool
emits a prediction at tier `C` or reads what is already stored.
`record_result` is the only one that writes a *measured fact* at tier `E1`,
and it is therefore the one write a reviewer should want to audit. Hiding
it under `discover` alongside `add_compound` would make the most
consequential write in the system the least visible. Nothing in this tier
is refused, but everything in it is logged with the run that produced it.

A note on the schemas, from a bug worth remembering: because
`asili/services.py` uses `from __future__ import annotations`, every
annotation arrives as a string. A type map keyed by the class silently
matched nothing and advertised all parameters as `string`, so a model was
told to send a string where a list was required. Resolved with
`inspect.signature(eval_str=True)`, and
`test_tool_schemas_report_real_types_not_everything_as_string` now checks
every tool.

Two ways to drive them:

- **`asili mcp`** — stdio MCP server for Claude Desktop, Cursor, Cline, Zed.
  Optional extra: `pip install "asili[mcp]"`.
- **`asili ask "..."`** — a built-in loop against a local Ollama model. Needs
  no extra dependency, because Ollama's chat endpoint is one POST and the
  stdlib can make it. Ollama is **not** itself an MCP client, which is why
  this second path exists: a researcher with a local model and no MCP client
  can still drive the whole node.

## Beyond tools: resources and prompts

Tools are the only part most MCP servers implement, and that leaves two
cheaper mechanisms unused.

**Resources** let a client browse state without spending a tool call or a
round of model reasoning:

```
genome://{accession}        plant://{id}         compound://{inchikey}
target://{uniprot}          job://{run_id}       evidence://scale
```

`evidence://scale` is small and matters more than it looks — it serves the
evidence ladder itself, so any client can render tiers correctly without the
model having to explain them.

**Prompts** encode expert workflows as parameterised templates:
`target_nomination`, `np_screen`, `phage_hunt`, `guide_design`,
`tree_to_trial`. This is how **a first-year graduate student runs a campaign
correctly** — the expert sequencing lives in the prompt, not in the student's
head or in a supervisor's availability. For a platform whose premise is
widening access to discovery, prompts may be the highest-leverage surface on
the server.

## Policy tiers

Every tool carries one of three policy levels, checked in the service layer
before anything runs:

| Group | Tools | Policy |
|---|---|---|
| **DISCOVER** | `search_sequences`, `get_sequence`, `find_phages`, `lookup_plant`, `extraction_plan` | Open, read-only |
| **ANALYSE** | `analyze_sequence`, `offtarget_scan`, variant effects, RNA folding, phylogenetics | Open |
| **DESIGN** | `design_crispr_guides`, analogue generation, phage cocktail, epitope selection | **Guarded.** Open organisms allowed; high-consequence organisms require a named human approval id; eradicated or reconstructed agents refused outright |
| **SIMULATE** | `screen_library_against_target`, `predict_structure`, `predict_binding_affinity`, `run_md`, `predict_admet` | Open; async, full provenance |
| **GOVERN** | `request_wetlab_approval`, `get_job`, ledger queries | The agent may only *request*. The decision is made by a human in the client UI |

The DESIGN tier's three-way split — **allowed / named approver / refused** — is
the right shape. A binary allow-or-block either stops legitimate work on
ordinary organisms or waves through work that should carry a signature.

### Human approval uses MCP elicitation

`request_wetlab_approval()` does not return an approval. It raises an
**elicitation** — the client surfaces the request to a human, who approves or
declines in their own UI, and the decision is written to the ledger with their
identity. The agent cannot approve itself because it has no code path to do so,
not because it was instructed not to.

## The loop

```
objective: "oral inhibitor of M. tuberculosis DprE1, start from African
            natural products, 40 compounds for assay by March"
   │
   ├─ run_target_discovery → confirm DprE1 essential, structure, pocket
   ├─ run_herb_analysis    → ANPDB compounds with plausible activity
   ├─ run_screen           → dock, rescore, ADMET
   ├─ reads results, forms a hypothesis about the SAR
   ├─ design_analogues     → REINVENT4 against that hypothesis
   ├─ run_screen (round 2) → score the generated set
   └─ proposes 40, clustered, with reasoning and a synthesis route each
   │
   └──────────────► HUMAN REVIEWS. BENCH TESTS. Results return as assertions.
```

The agent is good at the parts in the middle: tireless iteration, holding
hundreds of intermediate results, noticing a pattern across scaffolds. It is
bad at knowing when a number is meaningless. The loop is bounded so that the
second weakness cannot do damage.

## Bounds — the part that matters

An unbounded agent with a GPU and a compound generator will produce a million
molecules and a confident report, and all of it will be worthless. Bound it:

| Bound | Rule |
|---|---|
| **Budget** | Every loop declares max GPU-hours and max compounds *before* it starts. Exceed it, the run halts and asks. |
| **No self-scoring** | The agent cannot invent a scoring function or reweight the funnel mid-run. Scorers are pinned, versioned pipeline components. |
| **Human gate** | No wet-lab order, no synthesis request, no external purchase without explicit human approval. The agent proposes; a person signs. |
| **Known-answer checks** | A loop that cannot reproduce W5's validation set is not permitted to report novel results. |
| **Full audit** | Every tool call is a `run` row. The whole campaign is reconstructable months later, which is what makes it publishable. |
| **Dual-use screening** | Hard-blocked at the service layer, below MCP, so no prompt can route around it. See [08-governance.md](08-governance.md). |

The last point is a structural one worth stating plainly: **safety checks live
in `asili/services.py`, not in `mcp/`.** Anything enforced in the adapter layer can be
bypassed by calling the layer below. Anything enforced in the service layer
applies to the UI, the CLI, the API and every agent equally.

## Model choice

The loop is long-horizon tool use over structured scientific data — the
expensive-model case, because a cheap model that misreads a confidence
interval wastes a GPU-week and a bench month. Use a frontier model
(`claude-opus-5-6`) for the planning and interpretation loop; use cheap, local,
deterministic code for anything numerical. **Never let the LLM do arithmetic on
scores** — it calls a tool that computes them. This division is not a cost
optimisation, it is a correctness requirement.
