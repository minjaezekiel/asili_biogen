"""Storage. SQLite by default so that `pip install asili` is the whole install.

ponytail: SQLite, not Postgres. The design in docs/02-architecture.md specifies
Postgres for a shared node, and that is still right there -- but a Postgres
requirement means Docker, which means the platform does not install on a laptop
in Kisangani or on Windows without admin rights. SQLite ships inside Python,
does recursive CTEs, JSON and full-text search (FTS5), and handles the
single-institution scale this will run at for years.

Known ceiling: one writer at a time, no pgvector. Upgrade path is a Postgres
backend behind this same module's functions, when a node actually has
concurrent writers or needs vector search -- not before.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from . import evidence

SCHEMA_VERSION = 1

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- A thing: genome, protein, compound, plant, phage, guide RNA.
CREATE TABLE IF NOT EXISTS entity (
    id      INTEGER PRIMARY KEY,
    kind    TEXT NOT NULL,
    ref     TEXT NOT NULL,          -- canonical external id
    props   TEXT NOT NULL DEFAULT '{}',
    UNIQUE (kind, ref)
);
CREATE INDEX IF NOT EXISTS entity_kind ON entity (kind);

-- One execution of one workflow. The provenance record.
CREATE TABLE IF NOT EXISTS run (
    id            INTEGER PRIMARY KEY,
    workflow      TEXT NOT NULL,
    workflow_hash TEXT NOT NULL DEFAULT 'unversioned',
    params        TEXT NOT NULL DEFAULT '{}',
    inputs        TEXT NOT NULL DEFAULT '{}',   -- {name: sha256}
    image_digests TEXT NOT NULL DEFAULT '{}',
    status        TEXT NOT NULL DEFAULT 'queued',
    started_at    TEXT,
    finished_at   TEXT,
    CHECK (status IN ('queued','running','ok','failed'))
);
CREATE INDEX IF NOT EXISTS run_status ON run (status);

-- A claim about one or two entities, produced by a run.
CREATE TABLE IF NOT EXISTS assertion (
    id         INTEGER PRIMARY KEY,
    subject    INTEGER NOT NULL REFERENCES entity(id),
    predicate  TEXT NOT NULL,
    object     INTEGER REFERENCES entity(id),
    value      REAL,
    unit       TEXT,
    confidence REAL,
    evidence   TEXT NOT NULL,
    run_id     INTEGER NOT NULL REFERENCES run(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (evidence IN ('E0','E1','E2','E3','E4','C'))
);
CREATE INDEX IF NOT EXISTS assertion_subject ON assertion (subject, predicate);
CREATE INDEX IF NOT EXISTS assertion_object ON assertion (object, predicate);

-- Big files live outside the database, addressed by content.
CREATE TABLE IF NOT EXISTS blob (
    sha256     TEXT PRIMARY KEY,
    uri        TEXT NOT NULL,
    bytes      INTEGER,
    media_type TEXT
);

-- Traditional knowledge. consent_status is NOT NULL on purpose: see
-- docs/08-governance.md. A record may be stored and displayed but never used
-- in a commercial-intent workflow without an ABS agreement.
CREATE TABLE IF NOT EXISTS traditional_use (
    id             INTEGER PRIMARY KEY,
    plant_entity   INTEGER NOT NULL REFERENCES entity(id),
    use_text       TEXT NOT NULL,
    source_kind    TEXT NOT NULL,
    source_ref     TEXT NOT NULL,
    community      TEXT,
    country        TEXT,
    consent_status TEXT NOT NULL,
    abs_agreement  TEXT,
    CHECK (source_kind IN ('published','community','pharmacopoeia')),
    CHECK (consent_status IN ('pic_obtained','published_literature','unknown'))
);

-- What a human actually chose to put on a plate, and why. This is what makes
-- "does the model beat intuition?" an answerable question.
CREATE TABLE IF NOT EXISTS selection (
    id         INTEGER PRIMARY KEY,
    campaign   TEXT NOT NULL,
    entity_id  INTEGER NOT NULL REFERENCES entity(id),
    mode       TEXT NOT NULL,
    rank_shown INTEGER,
    p_hit      REAL,            -- frozen at selection time, never recalculated
    chosen_by  TEXT NOT NULL,
    note       TEXT,
    chosen_at  TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (mode IN ('model','human','traditional','explore','random'))
);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

-- Full-text search over entities, kept in step by triggers.
CREATE VIRTUAL TABLE IF NOT EXISTS entity_fts USING fts5 (
    ref, props, content='entity', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS entity_ai AFTER INSERT ON entity BEGIN
    INSERT INTO entity_fts(rowid, ref, props) VALUES (new.id, new.ref, new.props);
END;
CREATE TRIGGER IF NOT EXISTS entity_ad AFTER DELETE ON entity BEGIN
    INSERT INTO entity_fts(entity_fts, rowid, ref, props)
    VALUES ('delete', old.id, old.ref, old.props);
END;
CREATE TRIGGER IF NOT EXISTS entity_au AFTER UPDATE ON entity BEGIN
    INSERT INTO entity_fts(entity_fts, rowid, ref, props)
    VALUES ('delete', old.id, old.ref, old.props);
    INSERT INTO entity_fts(rowid, ref, props) VALUES (new.id, new.ref, new.props);
END;
"""


def default_path() -> Path:
    """Where this node's database lives.

    Override with the ASILI_DB environment variable, which is how the tests
    and the web server point at a scratch database.
    """
    env = os.environ.get("ASILI_DB")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".asili" / "asili.db"


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    """Open a connection, creating the parent directory if needed.

    Cheap -- microseconds. Open one per request or per thread rather than
    sharing one, because SQLite objects cannot cross threads.

    Opened in autocommit mode, so a write is durable the moment it
    returns. See the comment below for why that is not negotiable.

    Args:
        path: database file, or ":memory:" for a throwaway. None uses
            default_path().

    """
    p = Path(path) if path else default_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None is autocommit, and it is not a convenience.
    # Python's sqlite3 default opens an implicit transaction on the first
    # write and commits only when asked, so every write path had to
    # remember con.commit(). Two did not: a bench result ingested at tier
    # E1 and a written report both reported success and were gone on the
    # next open. Losing a prediction is an annoyance; losing a lab's
    # measurement is losing something nobody can recompute.
    #
    # Autocommit also matches what this project already says it wants:
    # finish_run's docstring states that "a failed run keeps whatever
    # assertions it already wrote", because a screen that dies at compound
    # 900 of 1000 has still learned 900 things. That is exactly autocommit
    # semantics, previously written down and not implemented.
    #
    # Callers needing a real transaction use `with con:` or explicit
    # BEGIN/COMMIT, which still work.
    con = sqlite3.connect(p, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init(con: sqlite3.Connection) -> None:
    """Create the schema if it is absent. Safe to call on every start.

    Every statement in SCHEMA is CREATE ... IF NOT EXISTS, so this is
    idempotent and doubles as the migration entry point. When the schema
    changes, bump SCHEMA_VERSION and add the migration here.
    """
    con.executescript(SCHEMA)
    con.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    con.commit()


# --- writing -----------------------------------------------------------------


def add_run(con, workflow: str, **kw) -> int:
    """Open a provenance record and return its id.

    Every assertion must point at a run. That is what makes a result
    reproducible: the run pins the workflow version, the parameters, the input
    hashes and the container digests that produced it.

    Args:
        con: an open connection.
        workflow: what is being run, e.g. "seed.plants" or "W2.screen".
        **kw: workflow_hash, params, inputs, image_digests, status.

    Returns:
        The new run id, to pass to add_assertion().

    """
    cur = con.execute(
        "INSERT INTO run (workflow, workflow_hash, params, inputs, image_digests,"
        " status, started_at) VALUES (?,?,?,?,?,?, datetime('now'))",
        (
            workflow,
            kw.get("workflow_hash", "unversioned"),
            json.dumps(kw.get("params", {})),
            json.dumps(kw.get("inputs", {})),
            json.dumps(kw.get("image_digests", {})),
            kw.get("status", "running"),
        ),
    )
    return cur.lastrowid


def finish_run(con, run_id: int, status: str = "ok") -> None:
    """Mark a run finished. Use status="failed" when it did not succeed.

    A failed run keeps whatever assertions it already wrote. That is
    deliberate: a screen that dies at compound 900 of 1000 has still learned
    900 things.
    """
    con.execute(
        "UPDATE run SET status = ?, finished_at = datetime('now') WHERE id = ?",
        (status, run_id),
    )


def add_entity(con, kind: str, ref: str, props: dict | None = None) -> int:
    """Insert or update. Returns the entity id."""
    body = json.dumps(props or {}, sort_keys=True)
    con.execute(
        "INSERT INTO entity (kind, ref, props) VALUES (?,?,?)"
        " ON CONFLICT (kind, ref) DO UPDATE SET props = excluded.props",
        (kind, ref, body),
    )
    row = con.execute(
        "SELECT id FROM entity WHERE kind = ? AND ref = ?", (kind, ref)
    ).fetchone()
    return row["id"]


def add_assertion(
    con,
    subject: int,
    predicate: str,
    tier: str,
    run_id: int,
    object: int | None = None,
    value: float | None = None,
    unit: str | None = None,
    confidence: float | None = None,
) -> int:
    """Record a claim. `tier` is required -- there is no default, deliberately.

    Omitting the evidence tier is the failure this whole system exists to
    prevent, so it cannot be omitted.
    """
    evidence.validate(tier)
    cur = con.execute(
        "INSERT INTO assertion (subject, predicate, object, value, unit,"
        " confidence, evidence, run_id) VALUES (?,?,?,?,?,?,?,?)",
        (subject, predicate, object, value, unit, confidence, tier, run_id),
    )
    return cur.lastrowid


def add_traditional_use(con, plant_entity: int, use_text: str, **kw) -> int:
    """Record a traditional use, with its consent status.

    consent_status is required and has no default. Traditional knowledge is
    governed by the Nagoya Protocol and national access-and-benefit-sharing
    law, so a record whose provenance is unknown must say "unknown" rather
    than silently look like published literature. See docs/08-governance.md.

    Args:
        con: an open connection.
        plant_entity: id of the plant this use belongs to.
        use_text: the ailment or use, as recorded.
        **kw: consent_status (required), source_kind, source_ref, community,
            country, abs_agreement.

    """
    cur = con.execute(
        "INSERT INTO traditional_use (plant_entity, use_text, source_kind,"
        " source_ref, community, country, consent_status, abs_agreement)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (
            plant_entity,
            use_text,
            kw.get("source_kind", "published"),
            kw.get("source_ref", "unknown"),
            kw.get("community"),
            kw.get("country"),
            kw["consent_status"],
            kw.get("abs_agreement"),
        ),
    )
    return cur.lastrowid


def blob_dir(db_path: Path | str | None = None) -> Path:
    """Directory holding content-addressed files, beside the database.

    Large files -- structures, alignments, docking outputs -- do not belong in
    SQLite. They live here, keyed by the SHA-256 of their own contents, which
    makes a cache hit a hash comparison and makes `run.inputs` verifiable
    rather than merely asserted.
    """
    base = Path(db_path) if db_path else default_path()
    return base.parent / "blobs"


def put_blob(
    con,
    data: bytes,
    media_type: str = "application/octet-stream",
    db_path: Path | str | None = None,
) -> str:
    """Store bytes by their own hash and return that hash.

    Idempotent: storing identical bytes twice costs one hash and no second
    copy. That is the whole point -- four workflows wanting the same
    reference genome download it once.
    """
    import hashlib

    digest = hashlib.sha256(data).hexdigest()
    target = blob_dir(db_path) / digest[:2] / digest
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    con.execute(
        "INSERT OR IGNORE INTO blob (sha256, uri, bytes, media_type) VALUES (?,?,?,?)",
        (digest, str(target), len(data), media_type),
    )
    return digest


def get_blob(con, sha256: str) -> bytes | None:
    """Read a stored file back by its hash, or None if the node lacks it."""
    row = con.execute("SELECT uri FROM blob WHERE sha256 = ?", (sha256,)).fetchone()
    if not row:
        return None
    path = Path(row["uri"])
    return path.read_bytes() if path.exists() else None


def blob_path(con, sha256: str) -> Path | None:
    """Filesystem path of a stored file, for tools that need a real file.

    Container runners cannot be handed bytes; they need something to mount.
    """
    row = con.execute("SELECT uri FROM blob WHERE sha256 = ?", (sha256,)).fetchone()
    if not row:
        return None
    path = Path(row["uri"])
    return path if path.exists() else None


# --- reading -----------------------------------------------------------------


def fts_terms(text: str) -> list[str]:
    """Split user text into FTS5-safe quoted prefix terms.

    SQLite's FTS5 has its own query language, and almost every punctuation
    mark means something in it. Passing a person's typing straight to
    MATCH is therefore a crash waiting to happen, and it was: an
    apostrophe, a hyphen, a plus sign, a stray bracket or an unclosed
    quote each raised OperationalError. Six of twelve ordinary-looking
    searches died that way, the request failed, and the page went blank --
    which reads to a user as the browser having fallen over.

    Each word becomes a quoted phrase with a prefix star, so `"typhoi"*`
    matches "typhoid". Quoting is what makes the term inert: inside
    double quotes FTS5 treats operators as ordinary characters.

    Args:
        text: whatever the person typed.

    Returns:
        Quoted terms, or an empty list when the text held no words at all.

    """
    # Letters and digits only. Dropping punctuation rather than escaping
    # it is the right trade here: nobody searching this node needs to
    # match a literal plus sign, and every character kept is another way
    # to break the query.
    words = re.findall(r"\w+", text, re.UNICODE)
    return ['"' + w.replace('"', '""') + '"*' for w in words]


def search(con, query: str, kind: str | None = None, limit: int = 20) -> list[dict]:
    """Full-text search over entities, safe for anything a person types.

    Tries all the words together first, then any of them. A question like
    "viral cure for bacteria typhoid" has no record containing every word,
    and returning nothing would be useless when the node holds plenty
    about bacteria; so a precise match is preferred when one exists and a
    broad one is the fallback.

    Every row carries a `match` key saying how it was found: "all" when
    the record contains every word of the query, "any" when it only
    shares one. The difference matters enormously to a reader. A search
    for "viral cure for bacteria typhoid" returns seven plants on the
    seed data, none of which has anything to do with typhoid -- they
    matched one word. Handing those back unlabelled would be the node
    implying a treatment it knows nothing about, which is the one thing
    this project must never do. Callers are expected to show the
    distinction; the web UI does.

    Args:
        con: an open connection.
        query: free text. Punctuation and FTS5 operators are stripped.
        kind: optionally restrict to one entity kind.
        limit: most rows to return.

    Returns:
        Matching entities, best first, each tagged with `match`. An empty
        list when nothing matched or the query held no searchable words
        -- never an exception.

    """
    terms = fts_terms(query)
    if not terms:
        return []

    def run(expression: str) -> list[dict]:
        sql = (
            "SELECT e.id, e.kind, e.ref, e.props FROM entity_fts f"
            " JOIN entity e ON e.id = f.rowid WHERE entity_fts MATCH ?"
        )
        args: list[Any] = [expression]
        if kind:
            sql += " AND e.kind = ?"
            args.append(kind)
        sql += " ORDER BY rank LIMIT ?"
        args.append(limit)
        return [_entity(r) for r in con.execute(sql, args)]

    hits = run(" AND ".join(terms))
    for h in hits:
        h["match"] = "all"
    if not hits and len(terms) > 1:
        hits = run(" OR ".join(terms))
        for h in hits:
            h["match"] = "any"
    return hits


def entities(con, kind: str, limit: int = 1000) -> list[dict]:
    """List every entity of one kind, ordered by name.

    Use this rather than writing SQL in a caller: all SQL belongs in this
    module, so that swapping SQLite for Postgres later touches one file.
    """
    rows = con.execute(
        "SELECT id, kind, ref, props FROM entity WHERE kind = ? ORDER BY ref LIMIT ?",
        (kind, limit),
    )
    return [_entity(r) for r in rows]


def get_entity(con, kind: str, ref: str) -> dict | None:
    """Fetch one entity by its exact kind and reference, or None.

    This is an exact match. For fuzzy lookup use search(), or
    services.get_plant() which falls back to search automatically.
    """
    row = con.execute(
        "SELECT id, kind, ref, props FROM entity WHERE kind = ? AND ref = ?",
        (kind, ref),
    ).fetchone()
    return _entity(row) if row else None


def assertions_about(con, entity_id: int) -> list[dict]:
    """Every claim where this entity is the subject OR the object.

    Both directions matter: "plant contains compound" is reached from either
    end, and a caller asking about a compound wants to know which plants
    carry it.
    """
    rows = con.execute(
        "SELECT a.*, s.ref AS subject_ref, s.kind AS subject_kind,"
        " o.ref AS object_ref, o.kind AS object_kind, r.workflow"
        " FROM assertion a"
        " JOIN entity s ON s.id = a.subject"
        " LEFT JOIN entity o ON o.id = a.object"
        " JOIN run r ON r.id = a.run_id"
        " WHERE a.subject = ? OR a.object = ?"
        " ORDER BY a.id",
        (entity_id, entity_id),
    )
    return [dict(r) for r in rows]


def explain(con, assertion_id: int) -> dict | None:
    """Full provenance for one claim, including the community it came from.

    Attribution is a query result, not a promise. See docs/08-governance.md.
    """
    row = con.execute(
        "SELECT a.*, s.ref AS subject_ref, s.kind AS subject_kind,"
        " o.ref AS object_ref, r.workflow, r.workflow_hash, r.params,"
        " r.image_digests, r.started_at"
        " FROM assertion a"
        " JOIN entity s ON s.id = a.subject"
        " LEFT JOIN entity o ON o.id = a.object"
        " JOIN run r ON r.id = a.run_id WHERE a.id = ?",
        (assertion_id,),
    ).fetchone()
    if not row:
        return None
    out = dict(row)
    out["evidence_meaning"] = evidence.describe(row["evidence"])
    out["is_prediction"] = evidence.is_prediction(row["evidence"])
    out["traditional_sources"] = [
        dict(t)
        for t in con.execute(
            "SELECT use_text, source_kind, source_ref, community, country,"
            " consent_status, abs_agreement FROM traditional_use"
            " WHERE plant_entity IN (?, ?)",
            (row["subject"], row["object"]),
        )
    ]
    return out


def stats(con) -> dict:
    """Summarise what this node holds, broken down by kind and evidence tier.

    The evidence breakdown is the useful half: it shows at a glance how much
    of the node is experimental (E0-E4) versus predicted (C).
    """
    out = {
        "entities": _scalar(con, "SELECT count(*) FROM entity"),
        "assertions": _scalar(con, "SELECT count(*) FROM assertion"),
        "runs": _scalar(con, "SELECT count(*) FROM run"),
        "traditional_uses": _scalar(con, "SELECT count(*) FROM traditional_use"),
    }
    out["by_kind"] = {
        r["kind"]: r["n"]
        for r in con.execute(
            "SELECT kind, count(*) AS n FROM entity GROUP BY kind ORDER BY n DESC"
        )
    }
    out["by_evidence"] = {
        r["evidence"]: r["n"]
        for r in con.execute(
            "SELECT evidence, count(*) AS n FROM assertion"
            " GROUP BY evidence ORDER BY evidence"
        )
    }
    return out


def _scalar(con, sql: str) -> int:
    """Run a query that returns exactly one number."""
    return con.execute(sql).fetchone()[0]


def _entity(row) -> dict:
    """Convert a database row to a dict, decoding the JSON props column."""
    d = dict(row)
    d["props"] = json.loads(d.pop("props", "{}") or "{}")
    return d
