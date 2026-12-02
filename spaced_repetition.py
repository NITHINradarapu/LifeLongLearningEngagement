"""SuperMemo-2 (SM-2) Spaced Repetition Scheduling Engine.

Schedules review intervals for existing assessment questions based on
verified learner recall quality (q in 0..5), ease factor (EF >= 1.3),
and repetition count.
"""
from datetime import date, datetime, timedelta


SCHEMA = """
CREATE TABLE IF NOT EXISTS review_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    course_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    topic TEXT NOT NULL DEFAULT 'General',
    repetitions INTEGER NOT NULL DEFAULT 0,
    ease_factor REAL NOT NULL DEFAULT 2.5,
    interval_days INTEGER NOT NULL DEFAULT 0,
    last_reviewed_at TEXT,
    next_review_date TEXT NOT NULL,
    last_quality INTEGER,
    UNIQUE(student_id, question_id),
    FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE,
    FOREIGN KEY(question_id) REFERENCES assessment_questions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_review_items_due
    ON review_items(student_id, next_review_date);
CREATE TABLE IF NOT EXISTS review_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    review_item_id INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    quality INTEGER NOT NULL,
    ease_factor REAL NOT NULL,
    interval_days INTEGER NOT NULL,
    reviewed_at TEXT NOT NULL,
    FOREIGN KEY(review_item_id) REFERENCES review_items(id) ON DELETE CASCADE,
    FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_review_logs_student
    ON review_logs(student_id, reviewed_at);
"""


def init_schema(db):
    db.executescript(SCHEMA)


def sm2_schedule(
    repetitions: int,
    ease_factor: float,
    interval_days: int,
    quality: int,
    today: date | None = None,
) -> dict:
    """Compute the next SM-2 review interval, ease factor, repetitions, and due date."""
    q = max(0, min(5, int(quality)))
    ef = max(1.3, float(ease_factor or 2.5))
    reps = max(0, int(repetitions or 0))
    prev_interval = max(0, int(interval_days or 0))
    ref_day = today or date.today()

    if q < 3:
        new_reps = 0
        new_interval = 1
    else:
        if reps == 0:
            new_interval = 1
        elif reps == 1:
            new_interval = 6
        else:
            new_interval = max(1, round(prev_interval * ef))
        new_reps = reps + 1

    new_ef = ef + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
    new_ef = round(max(1.3, new_ef), 2)
    next_date = (ref_day + timedelta(days=new_interval)).isoformat()

    return {
        "repetitions": new_reps,
        "ease_factor": new_ef,
        "interval_days": new_interval,
        "next_review_date": next_date,
    }


def enqueue_from_assessment(db, student_id: int, course_id: int, graded_items: list[tuple[int, str, bool]], today: date | None = None):
    """Enroll answered assessment questions into SM-2 review queue without duplicating questions.

    Missed questions (is_correct=False) are scheduled as due today (interval=0, reps=0);
    correct answers start at repetition=1, interval=1 day so learners see upcoming dates too.
    """
    ref_day = today or date.today()
    for question_id, topic, is_correct in graded_items:
        existing = db.execute(
            "SELECT id, repetitions, ease_factor, interval_days FROM review_items WHERE student_id=? AND question_id=?",
            (student_id, question_id),
        ).fetchone()
        if existing is None:
            if is_correct:
                next_due = (ref_day + timedelta(days=1)).isoformat()
                db.execute(
                    """INSERT INTO review_items(student_id,course_id,question_id,topic,repetitions,ease_factor,interval_days,next_review_date,last_quality)
                       VALUES(?,?,?,?,1,2.5,1,?,4)""",
                    (student_id, course_id, question_id, topic or "General", next_due),
                )
            else:
                db.execute(
                    """INSERT INTO review_items(student_id,course_id,question_id,topic,repetitions,ease_factor,interval_days,next_review_date,last_quality)
                       VALUES(?,?,?,?,0,2.5,0,?,1)""",
                    (student_id, course_id, question_id, topic or "General", ref_day.isoformat()),
                )
        elif not is_correct:
            # Missed again on a re-assessment: reset repetitions and schedule for immediate review today
            db.execute(
                """UPDATE review_items SET repetitions=0, interval_days=0, next_review_date=?, last_quality=1
                   WHERE id=?""",
                (ref_day.isoformat(), existing["id"]),
            )


def get_due_reviews(db, student_id: int, today: date | None = None, limit: int = 25) -> list[dict]:
    ref_day = (today or date.today()).isoformat()
    rows = db.execute(
        """SELECT ri.*, aq.question, aq.option_a, aq.option_b, aq.option_c, aq.option_d,
                  aq.correct_answer, aq.explanation, aq.difficulty, c.title AS course_title
           FROM review_items ri
           JOIN assessment_questions aq ON aq.id = ri.question_id
           JOIN courses c ON c.id = ri.course_id
           WHERE ri.student_id=? AND ri.next_review_date<=?
           ORDER BY ri.next_review_date ASC, ri.ease_factor ASC, ri.id ASC
           LIMIT ?""",
        (student_id, ref_day, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def get_upcoming_reviews(db, student_id: int, today: date | None = None, limit: int = 15) -> list[dict]:
    ref_day = (today or date.today()).isoformat()
    rows = db.execute(
        """SELECT ri.id, ri.topic, ri.repetitions, ri.ease_factor, ri.interval_days,
                  ri.next_review_date, ri.last_reviewed_at, c.title AS course_title, aq.question
           FROM review_items ri
           JOIN assessment_questions aq ON aq.id = ri.question_id
           JOIN courses c ON c.id = ri.course_id
           WHERE ri.student_id=? AND ri.next_review_date>?
           ORDER BY ri.next_review_date ASC
           LIMIT ?""",
        (student_id, ref_day, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def get_review_summary(db, student_id: int, today: date | None = None) -> dict:
    ref_day = (today or date.today()).isoformat()
    due_count = db.execute(
        "SELECT COUNT(*) n FROM review_items WHERE student_id=? AND next_review_date<=?",
        (student_id, ref_day),
    ).fetchone()["n"]
    total_items = db.execute(
        "SELECT COUNT(*) n FROM review_items WHERE student_id=?",
        (student_id,),
    ).fetchone()["n"]
    due_topics = [
        r["topic"]
        for r in db.execute(
            "SELECT DISTINCT topic FROM review_items WHERE student_id=? AND next_review_date<=? LIMIT 5",
            (student_id, ref_day),
        ).fetchall()
    ]
    next_row = db.execute(
        "SELECT MIN(next_review_date) d FROM review_items WHERE student_id=? AND next_review_date>?",
        (student_id, ref_day),
    ).fetchone()
    completed_reviews = db.execute(
        "SELECT COUNT(*) n FROM review_logs WHERE student_id=?",
        (student_id,),
    ).fetchone()["n"]
    return {
        "due_count": int(due_count),
        "total_items": int(total_items),
        "due_topics": due_topics,
        "next_review_date": next_row["d"] if next_row else None,
        "completed_reviews": int(completed_reviews),
    }


def record_review(db, student_id: int, item_id: int, quality: int, now: datetime | None = None) -> dict | None:
    now_dt = now or datetime.now()
    item = db.execute(
        """SELECT ri.*, aq.correct_answer, aq.explanation
           FROM review_items ri
           JOIN assessment_questions aq ON aq.id = ri.question_id
           WHERE ri.id=? AND ri.student_id=?""",
        (item_id, student_id),
    ).fetchone()
    if not item:
        return None
    sched = sm2_schedule(
        repetitions=item["repetitions"],
        ease_factor=item["ease_factor"],
        interval_days=item["interval_days"],
        quality=quality,
        today=now_dt.date(),
    )
    now_iso = now_dt.isoformat()
    db.execute(
        """UPDATE review_items
           SET repetitions=?, ease_factor=?, interval_days=?, last_reviewed_at=?, next_review_date=?, last_quality=?
           WHERE id=? AND student_id=?""",
        (
            sched["repetitions"],
            sched["ease_factor"],
            sched["interval_days"],
            now_iso,
            sched["next_review_date"],
            max(0, min(5, int(quality))),
            item_id,
            student_id,
        ),
    )
    db.execute(
        """INSERT INTO review_logs(review_item_id, student_id, quality, ease_factor, interval_days, reviewed_at)
           VALUES(?,?,?,?,?,?)""",
        (item_id, student_id, max(0, min(5, int(quality))), sched["ease_factor"], sched["interval_days"], now_iso),
    )
    return {
        "id": item_id,
        "topic": item["topic"],
        "correct_answer": item["correct_answer"],
        "explanation": item["explanation"],
        **sched,
    }
