"""Экспорт фрагмента по одному потоку и проверка ссылок при обратном чтении."""

import json

from db import transaction
from domain import ProjectError, date_text, identifier, integer


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_fragment(con, run_id):
    run_id = identifier(run_id, "run_id")
    with transaction(con, write=False):
        run = con.execute("SELECT * FROM course_runs WHERE run_id = ?", (run_id,)).fetchone()
        if run is None:
            raise ProjectError(f"Неизвестный поток {run_id}")
        course = con.execute("SELECT * FROM courses WHERE course_id = ?", (run["course_id"],)).fetchone()
        instructor = con.execute(
            "SELECT * FROM instructors WHERE instructor_id = ?", (run["instructor_id"],)
        ).fetchone()
        students = [dict(row) for row in con.execute(
            """SELECT s.* FROM students AS s JOIN enrollments AS e ON e.student_id = s.student_id
               WHERE e.run_id = ? ORDER BY s.student_id""", (run_id,),
        )]
        enrollments = []
        for row in con.execute(
            """SELECT e.student_id, e.run_id, e.enrolled_on, x.score, x.completed_on
               FROM enrollments AS e LEFT JOIN results AS x
                   ON x.student_id = e.student_id AND x.run_id = e.run_id
               WHERE e.run_id = ? ORDER BY e.student_id""", (run_id,),
        ):
            entry = dict(row)
            score, completed = entry.pop("score"), entry.pop("completed_on")
            entry["result"] = None if score is None else {
                "student_id": entry["student_id"], "run_id": run_id,
                "score": score, "completed_on": completed,
            }
            enrollments.append(entry)
    return {"format_version": 1, "run": dict(run), "course": dict(course),
            "instructor": dict(instructor), "students": students, "enrollments": enrollments}


def read_fragment(path):
    with path.open(encoding="utf-8") as stream:
        fragment = json.load(stream)
    try:
        if type(fragment["format_version"]) is not int or fragment["format_version"] != 1:
            raise ProjectError("Фрагмент должен иметь версию 1")
        run, course, instructor = fragment["run"], fragment["course"], fragment["instructor"]
        if run["course_id"] != course["course_id"] or run["instructor_id"] != instructor["instructor_id"]:
            raise ProjectError("Нарушены ссылки потока на курс или преподавателя")
        run_id = identifier(run["run_id"], "run_id")
        integer(run["capacity"], "capacity", 1, 200)
        integer(course["hours"], "hours", 1, 600)
        for key in ("opens_on", "starts_on", "ends_on"):
            date_text(run[key], key)
        if not isinstance(fragment["students"], list) or not isinstance(fragment["enrollments"], list):
            raise ProjectError("students и enrollments должны быть массивами")

        students = set()
        for student in fragment["students"]:
            code = identifier(student["student_id"], "student_id")
            if code in students:
                raise ProjectError(f"Повтор ключа студента {code}")
            if student["contact_email"] is not None and not isinstance(student["contact_email"], str):
                raise ProjectError("contact_email: требуется строка или JSON null")
            students.add(code)
        enrolled = set()
        for entry in fragment["enrollments"]:
            code = entry["student_id"]
            if code not in students or code in enrolled or entry["run_id"] != run_id:
                raise ProjectError("Нарушена связь или уникальность ключа записи")
            enrolled.add(code)
            date_text(entry["enrolled_on"], "enrolled_on")
            result = entry["result"]
            if result is not None:
                if result["student_id"] != code or result["run_id"] != run_id:
                    raise ProjectError("Нарушена ссылка результата на запись")
                integer(result["score"], "score", 0, 100)
                date_text(result["completed_on"], "completed_on")
        if students != enrolled:
            raise ProjectError("Список студентов не соответствует записям потока")
    except (KeyError, TypeError) as error:
        raise ProjectError("Фрагмент JSON неполон или имеет неверную структуру") from error
    return fragment
