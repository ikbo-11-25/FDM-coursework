"""Обход графа курсов и вывод над конечным множеством троек."""

from collections import defaultdict, deque

from domain import ProjectError, identifier

COURSE_CLASSES = {
    "foundation": "FoundationCourse",
    "practice": "PracticeCourse",
    "advanced": "AdvancedCourse",
}


def prerequisites(con):
    return [tuple(row) for row in con.execute(
        "SELECT course_id, prerequisite_id FROM course_prerequisites ORDER BY 1, 2"
    )]


def shortest_path(edges, start, target):
    """Кратчайшая цепочка «курс требует курс». Для start == target длина равна нулю."""
    neighbours = defaultdict(set)
    for source, destination in edges:
        neighbours[source].add(destination)
    parents = {start: None}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        if current == target:
            path = []
            while current is not None:
                path.append(current)
                current = parents[current]
            return path[::-1]
        for candidate in sorted(neighbours[current]):
            if candidate not in parents:
                parents[candidate] = current
                queue.append(candidate)
    return None


def infer(facts):
    """Применить наследование типа и транзитивность requires до неподвижной точки."""
    known = set(facts)
    while True:
        parents = defaultdict(set)
        required = defaultdict(set)
        for subject, predicate, obj in known:
            if predicate == "subClassOf":
                parents[subject].add(obj)
            elif predicate == "requires":
                required[subject].add(obj)
        derived = {
            (instance, "type", parent)
            for instance, predicate, subclass in known if predicate == "type"
            for parent in parents[subclass]
        }
        derived.update(
            (course, "requires", prerequisite)
            for course, direct_set in required.items()
            for direct in direct_set
            for prerequisite in required.get(direct, ())
        )
        new = derived - known
        if not new:
            return known
        known.update(new)


def base_facts(con):
    facts = {(subclass, "subClassOf", "Course") for subclass in COURSE_CLASSES.values()}
    for course_id, category in con.execute("SELECT course_id, category FROM courses"):
        facts.add((f"course:{course_id}", "type", COURSE_CLASSES[category]))
    for instructor_id, in con.execute("SELECT instructor_id FROM instructors"):
        facts.add((f"instructor:{instructor_id}", "type", "Instructor"))
    for run_id, course_id, instructor_id in con.execute(
        "SELECT run_id, course_id, instructor_id FROM course_runs"
    ):
        run = f"run:{run_id}"
        facts.update({
            (run, "type", "StudyRun"),
            (f"course:{course_id}", "hasRun", run),
            (run, "ledBy", f"instructor:{instructor_id}"),
        })
    for course_id, prerequisite_id in prerequisites(con):
        facts.add((f"course:{course_id}", "requires", f"course:{prerequisite_id}"))
    return facts


def describe(con, start, target):
    start = identifier(start, "start")
    target = identifier(target, "target")
    codes = {row[0] for row in con.execute("SELECT course_id FROM courses")}
    if not {start, target} <= codes:
        raise ProjectError("Обе вершины должны быть кодами известных курсов")
    base = base_facts(con)
    inferred = infer(base) - base
    return {"from": start, "to": target, "path": shortest_path(prerequisites(con), start, target),
            "base_count": len(base), "new_count": len(inferred),
            "base_facts": sorted(base), "new_facts": sorted(inferred)}
