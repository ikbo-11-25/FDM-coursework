"""Локальная система записи на учебные курсы."""

import argparse
import csv
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from benchmark import benchmark
from db import QUERY_DEFAULTS, complete, connect, enroll, initialize, query
from domain import ProjectError, category, date_text, identifier, integer
from export_data import read_fragment, run_fragment, write_json
from graph_model import describe
from import_data import import_sources
from seed import DATA_DIR

TABLES = ("students", "instructors", "courses", "course_runs", "course_prerequisites",
          "enrollments", "results", "enrollment_events")
FAILURE_POINTS = ("after_first", "after_event")


def query_parameters(query_id, inputs):
    allowed = QUERY_DEFAULTS[query_id].keys() - {"pass_score"}
    parameters = {}
    for item in inputs:
        name, separator, value = item.partition("=")
        if not separator or name not in allowed or name in parameters:
            raise ProjectError("Укажите параметр один раз в виде имя=значение. "
                               "Допустимы: " + ", ".join(sorted(allowed)))
        if name == "category":
            parameters[name] = category(value)
        elif name == "min_hours":
            try:
                hours = int(value)
            except ValueError as error:
                raise ProjectError("min_hours: требуется целое число") from error
            parameters[name] = integer(hours, name, 1, 600)
        elif name == "as_of":
            parameters[name] = date_text(value, name)
        else:
            parameters[name] = identifier(value, name)
    return parameters


def emit(value, output=None):
    if output is not None:
        write_json(output, value)
        print(f"JSON записан в {output}")
    else:
        print(json.dumps(value, ensure_ascii=False, indent=2))


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db", type=Path, default=Path("courses.sqlite3"), help="Путь к базе SQLite")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Создать новую базу из SQL-схемы")
    load = commands.add_parser("import-data", help="Загрузить CSV и JSON")
    load.add_argument("--students", type=Path, default=DATA_DIR / "students.csv")
    load.add_argument("--catalog", type=Path, default=DATA_DIR / "catalog.json")
    load.add_argument("--log", type=Path, default=Path("import-log.json"))
    sql = commands.add_parser("query", help="Выполнить выборку Q01–Q10")
    sql.add_argument("query_id", choices=tuple(QUERY_DEFAULTS))
    sql.add_argument("--param", action="append", default=[], metavar="ИМЯ=ЗНАЧЕНИЕ")
    sql.add_argument("--output", type=Path)
    for name, help_text in (("enroll", "Зачислить студента (Q11)"),
                            ("complete", "Установить результат по записи (Q12)")):
        action = commands.add_parser(name, help=help_text)
        action.add_argument("student_id")
        action.add_argument("run_id")
        if name == "complete":
            action.add_argument("score", type=int)
        action.add_argument("--date", required=True, metavar="YYYY-MM-DD")
        action.add_argument("--fail-at", choices=FAILURE_POINTS)
    export = commands.add_parser("export", help="Экспортировать поток и связанные записи в JSON")
    export.add_argument("run_id")
    export.add_argument("--output", type=Path, required=True)
    read = commands.add_parser("read-export", help="Проверить JSON и ссылки внутри фрагмента")
    read.add_argument("input", type=Path)
    graph = commands.add_parser("graph", help="Найти цепочку и применить два правила вывода")
    graph.add_argument("start")
    graph.add_argument("target")
    graph.add_argument("--output", type=Path)
    timer = commands.add_parser("benchmark", help="Сравнить Q02 на отдельной базе в памяти")
    timer.add_argument("--rows", type=int, default=50_000)
    timer.add_argument("--output", type=Path)
    commands.add_parser("stats", help="Посчитать строки и проверить ссылки")
    return cli


def database_command(con, args):
    match args.command:
        case "init":
            initialize(con)
            print(f"База создана: {args.db}")
        case "import-data":
            result = import_sources(con, args.students, args.catalog)
            write_json(args.log, result)
            emit(result["records"])
            print(f"Журнал импорта: {args.log}")
        case "query":
            emit(query(con, args.query_id, **query_parameters(args.query_id, args.param)), args.output)
        case "enroll":
            enroll(con, args.student_id, args.run_id, args.date, fail_at=args.fail_at)
            print(f"Q11: {args.student_id} зачислен в {args.run_id}")
        case "complete":
            complete(con, args.student_id, args.run_id, args.score, args.date, fail_at=args.fail_at)
            print(f"Q12: сохранён результат {args.score} и событие")
        case "export":
            emit(run_fragment(con, args.run_id), args.output)
        case "graph":
            emit(describe(con, args.start, args.target), args.output)
        case "stats":
            values = {name: con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in TABLES}
            emit({"rows": values, "total": sum(values.values()),
                  "foreign_key_errors": [tuple(row) for row in con.execute("PRAGMA foreign_key_check")]})


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "benchmark":
            emit(benchmark(args.rows), args.output)
            return 0
        if args.command == "read-export":
            fragment = read_fragment(args.input)
            emit({"run_id": fragment["run"]["run_id"], "students": len(fragment["students"]),
                  "enrollments": len(fragment["enrollments"]), "references": "ok"})
            return 0
        if args.command == "init" and args.db.exists():
            raise ProjectError(f"Файл {args.db} уже существует. Укажите новый путь через --db.")
        if args.command != "init" and not args.db.is_file():
            raise ProjectError(f"База {args.db} не найдена. Сначала выполните init.")
        with closing(connect(args.db)) as con:
            database_command(con, args)
    except (OSError, ValueError, sqlite3.Error, RuntimeError, csv.Error) as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
