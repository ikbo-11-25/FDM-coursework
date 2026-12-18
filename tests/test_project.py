"""Поведенческие проверки с явными входами и ожидаемыми результатами."""

import csv
import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Barrier
from uuid import uuid4

from benchmark import benchmark
from db import complete, connect, enroll, initialize, query
from domain import ProjectError
from export_data import read_fragment, run_fragment, write_json
from graph_model import describe, infer, shortest_path
from import_data import import_sources
from main import TABLES
from seed import DATA_DIR, generate


def snapshot(con):
    return {table: [tuple(row) for row in con.execute(
        f"SELECT * FROM {table} ORDER BY 1, 2"
    )] for table in TABLES}


def load(con, prefix):
    return import_sources(con, DATA_DIR / f"{prefix}students.csv", DATA_DIR / f"{prefix}catalog.json")


@contextmanager
def test_directory():
    """Каталог с обычными унаследованными правами на Windows."""
    directory = DATA_DIR.parent / (".test-" + uuid4().hex)
    directory.mkdir()
    try:
        yield directory
    finally:
        for file in directory.iterdir():
            file.unlink()
        directory.rmdir()


class SmallCase(unittest.TestCase):
    def setUp(self):
        self.con = connect()
        self.addCleanup(self.con.close)
        initialize(self.con)
        log = load(self.con, "mini_")
        self.assertEqual(log["records"]["rejected"], 0)

    def test_duplicate_composite_key_and_alternate_run_key(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute("INSERT INTO enrollments VALUES (?, ?, ?)",
                             ("S-001", "R-FND-M", "2025-12-20"))
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                """INSERT INTO course_runs
                   SELECT ?, course_id, instructor_id, term, opens_on, starts_on, ends_on, capacity
                   FROM course_runs WHERE run_id = ?""", ("R-DUPE", "R-FND-M"),
            )

    def test_result_cannot_reference_a_nonexistent_enrollment(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute("INSERT INTO results VALUES (?, ?, ?, ?)",
                             ("S-002", "R-DB1-M", 70, "2026-03-27"))

    def test_schema_rejects_score_and_impossible_calendar_date(self):
        for score, day in [(101, "2026-01-31"), (75, "2026-02-30")]:
            with self.subTest(score=score, day=day), self.assertRaises(sqlite3.IntegrityError):
                self.con.execute("INSERT INTO results VALUES (?, ?, ?, ?)",
                                 ("S-003", "R-FND-M", score, day))

    def test_exact_small_results_and_optional_relationship(self):
        expected = json.loads((DATA_DIR / "mini_expected.json").read_text(encoding="utf-8"))
        for query_id, spec in expected.items():
            with self.subTest(query=query_id):
                self.assertEqual(query(self.con, query_id, **spec["parameters"]), spec["rows"])
        self.assertEqual(query(self.con, "Q05", term="NO-TERM"), [])
        self.assertEqual(query(self.con, "Q02", cohort="DEMO-01"), [
            {"student_id": "S-001", "display_name": "Алиса", "cohort": "DEMO-01", "contact_email": None},
        ])

    def test_aggregation_excludes_missing_scores_and_keeps_empty_runs(self):
        self.assertEqual(query(self.con, "Q07", term="2026-SPR"), [
            {"course_id": "DB-01", "assessed": 1, "passed": 1, "pass_percent": 100.0},
            {"course_id": "FND-01", "assessed": 2, "passed": 1, "pass_percent": 50.0},
        ])
        self.assertEqual(query(self.con, "Q06", term="2026-FALL"), [
            {"run_id": "R-DB2-M", "capacity": 1, "occupied": 0, "free_places": 1},
            {"run_id": "R-VIS-M", "capacity": 2, "occupied": 1, "free_places": 1},
        ])

    def test_eligibility_uses_all_prerequisites_and_date(self):
        self.assertEqual(query(self.con, "Q09", run_id="R-DB2-M", as_of="2026-11-01"), [])
        with self.assertRaisesRegex(ProjectError, "не выполнил пререквизиты"):
            enroll(self.con, "S-002", "R-DB2-M", "2026-11-27")
        # Изолируем косвенное условие, временно убрав оценку по FND-01.
        self.con.execute("DELETE FROM results WHERE student_id = ? AND run_id = ?",
                         ("S-001", "R-FND-M"))
        self.assertEqual(query(self.con, "Q09", run_id="R-DB2-M"), [])

    def test_enrollment_rolls_back_after_first_insert_and_after_event(self):
        for point in ("after_first", "after_event"):
            before = snapshot(self.con)
            with self.subTest(point=point), self.assertRaisesRegex(RuntimeError, "Искусственная"):
                enroll(self.con, "S-001", "R-DB2-M", "2026-11-27", fail_at=point)
            self.assertEqual(snapshot(self.con), before)
            self.assertFalse(self.con.in_transaction)

    def test_completion_is_atomic_and_observes_end_date(self):
        enroll(self.con, "S-001", "R-DB2-M", "2026-11-27")
        before = snapshot(self.con)
        with self.assertRaisesRegex(ProjectError, "окончания"):
            complete(self.con, "S-001", "R-DB2-M", 84, "2027-01-14")
        for point in ("after_first", "after_event"):
            with self.subTest(point=point), self.assertRaisesRegex(RuntimeError, "Искусственная"):
                complete(self.con, "S-001", "R-DB2-M", 84, "2027-01-15", fail_at=point)
            self.assertEqual(snapshot(self.con), before)
            self.assertFalse(self.con.in_transaction)
        complete(self.con, "S-001", "R-DB2-M", 84, "2027-01-15")
        self.assertEqual(tuple(self.con.execute(
            "SELECT score, completed_on FROM results WHERE student_id=? AND run_id=?",
            ("S-001", "R-DB2-M"),
        ).fetchone()), (84, "2027-01-15"))
        events = self.con.execute(
            "SELECT kind, occurred_on FROM enrollment_events WHERE student_id=? AND run_id=? ORDER BY event_id",
            ("S-001", "R-DB2-M"),
        ).fetchall()
        self.assertEqual([tuple(row) for row in events],
                         [("enrolled", "2026-11-27"), ("completed", "2027-01-15")])
        self.assertFalse(self.con.in_transaction)

    def test_full_run_and_duplicate_registration_are_rejected(self):
        enroll(self.con, "S-001", "R-DB2-M", "2026-11-27")
        before = snapshot(self.con)
        with self.assertRaisesRegex(ProjectError, "уже записан"):
            enroll(self.con, "S-001", "R-DB2-M", "2026-11-27")
        with self.assertRaisesRegex(ProjectError, "нет свободных мест"):
            enroll(self.con, "S-002", "R-DB2-M", "2026-11-27")
        self.assertEqual(snapshot(self.con), before)
        self.assertFalse(self.con.in_transaction)

    def test_export_read_identifiers_integers_and_both_kinds_of_null(self):
        fragment = run_fragment(self.con, "R-FND-M")
        with test_directory() as directory:
            path = Path(directory) / "fragment.json"
            write_json(path, fragment)
            exported = read_fragment(path)
            self.assertEqual(exported, fragment)
            self.assertIsNone(exported["students"][0]["contact_email"])
            self.assertIsNone(exported["enrollments"][2]["result"])
            self.assertIs(type(exported["run"]["capacity"]), int)
            self.assertIs(type(exported["enrollments"][0]["result"]["score"]), int)
            self.assertEqual(exported["enrollments"][0]["result"]["score"], 80)
            exported["enrollments"][0]["result"]["run_id"] = "NO-RUN"
            write_json(path, exported)
            with self.assertRaisesRegex(ProjectError, "ссылка"):
                read_fragment(path)

    def test_graph_data_and_two_inferred_facts(self):
        result = describe(self.con, "DB-02", "FND-01")
        self.assertEqual(result["path"], ["DB-02", "DB-01", "FND-01"])
        self.assertIn(("course:DB-02", "requires", "course:FND-01"), result["new_facts"])
        self.assertIn(("course:DB-02", "type", "Course"), result["new_facts"])
        self.assertEqual(result["new_count"], 5)
        self.assertIsNone(describe(self.con, "DB-02", "VIS-01")["path"])


class IntegrationCase(unittest.TestCase):
    def test_large_import_bad_rows_and_idempotency(self):
        with closing(connect()) as con:
            initialize(con)
            first = load(con, "")
            self.assertEqual(first["records"], dict(created=187, updated=0, unchanged=1, rejected=8))
            self.assertTrue(any("цикл" in item["message"] for item in first["errors"]))
            self.assertEqual(len(first["errors"]), 8)
            start = snapshot(con)
            self.assertEqual([len(start[name]) for name in TABLES], [48, 6, 8, 10, 7, 108, 91, 199])
            self.assertFalse(any(row[:2] == ("S-040", "R-FND-A") for row in start["enrollments"]))
            self.assertFalse(any(row[1:3] == ("S-040", "R-FND-A") for row in start["enrollment_events"]))
            self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])
            second = load(con, "")
            self.assertEqual(second["records"], dict(created=0, updated=0, unchanged=188, rejected=8))
            self.assertEqual(second["errors"], first["errors"])
            self.assertEqual(snapshot(con), start)
            self.assertFalse(con.in_transaction)

    def test_import_applies_later_outcome_once_and_preserves_existing_result(self):
        with test_directory() as directory, closing(connect()) as con:
            initialize(con)
            load(con, "mini_")
            path = Path(directory) / "catalog.json"
            change = dict(version=1, instructors=[], courses=[], runs=[], prerequisites=[], activity=[
                {"student": "S-003", "run": "R-FND-M", "registered": "2025-12-20",
                 "outcome": {"score": 80, "date": "2026-01-31"}},
            ])
            write_json(path, change)
            args = (con, DATA_DIR / "mini_students.csv", path)
            self.assertEqual(import_sources(*args)["records"],
                             dict(created=0, updated=1, unchanged=3, rejected=0))
            self.assertEqual(import_sources(*args)["records"],
                             dict(created=0, updated=0, unchanged=4, rejected=0))
            change["activity"][0]["outcome"]["score"] = 69
            write_json(path, change)
            before = snapshot(con)
            self.assertEqual(import_sources(*args)["records"]["rejected"], 1)
            self.assertEqual(snapshot(con), before)

    def test_malformed_source_changes_nothing(self):
        with test_directory() as directory, closing(connect()) as con:
            initialize(con)
            invalid = Path(directory) / "catalog.json"
            invalid.write_text('{"version": ', encoding="utf-8")
            before = snapshot(con)
            with self.assertRaises(json.JSONDecodeError):
                import_sources(con, DATA_DIR / "students.csv", invalid)
            self.assertEqual(snapshot(con), before)
            self.assertFalse(con.in_transaction)

    def test_two_writers_cannot_take_the_last_place(self):
        with test_directory() as directory:
            path = Path(directory) / "concurrent.sqlite3"
            with closing(connect(path)) as con:
                initialize(con)
                load(con, "")
            barrier = Barrier(2)

            def try_enroll(student):
                with closing(connect(path)) as db:
                    barrier.wait(timeout=5)
                    try:
                        enroll(db, student, "R-DB3-B", "2026-11-27")
                    except ProjectError as error:
                        return str(error)
                    return "ok"

            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(try_enroll, ("S-001", "S-007")))
            self.assertEqual(outcomes.count("ok"), 1)
            self.assertEqual(sum("нет свободных мест" in outcome for outcome in outcomes), 1)
            with closing(connect(path)) as con:
                counts = [con.execute(f"SELECT COUNT(*) FROM {table} WHERE run_id=?", ("R-DB3-B",)).fetchone()[0]
                          for table in ("enrollments", "enrollment_events")]
                self.assertEqual(counts, [1, 1])

    def test_seed_produces_same_csv_and_json(self):
        with test_directory() as directory:
            root = Path(directory)
            generate(root)
            for filename in ("students.csv", "catalog.json", "mini_students.csv", "mini_catalog.json"):
                self.assertEqual((root / filename).read_bytes(), (DATA_DIR / filename).read_bytes())
            with (root / "students.csv").open(encoding="utf-8", newline="") as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), 52)


class GraphAndIndexCase(unittest.TestCase):
    def test_cyclic_graph_and_disconnected_vertex(self):
        edges = [("A", "B"), ("B", "C"), ("C", "A"), ("D", "E")]
        self.assertEqual(shortest_path(edges, "A", "C"), ["A", "B", "C"])
        self.assertEqual(shortest_path(edges, "C", "C"), ["C"])
        self.assertIsNone(shortest_path(edges, "A", "D"))

    def test_inference_reaches_fixed_point(self):
        facts = {("f", "type", "Special"), ("Special", "subClassOf", "Practice"),
                 ("Practice", "subClassOf", "Course"),
                 ("a", "requires", "b"), ("b", "requires", "c"), ("c", "requires", "d")}
        inferred = infer(facts)
        self.assertEqual(inferred - facts, {
            ("f", "type", "Practice"), ("f", "type", "Course"),
            ("a", "requires", "c"), ("b", "requires", "d"), ("a", "requires", "d"),
        })
        self.assertEqual(infer(inferred), inferred)

    def test_index_keeps_exact_rows_and_uses_same_protocol(self):
        result = benchmark(10_000)
        self.assertEqual(result["match_count"], 10)
        self.assertTrue(result["equal_rows"])
        self.assertEqual([len(result[s]["samples_ms"]) for s in ("before", "after")], [7, 7])
        self.assertTrue(any("SCAN" in item for item in result["before"]["plan"]))
        self.assertTrue(any("idx_students_cohort_missing_email" in item for item in result["after"]["plan"]))


if __name__ == "__main__":
    unittest.main()
