"""Tenant-bound PostgreSQL transactions, using the same query subset as SQLite."""
import os
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path


def setting(name):
    path = os.getenv(name + "_FILE")
    return Path(path).read_text().strip() if path else os.getenv(name)


class Postgres:
    def __init__(self, conn):
        self.conn = conn

    def translate(self, query):
        if query == "BEGIN IMMEDIATE":
            return "SELECT 1"  # tenant lock already acquired
        if query.startswith("CREATE TABLE IF NOT EXISTS"):
            query = query.replace("(", "(rowid BIGSERIAL UNIQUE,", 1)
            query = query.replace(" REAL", " DOUBLE PRECISION").replace(" INTEGER", " BIGINT")
        return query.replace("?", "%s")

    def execute(self, query, args=()):
        return self.conn.execute(self.translate(query), args or None)

    def executemany(self, query, args):
        with self.conn.cursor() as cur:
            cur.executemany(self.translate(query), args)


@contextmanager
def postgres(dsn, path):
    import psycopg
    from psycopg.rows import dict_row
    namespace = "tenant_" + sha256(Path(path).name.encode()).hexdigest()[:40]
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (namespace,))
        conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{namespace}"')
        conn.execute(f'SET LOCAL search_path TO "{namespace}"')
        yield Postgres(conn)
