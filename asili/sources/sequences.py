"""Proteomes and sequences, from UniProt.

Target nomination starts with a list of everything an organism makes.
UniProt is where that list comes from: a reference proteome is a curated,
non-redundant set of one protein per gene, which is exactly the right
granularity for asking "where can this pathogen be attacked".

Two shapes are fetched:

    annotation   TSV, one row per protein, with the fields that decide
                 druggability -- length, EC number, subcellular location,
                 transmembrane spans, whether anyone knows what it does.
    sequence     FASTA, for homology search and for translation work.

Both are cached by content hash like every other artefact, so a second
call is a hash lookup and a node with the internet down keeps working
(docs/09-nodes.md). A reference proteome is a few megabytes; downloading
one twice on a metered connection is the kind of waste this project
exists to avoid.

UniProt is CC-BY-4.0, so a node may redistribute what it mirrors.
"""

from __future__ import annotations

import csv
import io
import urllib.error
import urllib.parse
import urllib.request

from .. import store

LICENCE = "UniProt: CC-BY-4.0."
REDISTRIBUTABLE = True

#: Generic client name. Never put a user's identity in an outgoing header.
USER_AGENT = "asili-biogen/0.1 (open research tool)"

#: UniProt's REST search. `stream` would avoid paging but times out on
#: large proteomes; paged search with a cursor is slower and finishes.
SEARCH = "https://rest.uniprot.org/uniprotkb/search"

#: The annotation fields target nomination actually reads. Keeping this
#: list short matters: each field costs response size, and a reference
#: proteome has thousands of rows.
FIELDS = (
    "accession,id,protein_name,gene_names,length,ec,"
    "cc_subcellular_location,ft_transmem,cc_function,"
    "protein_existence,xref_pdb,xref_alphafolddb"
)

#: UniProt's page size cap for the search endpoint.
PAGE = 500

#: Well-known reference proteomes, so a user does not have to know a
#: UniProt proteome id to start. Every one of these is a pathogen that
#: kills at scale and is under-served by commercial pipelines.
KNOWN_PROTEOMES = {
    "mycobacterium tuberculosis": ("UP000001584", "Mycobacterium tuberculosis H37Rv"),
    "plasmodium falciparum": ("UP000001450", "Plasmodium falciparum 3D7"),
    "salmonella typhi": ("UP000000541", "Salmonella enterica serovar Typhi CT18"),
    "klebsiella pneumoniae": ("UP000007841", "Klebsiella pneumoniae MGH 78578"),
    "staphylococcus aureus": ("UP000008816", "Staphylococcus aureus NCTC 8325"),
    "vibrio cholerae": ("UP000000584", "Vibrio cholerae El Tor N16961"),
    "neisseria gonorrhoeae": ("UP000000535", "Neisseria gonorrhoeae FA 1090"),
    "schistosoma mansoni": ("UP000008854", "Schistosoma mansoni"),
    "trypanosoma brucei": ("UP000008524", "Trypanosoma brucei brucei 927"),
    "human": ("UP000005640", "Homo sapiens"),
}


#: Disease names, because that is what a clinician or a health ministry
#: actually types. Mapping them here rather than making people look up a
#: binomial is the difference between a tool for specialists and a tool
#: for the people with the problem.
DISEASES = {
    "tb": "mycobacterium tuberculosis",
    "tuberculosis": "mycobacterium tuberculosis",
    "malaria": "plasmodium falciparum",
    "typhoid": "salmonella typhi",
    "typhoid fever": "salmonella typhi",
    "enteric fever": "salmonella typhi",
    "cholera": "vibrio cholerae",
    "mrsa": "staphylococcus aureus",
    "staph": "staphylococcus aureus",
    "gonorrhoea": "neisseria gonorrhoeae",
    "gonorrhea": "neisseria gonorrhoeae",
    "schistosomiasis": "schistosoma mansoni",
    "bilharzia": "schistosoma mansoni",
    "sleeping sickness": "trypanosoma brucei",
    "african trypanosomiasis": "trypanosoma brucei",
}


def resolve(name: str) -> tuple[str | None, str]:
    """Turn an organism name, a disease name or a proteome id into an id.

    Deliberately forgiving, because the people this is for do not think
    in UniProt proteome ids. "UP000001584", "Mycobacterium tuberculosis",
    "M. tuberculosis", "tuberculosis" and "TB" all mean the same thing,
    and so does "typhoid" -- a clinician names the disease, not the
    organism, and a tool that only answers to the binomial is a tool for
    people who already know the answer.

    Args:
        name: a proteome id, an organism name, or a disease name.

    Returns:
        (proteome_id or None, a human-readable label).

    """
    text = (name or "").strip()
    if text.upper().startswith("UP") and text[2:].isdigit():
        return text.upper(), text.upper()

    key = text.lower().replace(".", " ").strip()
    if not key:
        return None, text
    if key in DISEASES:
        key = DISEASES[key]
    if key in KNOWN_PROTEOMES:
        return KNOWN_PROTEOMES[key]

    # Token match, so "M. tuberculosis" and "staph aureus" both resolve.
    # One-letter tokens are dropped: they are genus abbreviations, and
    # matching on "m" would hit everything.
    wanted = [t for t in key.split() if len(t) > 1]
    if not wanted:
        return None, text
    for known, (pid, label) in KNOWN_PROTEOMES.items():
        words = known.split()
        if all(any(w.startswith(t) for w in words) for t in wanted):
            return pid, label
    return None, text


def _get(url: str, timeout: int = 120) -> tuple[bytes, str | None]:
    """Fetch one page, returning its body and the cursor for the next.

    UniProt paginates with an RFC 5988 Link header rather than with a
    field in the body, so the caller cannot discover the next page from
    the content alone.
    """
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        link = resp.headers.get("Link", "") or ""
    nxt = None
    if 'rel="next"' in link:
        nxt = link.split("<", 1)[1].split(">", 1)[0]
    return body, nxt


def fetch_proteome(
    con,
    organism: str,
    fmt: str = "tsv",
    limit: int = 0,
    reviewed: bool = False,
    db_path=None,
    progress=None,
) -> dict:
    """Fetch an organism's reference proteome and store it by content hash.

    Paged rather than streamed. UniProt's stream endpoint is one request
    but times out on anything large, and a target-nomination run that
    dies at minute nine having written nothing is worse than a slower one
    that finishes.

    Args:
        con: an open connection.
        organism: a proteome id or a name resolve() understands.
        fmt: "tsv" for annotation, "fasta" for sequence.
        limit: stop after this many entries; 0 for all of them. Useful
            for trying a pipeline without downloading 20,000 proteins.
        reviewed: restrict to Swiss-Prot, the manually curated subset.
            Off by default, because many bacterial proteomes are mostly
            TrEMBL and filtering would throw away most of the organism.
            On for the human comparison set, where it is the difference
            between 20,000 canonical proteins and 80,000 entries that
            are mostly isoforms and predictions -- four times the
            download for a worse answer.
        db_path: where blobs live, for a non-default node.
        progress: called with (fetched_so_far, total) after each page, so
            a caller can report a download that takes minutes.

    Returns:
        A dict with `fetched`, the `proteome` id, `n_entries`, the
        `sha256` of the stored blob, and the licence. On failure,
        `fetched: False` with a reason -- never an exception, because a
        node with no network must stay usable.

    """
    pid, label = resolve(organism)
    if not pid:
        return {
            "fetched": False,
            "reason": f"{organism!r} is not a UniProt proteome id and is not "
            f"one of the organisms this node knows by name",
            "known": sorted(KNOWN_PROTEOMES),
            "hint": "Find a proteome id at https://www.uniprot.org/proteomes",
        }
    if fmt not in ("tsv", "fasta"):
        return {"fetched": False, "reason": f"unknown format {fmt!r}"}

    # Cached? This is what makes the rest of the docstring true. put_blob
    # deduplicates storage but not the download, so without this check a
    # second nomination run re-fetches twenty thousand human proteins over
    # whatever connection the node is on -- which is exactly the waste a
    # national mirror exists to prevent.
    ref = f"{pid}:{fmt}" + (":reviewed" if reviewed else "")
    if not limit:
        held = store.get_entity(con, "proteome", ref)
        if held and held["props"].get("sha256"):
            sha = held["props"]["sha256"]
            if store.get_blob(con, sha) is not None:
                return {
                    "fetched": True,
                    "cached": True,
                    "proteome": pid,
                    "organism": held["props"].get("organism", label),
                    "format": fmt,
                    "n_entries": held["props"].get("n_entries", 0),
                    "sha256": sha,
                    "licence": LICENCE,
                }

    search = f"proteome:{pid}"
    if reviewed:
        search += " AND reviewed:true"
    query = urllib.parse.urlencode(
        {"query": search, "format": fmt, "size": PAGE}
        | ({"fields": FIELDS} if fmt == "tsv" else {})
    )
    url = f"{SEARCH}?{query}"

    pages: list[str] = []
    seen, header = 0, None
    try:
        while url:
            body, url = _get(url)
            text = body.decode("utf-8", errors="replace")
            if fmt == "tsv":
                lines = text.splitlines()
                if not lines:
                    break
                # Every page repeats the header; keep the first only.
                if header is None:
                    header = lines[0]
                    pages.append(header)
                pages.extend(lines[1:])
                seen += max(0, len(lines) - 1)
            else:
                pages.append(text)
                # Count header lines, not every ">" in the page: a
                # protein name may contain one ("N->C terminal"), and
                # counting those overstates the proteome by a handful of
                # entries -- which then disagrees with the TSV count and
                # makes both look untrustworthy.
                seen += sum(1 for ln in text.splitlines() if ln.startswith(">"))
            if progress:
                progress(seen)
            if limit and seen >= limit:
                break
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        if not pages:
            return {
                "fetched": False,
                "reason": f"could not reach UniProt: {exc}",
                "hint": "This node works offline once a proteome is cached, "
                "but the first fetch needs the network.",
            }
        # Partial is reported as partial, never passed off as complete.
        return {
            "fetched": False,
            "partial": True,
            "n_entries": seen,
            "reason": f"the download stopped after {seen} entries: {exc}",
        }

    text = "\n".join(pages) if fmt == "tsv" else "".join(pages)
    media = "text/tab-separated-values" if fmt == "tsv" else "text/x-fasta"
    sha = store.put_blob(con, text.encode(), media, db_path=db_path)
    store.add_entity(
        con,
        "proteome",
        # The reviewed subset is a different artefact from the whole
        # proteome and must not overwrite it in the cache.
        ref,
        {
            "organism": label,
            "format": fmt,
            "n_entries": seen,
            "sha256": sha,
            "source": "UniProt",
            "licence": LICENCE,
        },
    )
    return {
        "fetched": True,
        "proteome": pid,
        "organism": label,
        "format": fmt,
        "n_entries": seen,
        "sha256": sha,
        "licence": LICENCE,
    }


def read_annotation(tsv_text: str) -> list[dict]:
    """Parse a stored annotation table into rows the scorer can read.

    UniProt's TSV column names are display labels and have changed before,
    so they are mapped to stable keys here rather than being used
    directly all over the codebase.

    Args:
        tsv_text: the contents of a stored annotation blob.

    Returns:
        One dict per protein with stable keys.

    """
    out = []
    for row in csv.DictReader(io.StringIO(tsv_text), delimiter="\t"):
        out.append(
            {
                "accession": (row.get("Entry") or "").strip(),
                "name": (row.get("Entry Name") or "").strip(),
                "protein": (row.get("Protein names") or "").strip(),
                "genes": (row.get("Gene Names") or "").strip(),
                "length": int(row["Length"])
                if (row.get("Length") or "").isdigit()
                else 0,
                "ec": (row.get("EC number") or "").strip(),
                "location": (row.get("Subcellular location [CC]") or "").strip(),
                "transmem": (row.get("Transmembrane") or "").strip(),
                "function": (row.get("Function [CC]") or "").strip(),
                "existence": (row.get("Protein existence") or "").strip(),
                "pdb": (row.get("PDB") or "").strip(),
                "alphafold": (row.get("AlphaFoldDB") or "").strip(),
            }
        )
    return [r for r in out if r["accession"]]
