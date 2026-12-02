"""Automated tests for the core learning-engagement rules.

Run with:  python -m pytest -q
Gemini is replaced with a fake generator, so no API key or network is needed.
"""
import os
import re
import sqlite3
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("ADMIN_EMAIL", "admin@test.local")
os.environ.setdefault("ADMIN_PASSWORD", "admin-pass-123")
import app as appmod  # noqa: E402

ADMIN = (os.environ["ADMIN_EMAIL"], os.environ["ADMIN_PASSWORD"])


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    db_path = str(tmp_path / "test.db")
    appmod.app.config.update(DATABASE=db_path, TESTING=True, CSRF_ENABLED=False)
    monkeypatch.setattr(appmod, "_db_ready_for", None)
    client = appmod.app.test_client()
    with appmod.app.app_context():
        appmod.ensure_database()

    def db():
        con = sqlite3.connect(db_path)
        con.row_factory = sqlite3.Row
        return con

    yield SimpleNamespace(client=client, db=db)
    appmod.app.config["CSRF_ENABLED"] = True


def login(client, email, password):
    return client.post("/login", data={"email": email, "password": password})


def register_student(client, email="learner@test.local", career="data analyst"):
    client.post("/register", data={"name": "Test Learner", "email": email, "career_goal": career,
                                   "password": "password123", "confirm_password": "password123"})
    login(client, email, "password123")


def make_course(ctx, checkpoints=((10, "B"), (20, "C"))):
    con = ctx.db()
    cur = con.execute("""INSERT INTO courses(title,description,category,level,career_target,video_url,published,created_at)
                         VALUES('Data 101','Intro to data analysis','Data','beginner','data analyst','',1,'2026-01-01')""")
    cid = cur.lastrowid
    cps = []
    for t, correct in checkpoints:
        cps.append(con.execute("""INSERT INTO checkpoints(course_id,timestamp_seconds,question,option_a,option_b,option_c,option_d,correct_option)
                                  VALUES(?,?,'Q?','a','b','c','d',?)""", (cid, t, correct)).lastrowid)
    con.commit()
    return cid, cps


def fake_quiz(n=5, correct="A"):
    q = lambda i: SimpleNamespace(question=f"Q{i}", option_a="a", option_b="b", option_c="c", option_d="d",
                                  correct_answer=correct, explanation="because", difficulty="beginner",
                                  topic="Topic1" if i % 2 else "Topic2", learning_objective="obj")
    return SimpleNamespace(title="Quiz", instructions="Do it", questions=[q(i) for i in range(n)])


# ---------------- checkpoints & verified learning ----------------

def test_checkpoint_requires_enrollment(ctx):
    register_student(ctx.client)
    cid, cps = make_course(ctx)
    r = ctx.client.post("/api/checkpoint", json={"checkpoint_id": cps[0], "answer": "B"})
    assert r.status_code == 403


def test_wrong_checkpoint_answer_can_be_retried(ctx):
    register_student(ctx.client)
    cid, cps = make_course(ctx)
    ctx.client.post(f"/student/enroll/{cid}")
    assert ctx.client.post("/api/checkpoint", json={"checkpoint_id": cps[0], "answer": "A"}).json["ok"] is False
    assert ctx.client.post("/api/checkpoint", json={"checkpoint_id": cps[0], "answer": "B"}).json["ok"] is True
    assert ctx.client.post("/api/checkpoint", json={"checkpoint_id": cps[0], "answer": "A"}).json["ok"] is True  # stays passed


def test_points_awarded_once_per_checkpoint(ctx):
    register_student(ctx.client)
    cid, cps = make_course(ctx)
    ctx.client.post(f"/student/enroll/{cid}")
    for cp, ans in zip(cps, ["B", "C"]):
        ctx.client.post("/api/checkpoint", json={"checkpoint_id": cp, "answer": ans})
        ctx.client.post("/api/checkpoint", json={"checkpoint_id": cp, "answer": ans})
    pts = ctx.db().execute("SELECT SUM(points) p FROM gamification_events WHERE event_type='checkpoint'").fetchone()["p"]
    assert pts == 20


def test_course_not_completed_without_checkpoints(ctx):
    register_student(ctx.client)
    cid, cps = make_course(ctx)
    ctx.client.post(f"/student/enroll/{cid}")
    r = ctx.client.post(f"/api/progress/{cid}", json={"progress": 100, "watched_seconds": 60})
    assert r.json["completed"] is False
    for cp, ans in zip(cps, ["B", "C"]):
        ctx.client.post("/api/checkpoint", json={"checkpoint_id": cp, "answer": ans})
    r = ctx.client.post(f"/api/progress/{cid}", json={"progress": 100, "watched_seconds": 60})
    assert r.json["completed"] is True


def test_progress_never_goes_backwards(ctx):
    register_student(ctx.client)
    cid, _ = make_course(ctx)
    ctx.client.post(f"/student/enroll/{cid}")
    ctx.client.post(f"/api/progress/{cid}", json={"progress": 60})
    assert ctx.client.post(f"/api/progress/{cid}", json={"progress": 10}).json["progress"] == 60


def test_learn_page_uses_course_id_not_enrollment_id(ctx):
    register_student(ctx.client)
    make_course(ctx)  # course 1 (not enrolled) shifts ids so enrollment id != course id
    cid, _ = make_course(ctx)
    ctx.client.post(f"/student/enroll/{cid}")
    page = ctx.client.get(f"/student/course/{cid}").data.decode()
    assert f'data-course-id="{cid}"' in page


def test_daily_minutes_tracked_and_capped(ctx):
    register_student(ctx.client)
    cid, _ = make_course(ctx)
    ctx.client.post(f"/student/enroll/{cid}")
    for _ in range(3):
        ctx.client.post(f"/api/progress/{cid}", json={"progress": 5, "played_seconds": 9999})
    goal = ctx.db().execute("SELECT completed_minutes FROM daily_learning_goals").fetchone()
    assert goal["completed_minutes"] == 3  # 3 reports x 60 s cap


# ---------------- assessments ----------------

def test_student_quiz_is_private_and_rate_limited(ctx, monkeypatch):
    monkeypatch.setattr(appmod, "generate_ai_quiz", lambda *a, **k: fake_quiz())
    monkeypatch.setattr(appmod, "STUDENT_AI_DAILY_LIMIT", 1)
    register_student(ctx.client, "a@test.local")
    cid, _ = make_course(ctx)
    ctx.client.post(f"/student/enroll/{cid}")
    r = ctx.client.post(f"/api/student/course/{cid}/generate-assessment", json={})
    assert r.json["ok"], r.json
    aid = r.json["assessment_id"]
    # Fake generator does not write logs; simulate the log the real one writes.
    con = ctx.db()
    sid = con.execute("SELECT id FROM users WHERE email='a@test.local'").fetchone()["id"]
    con.execute("INSERT INTO ai_generation_logs(student_id,course_id,model,question_count,status,created_at) VALUES(?,?,'x',5,'success',?)",
                (sid, cid, appmod.datetime.now().isoformat()))
    con.commit()
    assert ctx.client.post(f"/api/student/course/{cid}/generate-assessment", json={}).status_code == 429

    # Another enrolled learner can't see or submit the first learner's private quiz.
    ctx.client.get("/logout")
    register_student(ctx.client, "b@test.local")
    ctx.client.post(f"/student/enroll/{cid}")
    assert b"Quiz" not in ctx.client.get(f"/student/assessments/{cid}").data
    assert ctx.client.post(f"/api/assessment/{aid}/submit", json={"answers": {}}).status_code == 404


def test_submit_requires_enrollment_and_level_uses_average(ctx):
    cid, _ = make_course(ctx)
    with appmod.app.app_context():
        appmod.ensure_database()
        aid = appmod.save_assessment(cid, fake_quiz(5, "A"))
    register_student(ctx.client)
    assert ctx.client.post(f"/api/assessment/{aid}/submit", json={"answers": {}}).status_code == 403
    ctx.client.post(f"/student/enroll/{cid}")
    qids = [r["id"] for r in ctx.db().execute("SELECT id FROM assessment_questions WHERE assessment_id=?", (aid,))]
    all_right = {str(q): "A" for q in qids}
    for _ in range(3):
        assert ctx.client.post(f"/api/assessment/{aid}/submit", json={"answers": all_right}).json["skill_level"] == "advanced"
    # One failed attempt (0%) after three perfect ones: average 75% -> intermediate, not beginner.
    assert ctx.client.post(f"/api/assessment/{aid}/submit", json={"answers": {}}).json["skill_level"] == "intermediate"


# ---------------- security & admin ----------------

def test_csrf_blocks_post_without_token(ctx):
    cid, _ = make_course(ctx)
    register_student(ctx.client)
    appmod.app.config["CSRF_ENABLED"] = True
    assert ctx.client.post(f"/student/enroll/{cid}").status_code == 403
    assert ctx.client.post("/notifications/read-all", headers={"X-CSRF-Token": "wrong"}).status_code == 403
    page = ctx.client.get("/courses").data.decode()
    token = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
    # Header-only fetch() without a JSON body (the notification buttons) must be accepted.
    assert ctx.client.post("/notifications/read-all", headers={"X-CSRF-Token": token}).status_code == 200
    assert ctx.client.post(f"/student/enroll/{cid}", data={"_csrf_token": token}).status_code == 302
    assert ctx.db().execute("SELECT COUNT(*) n FROM enrollments").fetchone()["n"] == 1


def test_enroll_forms_include_csrf_token(ctx):
    make_course(ctx)
    register_student(ctx.client)
    for url in ["/student/dashboard", "/student/learning-path", "/courses"]:
        html = ctx.client.get(url).data.decode()
        for form in re.findall(r"<form[^>]*/student/enroll/[^>]*>.*?</form>", html, re.S):
            assert "_csrf_token" in form, url
        assert 'href="/student/enroll/' not in html, url  # enroll is POST-only


def test_students_cannot_open_admin_pages(ctx):
    register_student(ctx.client)
    r = ctx.client.get("/admin")
    assert r.status_code == 302


def test_admin_checkpoint_form_validates_input(ctx):
    cid, _ = make_course(ctx, checkpoints=())
    login(ctx.client, *ADMIN)
    r = ctx.client.post(f"/admin/course/{cid}/checkpoint/add", data={"timestamp_seconds": "abc"})
    assert r.status_code == 302
    r = ctx.client.post("/admin/course/new", data={"title": ""})
    assert r.status_code == 200 and b"at least 3 characters" in r.data
    assert ctx.db().execute("SELECT COUNT(*) n FROM checkpoints").fetchone()["n"] == 0


def test_main_pages_render(ctx):
    cid, _ = make_course(ctx)
    register_student(ctx.client)
    ctx.client.post(f"/student/enroll/{cid}")
    for url in ["/student/dashboard", "/student/learning-path", "/analytics", "/courses",
                f"/student/course/{cid}", f"/student/assessments/{cid}", "/contact-admin"]:
        assert ctx.client.get(url).status_code == 200, url
    ctx.client.get("/logout")
    login(ctx.client, *ADMIN)
    for url in ["/admin", "/admin/students", f"/admin/course/{cid}/edit", "/admin/ai-assessment"]:
        assert ctx.client.get(url).status_code == 200, url


def test_analytics_renders_with_quiz_results_and_topics(ctx):
    cid, _ = make_course(ctx)
    with appmod.app.app_context():
        appmod.ensure_database()
        aid = appmod.save_assessment(cid, fake_quiz(5, "A"))
    register_student(ctx.client, "analytics_learner@test.local")
    ctx.client.post(f"/student/enroll/{cid}")
    qids = [r["id"] for r in ctx.db().execute("SELECT id FROM assessment_questions WHERE assessment_id=?", (aid,))]
    ctx.client.post(f"/api/assessment/{aid}/submit", json={"answers": {str(q): "A" for q in qids}, "completion_seconds": 45})
    resp = ctx.client.get("/analytics")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "Topic mastery" in html
    assert "Quiz performance" in html
    assert "100%" in html


def test_checkpoint_initializes_daily_goal(ctx):
    cid, cps = make_course(ctx)
    register_student(ctx.client, "goal_learner@test.local")
    ctx.client.post(f"/student/enroll/{cid}")
    # Answer checkpoint directly without opening dashboard first
    r = ctx.client.post("/api/checkpoint", json={"checkpoint_id": cps[0], "answer": "B"})
    assert r.json["ok"] is True
    today = appmod.date.today().isoformat()
    goal = ctx.db().execute("SELECT * FROM daily_learning_goals WHERE goal_date=?", (today,)).fetchone()
    assert goal is not None
    assert goal["completed_checkpoints"] >= 1


def test_submit_assessment_with_int_keys(ctx):
    cid, _ = make_course(ctx)
    with appmod.app.app_context():
        appmod.ensure_database()
        aid = appmod.save_assessment(cid, fake_quiz(5, "A"))
    register_student(ctx.client, "intkey_learner@test.local")
    ctx.client.post(f"/student/enroll/{cid}")
    qids = [r["id"] for r in ctx.db().execute("SELECT id FROM assessment_questions WHERE assessment_id=?", (aid,))]
    # Send answers with integer keys
    int_answers = {q: "A" for q in qids}
    res = ctx.client.post(f"/api/assessment/{aid}/submit", json={"answers": int_answers})
    assert res.json["ok"] is True
    assert res.json["score"] == 100.0


def test_parse_course_form_normalizes_static_url():
    vals, err = appmod.parse_course_form({
        "title": "Normalized Course",
        "description": "A great course",
        "level": "beginner",
        "video_url": "static/video.mp4"
    })
    assert err is None
    assert vals[5] == "/static/video.mp4"


def test_registration_rejects_malformed_email(ctx):
    r = ctx.client.post("/register", data={
        "name": "Invalid Email",
        "email": "notanemail",
        "password": "ValidPassword123!",
        "confirm_password": "ValidPassword123!"
    })
    assert b"valid email address" in r.data


def test_react_islands_serve_valid_payloads_and_bundle(ctx):
    import json

    bundle = ctx.client.get("/static/react/islands.js")
    assert bundle.status_code == 200
    assert len(bundle.data) > 1000

    cid, _ = make_course(ctx)
    with appmod.app.app_context():
        appmod.ensure_database()
        aid = appmod.save_assessment(cid, fake_quiz(5, "A"))

    register_student(ctx.client, "react_student@test.local")
    ctx.client.post(f"/student/enroll/{cid}")
    sid = ctx.db().execute("SELECT id FROM users WHERE email='react_student@test.local'").fetchone()["id"]

    student_pages = [
        (f"/student/course/{cid}", "react-learn-root", "learn-payload"),
        (f"/student/assessments/{cid}", "react-student-assessments-root", "student-assessments-payload"),
        (f"/student/assessment/{aid}", "react-take-assessment-root", "take-assessment-payload"),
        ("/analytics", "react-analytics-root", "analytics-payload"),
    ]
    for url, root_id, payload_id in student_pages:
        html = ctx.client.get(url).data.decode("utf-8")
        assert f'id="{root_id}"' in html, url
        m = re.search(rf'<script id="{payload_id}" type="application/json">(.*?)</script>', html, re.S)
        assert m, f"Missing JSON payload {payload_id} on {url}"
        parsed = json.loads(m.group(1))
        assert isinstance(parsed, dict)

    ctx.client.get("/logout")
    login(ctx.client, *ADMIN)

    admin_pages = [
        ("/admin/at-risk", "react-admin-at-risk-root", "admin-at-risk-payload"),
        (f"/admin/student/{sid}", "react-admin-student-detail-root", "admin-student-detail-payload"),
    ]
    for url, root_id, payload_id in admin_pages:
        html = ctx.client.get(url).data.decode("utf-8")
        assert f'id="{root_id}"' in html, url
        m = re.search(rf'<script id="{payload_id}" type="application/json">(.*?)</script>', html, re.S)
        assert m, f"Missing JSON payload {payload_id} on {url}"
        parsed = json.loads(m.group(1))
        assert isinstance(parsed, dict)
