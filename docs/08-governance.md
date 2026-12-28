# 08 — Governance, benefit sharing, and safety

Not a compliance appendix. These are architectural requirements: each one is a
schema constraint or a service-layer gate, because a rule that lives only in a
policy document is a rule that will be broken by the first person in a hurry.

---

## 1 · Traditional knowledge and benefit sharing

The history here is specific and bad. Communities' plant knowledge has been
collected, patented elsewhere, and sold back — the *Hoodia* case (San people,
South Africa), the rosy periwinkle (Madagascar), neem, turmeric. A platform
that industrialises ethnobotanical screening without fixing this makes the
problem faster, not better.

**The Nagoya Protocol and national access-and-benefit-sharing law apply to
genetic resources and associated traditional knowledge.** Most African states
are party to it, and many have national ABS legislation with permit
requirements. This is law, not ethics.

### Enforced in the schema

Every traditional-use record carries, as **non-nullable** fields:

```sql
traditional_use(
  id              bigserial primary key,
  plant_entity    bigint not null references entity,
  use_text        text   not null,
  source_kind     text   not null,  -- 'published' | 'community' | 'pharmacopoeia'
  source_ref      text   not null,  -- citation or agreement id
  community       text,             -- named, where known and permitted
  country         text   not null,
  consent_status  text   not null,  -- 'pic_obtained' | 'published_literature'
                                    -- | 'unknown' | 'restricted'
  abs_agreement   text,             -- permit / MAT reference
  check (consent_status <> 'restricted')
);
```

And at the service layer:

- `consent_status = 'unknown'` → the record can be **stored and displayed but
  never used in a commercial-intent workflow or a patent-support export**. The
  gate is in `asili/services.py`, so no interface can route around it.
- Any export marked for commercial use fails loudly if any input record lacks
  an `abs_agreement`.

### Enforced in the licence

Outputs derived from community knowledge carry attribution through the
provenance chain automatically — `explain(assertion_id)` walks back to the
originating `traditional_use` row and names the community and the country.
Attribution becomes a query result, not a promise.

**Default licence: CC BY-SA.** Share-alike means a derived commercial dataset
cannot be closed. For patents arising from platform-identified leads, the
governing agreement — not the software — must specify benefit sharing with the
source community and institution. The software's job is to make it impossible
to *lose track* of who contributed what.

---

## 2 · Data sovereignty

The national-node design ([09-nodes.md](09-nodes.md)) exists for this reason as
much as for bandwidth. Principles, following the H3Africa data-sharing model
and CARE principles for Indigenous data governance:

- **Data stays in the country that generated it** unless its governance body
  decides otherwise. Federation shares *queries and results*, not raw data, by
  default.
- **African researchers get first-analysis rights** on data generated in their
  institutions, with a defined embargo, before global release.
- **Capacity, not extraction.** A collaboration that takes samples and returns
  a paper with African co-authors in the middle of the list is the pattern
  being replaced.

---

## 3 · Biosecurity and dual-use

A platform that predicts how molecules affect organisms can in principle be
asked the inverse question. Say the boundary in code, not in a README.

### Out of scope, permanently

- Enhancing transmissibility, virulence, host range or environmental stability
  of any pathogen
- Designing or optimising toxins
- Engineering resistance *into* an organism, or defeating a therapeutic
- Reconstructing controlled agents, or assembling sequences toward one
- Designing epitopes, mutations or constructs to **evade** immune recognition,
  diagnostics or existing therapeutics
- Human germline editing; gene drives

### Enforced at the service layer

Below MCP, below the API, below the UI — so no prompt, client or script
bypasses it:

1. **Three-tier organism policy**, checked on every DESIGN-tier action:

   | Tier | Organisms | Action |
   |---|---|---|
   | **Open** | Ordinary bacteria, parasites, plants, most viruses | Proceeds |
   | **Approval required** | High-consequence pathogens (select-agent and Australia Group lists, national equivalents) | Halts; requires a **named** human approver, recorded against the run — not a checkbox |
   | **Refused** | Eradicated agents (smallpox), reconstruction of controlled agents, any assembly route toward one | Refused outright, logged, no override path in the software |

   The middle tier is the one that makes this workable. A binary policy either
   blocks legitimate work on ordinary organisms or waves through work that
   should carry a signature.
2. **Intent screening on generation.** Generative chemistry runs against a
   declared protein target. A target that is a toxin, or a human protein
   without a stated therapeutic rationale, halts the run for review.
3. **Sequence-order screening.** Any export formatted for a DNA synthesis
   order passes a biosecurity screen (the IBBIS Common Mechanism, or an
   equivalent) before it leaves the system. Synthesis providers screen too;
   screening on both sides is the point.
4. **Human-in-the-loop at every physical boundary.** No agent orders a
   compound, a synthesis or a sequence. The agent proposes, a named person
   approves, and the approval is a row.
5. **Immutable audit.** Append-only run log. The audit trail is what lets an
   institution defend this work to a regulator or a funder — it is an enabler,
   not a tax.

### Why this is also a product requirement

No African ministry of health, no ethics committee, and no funder — Wellcome,
Gates, NIH, EDCTP, the AU — will touch an open pathogen-analysis platform
without this. **Governance is not what slows the platform down; it is what
makes institutional adoption possible at all.** Building it in from the
schema up costs weeks. Retrofitting it after a funder asks costs the project.

---

## 4 · Clinical and regulatory boundary

Nothing in Asili Biogen diagnoses, treats, or advises on patient care, and nothing in
it is a medical device. Every output is a research hypothesis.

The path from a computational hit to an approved medicine runs through the
African Medicines Agency and national regulators, AVAREF for trial review, and
— for herbal medicines specifically — national traditional-medicine
regulations, which differ substantially by country. These are long, and the
platform should produce documentation that *feeds* them (reproducible
provenance, characterised compounds, standardised extracts) rather than
pretending to shorten them.

### Planned from day one, not at the end

A programme opens with three documents alongside its scientific plan, and the
platform generates their first drafts:

1. **Regulatory path** — target indication, national regulator, AMA route,
   AVAREF review, and for plant-derived products the relevant national
   traditional-medicine regulations, which differ substantially by country.
2. **Manufacturing route** — can this be made at a WHO-prequalified African
   facility, and from what starting material? A molecule requiring a synthesis
   nobody on the continent can run is a lead with a built-in dependency.
   Includes **formulation for the climate it will be used in**: stability
   testing at ICH Zone IVb conditions (30 °C / 75% RH), not the temperate
   defaults most products are developed against; taste-masking for paediatric
   syrups; fixed-dose combinations with existing therapies. A medicine that
   degrades in a district clinic's cupboard has not reached the patient.
   *Implemented so far:* `production_estimate()` scales from a daily dose to
   campaign tonnage, applies route yield, and converts an access-price target
   into an implied API cost per kilogram. Its value is finding
   order-of-magnitude blockers early — a programme that needs 280 tonnes of
   bark discovers it in a second rather than in year three.

3. **Access price** — the target cost per course, set before chemistry is
   locked. It is a *design constraint* on the molecule: step count, catalyst
   cost and starting-material availability are chosen against it. A medicine
   the burden-carrying population cannot afford has not solved the problem it
   was built for.

4. **Pharmacovigilance plan** — signal detection once a product is in use.
   The same evidence store that held `C`-tier predictions holds post-market
   reports, and the loop that calibrated the screening models is the loop that
   detects a safety signal.

The realistic honest claim: **Asili Biogen shortens discovery, not
development.** Discovery is the part Africa can own now, with the resources it
has — and planning the later stages early is what stops a good lead dying at
the first gate nobody thought about.
