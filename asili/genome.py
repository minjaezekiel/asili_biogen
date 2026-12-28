"""Reading DNA, RNA and protein sequence: the front of the funnel.

Everything downstream of this module -- structures, docking, screening,
the bench loop -- already works on any organism. What was missing was the
step before all of it: taking a pathogen's own sequence and asking where
it can be attacked. This module is that step's arithmetic.

Pure functions, no dependencies, no network. A sequence is a string and
every function here takes one and returns a value; nothing is cached,
nothing is global, and the whole file runs offline in milliseconds. The
network half lives in `asili/sources/sequences.py`, for the same reason
structures are fetched in `asili/sources/structures.py`: a node with no
internet must still be able to analyse what it already holds.

What this does NOT do, stated here because the gap matters more than the
feature: there is no alignment, no homology search, no annotation
transfer, no phylogenetics and no secondary-structure folding. Finding an
open reading frame is not annotating a genome, and a long ORF is a
hypothesis about a gene, not a gene. Target nomination worth the name
needs essentiality evidence and a human-homology check, and neither is
here. See docs/07-roadmap.md.
"""

from __future__ import annotations

from collections import Counter

#: The standard genetic code. Bacterial, archaeal and plant plastid code
#: (NCBI table 11) uses the same 64 assignments and differs only in which
#: codons may initiate, which `orfs` handles with `starts`.
CODONS = {
    "TTT": "F", "TTC": "F", "TTA": "L", "TTG": "L",
    "CTT": "L", "CTC": "L", "CTA": "L", "CTG": "L",
    "ATT": "I", "ATC": "I", "ATA": "I", "ATG": "M",
    "GTT": "V", "GTC": "V", "GTA": "V", "GTG": "V",
    "TCT": "S", "TCC": "S", "TCA": "S", "TCG": "S",
    "CCT": "P", "CCC": "P", "CCA": "P", "CCG": "P",
    "ACT": "T", "ACC": "T", "ACA": "T", "ACG": "T",
    "GCT": "A", "GCC": "A", "GCA": "A", "GCG": "A",
    "TAT": "Y", "TAC": "Y", "TAA": "*", "TAG": "*",
    "CAT": "H", "CAC": "H", "CAA": "Q", "CAG": "Q",
    "AAT": "N", "AAC": "N", "AAA": "K", "AAG": "K",
    "GAT": "D", "GAC": "D", "GAA": "E", "GAG": "E",
    "TGT": "C", "TGC": "C", "TGA": "*", "TGG": "W",
    "CGT": "R", "CGC": "R", "CGA": "R", "CGG": "R",
    "AGT": "S", "AGC": "S", "AGA": "R", "AGG": "R",
    "GGT": "G", "GGC": "G", "GGA": "G", "GGG": "G",
}  # fmt: skip

#: Start codons for NCBI table 11. ATG is overwhelmingly the commonest;
#: GTG and TTG initiate a real minority of bacterial genes and dropping
#: them loses genuine coding sequence.
BACTERIAL_STARTS = ("ATG", "GTG", "TTG")

#: Start codons for the standard eukaryotic code.
STANDARD_STARTS = ("ATG",)

#: Complement for DNA, RNA and the IUPAC ambiguity codes. N stays N; a
#: position nobody could read stays unreadable when you turn it round.
_COMPLEMENT = str.maketrans(
    "ACGTUNRYSWKMBDHVacgtunryswkmbdhv",
    "TGCAANYRSWMKVHDBtgcaanyrswmkvhdb",
)

#: Unambiguous residues that only ever appear in protein.
_PROTEIN_ONLY = set("EFILPQZXJO")


def clean(text: str) -> str:
    """Strip whitespace, digits and line numbers from a pasted sequence.

    People paste sequence out of papers, GenBank flat files and web pages,
    and it arrives wrapped, numbered and in mixed case. Refusing that
    input would make the tool unusable for exactly the person it is for.

    Args:
        text: raw text, possibly with numbers, spaces and newlines.

    Returns:
        Upper-case letters, asterisks and gap characters only.

    """
    return "".join(c for c in text.upper() if c.isalpha() or c in "*-")


def kind_of(seq: str) -> str:
    """Guess whether a sequence is DNA, RNA or protein.

    A guess, not a determination, and it is wrong in one knowable way: a
    very short peptide made only of the letters ACGT is indistinguishable
    from DNA and will be called DNA. Callers that know better should say
    so rather than rely on this.

    Args:
        seq: a cleaned sequence.

    Returns:
        "dna", "rna", "protein", or "unknown" for an empty or gap-only
        sequence.

    """
    letters = [c for c in clean(seq) if c.isalpha()]
    if not letters:
        return "unknown"
    counts = Counter(letters)
    if set(counts) & _PROTEIN_ONLY:
        return "protein"
    nucleotide = sum(counts[c] for c in "ACGTUN")
    if nucleotide / len(letters) < 0.9:
        return "protein"
    return "rna" if counts["U"] > counts["T"] else "dna"


def composition(seq: str) -> dict:
    """Count the residues, and the things a reader checks first.

    GC content is reported for nucleotide sequence because it is the one
    number that immediately says something: it varies from about 25% to
    75% across bacteria, it drives melting temperature and primer design,
    and a value far from a genome's own average marks a region worth
    looking at.

    Args:
        seq: any sequence.

    Returns:
        A dict with `kind`, `length`, per-residue `counts`, and for
        nucleotide sequence `gc_percent` and `ambiguous` (the N count,
        which is how much of the read is unreadable).

    """
    s = clean(seq)
    counts = Counter(s)
    out = {
        "kind": kind_of(s),
        "length": len(s),
        "counts": dict(sorted(counts.items())),
    }
    if out["kind"] in ("dna", "rna"):
        gc = counts["G"] + counts["C"]
        acgt = gc + counts["A"] + counts["T"] + counts["U"]
        out["gc_percent"] = round(100 * gc / acgt, 2) if acgt else None
        out["ambiguous"] = counts["N"]
    return out


def reverse_complement(seq: str) -> str:
    """The other strand, read in its own direction.

    Half of a bacterial genome's genes are on this strand, so any search
    that skips it misses roughly half the answer.
    """
    return clean(seq).translate(_COMPLEMENT)[::-1]


def transcribe(dna: str) -> str:
    """DNA to RNA: every T becomes U."""
    return clean(dna).replace("T", "U")


def back_transcribe(rna: str) -> str:
    """RNA to DNA: every U becomes T."""
    return clean(rna).replace("U", "T")


def translate(seq: str, stop_at_stop: bool = False) -> str:
    """Translate a nucleotide sequence in frame 1.

    An unrecognised codon -- one containing N or any ambiguity code --
    becomes `X` rather than being skipped. Skipping it would silently
    shift every residue after it, which is the kind of error that looks
    like a real result.

    Args:
        seq: DNA or RNA. RNA is converted first.
        stop_at_stop: end at the first stop codon instead of marking it
            with `*` and continuing.

    Returns:
        A protein sequence in one-letter code.

    """
    s = back_transcribe(clean(seq))
    out = []
    for i in range(0, len(s) - len(s) % 3, 3):
        aa = CODONS.get(s[i : i + 3], "X")
        if aa == "*" and stop_at_stop:
            break
        out.append(aa)
    return "".join(out)


def orfs(
    seq: str,
    min_aa: int = 100,
    starts: tuple[str, ...] = BACTERIAL_STARTS,
    both_strands: bool = True,
) -> list[dict]:
    """Find open reading frames in all six frames.

    An ORF is a stretch from a start codon to an in-frame stop with no
    stop between them. That is a hypothesis about a gene and nothing
    more. Real gene calling uses a trained model (Prodigal, GeneMark),
    ribosome-binding sites and homology; a long ORF found this way is a
    place to look, which is all this claims.

    `min_aa` defaults to 100 because short ORFs occur by chance in any
    sequence: in random DNA a stop appears roughly every 21 codons, so
    anything under about 50 residues is mostly noise.

    Args:
        seq: DNA or RNA.
        min_aa: shortest ORF to report, in amino acids.
        starts: which codons may initiate.
        both_strands: search the reverse complement too.

    Returns:
        ORFs sorted longest first. Each carries `start` and `end` as
        1-based coordinates **on the forward strand**, so a reverse-strand
        hit can be found in the original sequence without recomputing
        anything; `strand` as "+" or "-"; `frame` 1-3; the `protein`; and
        `length_aa`.

    """
    s = back_transcribe(clean(seq))
    n = len(s)
    found = []

    for strand in ("+", "-") if both_strands else ("+",):
        text = s if strand == "+" else reverse_complement(s)
        for frame in range(3):
            i = frame
            while i < len(text) - 2:
                if text[i : i + 3] not in starts:
                    i += 3
                    continue
                # Walk to the first in-frame stop.
                j = i
                while j < len(text) - 2 and CODONS.get(text[j : j + 3]) != "*":
                    j += 3
                aa = translate(text[i:j])
                if len(aa) >= min_aa:
                    # Report on forward-strand coordinates whichever
                    # strand it was found on: a biologist looking at a
                    # genome browser needs one coordinate system.
                    if strand == "+":
                        lo, hi = i + 1, min(j + 3, len(text))
                    else:
                        lo, hi = n - min(j + 3, len(text)) + 1, n - i
                    found.append(
                        {
                            "strand": strand,
                            "frame": frame + 1,
                            "start": lo,
                            "end": hi,
                            "length_aa": len(aa),
                            # M, because a GTG or TTG start is still
                            # translated as methionine when it initiates.
                            "protein": "M" + aa[1:] if aa else aa,
                        }
                    )
                    i = j + 3
                else:
                    i += 3
    return sorted(found, key=lambda o: -o["length_aa"])


def codon_usage(seq: str) -> dict:
    """Codon frequencies of a coding sequence, as counts and per-thousand.

    Useful for one practical decision this platform will have to make:
    expressing a pathogen gene in E. coli to raise protein for an assay
    often fails on rare codons, and that is visible here before anyone
    orders a construct.
    """
    s = back_transcribe(clean(seq))
    codons = [s[i : i + 3] for i in range(0, len(s) - len(s) % 3, 3)]
    counts = Counter(c for c in codons if len(c) == 3)
    total = sum(counts.values())
    return {
        "codons_counted": total,
        "counts": dict(sorted(counts.items())),
        "per_thousand": {
            c: round(1000 * v / total, 1) for c, v in sorted(counts.items())
        }
        if total
        else {},
    }


def read_fasta(text: str) -> list[dict]:
    """Parse FASTA, tolerating the ways real files are malformed.

    Handles multiple records, blank lines, Windows line endings, and
    sequence before any header (which some tools emit and which is
    returned under an empty id rather than thrown away).

    Args:
        text: the contents of a FASTA file.

    Returns:
        One dict per record with `id`, `description` and `sequence`.

    """
    records: list[dict] = []
    header, chunks = None, []

    def flush():
        if header is None and not chunks:
            return
        name = (header or "").split(None, 1)
        records.append(
            {
                "id": name[0] if name else "",
                "description": name[1] if len(name) > 1 else "",
                "sequence": clean("".join(chunks)),
            }
        )

    for line in text.splitlines():
        line = line.strip()
        if line.startswith(">"):
            flush()
            header, chunks = line[1:].strip(), []
        elif line:
            chunks.append(line)
    flush()
    return [r for r in records if r["sequence"]]


def write_fasta(records: list[dict], width: int = 60) -> str:
    """Render records back to FASTA, wrapped at the conventional 60 columns."""
    out = []
    for r in records:
        desc = f" {r['description']}" if r.get("description") else ""
        out.append(f">{r.get('id', '')}{desc}")
        seq = r.get("sequence", "")
        out.extend(seq[i : i + width] for i in range(0, len(seq), width))
    return "\n".join(out) + ("\n" if out else "")
