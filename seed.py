"""Воспроизводимая генерация двух синтетических источников и малых примеров."""

import argparse
import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

DEFAULT_SEED = 73142
DATA_DIR = Path(__file__).resolve().parent / "data"


def make_run(code, course, teacher, term, opens, start, end, seats):
    return {"code": code, "course": course, "teacher": teacher, "term": term,
            "dates": {"opens": opens, "start": start, "end": end}, "seats": seats}


def person(number):
    return f"S-{number:03}"


def build_large(seed):
    rng = random.Random(seed)
    csv_rows = [(person(i), "Участник А" if i in (1, 2) else f"Участник {i:03}",
                 f"DEMO-{(i - 1) % 4 + 1:02}", "" if i % 5 in (1, 3) else f"s{i:03}@example.invalid")
                for i in range(1, 49)]
    csv_rows += [csv_rows[0], (" S-001 ", "Другое имя", "DEMO-01", ""),
                 ("S-050", "", "DEMO-01", ""), ("S-051", "Участник 051", "DEMO-02", "invalid")]
    courses = [
        ("FND-01", "Основы Python", 36, "foundation"),
        ("ALG-01", "Алгоритмы", 48, "foundation"),
        ("DB-01", "Модели данных", 54, "practice"),
        ("DB-02", "SQL и соединения", 48, "practice"),
        ("DB-03", "Проектирование баз данных", 72, "advanced"),
        ("ANA-01", "Анализ данных", 54, "practice"),
        ("VIS-01", "Визуализация данных", 36, "advanced"),
        ("QA-01", "Тестирование данных", 42, "advanced"),
    ]
    spring, fall = "2026-SPR", "2026-FALL"
    runs = [
        make_run("R-FND-A", "FND-01", "T-01", spring, "2025-12-15", "2026-01-12", "2026-01-30", 32),
        make_run("R-FND-B", "FND-01", "T-02", spring, "2025-12-15", "2026-01-19", "2026-02-06", 24),
        make_run("R-ALG-A", "ALG-01", "T-03", spring, "2025-12-16", "2026-01-19", "2026-02-06", 26),
        make_run("R-DB1-A", "DB-01", "T-01", spring, "2026-02-12", "2026-03-02", "2026-03-27", 24),
        make_run("R-ANA-A", "ANA-01", "T-04", spring, "2026-02-12", "2026-03-09", "2026-04-03", 22),
        make_run("R-DB2-A", "DB-02", "T-02", spring, "2026-04-03", "2026-05-04", "2026-05-29", 24),
        make_run("R-DB3-A", "DB-03", "T-04", fall, "2026-11-02", "2026-12-07", "2027-01-15", 9),
        make_run("R-DB3-B", "DB-03", "T-05", fall, "2026-11-02", "2026-12-14", "2027-01-22", 1),
        make_run("R-VIS-A", "VIS-01", "T-05", fall, "2026-11-02", "2026-12-07", "2027-01-15", 16),
        make_run("R-QA-A", "QA-01", "T-06", fall, "2026-11-02", "2026-12-07", "2027-01-15", 6),
    ]
    edges = [("DB-01", "FND-01"), ("DB-02", "DB-01"), ("DB-03", "DB-02"),
             ("DB-03", "ALG-01"), ("ANA-01", "FND-01"), ("VIS-01", "ANA-01"), ("QA-01", "DB-02")]
    assignments = [
        (range(1, 21), True), (range(21, 37), True), (range(1, 19), True),
        (range(1, 19), True), (range(21, 33), True), (range(1, 14), True),
        (range(2, 7), False), ((), False), ((), False), (range(2, 8), False),
    ]
    activity = []
    for run, (numbers, historical) in zip(runs, assignments, strict=True):
        opens, end = map(date.fromisoformat, (run["dates"]["opens"], run["dates"]["end"]))
        for position, number in enumerate(numbers):
            registration = opens + timedelta(days=rng.randrange(5))
            outcome = None
            if historical and position < len(numbers) - 1:
                interval = (40, 59) if position == len(numbers) - 2 else (60, 100)
                outcome = {"score": rng.randint(*interval),
                           "date": (end + timedelta(days=rng.randrange(4))).isoformat()}
            activity.append({"student": person(number), "run": run["code"],
                             "registered": registration.isoformat(), "outcome": outcome})
    # Намеренно ошибочные записи проверяют журнал и частичный откат импорта.
    runs.extend([
        make_run("R-BROKEN", "NO-COURSE", "T-01", fall, "2026-11-02", "2026-12-07", "2027-01-15", 6),
        make_run("R-NO-SEATS", "QA-01", "T-04", fall, "2026-11-02", "2026-12-09", "2027-01-15", 0),
    ])
    edges.append(("FND-01", "DB-03"))
    activity.extend([
        {"student": "S-999", "run": "R-FND-A", "registered": "2025-12-20", "outcome": None},
        {"student": "S-040", "run": "R-FND-A", "registered": "2025-12-20",
         "outcome": {"score": 150, "date": "2026-01-31"}},
    ])
    return csv_rows, {
        "version": 1,
        "instructors": [{"code": f"T-{i:02}", "name": f"Преподаватель {i:02}"} for i in range(1, 7)],
        "courses": [{"code": code, "label": title, "hours": hours, "level": level}
                    for code, title, hours, level in courses],
        "runs": runs,
        "prerequisites": [{"course": code, "requires": needed} for code, needed in edges],
        "activity": activity,
    }


def build_small():
    spring, fall = "2026-SPR", "2026-FALL"
    student_rows = [
        ("S-001", "Алиса", "DEMO-01", ""),
        ("S-002", "Борис", "DEMO-01", "s002@example.invalid"),
        ("S-003", "Вера", "DEMO-02", ""),
    ]
    courses = [
        ("FND-01", "Основы Python", 36, "foundation"),
        ("DB-01", "Модели данных", 54, "practice"),
        ("DB-02", "SQL и соединения", 48, "advanced"),
        ("VIS-01", "Визуализация", 24, "practice"),
    ]
    return student_rows, {
        "version": 1,
        "instructors": [{"code": "T-01", "name": "Ирина"}, {"code": "T-02", "name": "Лев"}],
        "courses": [{"code": code, "label": title, "hours": hours, "level": level}
                    for code, title, hours, level in courses],
        "runs": [
            make_run("R-FND-M", "FND-01", "T-01", spring, "2025-12-15", "2026-01-12", "2026-01-30", 4),
            make_run("R-DB1-M", "DB-01", "T-01", spring, "2026-02-08", "2026-03-02", "2026-03-27", 3),
            make_run("R-DB2-M", "DB-02", "T-02", fall, "2026-11-02", "2026-12-07", "2027-01-15", 1),
            make_run("R-VIS-M", "VIS-01", "T-02", fall, "2026-11-02", "2026-12-07", "2027-01-15", 2),
        ],
        "prerequisites": [{"course": "DB-01", "requires": "FND-01"},
                          {"course": "DB-02", "requires": "DB-01"}],
        "activity": [
            {"student": "S-001", "run": "R-FND-M", "registered": "2025-12-20",
             "outcome": {"score": 80, "date": "2026-01-30"}},
            {"student": "S-002", "run": "R-FND-M", "registered": "2025-12-20",
             "outcome": {"score": 59, "date": "2026-01-30"}},
            {"student": "S-003", "run": "R-FND-M", "registered": "2025-12-20", "outcome": None},
            {"student": "S-001", "run": "R-DB1-M", "registered": "2026-02-10",
             "outcome": {"score": 70, "date": "2026-03-27"}},
            {"student": "S-003", "run": "R-VIS-M", "registered": "2026-11-05", "outcome": None},
        ],
    }


def write_sources(directory, prefix, records):
    directory.mkdir(parents=True, exist_ok=True)
    student_rows, catalog = records
    with (directory / f"{prefix}students.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("person_ref", "student_name", "group_code", "email"))
        writer.writerows(student_rows)
    (directory / f"{prefix}catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n",
    )


def generate(directory, seed=DEFAULT_SEED):
    write_sources(directory, "", build_large(seed))
    write_sources(directory, "mini_", build_small())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--output", type=Path, default=DATA_DIR)
    args = parser.parse_args()
    generate(args.output, args.seed)
    print(f"Данные сохранены в {args.output}. Seed = {args.seed}.")


if __name__ == "__main__":
    main()
