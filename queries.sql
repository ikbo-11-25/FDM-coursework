-- Q01 Фильтрация каталога по категории и минимальному объёму часов
SELECT course_id, title, hours
FROM courses
WHERE category = :category AND hours >= :min_hours
ORDER BY course_id;

-- Q02 Фильтрация студентов группы без адреса электронной почты
SELECT student_id, display_name, cohort, contact_email
FROM students
WHERE cohort = :cohort AND contact_email IS NULL
ORDER BY student_id;

-- Q03 Соединение потоков с каталогом курсов и преподавателями
SELECT r.run_id, c.course_id, c.title, i.display_name AS instructor, r.starts_on, r.capacity
FROM course_runs AS r
JOIN courses AS c ON c.course_id = r.course_id
JOIN instructors AS i ON i.instructor_id = r.instructor_id
WHERE r.term = :term
ORDER BY r.starts_on, r.run_id;

-- Q04 Соединение для истории записей и результатов студента
SELECT s.student_id, r.run_id, c.title, e.enrolled_on, x.score, x.completed_on
FROM enrollments AS e
JOIN students AS s ON s.student_id = e.student_id
JOIN course_runs AS r ON r.run_id = e.run_id
JOIN courses AS c ON c.course_id = r.course_id
LEFT JOIN results AS x ON x.student_id = e.student_id AND x.run_id = e.run_id
WHERE e.student_id = :student_id
ORDER BY e.enrolled_on, r.run_id;

-- Q05 Левое соединение списков потоков, записей и результатов
SELECT r.run_id, e.student_id, x.score
FROM course_runs AS r
LEFT JOIN enrollments AS e ON e.run_id = r.run_id
LEFT JOIN results AS x ON x.student_id = e.student_id AND x.run_id = e.run_id
WHERE r.term = :term
ORDER BY r.run_id, e.student_id;

-- Q06 Группировка для подсчёта занятых и свободных мест по потокам
SELECT r.run_id, r.capacity, COUNT(e.student_id) AS occupied,
       r.capacity - COUNT(e.student_id) AS free_places
FROM course_runs AS r
LEFT JOIN enrollments AS e ON e.run_id = r.run_id
WHERE r.term = :term
GROUP BY r.run_id, r.capacity
ORDER BY r.run_id;

-- Q07 Группировка для доли успешных результатов из всех выставленных оценок
SELECT c.course_id, COUNT(*) AS assessed,
       SUM(CASE WHEN x.score >= :pass_score THEN 1 ELSE 0 END) AS passed,
       ROUND(100.0 * SUM(CASE WHEN x.score >= :pass_score THEN 1 ELSE 0 END)
             / COUNT(*), 1) AS pass_percent
FROM results AS x
JOIN course_runs AS r ON r.run_id = x.run_id
JOIN courses AS c ON c.course_id = r.course_id
WHERE r.term = :term
GROUP BY c.course_id
ORDER BY c.course_id;

-- Q08 Группировка нагрузки преподавателей по числу потоков и мест
SELECT i.instructor_id, i.display_name, COUNT(r.run_id) AS run_count,
       COALESCE(SUM(r.capacity), 0) AS seat_count
FROM instructors AS i
LEFT JOIN course_runs AS r ON r.instructor_id = i.instructor_id AND r.term = :term
GROUP BY i.instructor_id, i.display_name
ORDER BY i.instructor_id;

-- Q09 NOT EXISTS для каждого обязательного прямого или косвенного пререквизита
WITH RECURSIVE target AS (
    SELECT run_id, course_id FROM course_runs
    WHERE run_id = :run_id AND opens_on <= :as_of AND :as_of < starts_on
), required(course_id) AS (
    SELECT p.prerequisite_id
    FROM course_prerequisites AS p
    JOIN target AS t ON t.course_id = p.course_id
    UNION
    SELECT p.prerequisite_id
    FROM course_prerequisites AS p
    JOIN required AS r ON p.course_id = r.course_id
)
SELECT s.student_id, s.display_name
FROM students AS s CROSS JOIN target AS t
WHERE (:student_id IS NULL OR s.student_id = :student_id)
  AND NOT EXISTS (
      SELECT 1 FROM enrollments AS e
      WHERE e.student_id = s.student_id AND e.run_id = t.run_id
  )
  AND NOT EXISTS (
      SELECT 1 FROM required AS p
      WHERE NOT EXISTS (
          SELECT 1 FROM results AS x
          JOIN course_runs AS previous_run ON previous_run.run_id = x.run_id
          WHERE x.student_id = s.student_id AND previous_run.course_id = p.course_id
            AND x.score >= :pass_score AND x.completed_on <= :as_of
      )
  )
ORDER BY s.student_id;

-- Q10 NOT EXISTS для курсов, у которых нет потока в семестре
SELECT c.course_id, c.title
FROM courses AS c
WHERE NOT EXISTS (
    SELECT 1 FROM course_runs AS r WHERE r.course_id = c.course_id AND r.term = :term
)
ORDER BY c.course_id;

-- Q11 Изменение: зачисление совместно с событием, одна транзакция
INSERT INTO enrollments (student_id, run_id, enrolled_on)
VALUES (:student_id, :run_id, :on_date);
INSERT INTO enrollment_events (student_id, run_id, kind, occurred_on)
VALUES (:student_id, :run_id, 'enrolled', :on_date);

-- Q12 Изменение: выставление результата совместно с событием, одна транзакция
INSERT INTO results (student_id, run_id, score, completed_on)
VALUES (:student_id, :run_id, :score, :on_date);
INSERT INTO enrollment_events (student_id, run_id, kind, occurred_on)
VALUES (:student_id, :run_id, 'completed', :on_date);
