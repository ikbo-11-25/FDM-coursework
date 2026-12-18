-- Операционная схема. Приложение включает foreign_keys для каждого соединения.
CREATE TABLE students (
    student_id TEXT PRIMARY KEY CHECK (length(student_id) BETWEEN 2 AND 24),
    display_name TEXT NOT NULL CHECK (length(trim(display_name)) BETWEEN 1 AND 100),
    cohort TEXT NOT NULL CHECK (length(trim(cohort)) BETWEEN 2 AND 24),
    contact_email TEXT CHECK (contact_email IS NULL OR
        (length(contact_email) <= 254 AND contact_email LIKE '%_@_%._%'))
) STRICT;

CREATE TABLE instructors (
    instructor_id TEXT PRIMARY KEY CHECK (length(instructor_id) BETWEEN 2 AND 24),
    display_name TEXT NOT NULL CHECK (length(trim(display_name)) BETWEEN 1 AND 100)
) STRICT;

CREATE TABLE courses (
    course_id TEXT PRIMARY KEY CHECK (length(course_id) BETWEEN 2 AND 24),
    title TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 100),
    hours INTEGER NOT NULL CHECK (hours BETWEEN 1 AND 600),
    category TEXT NOT NULL CHECK (category IN ('foundation', 'practice', 'advanced'))
) STRICT;

CREATE TABLE course_runs (
    run_id TEXT PRIMARY KEY CHECK (length(run_id) BETWEEN 2 AND 24),
    course_id TEXT NOT NULL REFERENCES courses(course_id),
    instructor_id TEXT NOT NULL REFERENCES instructors(instructor_id),
    term TEXT NOT NULL CHECK (length(trim(term)) BETWEEN 2 AND 24),
    opens_on TEXT NOT NULL CHECK (date(opens_on, '+0 days') IS NOT NULL
        AND date(opens_on, '+0 days') = opens_on),
    starts_on TEXT NOT NULL CHECK (date(starts_on, '+0 days') IS NOT NULL
        AND date(starts_on, '+0 days') = starts_on),
    ends_on TEXT NOT NULL CHECK (date(ends_on, '+0 days') IS NOT NULL
        AND date(ends_on, '+0 days') = ends_on),
    capacity INTEGER NOT NULL CHECK (capacity BETWEEN 1 AND 200),
    UNIQUE (course_id, starts_on),
    CHECK (opens_on < starts_on AND starts_on <= ends_on)
) STRICT;

CREATE TABLE course_prerequisites (
    course_id TEXT NOT NULL REFERENCES courses(course_id),
    prerequisite_id TEXT NOT NULL REFERENCES courses(course_id),
    PRIMARY KEY (course_id, prerequisite_id),
    CHECK (course_id <> prerequisite_id)
) STRICT;

CREATE TABLE enrollments (
    student_id TEXT NOT NULL REFERENCES students(student_id),
    run_id TEXT NOT NULL REFERENCES course_runs(run_id),
    enrolled_on TEXT NOT NULL CHECK (date(enrolled_on, '+0 days') IS NOT NULL
        AND date(enrolled_on, '+0 days') = enrolled_on),
    PRIMARY KEY (student_id, run_id)
) STRICT;

CREATE TABLE results (
    student_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
    completed_on TEXT NOT NULL CHECK (date(completed_on, '+0 days') IS NOT NULL
        AND date(completed_on, '+0 days') = completed_on),
    PRIMARY KEY (student_id, run_id),
    FOREIGN KEY (student_id, run_id) REFERENCES enrollments(student_id, run_id)
) STRICT;

CREATE TABLE enrollment_events (
    event_id INTEGER PRIMARY KEY,
    student_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('enrolled', 'completed')),
    occurred_on TEXT NOT NULL CHECK (date(occurred_on, '+0 days') IS NOT NULL
        AND date(occurred_on, '+0 days') = occurred_on),
    UNIQUE (student_id, run_id, kind),
    FOREIGN KEY (student_id, run_id) REFERENCES enrollments(student_id, run_id)
) STRICT;

CREATE INDEX idx_enrollments_run ON enrollments(run_id, student_id);
CREATE INDEX idx_course_runs_term ON course_runs(term, run_id);
