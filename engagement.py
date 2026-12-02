"""Engagement risk engine: detect learners who are drifting away and nudge them back.

The risk score (0-100) is a transparent, rule-based sum of five signals that the
platform already records. Every point added comes with a human-readable reason,
so an instructor can see *why* a learner was flagged (explainable by design):

    Signal                 Max   Source tables
    ---------------------  ----  ----------------------------------------------
    Inactivity              35   users.last_active, attempts, attendance
    Low weekly activity     15   distinct active days in the last 7 days
    Assessment performance  25   assessment_attempts (recent average + decline)
    Checkpoint struggle     10   checkpoint_attempts still failing (14 days)
    Stalled progress        15   enrollments that are old but barely started

    Level: high >= 60, medium >= 30, otherwise low.

Nudges are short, personalised in-app notifications chosen from the learner's
biggest risk factor. A nudge counts as *effective* when the learner performs a
learning action within NUDGE_RETURN_HOURS of receiving it; the return rate is
the platform's measurable outcome for the research study.

All functions take an open sqlite3 connection (row_factory=sqlite3.Row) and an
optional `now`, which keeps them independent of Flask and easy to unit-test.
"""
import json
from datetime import datetime, date, timedelta

HIGH_RISK = 60
MEDIUM_RISK = 30
NUDGE_RETURN_HOURS = 48
NUDGE_COOLDOWN_DAYS = 3
TARGET_ACTIVE_DAYS_PER_WEEK = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS risk_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    snapshot_date TEXT NOT NULL,
    score INTEGER NOT NULL,
    level TEXT NOT NULL,
    reasons TEXT NOT NULL DEFAULT '[]',
    computed_at TEXT NOT NULL,
    UNIQUE(student_id, snapshot_date),
    FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS nudges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    trigger_reason TEXT NOT NULL,
    risk_score INTEGER NOT NULL,
    risk_level TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT 'in_app',
    sent_by INTEGER,
    sent_at TEXT NOT NULL,
    returned_at TEXT,
    FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY(sent_by) REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_nudges_student ON nudges(student_id, sent_at);
"""


def init_schema(db):
    db.executescript(SCHEMA)


def _to_date(value):
    """Parse an ISO date or datetime string into a date (None if empty/invalid)."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)).date()
    except ValueError:
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None


def level_for(score):
    if score >= HIGH_RISK:
        return "high"
    if score >= MEDIUM_RISK:
        return "medium"
    return "low"


def _activity_dates(db, student_id, since):
    """Distinct dates (>= since) on which the learner did a real learning action."""
    if hasattr(since, "date"):
        s = since.date().isoformat()
    elif isinstance(since, date):
        s = since.isoformat()
    else:
        d = _to_date(since)
        s = d.isoformat() if d else str(since)[:10]

    tables = {
        r[0]
        for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    unions = [
        "SELECT date(attempted_at) d FROM checkpoint_attempts WHERE student_id=? AND date(attempted_at)>=?",
        "SELECT date(completed_at) FROM assessment_attempts WHERE student_id=? AND date(completed_at)>=?",
        "SELECT attendance_date FROM attendance WHERE student_id=? AND attendance_date>=?",
        "SELECT goal_date FROM daily_learning_goals WHERE student_id=? AND goal_date>=? AND (completed_seconds>0 OR completed_checkpoints>0)",
        "SELECT date(enrolled_at) FROM enrollments WHERE student_id=? AND date(enrolled_at)>=?",
    ]
    if "review_logs" in tables:
        unions.append("SELECT date(reviewed_at) FROM review_logs WHERE student_id=? AND date(reviewed_at)>=?")
    if "tutor_messages" in tables:
        unions.append("SELECT date(created_at) FROM tutor_messages WHERE student_id=? AND role='user' AND date(created_at)>=?")

    sql = " UNION ".join(unions)
    rows = db.execute(sql, (student_id, s) * len(unions)).fetchall()
    return {_to_date(r[0]) for r in rows if r[0]}


def compute_risk(db, student, now=None):
    """Return {'score', 'level', 'reasons', 'signals'} for one learner row."""
    now = now or datetime.now()
    today = now.date()
    sid = student["id"]
    reasons = []

    def add(key, points, label, detail=""):
        points = int(round(points))
        if points > 0:
            reasons.append({"key": key, "points": points, "label": label, "detail": detail})

    created = _to_date(student["created_at"]) or today
    account_age = max(0, (today - created).days)

    # 1. Inactivity: days since the most recent learning action (or sign-in).
    week_ago = today - timedelta(days=6)
    recent_dates = _activity_dates(db, sid, today - timedelta(days=60))
    candidates = [d for d in recent_dates if d] + [d for d in [_to_date(student["last_active"])] if d]
    last_activity = max(candidates) if candidates else created
    days_inactive = max(0, (today - last_activity).days)
    if days_inactive >= 2:
        add("inactivity", min(35, (days_inactive - 1) * 35 / 6),
            f"Inactive for {days_inactive} days", f"Last learning activity on {last_activity.isoformat()}")

    # 2. Low weekly activity, compared with a target of 3 active days a week
    #    (scaled down for accounts younger than a week).
    active_days = len([d for d in recent_dates if d and d >= week_ago])
    expected = min(TARGET_ACTIVE_DAYS_PER_WEEK, account_age + 1)
    if active_days < expected:
        add("low_activity", 15 * (expected - active_days) / expected,
            f"Active on {active_days} of the last 7 days", f"Target is {TARGET_ACTIVE_DAYS_PER_WEEK} active days per week")

    # 3. Assessment performance: low recent average and/or a sharp decline.
    scores = [r["score"] for r in db.execute(
        "SELECT score FROM assessment_attempts WHERE student_id=? ORDER BY completed_at DESC, id DESC LIMIT 6", (sid,))]
    recent_avg = None
    if scores:
        recent = scores[:3]
        recent_avg = sum(recent) / len(recent)
        perf = 0.0
        if recent_avg < 60:
            perf += 20 * (60 - recent_avg) / 60
        previous = scores[1:4]
        if len(scores) >= 2 and previous and scores[0] <= (sum(previous) / len(previous)) - 15:
            perf += 5
            detail = f"Latest {scores[0]:.0f}% vs earlier average {sum(previous) / len(previous):.0f}%"
        else:
            detail = f"Average of last {len(recent)} quiz(zes)"
        add("low_scores", min(25, perf), f"Recent quiz average {recent_avg:.0f}%", detail)

    # 4. Checkpoint struggle: checkpoints attempted recently but still not passed.
    failing = db.execute("""SELECT COUNT(*) n FROM checkpoint_attempts
                            WHERE student_id=? AND correct=0 AND date(attempted_at)>=?""",
                         (sid, (today - timedelta(days=14)).isoformat())).fetchone()["n"]
    if failing:
        add("checkpoint_struggle", min(10, 4 * failing),
            f"{failing} checkpoint(s) attempted but not passed", "Within the last 14 days")

    # 5. Stalled progress: enrolled over a week ago, under 50% and not completed.
    enrolled = db.execute("SELECT COUNT(*) n FROM enrollments WHERE student_id=?", (sid,)).fetchone()["n"]
    stalled = db.execute("""SELECT COUNT(*) n FROM enrollments
                            WHERE student_id=? AND completed=0 AND progress<50 AND date(enrolled_at)<=?""",
                         (sid, (today - timedelta(days=7)).isoformat())).fetchone()["n"]
    if enrolled == 0 and account_age >= 3:
        add("no_enrollment", 15, "Has not started any course", f"Account created {account_age} days ago")
    elif stalled:
        add("stalled", min(15, 8 * stalled), f"{stalled} course(s) stalled below 50%", "Enrolled more than a week ago")

    score = min(100, sum(r["points"] for r in reasons))
    reasons.sort(key=lambda r: r["points"], reverse=True)
    return {
        "score": score,
        "level": level_for(score),
        "reasons": reasons,
        "signals": {"days_inactive": days_inactive, "last_activity": last_activity.isoformat(),
                    "active_days_7": active_days, "recent_avg": recent_avg,
                    "failing_checkpoints": failing, "stalled_courses": stalled, "enrolled_courses": enrolled},
    }


def evaluate_all(db, now=None):
    """Risk for every learner, highest first."""
    students = db.execute("SELECT * FROM users WHERE role='student'").fetchall()
    results = []
    for s in students:
        r = compute_risk(db, s, now)
        r["student"] = s
        results.append(r)
    results.sort(key=lambda r: r["score"], reverse=True)
    return results


def save_snapshot(db, student_id, risk, now=None):
    """Store one risk reading per learner per day (latest reading of the day wins)."""
    now = now or datetime.now()
    db.execute("""INSERT INTO risk_snapshots(student_id,snapshot_date,score,level,reasons,computed_at)
                  VALUES(?,?,?,?,?,?)
                  ON CONFLICT(student_id,snapshot_date) DO UPDATE SET
                  score=excluded.score, level=excluded.level, reasons=excluded.reasons, computed_at=excluded.computed_at""",
               (student_id, now.date().isoformat(), risk["score"], risk["level"],
                json.dumps(risk["reasons"]), now.isoformat()))


def _focus_course(db, student_id):
    return db.execute("""SELECT c.title, e.progress FROM enrollments e JOIN courses c ON c.id=e.course_id
                         WHERE e.student_id=? AND e.completed=0 ORDER BY e.progress DESC, e.enrolled_at DESC LIMIT 1""",
                      (student_id,)).fetchone()


def _weakest_topic(db, student_id):
    row = db.execute("""SELECT topic FROM learner_topic_performance WHERE student_id=?
                        ORDER BY accuracy ASC LIMIT 1""", (student_id,)).fetchone()
    return row["topic"] if row else None


def compose_nudge(db, student, risk):
    """Pick a personalised message for the learner's biggest risk factor.

    Returns (title, message, trigger_reason)."""
    first = (student["name"] or "there").split()[0]
    trigger = risk["reasons"][0]["key"] if risk["reasons"] else "check_in"
    course = _focus_course(db, student["id"])
    course_hint = f" Continue {course['title']} ({course['progress']:.0f}% done)." if course else ""

    if trigger == "inactivity":
        days = risk["signals"]["days_inactive"]
        return (f"We miss you, {first}!",
                f"It's been {days} days since your last session. A 10-minute session today restarts your streak.{course_hint}",
                trigger)
    if trigger == "low_scores":
        topic = _weakest_topic(db, student["id"])
        focus = f" on {topic}" if topic else ""
        return ("Let's strengthen the tricky parts",
                f"Your recent quiz average is {risk['signals']['recent_avg']:.0f}%. Review the explanations{focus} "
                "and take a new adaptive quiz: it focuses on exactly what you missed.", trigger)
    if trigger == "checkpoint_struggle":
        return ("You're close on a checkpoint",
                "Rewatch the minute before the checkpoint and try again. You can retry as many times as you need."
                + course_hint, trigger)
    if trigger == "stalled":
        return ("Pick up where you left off",
                f"Your next checkpoint is only a few minutes away.{course_hint or ' Open your learning path to continue.'}",
                trigger)
    if trigger == "no_enrollment":
        goal = student["career_goal"] or "your goals"
        return ("Start your learning path",
                f"Courses matched to {goal} are waiting in your personalised learning path. Enrol in one to begin.",
                trigger)
    if trigger == "low_activity":
        return ("Small steps, big gains",
                f"Learning a little on 3 days a week builds lasting skills. How about 15 minutes today?{course_hint}",
                trigger)
    return ("Keep your momentum going", f"Great work so far, {first}! Plan your next session today.{course_hint}", trigger)


def send_nudge(db, student, risk, sent_by=None, now=None, email_sender=None):
    """Create the nudge record and the in-app notification the learner sees. Returns the nudge id.

    email_sender(to, subject, body) -> bool is optional. In-app notifications are only
    seen once a learner comes back, so email is what can reach someone who is away."""
    now = now or datetime.now()
    title, message, trigger = compose_nudge(db, student, risk)
    channel = "in_app"
    if email_sender is not None:
        channel = "in_app+email" if email_sender(student["email"], title, message) else "in_app (email failed)"
    cur = db.execute("""INSERT INTO nudges(student_id,title,message,trigger_reason,risk_score,risk_level,channel,sent_by,sent_at)
                        VALUES(?,?,?,?,?,?,?,?,?)""",
                     (student["id"], title, message, trigger, risk["score"], risk["level"], channel, sent_by, now.isoformat()))
    db.execute("""INSERT INTO notifications(recipient_id,title,message,notification_type,is_read,created_at)
                  VALUES(?,?,?,'nudge',0,?)""", (student["id"], title, message, now.isoformat()))
    return cur.lastrowid


def recently_nudged(db, student_id, now=None, days=NUDGE_COOLDOWN_DAYS):
    now = now or datetime.now()
    return db.execute("SELECT 1 FROM nudges WHERE student_id=? AND sent_at>=? LIMIT 1",
                      (student_id, (now - timedelta(days=days)).isoformat())).fetchone() is not None


def mark_return(db, student_id, now=None):
    """Called on every learning action: credits open nudges from the last 48 hours as effective."""
    now = now or datetime.now()
    db.execute("""UPDATE nudges SET returned_at=? WHERE student_id=? AND returned_at IS NULL AND sent_at>=? AND sent_at<=?""",
               (now.isoformat(), student_id, (now - timedelta(hours=NUDGE_RETURN_HOURS)).isoformat(), now.isoformat()))


def run_cycle(db, now=None, auto_nudge_level="high", email_sender=None):
    """Evaluate everyone, save today's snapshots and auto-nudge eligible learners.

    auto_nudge_level: 'high' (default), 'medium' (medium and high) or 'off'.
    Learners nudged within NUDGE_COOLDOWN_DAYS are skipped to avoid spamming."""
    now = now or datetime.now()
    eligible = {"high": {"high"}, "medium": {"high", "medium"}}.get(auto_nudge_level, set())
    results = evaluate_all(db, now)
    sent = 0
    for r in results:
        save_snapshot(db, r["student"]["id"], r, now)
        if r["level"] in eligible and not recently_nudged(db, r["student"]["id"], now):
            send_nudge(db, r["student"], r, sent_by=None, now=now, email_sender=email_sender)
            sent += 1
    db.commit()
    return {"evaluated": len(results), "nudged": sent,
            "high": sum(r["level"] == "high" for r in results),
            "medium": sum(r["level"] == "medium" for r in results),
            "low": sum(r["level"] == "low" for r in results)}


def nudge_effectiveness(db, now=None, days=30):
    """Return-rate statistics for nudges sent in the last `days` days.

    Only nudges whose 48-hour window has finished (or that already got a return)
    are 'evaluable', so fresh nudges don't drag the rate down."""
    now = now or datetime.now()
    since = (now - timedelta(days=days)).isoformat()
    cutoff = (now - timedelta(hours=NUDGE_RETURN_HOURS)).isoformat()
    rows = db.execute("SELECT sent_at, returned_at, sent_by, trigger_reason FROM nudges WHERE sent_at>=?", (since,)).fetchall()
    evaluable = [r for r in rows if r["returned_at"] or r["sent_at"] <= cutoff]
    returned = [r for r in evaluable if r["returned_at"]]
    hours = []
    for r in returned:
        try:
            h = (datetime.fromisoformat(str(r["returned_at"])) - datetime.fromisoformat(str(r["sent_at"]))).total_seconds() / 3600
            hours.append(max(0.0, h))
        except (ValueError, TypeError):
            pass
    by_reason = {}
    for r in evaluable:
        b = by_reason.setdefault(r["trigger_reason"], {"sent": 0, "returned": 0})
        b["sent"] += 1
        b["returned"] += int(bool(r["returned_at"]))
    return {
        "sent": len(rows),
        "automatic": sum(r["sent_by"] is None for r in rows),
        "evaluable": len(evaluable),
        "returned": len(returned),
        "return_rate": round(100 * len(returned) / len(evaluable), 1) if evaluable else None,
        "avg_hours_to_return": round(sum(hours) / len(hours), 1) if hours else None,
        "by_reason": by_reason,
    }


def risk_history(db, student_id=None, days=14, now=None):
    """Daily snapshots for charts: per learner, or platform-wide averages and counts."""
    now = now or datetime.now()
    since = (now.date() - timedelta(days=days - 1)).isoformat()
    if student_id is not None:
        return [dict(r) for r in db.execute(
            "SELECT snapshot_date, score, level FROM risk_snapshots WHERE student_id=? AND snapshot_date>=? ORDER BY snapshot_date",
            (student_id, since))]
    return [dict(r) for r in db.execute("""
        SELECT snapshot_date, COALESCE(ROUND(AVG(score),1),0) avg_score,
               COALESCE(SUM(level='high'),0) high, COALESCE(SUM(level='medium'),0) medium, COALESCE(SUM(level='low'),0) low
        FROM risk_snapshots WHERE snapshot_date>=? GROUP BY snapshot_date ORDER BY snapshot_date""", (since,))]
