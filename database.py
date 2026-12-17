import random
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from time import monotonic, perf_counter

SAMPLE = Path(__file__).with_name("data") / "sample.sqlite3"
SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, region TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
    ordered_on TEXT NOT NULL, total_cents INTEGER NOT NULL, status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS orders_by_customer ON orders(customer_id);
CREATE INDEX IF NOT EXISTS orders_by_date ON orders(ordered_on);
"""


def initialize_sample():
    SAMPLE.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(SAMPLE)) as db, db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM customers LIMIT 1").fetchone():
            return
        rng = random.Random(42)
        regions = ("North", "South", "East", "West")
        db.executemany("INSERT INTO customers VALUES (?, ?, ?)", [
            (i, f"Customer {i:03d}", regions[(i - 1) % 4])
            for i in range(1, 101)
        ])
        db.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?)", [
            (i, rng.randint(1, 100),
             (date(2025, 1, 1) + timedelta(days=rng.randrange(365))).isoformat(),
             rng.randint(500, 60000), rng.choice(("paid", "paid", "pending", "refunded")))
            for i in range(1, 3001)
        ])
        db.execute("ANALYZE")


def connect(path):
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    db.execute("PRAGMA query_only = ON")
    db.execute("PRAGMA trusted_schema = OFF")
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
    return db


def describe(path):
    with closing(connect(path)) as db:
        objects = db.execute("""
            SELECT sql FROM sqlite_schema
            WHERE type IN ('table', 'view', 'index') AND name NOT GLOB 'sqlite_*'
              AND sql IS NOT NULL ORDER BY type, name
        """).fetchall()
    return ";\n".join(sql for (sql,) in objects)


def authorize(action, arg1, arg2, database, source):
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() != "load_extension":
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def evaluate(path, sql, *, execute=False):
    with closing(connect(path)) as db:
        db.set_authorizer(authorize)
        deadline = monotonic() + 2
        db.set_progress_handler(lambda: monotonic() >= deadline, 1000)
        started = perf_counter()
        plan = db.execute("EXPLAIN QUERY PLAN " + sql).fetchmany(100)
        result = {"plan": [row[3] for row in plan],
                  "plan_ms": round((perf_counter() - started) * 1000, 2)}
        if execute:
            started = perf_counter()
            cursor = db.execute(sql)
            if cursor.description is None:
                raise sqlite3.OperationalError("Enter a SELECT query.")
            rows = cursor.fetchmany(101)
            result.update(columns=[c[0] for c in cursor.description],
                          rows=[[preview(cell) for cell in row] for row in rows[:100]],
                          truncated=len(rows) > 100,
                          query_ms=round((perf_counter() - started) * 1000, 2))
        return result


def preview(value):
    if isinstance(value, bytes):
        return f"<BLOB · {len(value)} bytes>"
    if isinstance(value, str) and len(value) > 500:
        return value[:500] + "…"
    if isinstance(value, float) and abs(value) == float("inf"):
        return str(value)
    return value
