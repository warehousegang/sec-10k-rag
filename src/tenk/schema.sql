-- One row per 10-K filing. raw_sha256 + parser_version make re-indexing incremental:
-- a filing is re-chunked only when its bytes or the parser change.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    id              serial PRIMARY KEY,
    accession       text UNIQUE NOT NULL,
    cik             integer NOT NULL,
    ticker          text NOT NULL,
    company         text NOT NULL,
    form            text NOT NULL,
    fiscal_year     integer NOT NULL,
    report_date     date NOT NULL,
    filing_date     date NOT NULL,
    url             text NOT NULL,
    n_pages         integer NOT NULL,
    raw_sha256      text NOT NULL,
    parser_version  text NOT NULL,
    indexed_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS documents_ticker_year ON documents (ticker, fiscal_year);

-- Chunks are list-partitioned by chunker so each strategy gets its own HNSW index and a
-- query for one strategy never has to post-filter the others' vectors.
CREATE TABLE IF NOT EXISTS chunks (
    id            bigserial,
    chunker       text NOT NULL,
    doc_id        integer NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    idx           integer NOT NULL,
    kind          text NOT NULL,
    item          text NOT NULL,
    heading       text NOT NULL,
    page_start    integer NOT NULL,
    page_end      integer NOT NULL,
    text          text NOT NULL,
    embed_text    text NOT NULL,
    content_hash  text NOT NULL,
    n_words       integer NOT NULL,
    embedding     vector(384) NOT NULL,
    tsv           tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
    PRIMARY KEY (chunker, id),
    UNIQUE (chunker, doc_id, idx)
) PARTITION BY LIST (chunker);

-- Which (document, chunker) pairs are fully indexed, and with what settings.
CREATE TABLE IF NOT EXISTS index_state (
    doc_id        integer NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    chunker       text NOT NULL,
    config_hash   text NOT NULL,
    n_chunks      integer NOT NULL,
    PRIMARY KEY (doc_id, chunker)
);
