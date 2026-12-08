"""SQLite 并行表审计基准；用于本地性能回归，不连接真实业务库。"""
from __future__ import annotations

import argparse
import os
import sqlite3
import tempfile
import time

from migaudit.engine import run_audit


def make_db(path: str, tables: int, rows: int) -> None:
    conn = sqlite3.connect(path)
    for index in range(tables):
        conn.execute(f"CREATE TABLE t{index:03d} (id INTEGER PRIMARY KEY, name TEXT, amount REAL, created_at TEXT)")
        conn.executemany(
            f"INSERT INTO t{index:03d} VALUES (?,?,?,?)",
            [(row, f"name-{row}", row * 1.25, "2024-05-01 10:00:00") for row in range(1, rows + 1)],
        )
    conn.commit()
    conn.close()


def run_case(workers: int, base: str, source: str, target: str, tables: int) -> float:
    job = {
        "name": f"benchmark-{workers}",
        "source": {"type": "sqlite", "path": source},
        "target": {"type": "sqlite", "path": target},
        "options": {"parallel_tables": workers, "inventory": True, "sample_limit": 20},
        "tables": [
            {"name": f"t{index:03d}", "pk": ["id"], "checks": ["presence", "count", "hash", "diff"]}
            for index in range(tables)
        ],
    }
    started = time.monotonic()
    result = run_audit(job, base_dir=base)
    elapsed = time.monotonic() - started
    if result.get("status") != "passed":
        raise RuntimeError(result.get("error") or result.get("summary"))
    return elapsed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tables", type=int, default=20)
    parser.add_argument("--rows", type=int, default=2000)
    parser.add_argument("--workers", default="1,2,4")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        source = os.path.join(tmp, "source.db")
        target = os.path.join(tmp, "target.db")
        make_db(source, args.tables, args.rows)
        make_db(target, args.tables, args.rows)
        print(f"SQLite benchmark: {args.tables} tables x {args.rows} rows")
        for value in args.workers.split(","):
            workers = max(1, min(8, int(value)))
            elapsed = run_case(workers, tmp, source, target, args.tables)
            print(f"  parallel_tables={workers:<2} elapsed={elapsed:.3f}s")


if __name__ == "__main__":
    main()
