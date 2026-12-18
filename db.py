"""Схема, запросы и транзакции системы записи на курсы."""

import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from domain import PASS_SCORE, ProjectError, date_text, identifier, integer

ROOT = Path(__file__).resolve().parent
INDEX_SQL = (ROOT / "index.sql").read_text(encoding="utf-8")


def load_queries():
    source = (ROOT / "queries.sql").read_text(encoding="utf-8")
    chunks = re.split(r"^-- (Q\d{2}) [^\n]*\n", source, flags=re.MULTILINE)
    queries = {}
    for query_id, body in zip(chunks[1::2], chunks[2::2], strict=True):
        statements, pending = [], ""
        for line in body.splitlines(keepends=True):
            pending += line
            if sqlite3.complete_statement(pending):
                statements.append(pending.strip())
                pending = ""
        expected_count = 2 if query_id in {"Q11", "Q12"} else 1
        if query_id in queries or pending.strip() or len(statements) != expected_count:
            raise RuntimeError(f"Некорректный блок {query_id} в queries.sql")
        queries[query_id] = tuple(statements)
    if tuple(queries) != tuple(f"Q{i:02d}" for i in range(1, 13)):
        raise RuntimeError("В queries.sql ожидаются операции Q01–Q12")
    return queries


QUERIES = load_queries()
QUERY_DEFAULTS = {
    "Q01": {"category": "foundation", "min_hours": 30},
    "Q02": {"cohort": "DEMO-01"},
    "Q03": {"term": "2026-FALL"},
    "Q04": {"student_id": "S-001"},
    "Q05": {"term": "2026-FALL"},
    "Q06": {"term": "2026-FALL"},
    "Q07": {"term": "2026-SPR", "pass_score": PASS_SCORE},
    "Q08": {"term": "2026-FALL"},
    "Q09": {"run_id": "R-DB3-A", "as_of": "2026-11-27",
            "student_id": None, "pass_score": PASS_SCORE},
    "Q10": {"term": "2026-FALL"},
}


def connect(path=":memory:", *, cached_statements=128):
    if sqlite3.sqlite_version_info < (3, 37, 0):
        raise ProjectError("Требуется SQLite 3.37.0 или новее")
    con = sqlite3.connect(path, autocommit=True, timeout=5, cached_statements=cached_statements)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    if con.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
        con.close()
        raise RuntimeError("Не удалось включить внешние ключи")
    return con


def initialize(con, *, with_index=True):
    schema = (ROOT / "schema.sql").read_text(encoding="utf-8")
    with transaction(con):
        # Скрипт состоит из DDL. При включённом autocommit executescript
        # не фиксирует уже начатую здесь транзакцию неявно.
        con.executescript(schema + (INDEX_SQL if with_index else ""))


@contextmanager
def transaction(con, *, write=True):
    if con.in_transaction:
        raise RuntimeError("У соединения уже есть открытая транзакция")
    con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise


def query(con, query_id, **overrides):
    if query_id not in QUERY_DEFAULTS:
        raise ProjectError(f"Неизвестная выборка {query_id}")
    params = QUERY_DEFAULTS[query_id] | overrides
    extra = overrides.keys() - QUERY_DEFAULTS[query_id].keys()
    if extra:
        raise ProjectError("Неизвестные параметры: " + ", ".join(sorted(extra)))
    return [dict(row) for row in con.execute(QUERIES[query_id][0], params)]


def run_change(con, query_id, parameters, fail_at):
    first, event = QUERIES[query_id]
    con.execute(first, parameters)
    if fail_at == "after_first":
        raise RuntimeError("Искусственная ошибка после первого INSERT")
    con.execute(event, parameters)
    if fail_at == "after_event":
        raise RuntimeError("Искусственная ошибка после записи события")


def enroll_row(con, student_id, run_id, on_date, *, fail_at=None):
    """Зачисление внутри транзакции вызывающей стороны."""
    student_id = identifier(student_id, "student_id")
    run_id = identifier(run_id, "run_id")
    on_date = date_text(on_date, "enrolled_on")
    if con.execute("SELECT 1 FROM students WHERE student_id = ?", (student_id,)).fetchone() is None:
        raise ProjectError(f"Неизвестный студент {student_id}")
    run = con.execute(
        "SELECT opens_on, starts_on, capacity FROM course_runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    if run is None:
        raise ProjectError(f"Неизвестный поток {run_id}")
    if not run["opens_on"] <= on_date < run["starts_on"]:
        raise ProjectError(f"Запись в поток {run_id} закрыта на дату {on_date}")
    if con.execute(
        "SELECT 1 FROM enrollments WHERE student_id = ? AND run_id = ?", (student_id, run_id)
    ).fetchone():
        raise ProjectError(f"Студент {student_id} уже записан в поток {run_id}")
    occupied = con.execute("SELECT COUNT(*) FROM enrollments WHERE run_id = ?", (run_id,)).fetchone()[0]
    if occupied >= run["capacity"]:
        raise ProjectError(f"В потоке {run_id} нет свободных мест")
    qualified = query(con, "Q09", student_id=student_id, run_id=run_id, as_of=on_date)
    if not qualified:
        raise ProjectError(f"Студент {student_id} не выполнил пререквизиты на {on_date}")
    run_change(con, "Q11", {"student_id": student_id, "run_id": run_id, "on_date": on_date}, fail_at)


def complete_row(con, student_id, run_id, score, on_date, *, fail_at=None):
    """Фиксация результата внутри транзакции вызывающей стороны."""
    student_id = identifier(student_id, "student_id")
    run_id = identifier(run_id, "run_id")
    score = integer(score, "score", 0, 100)
    on_date = date_text(on_date, "completed_on")
    row = con.execute(
        """SELECT r.ends_on, x.score
           FROM enrollments AS e JOIN course_runs AS r ON r.run_id = e.run_id
           LEFT JOIN results AS x ON x.student_id = e.student_id AND x.run_id = e.run_id
           WHERE e.student_id = ? AND e.run_id = ?""",
        (student_id, run_id),
    ).fetchone()
    if row is None:
        raise ProjectError("Для результата требуется зачисление в этот поток")
    if row["score"] is not None:
        raise ProjectError("Результат по этому зачислению уже выставлен")
    if on_date < row["ends_on"]:
        raise ProjectError("Результат можно выставить с даты окончания потока")
    params = {"student_id": student_id, "run_id": run_id, "score": score, "on_date": on_date}
    run_change(con, "Q12", params, fail_at)


def enroll(con, student_id, run_id, on_date, *, fail_at=None):
    with transaction(con):
        enroll_row(con, student_id, run_id, on_date, fail_at=fail_at)


def complete(con, student_id, run_id, score, on_date, *, fail_at=None):
    with transaction(con):
        complete_row(con, student_id, run_id, score, on_date, fail_at=fail_at)
