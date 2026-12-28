"""Protein structures, from AlphaFold DB and the PDB.

Docking needs a receptor, and this is where one comes from. Two sources:

    AlphaFold DB   a UniProt accession, e.g. P9WPE5. Over 200 million
                   predicted structures -- ALWAYS look here before folding
                   anything yourself. Folding what already exists is the
                   commonest way to waste a GPU-week.
    RCSB PDB       a four-character PDB id, e.g. 4R9S. Experimental, and the
                   only kind whose ligand poses are worth trusting.

Both are fetched once and stored by content hash, so a second request is a
hash lookup and an offline node keeps working (docs/09-nodes.md).
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from .. import store

LICENCE = "AlphaFold DB: CC-BY-4.0. RCSB PDB: public domain."
REDISTRIBUTABLE = True

#: Generic client name. Never put a user's identity in an outgoing header.
USER_AGENT = "asili-biogen/0.1 (open research tool)"

ALPHAFOLD_API = "https://alphafold.ebi.ac.uk/api/prediction/{acc}"
RCSB_FILE = "https://files.rcsb.org/download/{pdb_id}.pdb"

_PDB_ID = re.compile(r"^[0-9][A-Za-z0-9]{3}$")


def looks_like_pdb_id(accession: str) -> bool:
    """Whether this is a PDB id (4 chars, leading digit) not a UniProt one."""
    return bool(_PDB_ID.match(accession.strip()))


def _get(url: str, timeout: int = 60) -> bytes:
    """Fetch a URL with a generic user agent.

    AlphaFold rejects requests with no User-Agent, so one is always sent --
    identifying the tool, never the person running it.
    """
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def mean_plddt(pdb_text: str) -> float | None:
    """Mean per-residue confidence of an AlphaFold model, from the B-factors.

    AlphaFold writes pLDDT into the B-factor column. The bands that matter:

        > 90   backbone and side chains both reliable
        70-90  backbone reliable, side chains less so
        50-70  low confidence, treat with caution
        < 50   usually disordered, not a real conformation

    Docking into a sub-70 pocket produces numbers that look exactly like
    numbers from a good structure, which is why this must always be reported
    alongside a score rather than quietly dropped.
    """
    values = [
        float(line[60:66])
        for line in pdb_text.splitlines()
        if line.startswith("ATOM") and line[12:16].strip() == "CA"
    ]
    return round(sum(values) / len(values), 1) if values else None


def fetch(con, accession: str, db_path=None) -> dict:
    """Fetch a structure, store it by content hash, and record provenance.

    Args:
        con: an open connection.
        accession: a UniProt accession for AlphaFold, or a PDB id.
        db_path: where the node lives, for locating the blob directory.

    Returns:
        The entity reference, the blob hash, the source, and for predicted
        models their mean pLDDT. On failure, an `error` key with what went
        wrong -- a missing structure is an ordinary outcome, not an
        exception.

    """
    accession = accession.strip()
    is_pdb = looks_like_pdb_id(accession)
    kind = "experimental" if is_pdb else "predicted"

    existing = store.get_entity(con, "structure", accession)
    if existing and existing["props"].get("sha256"):
        return {**existing["props"], "accession": accession, "cached": True}

    run_id = store.add_run(
        con, "sources.structures.fetch", params={"accession": accession}
    )
    try:
        if is_pdb:
            text = _get(RCSB_FILE.format(pdb_id=accession.upper())).decode()
            meta, url = {}, RCSB_FILE.format(pdb_id=accession.upper())
        else:
            records = json.loads(_get(ALPHAFOLD_API.format(acc=accession)))
            if not records:
                raise ValueError(f"AlphaFold DB has no model for {accession}")
            # Ask the API for the current file rather than guessing a model
            # version: the version advances and hardcoding it 404s later.
            entry = records[0]
            url = entry["pdbUrl"]
            text = _get(url).decode()
            meta = {
                "description": entry.get("uniprotDescription"),
                "organism": entry.get("organismScientificName"),
                "model_version": entry.get("latestVersion"),
            }
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        store.finish_run(con, run_id, "failed")
        con.commit()
        return {
            "accession": accession,
            "error": f"could not fetch {accession}: {exc}",
            "hint": "Check the accession, and that this node is online. "
            "Structures are cached, so a node that fetched it once "
            "keeps working offline.",
        }

    digest = store.put_blob(con, text.encode(), "chemical/x-pdb", db_path)
    props = {
        "sha256": digest,
        "source": "RCSB PDB" if is_pdb else "AlphaFold DB",
        "source_url": url,
        "kind": kind,
        "residues": text.count("\n CA "),
        **meta,
    }
    if not is_pdb:
        props["mean_plddt"] = mean_plddt(text)
        props["confidence_note"] = (
            "A PREDICTED structure. Report mean_plddt alongside any score "
            "derived from it: below 70 the pocket geometry may not be real, "
            "and a docking score computed in it looks identical to one "
            "computed in a good structure."
        )

    entity_id = store.add_entity(con, "structure", accession, props)
    store.add_assertion(
        con,
        entity_id,
        "has_structure",
        "E1" if is_pdb else "C",
        run_id,
        confidence=(props.get("mean_plddt") or 0) / 100 if not is_pdb else 1.0,
    )
    store.finish_run(con, run_id)
    con.commit()
    return {**props, "accession": accession, "cached": False}
