-- Частичный индекс для Q02. Создаётся при init и после замера исходного плана.
CREATE INDEX idx_students_cohort_missing_email
ON students (cohort, student_id)
WHERE contact_email IS NULL;
