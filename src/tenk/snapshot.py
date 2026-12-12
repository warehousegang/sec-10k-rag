"""A prebuilt index as downloadable files, so a fresh deploy skips the ~70 min ingest.

    make_snapshot   the documents and one chunker's chunks as binary COPY files, the
                    BM25 index, the LLM response cache, and a manifest of SHA-256 sums
    bootstrap       on an empty database, download and restore them; then fill in
                    whatever local files (BM25, LLM cache) are missing

The files are published as GitHub release assets; SNAPSHOT_URL points at the release.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import shutil
import tarfile
import tempfile
from pathlib import Path

import httpx
import psycopg

from tenk.config import get_settings
from tenk.db import connect, ensure_partition, init_schema

log = logging.getLogger(__name__)

BM25 = "bm25.tgz"
LLM_CACHE = "llm_cache.sqlite"
MANIFEST = "manifest.json"

# Tables as binary COPY streams: no pg_dump/pg_restore binaries needed and no client/server
# version coupling (dev runs Postgres 16, the host 18). The generated tsv column is left
# out and recomputed on load; indexes are built after the load, which is much faster.
CHUNK_COLUMNS = ("id, chunker, doc_id, idx, kind, item, heading, page_start, page_end, "
                 "text, embed_text, content_hash, n_words, embedding")  # fmt: skip


def _tables(chunker: str) -> dict[str, str]:
    """File name -> the SELECT that produces it, in load order."""
    return {
        "documents.copy.gz": "SELECT * FROM documents",
        f"chunks_{chunker}.copy.gz": f"SELECT {CHUNK_COLUMNS} FROM chunks_{chunker}",
        "index_state.copy.gz": f"SELECT * FROM index_state WHERE chunker = '{chunker}'",
    }


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def make_snapshot(out: Path, chunker: str = "structured") -> dict:
    """Write the snapshot files to `out` and return the manifest."""
    settings = get_settings()
    out.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(settings.database_url) as conn:
        for name, select in _tables(chunker).items():
            sql = f"COPY ({select}) TO STDOUT (FORMAT binary)"
            with gzip.open(out / name, "wb") as f, conn.cursor().copy(sql) as copy:
                for block in copy:
                    f.write(block)
    with tarfile.open(out / BM25, "w:gz") as tar:
        for d in sorted((settings.data_dir / "bm25").glob(f"{chunker}-*")):
            tar.add(d, arcname=f"bm25/{d.name}")
    cache = settings.data_dir / LLM_CACHE
    if cache.exists():
        shutil.copy(cache, out / LLM_CACHE)
    files = {p.name: _sha256(p) for p in sorted(out.iterdir()) if p.name != MANIFEST}
    manifest = {"chunker": chunker, "files": files}
    (out / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def _load(conn: psycopg.Connection, chunker: str, paths: dict[str, Path]) -> None:
    """Create the schema, bulk-load the tables, then build indexes and fix sequences."""
    init_schema(conn)
    conn.execute(f"CREATE TABLE IF NOT EXISTS chunks_{chunker} PARTITION OF chunks "
                 f"FOR VALUES IN ('{chunker}')")  # fmt: skip
    targets = {
        "documents.copy.gz": "documents",
        f"chunks_{chunker}.copy.gz": f"chunks ({CHUNK_COLUMNS})",
        "index_state.copy.gz": "index_state",
    }
    for name, target in targets.items():
        sql = f"COPY {target} FROM STDIN (FORMAT binary)"
        with gzip.open(paths[name], "rb") as f, conn.cursor().copy(sql) as copy:
            while block := f.read(1 << 20):
                copy.write(block)
    conn.commit()
    ensure_partition(conn, chunker)  # HNSW, GIN and doc indexes
    conn.execute("SELECT setval(pg_get_serial_sequence('documents', 'id'), max(id)) FROM documents")
    conn.execute("SELECT setval(pg_get_serial_sequence('chunks', 'id'), max(id)) FROM chunks")
    conn.execute("ANALYZE")
    conn.commit()


def _download(client: httpx.Client, url: str, dest: Path, sha256: str) -> None:
    log.info("downloading %s", url)
    with client.stream("GET", url) as r:
        r.raise_for_status()
        with dest.open("wb") as f:
            for block in r.iter_bytes(1 << 20):
                f.write(block)
    if _sha256(dest) != sha256:
        raise RuntimeError(f"checksum mismatch for {dest.name}")


def _indexed_filings(database_url: str) -> int:
    with psycopg.connect(database_url) as conn:
        exists = conn.execute("SELECT to_regclass('public.documents')").fetchone()[0]
        return conn.execute("SELECT count(*) FROM documents").fetchone()[0] if exists else 0


def bootstrap(url: str) -> list[str]:
    """Restore whatever is missing from the snapshot at `url`. Returns what was restored."""
    settings = get_settings()
    data = settings.data_dir
    data.mkdir(parents=True, exist_ok=True)
    restored: list[str] = []
    with httpx.Client(follow_redirects=True, timeout=120) as client, \
            tempfile.TemporaryDirectory() as tmp:  # fmt: skip
        base = url.rstrip("/")
        manifest = client.get(f"{base}/{MANIFEST}").raise_for_status().json()
        files = manifest["files"]

        chunker = manifest["chunker"]
        if _indexed_filings(settings.database_url) == 0:
            paths = {}
            for name in _tables(chunker):
                paths[name] = Path(tmp) / name
                _download(client, f"{base}/{name}", paths[name], files[name])
            log.info("loading tables and building indexes (a few minutes)")
            with connect() as conn:
                _load(conn, chunker, paths)
            restored.append(f"database ({_indexed_filings(settings.database_url)} filings)")

        if not any((data / "bm25").glob(f"{chunker}-*")):
            archive = Path(tmp) / BM25
            _download(client, f"{base}/{BM25}", archive, files[BM25])
            with tarfile.open(archive) as tar:
                tar.extractall(data, filter="data")
            restored.append("bm25 index")

        if LLM_CACHE in files and not (data / LLM_CACHE).exists():
            _download(client, f"{base}/{LLM_CACHE}", data / LLM_CACHE, files[LLM_CACHE])
            restored.append("llm response cache")
    return restored
