"""Postgres access: connection, schema bootstrap, per-chunker partitions."""

from __future__ import annotations

import re
from importlib.resources import files

import psycopg
from pgvector.psycopg import register_vector

from tenk.config import get_settings


def connect(autocommit: bool = False) -> psycopg.Connection:
    conn = psycopg.connect(get_settings().database_url, autocommit=autocommit)
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    return conn


def init_schema(conn: psycopg.Connection) -> None:
    conn.execute(files("tenk").joinpath("schema.sql").read_text())
    conn.commit()


def ensure_partition(conn: psycopg.Connection, chunker: str) -> str:
    if not re.fullmatch(r"[a-z0-9_]+", chunker):
        raise ValueError(f"invalid chunker name: {chunker!r}")
    table = f"chunks_{chunker}"
    conn.execute(
        f"CREATE TABLE IF NOT EXISTS {table} PARTITION OF chunks FOR VALUES IN ('{chunker}')"
    )
    conn.execute(
        f"CREATE INDEX IF NOT EXISTS {table}_hnsw ON {table} "
        "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )
    conn.execute(f"CREATE INDEX IF NOT EXISTS {table}_tsv ON {table} USING gin (tsv)")
    conn.execute(f"CREATE INDEX IF NOT EXISTS {table}_doc ON {table} (doc_id)")
    conn.commit()
    return table
