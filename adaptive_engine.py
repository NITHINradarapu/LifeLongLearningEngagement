"""Explainable adaptive learning engine.

Uses multi-attempt performance smoothing, whole-word topic/career matching,
and transparent rules (no black-box ML or fabricated Q-Learning).
"""
import re
from datetime import datetime

SHORT_TECH_TERMS = {"ai", "ml", "dl", "js", "ts", "go", "ui", "ux", "qa", "bi", "db", "c#"}
STOP_WORDS = {
    "the", "and", "for", "with", "into", "from", "that", "this", "your",
    "want", "become", "role", "job", "work", "career", "learn", "learning",
}


def extract_meaningful_terms(text: str) -> list[str]:
    """Extract normalized tokens, filtering short non-technical words to prevent false matches."""
    if not text:
        return []
    raw_tokens = re.findall(r"[a-z0-9#\+]+", str(text).lower())
    terms = []
    seen = set()
    for tok in raw_tokens:
        if tok in STOP_WORDS:
            continue
        if len(tok) >= 3 or tok in SHORT_TECH_TERMS:
            if tok not in seen:
                seen.add(tok)
                terms.append(tok)
    return terms


def contains_whole_term(haystack: str, term: str) -> bool:
    """Match a term on word boundaries so 'go' does not match 'good' or 'ai' match 'email'."""
    if not haystack or not term:
        return False
    pattern = rf"(?<![a-z0-9]){re.escape(term.lower())}(?![a-z0-9])"
    return re.search(pattern, haystack.lower()) is not None


def analyze_learner_performance(db, student_id: int) -> dict:
    """Aggregate multi-attempt assessment, topic, checkpoint, and enrollment history."""
    student = db.execute("SELECT * FROM users WHERE id=?", (student_id,)).fetchone()
    if not student:
        return {
            "strong_topics": [],
            "developing_topics": [],
            "weak_topics": [],
            "repeated_mistakes": [],
            "recent_avg": None,
            "attempt_count": 0,
            "trend": "insufficient_data",
            "recommended_actions": [],
        }

    attempts = db.execute(
        """SELECT aa.score, aa.completed_at, a.course_id, c.title AS course_title
           FROM assessment_attempts aa
           JOIN assessments a ON a.id = aa.assessment_id
           JOIN courses c ON c.id = a.course_id
           WHERE aa.student_id=?
           ORDER BY aa.completed_at DESC, aa.id DESC LIMIT 10""",
        (student_id,),
    ).fetchall()

    scores = [float(a["score"]) for a in attempts]
    recent_avg = round(sum(scores[:5]) / len(scores[:5]), 1) if scores else None
    trend = "insufficient_data"
    if len(scores) >= 3:
        recent_slice = sum(scores[:2]) / 2
        prior_slice = sum(scores[2:5]) / len(scores[2:5])
        if recent_slice >= prior_slice + 8:
            trend = "improving"
        elif recent_slice <= prior_slice - 8:
            trend = "declining"
        else:
            trend = "steady"

    topics = db.execute(
        """SELECT t.course_id, c.title AS course_title, t.topic, t.attempts, t.correct_answers, t.accuracy, t.strength_level
           FROM learner_topic_performance t
           JOIN courses c ON c.id = t.course_id
           WHERE t.student_id=?
           ORDER BY t.accuracy ASC, t.attempts DESC""",
        (student_id,),
    ).fetchall()

    strong_topics = []
    developing_topics = []
    weak_topics = []
    repeated_mistakes = []

    for row in topics:
        t = dict(row)
        acc = float(t["accuracy"] or 0)
        misses = int(t["attempts"] or 0) - int(t["correct_answers"] or 0)
        if acc >= 80:
            strong_topics.append(t)
        elif acc >= 60:
            developing_topics.append(t)
        else:
            weak_topics.append(t)
        if misses >= 2 and acc < 70:
            repeated_mistakes.append(t)

    active_enrollments = db.execute(
        """SELECT e.course_id, e.progress, e.completed, c.title
           FROM enrollments e JOIN courses c ON c.id = e.course_id
           WHERE e.student_id=? AND e.completed=0
           ORDER BY e.progress DESC, e.enrolled_at DESC""",
        (student_id,),
    ).fetchall()

    failing_checkpoints = db.execute(
        """SELECT cp.course_id, c.title AS course_title, COUNT(*) AS failing_count
           FROM checkpoint_attempts ca
           JOIN checkpoints cp ON cp.id = ca.checkpoint_id
           JOIN courses c ON c.id = cp.course_id
           WHERE ca.student_id=? AND ca.correct=0
           GROUP BY cp.course_id, c.title""",
        (student_id,),
    ).fetchall()

    actions = []
    if weak_topics:
        top_weak = weak_topics[0]
        actions.append({
            "type": "revise_topic",
            "title": f"Revise {top_weak['topic']}",
            "description": f"Your accuracy in {top_weak['topic']} ({top_weak['course_title']}) is {top_weak['accuracy']:.0f}%. Review lesson notes or ask the AI Tutor before retesting.",
            "course_id": top_weak["course_id"],
            "action_label": "Open course",
            "endpoint": "learn_course",
        })
    if failing_checkpoints:
        fc = failing_checkpoints[0]
        actions.append({
            "type": "retry_checkpoint",
            "title": f"Complete pending checkpoint in {fc['course_title']}",
            "description": f"You have {fc['failing_count']} unpassed video checkpoint(s). Rewatch the segment and retry without penalty.",
            "course_id": fc["course_id"],
            "action_label": "Resume lesson",
            "endpoint": "learn_course",
        })
    if active_enrollments:
        top_course = active_enrollments[0]
        if top_course["progress"] >= 50:
            actions.append({
                "type": "finish_course",
                "title": f"Finish {top_course['title']}",
                "description": f"You are {top_course['progress']:.0f}% through this course. Complete remaining checkpoints to earn +50 XP.",
                "course_id": top_course["course_id"],
                "action_label": "Continue",
                "endpoint": "learn_course",
            })
        elif not weak_topics:
            actions.append({
                "type": "practice_quiz",
                "title": f"Take an adaptive quiz in {top_course['title']}",
                "description": "Diagnose your topic strengths and calibrate your skill progression.",
                "course_id": top_course["course_id"],
                "action_label": "Take quiz",
                "endpoint": "student_assessments",
            })
    if not active_enrollments and not weak_topics:
        actions.append({
            "type": "explore",
            "title": "Enroll in a recommended course",
            "description": "Start a course aligned with your career goal and current skill level.",
            "course_id": None,
            "action_label": "Browse catalog",
            "endpoint": "course_catalog",
        })

    return {
        "strong_topics": strong_topics,
        "developing_topics": developing_topics,
        "weak_topics": weak_topics,
        "repeated_mistakes": repeated_mistakes,
        "recent_avg": recent_avg,
        "attempt_count": len(scores),
        "trend": trend,
        "recommended_actions": actions[:4],
    }


def resolve_adaptive_difficulty(db, student_id: int | None, course_id: int, requested: str = "adaptive") -> tuple[str, str]:
    """Resolve an explainable target difficulty ('beginner'|'intermediate'|'advanced') and rationale."""
    req = str(requested or "adaptive").strip().lower()
    if req in ("beginner", "intermediate", "advanced"):
        return req, f"explicitly requested {req} difficulty"
    if not student_id:
        course = db.execute("SELECT level FROM courses WHERE id=?", (course_id,)).fetchone()
        lvl = (course["level"] if course and course["level"] in ("beginner", "intermediate", "advanced") else "beginner")
        return lvl, f"course-level default ({lvl})"

    student = db.execute("SELECT skill_level FROM users WHERE id=?", (student_id,)).fetchone()
    skill = (student["skill_level"] if student else "beginner") or "beginner"

    course_attempts = db.execute(
        """SELECT aa.score FROM assessment_attempts aa
           JOIN assessments a ON a.id = aa.assessment_id
           WHERE aa.student_id=? AND a.course_id=?
           ORDER BY aa.completed_at DESC, aa.id DESC LIMIT 5""",
        (student_id, course_id),
    ).fetchall()
    all_attempts = db.execute(
        "SELECT score FROM assessment_attempts WHERE student_id=? ORDER BY completed_at DESC, id DESC LIMIT 5",
        (student_id,),
    ).fetchall()

    scores = [float(r["score"]) for r in (course_attempts or all_attempts)]
    failing_cp = db.execute(
        """SELECT COUNT(*) n FROM checkpoint_attempts ca
           JOIN checkpoints cp ON cp.id = ca.checkpoint_id
           WHERE ca.student_id=? AND cp.course_id=? AND ca.correct=0""",
        (student_id, course_id),
    ).fetchone()["n"]

    if not scores:
        if failing_cp >= 2:
            return "beginner", "checkpoint struggles detected; starting with foundational questions"
        return (skill if skill in ("beginner", "intermediate", "advanced") else "beginner"), f"based on learner skill level ({skill})"

    # Weight recent attempts smoothly so one outlier doesn't swing difficulty wildly.
    avg_score = sum(scores) / len(scores)
    if failing_cp >= 2 and avg_score < 70:
        return "beginner", f"recent average {avg_score:.0f}% with {failing_cp} unpassed checkpoints"
    if avg_score >= 82 and (len(scores) >= 2 or skill == "advanced"):
        return "advanced", f"sustained high average ({avg_score:.0f}% across {len(scores)} attempt(s))"
    if avg_score >= 55 or (skill in ("intermediate", "advanced") and len(scores) == 1 and avg_score >= 45):
        return "intermediate", f"smoothed average ({avg_score:.0f}%) supports intermediate challenge"
    return "beginner", f"smoothed average ({avg_score:.0f}%) prioritizes foundational reinforcement"


def build_recommendations(db, student_id: int, limit: int = 6) -> list[dict]:
    """Explainable multi-factor course recommender using whole-word topic & career matching."""
    student = db.execute("SELECT * FROM users WHERE id=?", (student_id,)).fetchone()
    if not student:
        return []

    enrolled_rows = db.execute("SELECT course_id, completed FROM enrollments WHERE student_id=?", (student_id,)).fetchall()
    enrolled = {r["course_id"] for r in enrolled_rows}
    completed_ids = {r["course_id"] for r in enrolled_rows if r["completed"]}

    perf = analyze_learner_performance(db, student_id)
    weak_topics = perf["weak_topics"] + perf["developing_topics"][:2]
    career_terms = extract_meaningful_terms(student["career_goal"] or "")
    level = (student["skill_level"] or "beginner").lower()
    recent_avg = perf["recent_avg"]

    courses = db.execute("SELECT * FROM courses WHERE published=1 ORDER BY id DESC").fetchall()
    course_cols = set(courses[0].keys()) if courses else set()

    ranked = []
    for c in courses:
        if c["id"] in enrolled:
            continue

        # Respect explicit prerequisite if present on schema
        prereq_id = c["prerequisite_course_id"] if "prerequisite_course_id" in course_cols else None
        if prereq_id and prereq_id not in completed_ids:
            continue

        score = 0.0
        reasons = []
        clevel = (c["level"] or "beginner").lower()
        text = " ".join([
            c["title"] or "",
            c["description"] or "",
            c["category"] or "",
            c["career_target"] or "",
            (c["skills_covered"] or "") if "skills_covered" in course_cols else "",
        ])

        if clevel == level:
            score += 45
            reasons.append(f"matches your {level} level")
        elif (level == "beginner" and clevel == "intermediate") or (level == "intermediate" and clevel == "advanced"):
            # Give stronger readiness boost if learner is scoring well
            bonus = 30 if (recent_avg is not None and recent_avg >= 75) else 20
            score += bonus
            reasons.append(f"natural next step toward {clevel} mastery")

        matched_career = [term for term in career_terms if contains_whole_term(text, term)]
        if matched_career:
            score += 35
            reasons.append(f"aligned with your career goal ({student['career_goal']})")

        matched_weak = None
        for wt in weak_topics:
            topic_terms = extract_meaningful_terms(wt["topic"])
            if any(contains_whole_term(text, tt) for tt in topic_terms) or contains_whole_term(text, wt["topic"]):
                matched_weak = wt
                break
        if matched_weak:
            score += 35
            reasons.append(
                f"recommended because your {matched_weak['course_title']} results show {matched_weak['topic']} needs practice ({matched_weak['accuracy']:.0f}%)"
            )

        if c["category"] and any(contains_whole_term(text, k) for k in ("project", "practice", "hands-on")):
            score += 4
        score += min(int(c["id"]), 20) * 0.1

        reason_text = "; ".join(reasons[:2]) or "a useful next step in your learning journey"
        ranked.append((score, c, reason_text))

    ranked.sort(key=lambda x: x[0], reverse=True)
    selected = ranked[:limit]

    now = datetime.now().isoformat()
    for priority, (_, c, reason) in enumerate(selected, 1):
        db.execute(
            """INSERT INTO learning_path_items(student_id,course_id,reason,priority,status,created_at)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(student_id,course_id) DO UPDATE SET
               reason=excluded.reason, priority=excluded.priority, status='recommended',
               created_at=excluded.created_at""",
            (student_id, c["id"], reason, priority, "recommended", now),
        )
    db.commit()
    return [
        dict(c, recommendation_reason=reason, recommendation_priority=i, already_enrolled=False)
        for i, (_, c, reason) in enumerate(selected, 1)
    ]
