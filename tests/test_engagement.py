"""Tests for the engagement risk engine and nudges (engagement.py + admin routes)."""
import os
import re
import sqlite3
import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("ADMIN_EMAIL", "admin@test.local")
os.environ.setdefault("ADMIN_PASSWORD", "admin-pass-123")
import app as appmod  # noqa: E402
import engagement  # noqa: E402

NOW = datetime(2026, 6, 15, 12, 0, 0)


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = str(tmp_path / "eng.db")
    appmod.app.config.update(DATABASE=path, TESTING=True, CSRF_ENABLED=False, ENGAGEMENT_AUTORUN=False)
    monkeypatch.setattr(appmod, "_db_ready_for", None)
    with appmod.app.app_context():
        appmod.ensure_database()
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    yield con
    con.close()
    appmod.app.config.update(CSRF_ENABLED=True, ENGAGEMENT_AUTORUN=True)


def add_student(db, name="Asha Rao", created_days_ago=30, last_active_days_ago=0):
    cur = db.execute("""INSERT INTO users(name,email,password_hash,role,created_at,last_active)
                        VALUES(?,?,'x','student',?,?)""",
                     (name, f"{name.split()[0].lower()}{datetime.now().timestamp()}@t.io",
                      (NOW - timedelta(days=created_days_ago)).isoformat(),
                      (NOW - timedelta(days=last_active_days_ago)).date().isoformat()))
    db.commit()
    return db.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()


def add_course(db, title="Data 101"):
    cid = db.execute("""INSERT INTO courses(title,description,level,published,created_at)
                        VALUES(?,'d','beginner',1,'2026-01-01')""", (title,)).lastrowid
    db.commit()
    return cid


def enroll(db, sid, cid, days_ago=0, progress=0):
    db.execute("INSERT INTO enrollments(student_id,course_id,enrolled_at,progress) VALUES(?,?,?,?)",
               (sid, cid, (NOW - timedelta(days=days_ago)).isoformat(), progress))
    db.commit()


def add_attempt_scores(db, sid, cid, scores, newest_days_ago=1):
    aid = db.execute("INSERT INTO assessments(course_id,title,created_at) VALUES(?,'Q','2026-01-01')", (cid,)).lastrowid
    for i, s in enumerate(scores):  # scores listed oldest -> newest
        db.execute("""INSERT INTO assessment_attempts(assessment_id,student_id,score,correct_answers,total_questions,completed_at)
                      VALUES(?,?,?,0,10,?)""", (aid, sid, s, (NOW - timedelta(days=newest_days_ago + len(scores) - 1 - i)).isoformat()))
    db.commit()


def activity_today(db, sid, cid):
    db.execute("INSERT INTO attendance(student_id,course_id,attendance_date) VALUES(?,?,?)", (sid, cid, NOW.date().isoformat()))
    db.commit()


# ---------------- scoring ----------------

def test_active_learner_is_low_risk(db):
    s = add_student(db)
    cid = add_course(db)
    enroll(db, s["id"], cid, days_ago=2, progress=60)
    for d in range(3):
        db.execute("INSERT INTO attendance(student_id,course_id,attendance_date) VALUES(?,?,?)",
                   (s["id"], cid, (NOW - timedelta(days=d)).date().isoformat()))
    db.commit()
    r = engagement.compute_risk(db, s, NOW)
    assert r["level"] == "low" and r["score"] < engagement.MEDIUM_RISK, r


def test_inactive_struggling_learner_is_high_risk_with_reasons(db):
    s = add_student(db, last_active_days_ago=8)
    cid = add_course(db)
    enroll(db, s["id"], cid, days_ago=20, progress=10)
    add_attempt_scores(db, s["id"], cid, [80, 30, 20], newest_days_ago=9)
    r = engagement.compute_risk(db, s, NOW)
    keys = {x["key"] for x in r["reasons"]}
    assert r["level"] == "high", r
    assert {"inactivity", "low_activity", "low_scores", "stalled"} <= keys
    assert r["score"] == min(100, sum(x["points"] for x in r["reasons"]))  # explainable: score = sum of reasons
    assert r["reasons"] == sorted(r["reasons"], key=lambda x: x["points"], reverse=True)


def test_inactivity_points_scale_and_cap(db):
    pts = []
    for days in (1, 2, 4, 7, 30):
        s = add_student(db, name=f"P{days} X", last_active_days_ago=days)
        r = engagement.compute_risk(db, s, NOW)
        pts.append(next((x["points"] for x in r["reasons"] if x["key"] == "inactivity"), 0))
    assert pts[0] == 0 and pts[1] > 0 and pts[1] < pts[2] < pts[3] and pts[3] == pts[4] == 35


def test_new_account_not_punished_for_short_history(db):
    s = add_student(db, created_days_ago=0, last_active_days_ago=0)
    r = engagement.compute_risk(db, s, NOW)
    assert r["score"] < engagement.MEDIUM_RISK, r
    assert "no_enrollment" not in {x["key"] for x in r["reasons"]}


def test_score_decline_is_detected(db):
    s = add_student(db)
    cid = add_course(db)
    activity_today(db, s["id"], cid)
    add_attempt_scores(db, s["id"], cid, [90, 90, 85, 55])
    r = engagement.compute_risk(db, s, NOW)
    perf = next(x for x in r["reasons"] if x["key"] == "low_scores")
    assert "Latest 55%" in perf["detail"]


# ---------------- nudges ----------------

def test_nudge_message_targets_top_reason(db):
    s = add_student(db, name="Ravi Kumar", last_active_days_ago=9)
    cid = add_course(db, "Python Basics")
    enroll(db, s["id"], cid, days_ago=12, progress=40)
    r = engagement.compute_risk(db, s, NOW)
    title, message, trigger = engagement.compose_nudge(db, s, r)
    assert trigger == "inactivity" and "Ravi" in title and "Python Basics" in message


def test_cycle_auto_nudges_high_risk_once_per_cooldown(db):
    s = add_student(db, last_active_days_ago=10, created_days_ago=40)
    add_student(db, name="Active One", last_active_days_ago=0)
    summary = engagement.run_cycle(db, NOW, "high")
    assert summary["nudged"] == 1
    assert db.execute("SELECT COUNT(*) n FROM notifications WHERE recipient_id=? AND notification_type='nudge'", (s["id"],)).fetchone()["n"] == 1
    assert engagement.run_cycle(db, NOW + timedelta(hours=5), "high")["nudged"] == 0          # cooldown
    assert engagement.run_cycle(db, NOW + timedelta(days=4), "high")["nudged"] == 1           # after cooldown
    assert engagement.run_cycle(db, NOW + timedelta(days=9), "off")["nudged"] == 0            # disabled
    assert db.execute("SELECT COUNT(*) n FROM risk_snapshots WHERE student_id=?", (s["id"],)).fetchone()["n"] == 3  # one per day


def test_return_tracking_and_effectiveness(db):
    a = add_student(db, name="Ann A", last_active_days_ago=10)
    b = add_student(db, name="Ben B", last_active_days_ago=10)
    c = add_student(db, name="Cal C", last_active_days_ago=10)
    for s in (a, b, c):
        engagement.send_nudge(db, s, engagement.compute_risk(db, s, NOW), now=NOW)
    engagement.mark_return(db, a["id"], NOW + timedelta(hours=5))    # returned in time
    engagement.mark_return(db, b["id"], NOW + timedelta(hours=60))   # too late: not credited
    db.commit()
    eff = engagement.nudge_effectiveness(db, NOW + timedelta(days=3))
    assert eff["sent"] == 3 and eff["evaluable"] == 3 and eff["returned"] == 1
    assert eff["return_rate"] == pytest.approx(33.3) and eff["avg_hours_to_return"] == 5.0
    # A nudge still inside its 48 h window is not yet counted against the rate.
    fresh = engagement.nudge_effectiveness(db, NOW + timedelta(hours=10))
    assert fresh["evaluable"] == 1 and fresh["return_rate"] == 100.0


def test_email_channel_recorded(db):
    s = add_student(db, last_active_days_ago=10)
    sent = []
    engagement.send_nudge(db, s, engagement.compute_risk(db, s, NOW), now=NOW,
                          email_sender=lambda to, subj, body: sent.append(to) or True)
    engagement.send_nudge(db, s, engagement.compute_risk(db, s, NOW), now=NOW,
                          email_sender=lambda *a: False)
    channels = [r["channel"] for r in db.execute("SELECT channel FROM nudges ORDER BY id")]
    assert sent == [s["email"]] and channels == ["in_app+email", "in_app (email failed)"]


# ---------------- app integration ----------------

def login_admin(client):
    client.post("/login", data={"email": os.environ["ADMIN_EMAIL"], "password": os.environ["ADMIN_PASSWORD"]})


def test_admin_pages_show_risk_and_manual_nudge(db):
    s = add_student(db, name="Zara Khan", last_active_days_ago=12, created_days_ago=60)
    c = appmod.app.test_client()
    login_admin(c)
    page = c.get("/admin/at-risk").data.decode()
    assert "Zara Khan" in page and "Inactive for" in page
    assert c.get(f"/admin/student/{s['id']}").status_code == 200
    assert b"Zara Khan" in c.get("/admin/students").data
    assert c.get("/admin").status_code == 200
    r = c.post(f"/admin/at-risk/{s['id']}/nudge", data={"next": "https://evil.example/"})
    assert r.headers["Location"].endswith("/admin/at-risk")  # open redirect blocked
    n = db.execute("SELECT * FROM nudges WHERE student_id=?", (s["id"],)).fetchone()
    assert n is not None and n["sent_by"] is not None
    assert c.post("/admin/at-risk/nudge-high").status_code == 302


def test_learning_action_marks_return_but_login_does_not(db):
    c = appmod.app.test_client()
    c.post("/register", data={"name": "Lee Learner", "email": "lee@t.io", "password": "password123",
                              "confirm_password": "password123"})
    sid = db.execute("SELECT id FROM users WHERE email='lee@t.io'").fetchone()["id"]
    s = db.execute("SELECT * FROM users WHERE id=?", (sid,)).fetchone()
    engagement.send_nudge(db, s, engagement.compute_risk(db, s), now=datetime.now() - timedelta(hours=1))
    db.commit()
    c.post("/login", data={"email": "lee@t.io", "password": "password123"})
    assert db.execute("SELECT returned_at FROM nudges WHERE student_id=?", (sid,)).fetchone()["returned_at"] is None
    cid = add_course(db)
    c.post(f"/student/enroll/{cid}")
    assert db.execute("SELECT returned_at FROM nudges WHERE student_id=?", (sid,)).fetchone()["returned_at"] is not None


def test_autorun_only_on_admin_requests(db, monkeypatch):
    calls = []
    monkeypatch.setattr(appmod.engagement, "run_cycle", lambda *a, **k: calls.append(1))
    monkeypatch.setattr(appmod, "_last_engagement_cycle", None)
    appmod.app.config["ENGAGEMENT_AUTORUN"] = True
    c = appmod.app.test_client()
    c.get("/login")
    assert calls == []  # anonymous / learner requests never trigger nudges
    login_admin(c)
    c.get("/admin")
    c.get("/admin/students")
    assert calls == [1]  # once per hour at most


def test_students_cannot_access_risk_pages(db):
    c = appmod.app.test_client()
    c.post("/register", data={"name": "Stu Dent", "email": "stu@t.io", "password": "password123",
                              "confirm_password": "password123"})
    c.post("/login", data={"email": "stu@t.io", "password": "password123"})
    assert c.get("/admin/at-risk").status_code == 302
    assert c.post("/admin/at-risk/nudge-high").status_code == 302
    assert db.execute("SELECT COUNT(*) n FROM nudges").fetchone()["n"] == 0


def test_activity_dates_handles_datetime_since(db):
    s = add_student(db, name="DT Test", last_active_days_ago=0)
    cid = add_course(db)
    # Add attendance on NOW's date
    activity_today(db, s["id"], cid)
    # Passing datetime object with time != 00:00:00 must still include NOW
    since_dt = NOW - timedelta(days=2)
    dates = engagement._activity_dates(db, s["id"], since_dt)
    assert len(dates) >= 1


def test_activity_dates_includes_sm2_reviews_and_tutor_turns(db):
    s = add_student(db, name="SM2 Tutor Learner", last_active_days_ago=10)
    cid = add_course(db)
    review_day = (NOW - timedelta(days=1)).date().isoformat()
    tutor_day = NOW.date().isoformat()

    aid = db.execute(
        """INSERT INTO assessments(course_id,title,instructions,difficulty,question_count,status,created_at)
           VALUES(?,'Q','Inst','beginner',1,'published',?)""",
        (cid, NOW.isoformat()),
    ).lastrowid
    qid = db.execute(
        """INSERT INTO assessment_questions(assessment_id,question,option_a,option_b,option_c,option_d,correct_answer,explanation,difficulty,topic,learning_objective)
           VALUES(?,'Q?','A','B','C','D','A','Because','beginner','SQL','Queries')""",
        (aid,),
    ).lastrowid
    item_id = db.execute(
        """INSERT INTO review_items(student_id,course_id,question_id,topic,next_review_date)
           VALUES(?,?,?,'SQL',?)""",
        (s["id"], cid, qid, review_day),
    ).lastrowid
    db.execute(
        """INSERT INTO review_logs(review_item_id,student_id,quality,ease_factor,interval_days,reviewed_at)
           VALUES(?,?,4,2.5,1,?)""",
        (item_id, s["id"], f"{review_day}T10:00:00"),
    )
    db.execute(
        """INSERT INTO tutor_messages(student_id,course_id,role,style,content,created_at)
           VALUES(?,?,'user','balanced','Explain GROUP BY',?)""",
        (s["id"], cid, f"{tutor_day}T11:00:00"),
    )
    db.commit()

    dates = engagement._activity_dates(db, s["id"], NOW - timedelta(days=7))
    assert (NOW - timedelta(days=1)).date() in dates
    assert NOW.date() in dates
