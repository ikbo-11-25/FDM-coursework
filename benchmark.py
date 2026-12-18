"""Сравнение плана и времени Q02 на отдельной синтетической базе в памяти."""

import platform
import sqlite3
from contextlib import closing
from statistics import median
from time import perf_counter_ns

from db import INDEX_SQL, QUERIES, connect, initialize, transaction
from domain import ProjectError


def has_missing_email(number):
    return number // 200 % 5 == 0


def student_rows(size):
    for number in range(size):
        yield (f"B-{number:06}", f"Участник {number:06}", f"GR-{number % 200:03}",
               None if has_missing_email(number) else f"b{number:06}@example.invalid")


def measure(con, statement, parameters):
    plan = [row[3] for row in con.execute("EXPLAIN QUERY PLAN " + statement, parameters)]
    for _ in range(2):
        con.execute(statement, parameters).fetchall()
    samples, rows = [], None
    for _ in range(7):
        start = perf_counter_ns()
        rows = con.execute(statement, parameters).fetchall()
        samples.append((perf_counter_ns() - start) / 1_000_000)
    return {"plan": plan, "samples_ms": samples, "median_ms": median(samples)}, [tuple(r) for r in rows]


def benchmark(size=50_000):
    if not 10_000 <= size <= 100_000:
        raise ProjectError("Для замера требуется 10 000–100 000 строк")
    statement = QUERIES["Q02"][0]
    parameters = {"cohort": "GR-042"}
    with closing(connect(cached_statements=0)) as con:
        initialize(con, with_index=False)
        with transaction(con):
            con.executemany(
                "INSERT INTO students (student_id, display_name, cohort, contact_email) VALUES (?, ?, ?, ?)",
                student_rows(size),
            )
        before, before_rows = measure(con, statement, parameters)
        con.execute(INDEX_SQL)
        after, after_rows = measure(con, statement, parameters)

    expected = [(f"B-{i:06}", f"Участник {i:06}", "GR-042", None)
                for i in range(42, size, 1000)]
    if before_rows != expected or after_rows != expected:
        raise AssertionError("Индекс изменил значения, количество или порядок строк Q02")
    return {
        "query": "Q02", "n": size, "match_count": len(expected),
        "parameters": parameters, "equal_rows": True, "warmups": 2, "runs": 7,
        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        "platform": platform.system() + " " + platform.machine(),
        "before": before, "after": after,
    }
