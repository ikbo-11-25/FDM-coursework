"""Импорт CSV студентов и JSON каталога с журналом приёмки записей."""

import csv
import json
import sqlite3

from db import complete_row, enroll_row, transaction
from domain import ProjectError, category, date_text, email, identifier, integer, text
from graph_model import prerequisites, shortest_path

CSV_FIELDS = ("person_ref", "student_name", "group_code", "email")
JSON_SECTIONS = ("instructors", "courses", "runs", "prerequisites", "activity")
# Имена таблиц и столбцов берутся только из этих констант. Значения передаются параметрами.
COLUMNS = {
    "students": ("student_id", "display_name", "cohort", "contact_email"),
    "instructors": ("instructor_id", "display_name"),
    "courses": ("course_id", "title", "hours", "category"),
    "course_runs": ("run_id", "course_id", "instructor_id", "term", "opens_on",
                    "starts_on", "ends_on", "capacity"),
    "course_prerequisites": ("course_id", "prerequisite_id"),
}


def read_sources(csv_path, json_path):
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        fields = reader.fieldnames or []
        if len(fields) != len(CSV_FIELDS) or set(fields) != set(CSV_FIELDS):
            raise ProjectError("CSV: требуются поля " + ", ".join(CSV_FIELDS))
        student_rows = [(reader.line_num, row) for row in reader]
    with json_path.open(encoding="utf-8-sig") as stream:
        catalog = json.load(stream)
    if not isinstance(catalog, dict) or type(catalog.get("version")) is not int or catalog["version"] != 1:
        raise ProjectError("JSON: требуется объект версии 1")
    for section in JSON_SECTIONS:
        if not isinstance(catalog.get(section), list):
            raise ProjectError(f"JSON: {section} должен быть массивом")
    return student_rows, catalog


def required(record, key):
    if not isinstance(record, dict) or key not in record:
        raise ProjectError(f"Нет обязательного поля {key}")
    return record[key]


def insert_once(con, table, values, key_size=1):
    columns = COLUMNS[table]
    where = " AND ".join(f"{column} = ?" for column in columns[:key_size])
    projection = ", ".join(columns)
    current = con.execute(
        f"SELECT {projection} FROM {table} WHERE {where}", values[:key_size]
    ).fetchone()
    if current is not None:
        if tuple(current) == values:
            return "unchanged"
        raise ProjectError(f"Конфликт данных для ключа {values[:key_size]}")
    placeholders = ", ".join("?" for _ in columns)
    con.execute(f"INSERT INTO {table} ({projection}) VALUES ({placeholders})", values)
    return "created"


def import_student(con, row):
    if None in row or None in row.values():
        raise ProjectError("Число полей не совпадает с заголовком CSV")
    return insert_once(con, "students", (
        identifier(row["person_ref"], "person_ref"),
        text(row["student_name"], "student_name"),
        identifier(row["group_code"], "group_code"),
        email(row["email"]),
    ))


def import_instructor(con, row):
    return insert_once(con, "instructors", (
        identifier(required(row, "code"), "code"),
        text(required(row, "name"), "name"),
    ))


def import_course(con, row):
    return insert_once(con, "courses", (
        identifier(required(row, "code"), "code"),
        text(required(row, "label"), "label"),
        integer(required(row, "hours"), "hours", 1, 600),
        category(required(row, "level")),
    ))


def import_run(con, row):
    dates = required(row, "dates")
    return insert_once(con, "course_runs", (
        identifier(required(row, "code"), "code"),
        identifier(required(row, "course"), "course"),
        identifier(required(row, "teacher"), "teacher"),
        identifier(required(row, "term"), "term"),
        date_text(required(dates, "opens"), "dates.opens"),
        date_text(required(dates, "start"), "dates.start"),
        date_text(required(dates, "end"), "dates.end"),
        integer(required(row, "seats"), "seats", 1, 200),
    ))


def import_prerequisite(con, row):
    course = identifier(required(row, "course"), "course")
    prerequisite = identifier(required(row, "requires"), "requires")
    edges = prerequisites(con)
    if (course, prerequisite) in edges:
        return "unchanged"
    for code in (course, prerequisite):
        if con.execute("SELECT 1 FROM courses WHERE course_id = ?", (code,)).fetchone() is None:
            raise ProjectError(f"В пререквизите указан неизвестный курс {code}")
    if shortest_path(edges, prerequisite, course) is not None:
        raise ProjectError("Новая связь образует цикл пререквизитов")
    if con.execute("SELECT 1 FROM enrollments LIMIT 1").fetchone() is not None:
        raise ProjectError("Новые пререквизиты можно добавить только до первой записи")
    return insert_once(con, "course_prerequisites", (course, prerequisite), key_size=2)


def import_activity(con, row):
    student = identifier(required(row, "student"), "student")
    run = identifier(required(row, "run"), "run")
    registered = date_text(required(row, "registered"), "registered")
    enrollment = con.execute(
        "SELECT enrolled_on FROM enrollments WHERE student_id = ? AND run_id = ?", (student, run)
    ).fetchone()
    if enrollment is not None and enrollment[0] != registered:
        raise ProjectError("Конфликт даты зачисления для пары студент–поток")
    status = "unchanged"
    if enrollment is None:
        enroll_row(con, student, run, registered)
        status = "created"
    outcome = row.get("outcome")
    if outcome is not None:
        score = integer(required(outcome, "score"), "outcome.score", 0, 100)
        completed = date_text(required(outcome, "date"), "outcome.date")
        result = con.execute(
            "SELECT score, completed_on FROM results WHERE student_id = ? AND run_id = ?",
            (student, run),
        ).fetchone()
        if result is None:
            complete_row(con, student, run, score, completed)
            if status == "unchanged":
                status = "updated"
        elif tuple(result) != (score, completed):
            raise ProjectError("Конфликт результата для пары студент–поток")
    return status


HANDLERS = {
    "instructors": import_instructor,
    "courses": import_course,
    "runs": import_run,
    "prerequisites": import_prerequisite,
    "activity": import_activity,
}


def import_sources(con, csv_path, json_path):
    """Записать корректные записи, отклонить с ошибкой только проблемные строки."""
    students, catalog = read_sources(csv_path, json_path)
    counts = dict.fromkeys(("created", "updated", "unchanged", "rejected"), 0)
    errors = []

    def apply(source, section, number, record, handler):
        con.execute("SAVEPOINT input_record")
        try:
            status = handler(con, record)
        except (ProjectError, sqlite3.IntegrityError) as error:
            con.execute("ROLLBACK TO input_record")
            counts["rejected"] += 1
            errors.append({"source": source, "section": section, "position": number,
                           "message": str(error)})
        else:
            counts[status] += 1
        con.execute("RELEASE input_record")

    with transaction(con):
        for line, record in students:
            apply(csv_path.name, "students", line, record, import_student)
        for section, handler in HANDLERS.items():
            for number, record in enumerate(catalog[section], 1):
                apply(json_path.name, section, number, record, handler)
    return {"records": counts, "errors": errors}
