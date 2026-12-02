import re
import os
import json
import sqlite3
import secrets
import time
import threading
from collections import defaultdict, deque
from datetime import datetime, date, timedelta
from functools import wraps

try:
    from dotenv import load_dotenv
    # Load .env next to app.py (works no matter which folder the app is started from).
    load_dotenv(os.path.join(os.path.abspath(os.path.dirname(__file__)), ".env"))
except ImportError:
    pass

from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, g, abort
from werkzeug.security import generate_password_hash, check_password_hash

import engagement
import ai_engine
import adaptive_engine
import spaced_repetition
import i18n

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "learninglearning.db")

app = Flask(__name__)
_env_secret = os.environ.get("SECRET_KEY", "").strip()
if not _env_secret:
    if os.environ.get("APP_ENV", "").strip().lower() == "production":
        raise RuntimeError("SECRET_KEY environment variable is required in production.")
    _env_secret = secrets.token_hex(32)
    print("WARNING: SECRET_KEY is not set; generated an ephemeral session key for this run. Set SECRET_KEY in .env before deploying.")
app.config["SECRET_KEY"] = _env_secret
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)
app.config["DATABASE"] = DB_PATH
app.config["RATELIMIT_ENABLED"] = os.environ.get("RATELIMIT_ENABLED", "1") == "1"

# Gemini is optional at import/startup time. The AI features provide a clear setup error if the SDK/key is missing.
try:
    from google import genai
    from pydantic import BaseModel, Field
    GEMINI_SDK_AVAILABLE = True
except Exception:
    genai = None
    BaseModel = object
    Field = lambda *a, **k: None
    GEMINI_SDK_AVAILABLE = False

# Read model from the environment; fall back to a known-good public alias.
GEMINI_MODEL = os.environ.get("GEMINI_MODEL") or os.environ.get("GOOGLE_GENAI_MODEL") or "gemini-2.0-flash"

# The video page reports progress every ~15 s; never credit more playback than this per report.
MAX_PLAYBACK_REPORT_SECONDS = 60
# Learner-triggered Gemini generations allowed per rolling 24 hours (protects the API quota).
STUDENT_AI_DAILY_LIMIT = int(os.environ.get("STUDENT_AI_DAILY_LIMIT", "5"))
STUDENT_TUTOR_DAILY_LIMIT = int(os.environ.get("STUDENT_TUTOR_DAILY_LIMIT", "25"))
LEVELS = ("beginner", "intermediate", "advanced")
DIFFICULTIES = ("adaptive",) + LEVELS
# Engagement risk engine (see engagement.py). The cycle re-scores every learner and
# auto-nudges eligible ones at most once an hour. AUTO_NUDGE_LEVEL: high | medium | off.
AUTO_NUDGE_LEVEL = os.environ.get("AUTO_NUDGE_LEVEL", "high").strip().lower()
ENGAGEMENT_CYCLE_MINUTES = 60
app.config["ENGAGEMENT_AUTORUN"] = os.environ.get("ENGAGEMENT_AUTORUN", "1") == "1"

if GEMINI_SDK_AVAILABLE:
    class AIQuestion(BaseModel):
        question: str
        option_a: str
        option_b: str
        option_c: str
        option_d: str
        correct_answer: str = Field(description="One of A, B, C, D")
        explanation: str
        difficulty: str
        topic: str
        learning_objective: str

    class AIQuiz(BaseModel):
        title: str
        instructions: str
        questions: list[AIQuestion]


def get_db():
    if "db" not in g:
        db_target = app.config["DATABASE"]
        g.db = sqlite3.connect(db_target, timeout=30.0)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        if db_target != ":memory:":
            g.db.execute("PRAGMA journal_mode = WAL")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    os.makedirs(BASE_DIR, exist_ok=True)
    db = get_db()
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL CHECK(role IN ('student','admin')),
        skill_level TEXT NOT NULL DEFAULT 'beginner',
        career_goal TEXT DEFAULT '',
        streak INTEGER NOT NULL DEFAULT 0,
        last_active TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS courses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        category TEXT DEFAULT 'General',
        level TEXT NOT NULL DEFAULT 'beginner',
        career_target TEXT DEFAULT '',
        video_url TEXT DEFAULT '',
        published INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS enrollments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        course_id INTEGER NOT NULL,
        enrolled_at TEXT NOT NULL,
        progress REAL NOT NULL DEFAULT 0,
        completed INTEGER NOT NULL DEFAULT 0,
        last_watched REAL NOT NULL DEFAULT 0,
        UNIQUE(student_id, course_id),
        FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS checkpoints (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        course_id INTEGER NOT NULL,
        timestamp_seconds REAL NOT NULL,
        question TEXT NOT NULL,
        option_a TEXT NOT NULL,
        option_b TEXT NOT NULL,
        option_c TEXT NOT NULL,
        option_d TEXT NOT NULL,
        correct_option TEXT NOT NULL,
        FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS checkpoint_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        checkpoint_id INTEGER NOT NULL,
        correct INTEGER NOT NULL,
        attempted_at TEXT NOT NULL,
        UNIQUE(student_id, checkpoint_id),
        FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(checkpoint_id) REFERENCES checkpoints(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS quiz_results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        course_id INTEGER NOT NULL,
        score REAL NOT NULL,
        completion_seconds REAL NOT NULL DEFAULT 0,
        taken_at TEXT NOT NULL,
        FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS attendance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        course_id INTEGER NOT NULL,
        attendance_date TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'present',
        UNIQUE(student_id, course_id, attendance_date),
        FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS assessments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        course_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        instructions TEXT DEFAULT '',
        difficulty TEXT NOT NULL DEFAULT 'adaptive',
        question_count INTEGER NOT NULL DEFAULT 10,
        generated_by TEXT NOT NULL DEFAULT 'gemini',
        status TEXT NOT NULL DEFAULT 'published',
        created_at TEXT NOT NULL,
        FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS assessment_questions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        assessment_id INTEGER NOT NULL,
        question TEXT NOT NULL,
        option_a TEXT NOT NULL,
        option_b TEXT NOT NULL,
        option_c TEXT NOT NULL,
        option_d TEXT NOT NULL,
        correct_answer TEXT NOT NULL,
        explanation TEXT DEFAULT '',
        difficulty TEXT DEFAULT 'intermediate',
        topic TEXT DEFAULT '',
        learning_objective TEXT DEFAULT '',
        FOREIGN KEY(assessment_id) REFERENCES assessments(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS assessment_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        assessment_id INTEGER NOT NULL,
        student_id INTEGER NOT NULL,
        score REAL NOT NULL,
        correct_answers INTEGER NOT NULL,
        total_questions INTEGER NOT NULL,
        completion_seconds REAL NOT NULL DEFAULT 0,
        started_at TEXT,
        completed_at TEXT NOT NULL,
        FOREIGN KEY(assessment_id) REFERENCES assessments(id) ON DELETE CASCADE,
        FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS assessment_answers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        attempt_id INTEGER NOT NULL,
        question_id INTEGER NOT NULL,
        selected_answer TEXT NOT NULL,
        is_correct INTEGER NOT NULL,
        FOREIGN KEY(attempt_id) REFERENCES assessment_attempts(id) ON DELETE CASCADE,
        FOREIGN KEY(question_id) REFERENCES assessment_questions(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS learner_topic_performance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        course_id INTEGER NOT NULL,
        topic TEXT NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0,
        correct_answers INTEGER NOT NULL DEFAULT 0,
        accuracy REAL NOT NULL DEFAULT 0,
        strength_level TEXT NOT NULL DEFAULT 'developing',
        last_updated TEXT NOT NULL,
        UNIQUE(student_id, course_id, topic),
        FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        recipient_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        message TEXT NOT NULL,
        notification_type TEXT NOT NULL DEFAULT 'info',
        is_read INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        FOREIGN KEY(recipient_id) REFERENCES users(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_notifications_recipient
        ON notifications(recipient_id, is_read, created_at);
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sender_id INTEGER NOT NULL,
        recipient_id INTEGER NOT NULL,
        subject TEXT NOT NULL DEFAULT 'Student Query',
        message TEXT NOT NULL,
        is_read INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        FOREIGN KEY(sender_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(recipient_id) REFERENCES users(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_messages_recipient ON messages(recipient_id, is_read, created_at);

    CREATE TABLE IF NOT EXISTS learning_path_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        course_id INTEGER NOT NULL,
        reason TEXT NOT NULL,
        priority INTEGER NOT NULL DEFAULT 50,
        status TEXT NOT NULL DEFAULT 'recommended',
        created_at TEXT NOT NULL,
        FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE,
        UNIQUE(student_id, course_id)
    );

    CREATE TABLE IF NOT EXISTS daily_learning_goals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        goal_date TEXT NOT NULL,
        target_minutes INTEGER NOT NULL DEFAULT 30,
        completed_minutes INTEGER NOT NULL DEFAULT 0,
        target_checkpoints INTEGER NOT NULL DEFAULT 1,
        completed_checkpoints INTEGER NOT NULL DEFAULT 0,
        UNIQUE(student_id, goal_date),
        FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS gamification_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        event_type TEXT NOT NULL,
        points INTEGER NOT NULL DEFAULT 0,
        description TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS ai_generation_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        admin_id INTEGER,
        student_id INTEGER,
        course_id INTEGER,
        model TEXT NOT NULL,
        question_count INTEGER NOT NULL,
        prompt_context TEXT,
        status TEXT NOT NULL,
        error_message TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY(admin_id) REFERENCES users(id) ON DELETE SET NULL,
        FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE SET NULL,
        FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE SET NULL
    );
    """)

    # Existing databases from earlier versions may not have created_at.
    cols = {r[1] for r in db.execute("PRAGMA table_info(users)").fetchall()}
    if "created_at" not in cols:
        db.execute("ALTER TABLE users ADD COLUMN created_at TEXT")
        db.execute("UPDATE users SET created_at=? WHERE created_at IS NULL", (datetime.now().isoformat(),))
    if "learning_interests" not in cols:
        db.execute("ALTER TABLE users ADD COLUMN learning_interests TEXT NOT NULL DEFAULT ''")
    if "preferred_level" not in cols:
        db.execute("ALTER TABLE users ADD COLUMN preferred_level TEXT NOT NULL DEFAULT ''")
    if "preferences_json" not in cols:
        db.execute("ALTER TABLE users ADD COLUMN preferences_json TEXT NOT NULL DEFAULT '{}'")
    # Learner-generated assessments are private to that learner (NULL = course-wide, admin-created).
    if "created_for" not in {r[1] for r in db.execute("PRAGMA table_info(assessments)").fetchall()}:
        db.execute("ALTER TABLE assessments ADD COLUMN created_for INTEGER REFERENCES users(id) ON DELETE CASCADE")
    # Daily goals track real watch time in seconds; completed_minutes is derived from it.
    if "completed_seconds" not in {r[1] for r in db.execute("PRAGMA table_info(daily_learning_goals)").fetchall()}:
        db.execute("ALTER TABLE daily_learning_goals ADD COLUMN completed_seconds REAL NOT NULL DEFAULT 0")
    # Instructor-authored lesson notes, covered skills, and optional prerequisite course.
    course_cols = {r[1] for r in db.execute("PRAGMA table_info(courses)").fetchall()}
    if "lesson_notes" not in course_cols:
        db.execute("ALTER TABLE courses ADD COLUMN lesson_notes TEXT NOT NULL DEFAULT ''")
    if "skills_covered" not in course_cols:
        db.execute("ALTER TABLE courses ADD COLUMN skills_covered TEXT NOT NULL DEFAULT ''")
    if "prerequisite_course_id" not in course_cols:
        db.execute("ALTER TABLE courses ADD COLUMN prerequisite_course_id INTEGER REFERENCES courses(id) ON DELETE SET NULL")
    if "captions_url" not in course_cols:
        db.execute("ALTER TABLE courses ADD COLUMN captions_url TEXT NOT NULL DEFAULT ''")
    if "transcript" not in course_cols:
        db.execute("ALTER TABLE courses ADD COLUMN transcript TEXT NOT NULL DEFAULT ''")
    if "time_limit_seconds" not in {r[1] for r in db.execute("PRAGMA table_info(checkpoints)").fetchall()}:
        db.execute("ALTER TABLE checkpoints ADD COLUMN time_limit_seconds INTEGER NOT NULL DEFAULT 30")
    if "response_ms" not in {r[1] for r in db.execute("PRAGMA table_info(checkpoint_attempts)").fetchall()}:
        db.execute("ALTER TABLE checkpoint_attempts ADD COLUMN response_ms INTEGER")
    ai_log_cols = {r[1] for r in db.execute("PRAGMA table_info(ai_generation_logs)").fetchall()}
    if "request_type" not in ai_log_cols:
        db.execute("ALTER TABLE ai_generation_logs ADD COLUMN request_type TEXT NOT NULL DEFAULT 'assessment'")
        db.execute(
            "UPDATE ai_generation_logs SET request_type='tutor' WHERE prompt_context LIKE '[TUTOR%'"
        )
    if "latency_ms" not in ai_log_cols:
        db.execute("ALTER TABLE ai_generation_logs ADD COLUMN latency_ms INTEGER")
    if "input_tokens" not in ai_log_cols:
        db.execute("ALTER TABLE ai_generation_logs ADD COLUMN input_tokens INTEGER")
    if "output_tokens" not in ai_log_cols:
        db.execute("ALTER TABLE ai_generation_logs ADD COLUMN output_tokens INTEGER")
    if "error_category" not in ai_log_cols:
        db.execute("ALTER TABLE ai_generation_logs ADD COLUMN error_category TEXT")

    # Create the first administrator from environment variables. No demo student is created.
    admin_email = os.environ.get("ADMIN_EMAIL", "admin@adaptivelearn.local").strip().lower()
    admin_name = os.environ.get("ADMIN_NAME", "Platform Administrator")
    if not db.execute("SELECT id FROM users WHERE email=?", (admin_email,)).fetchone():
        admin_password = os.environ.get("ADMIN_PASSWORD")
        if not admin_password:
            # Never ship a guessable default; print a one-time random password instead.
            admin_password = secrets.token_urlsafe(12)
            print(f"Created admin {admin_email} with generated password: {admin_password}  (set ADMIN_PASSWORD to choose one)")
        db.execute("""INSERT INTO users(name,email,password_hash,role,skill_level,career_goal,created_at)
                      VALUES(?,?,?,?,?,?,?)""", (admin_name, admin_email, generate_password_hash(admin_password),
                      "admin", "advanced", "Learning Platform Administration", datetime.now().isoformat()))

    # Performance indexes for frequent student/course/AI lookups (safe on existing DBs).
    db.executescript("""
    CREATE INDEX IF NOT EXISTS idx_enrollments_student
        ON enrollments(student_id, course_id);
    CREATE INDEX IF NOT EXISTS idx_checkpoint_attempts_student
        ON checkpoint_attempts(student_id, correct);
    CREATE INDEX IF NOT EXISTS idx_assessment_attempts_student
        ON assessment_attempts(student_id, completed_at);
    CREATE INDEX IF NOT EXISTS idx_ai_logs_student_date
        ON ai_generation_logs(student_id, status, created_at);
    CREATE TABLE IF NOT EXISTS tutor_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER NOT NULL,
        course_id INTEGER NOT NULL,
        role TEXT NOT NULL CHECK(role IN ('user','assistant')),
        style TEXT NOT NULL DEFAULT 'balanced',
        content TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY(student_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_tutor_messages_thread
        ON tutor_messages(student_id, course_id, created_at);
    """)
    engagement.init_schema(db)
    spaced_repetition.init_schema(db)
    db.commit()


_db_ready_for = None


def ensure_database():
    """Create or migrate the database once per process (also covers `flask run`)."""
    global _db_ready_for
    if _db_ready_for != app.config["DATABASE"]:
        init_db()
        _db_ready_for = app.config["DATABASE"]


@app.before_request
def startup_database():
    ensure_database()


_last_engagement_cycle = None


@app.before_request
def engagement_autorun():
    """Run the risk/nudge cycle at most once per ENGAGEMENT_CYCLE_MINUTES.

    It is triggered only by administrator page views (and by `flask engagement-cycle`,
    which can be scheduled). Running it on a learner's own request would nudge them
    at the moment they return and inflate the measured return rate."""
    global _last_engagement_cycle
    if not app.config.get("ENGAGEMENT_AUTORUN") or session.get("role") != "admin" or request.endpoint == "static":
        return
    now = datetime.now()
    if _last_engagement_cycle and now - _last_engagement_cycle < timedelta(minutes=ENGAGEMENT_CYCLE_MINUTES):
        return
    _last_engagement_cycle = now
    try:
        engagement.run_cycle(get_db(), now, AUTO_NUDGE_LEVEL, email_sender=email_sender())
    except Exception as exc:  # never block a page because of the background job
        app.logger.warning("Engagement cycle failed: %s", exc)


# ---------------------------------------------------------------------------
# Sliding-window rate limiter & CSRF protection
# ---------------------------------------------------------------------------

_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, deque] = defaultdict(deque)


def _check_rate_limit(bucket: str, key: str, limit: int, window_seconds: int) -> bool:
    """Return True if the request is allowed; False if rate limit is exceeded."""
    if not app.config.get("RATELIMIT_ENABLED", True):
        return True
    now = time.monotonic()
    cutoff = now - window_seconds
    full_key = f"{bucket}:{key}"
    with _RATE_LOCK:
        q = _RATE_BUCKETS[full_key]
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True


def _client_ip() -> str:
    return (request.remote_addr or "unknown").strip()


CSRF_EXEMPT_ENDPOINTS = {"static"}


def _csrf_token() -> str:
    """Return (creating if needed) a per-session CSRF token."""
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(32)
    return session["_csrf_token"]


@app.before_request
def csrf_protect():
    """Reject mutating requests that do not carry a valid CSRF token."""
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    if request.endpoint in CSRF_EXEMPT_ENDPOINTS or not app.config.get("CSRF_ENABLED", True):
        return
    # fetch() calls send the token in a custom header (with or without a JSON body);
    # regular HTML forms send it as a hidden field.
    header_token = request.headers.get("X-CSRF-Token")
    token = header_token or request.form.get("_csrf_token", "")
    expected = session.get("_csrf_token", "")
    if not expected or not secrets.compare_digest(token, expected):
        if header_token is not None or request.is_json:
            return jsonify({"ok": False, "message": "Your session expired. Refresh the page and try again."}), 403
        abort(403, description="CSRF token missing or invalid.")


@app.context_processor
def inject_csrf_token():
    """Make csrf_token() available to every template automatically."""
    return {"csrf_token": _csrf_token}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        # A session can outlive a deleted/reset database user. Always verify
        # that the user still exists before allowing a protected view to run.
        if "user_id" not in session:
            return redirect(url_for("login"))
        user = current_user()
        if user is None:
            flash("Your session is no longer valid. Please sign in again.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if session.get("role") != role:
                flash("You are not authorized to access that page.", "danger")
                return redirect(url_for("index"))
            return view(*args, **kwargs)
        return wrapped
    return decorator


def current_user():
    if "user_id" not in session:
        return None
    user = get_db().execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()
    if user is None:
        session.clear()
    return user


DEFAULT_USER_PREFERENCES = {
    "font_scale": "normal",
    "high_contrast": False,
    "reduced_motion": False,
    "lang": "en",
}


def normalize_user_preferences(raw_prefs):
    base = dict(DEFAULT_USER_PREFERENCES)
    if not isinstance(raw_prefs, dict):
        return base
    fs = str(raw_prefs.get("font_scale", "normal")).strip().lower()
    if fs in {"normal", "large", "xlarge"}:
        base["font_scale"] = fs
    base["high_contrast"] = bool(raw_prefs.get("high_contrast", False))
    base["reduced_motion"] = bool(raw_prefs.get("reduced_motion", False))
    base["lang"] = i18n.normalize_lang(raw_prefs.get("lang", "en"))
    return base


def get_user_preferences(user=None):
    merged = dict(DEFAULT_USER_PREFERENCES)
    if user is not None:
        try:
            raw = user["preferences_json"] if "preferences_json" in user.keys() else "{}"
            stored = json.loads(raw or "{}")
            merged.update(normalize_user_preferences(stored))
        except (TypeError, ValueError):
            pass
    sess_prefs = session.get("ui_preferences")
    if isinstance(sess_prefs, dict):
        merged.update(normalize_user_preferences({**merged, **sess_prefs}))
    return merged


@app.context_processor
def inject_globals():
    user = current_user()
    prefs = get_user_preferences(user)
    lang = prefs["lang"]
    return {
        "current_user": user,
        "prefs": prefs,
        "lang": lang,
        "supported_langs": i18n.SUPPORTED_LANGUAGES,
        "t": lambda key, default=None: i18n.translate(lang, key, default),
    }


def record_learning_action(user_id):
    """A real learning action (not just signing in) within 48 h of a nudge counts as a successful return."""
    engagement.mark_return(get_db(), user_id)
    get_db().commit()


def update_streak(user_id):
    db = get_db()
    row = db.execute("SELECT streak,last_active FROM users WHERE id=?", (user_id,)).fetchone()
    # A stale session can point to a deleted user. Never subscript a missing row.
    if row is None:
        session.clear()
        return 0
    today = date.today()
    last = None
    if row["last_active"]:
        try:
            last = date.fromisoformat(str(row["last_active"])[:10])
        except (ValueError, TypeError):
            pass
    streak = row["streak"] or 0
    if last == today:
        return streak
    streak = streak + 1 if last == today - timedelta(days=1) else 1
    db.execute("UPDATE users SET streak=?,last_active=? WHERE id=?", (streak, today.isoformat(), user_id))
    db.commit()
    return streak


def calculate_level(score):
    if score >= 80:
        return "advanced"
    if score >= 50:
        return "intermediate"
    return "beginner"


def get_adaptive_context(student_id, course_id):
    db = get_db()
    student = db.execute("SELECT * FROM users WHERE id=? AND role='student'", (student_id,)).fetchone()
    course = db.execute("SELECT * FROM courses WHERE id=?", (course_id,)).fetchone()
    if student is None:
        raise ValueError("The selected learner no longer exists. Please choose another learner.")
    if course is None:
        raise ValueError("The selected course no longer exists.")
    history = db.execute("""SELECT score, completion_seconds, completed_at AS taken_at FROM assessment_attempts aa
                           JOIN assessments a ON a.id=aa.assessment_id
                           WHERE aa.student_id=? AND a.course_id=? ORDER BY aa.completed_at DESC LIMIT 8""", (student_id, course_id)).fetchall()
    if not history:
        history = db.execute("""SELECT score, completion_seconds, taken_at FROM quiz_results
                               WHERE student_id=? AND course_id=? ORDER BY taken_at DESC LIMIT 8""", (student_id, course_id)).fetchall()
    topics = db.execute("""SELECT topic, attempts, accuracy, strength_level FROM learner_topic_performance
                          WHERE student_id=? AND course_id=? ORDER BY accuracy ASC""", (student_id, course_id)).fetchall()
    return student, course, history, topics


def _classify_ai_error(exc: Exception) -> str:
    msg = str(exc).lower()
    if "quota" in msg or "429" in msg or "rate" in msg:
        return "rate_limit"
    if "api key" in msg or "permission" in msg or "401" in msg or "403" in msg:
        return "auth_config"
    if "validation" in msg or "json" in msg or "too few questions" in msg or "empty" in msg:
        return "invalid_output"
    if isinstance(exc, ValueError):
        return "validation_error"
    return "provider_error"


def generate_ai_quiz(student_id, course_id, count=10, difficulty="adaptive", admin_id=None, topic=""):
    if not GEMINI_SDK_AVAILABLE:
        raise RuntimeError("Google GenAI SDK is not installed. Run: pip install -r requirements.txt")
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
    if not api_key:
        raise RuntimeError("Gemini API key is not configured. Set GEMINI_API_KEY in your environment.")

    db = get_db()
    if student_id:
        student, course, history, topics = get_adaptive_context(student_id, course_id)
    else:
        course = db.execute("SELECT * FROM courses WHERE id=?", (course_id,)).fetchone()
        if course is None:
            raise ValueError("The selected course no longer exists.")
        student = {"skill_level": course["level"] or "beginner", "career_goal": course["career_target"] or "Not specified"}
        history, topics = [], []
    weak_topics = [f"{t['topic']} ({t['accuracy']:.0f}% accuracy)" for t in topics if t["accuracy"] < 70][:6]
    strong_topics = [f"{t['topic']} ({t['accuracy']:.0f}% accuracy)" for t in topics if t["accuracy"] >= 70][:6]
    history_text = "; ".join(f"{h['score']:.0f}%" for h in history) or "No previous assessments"
    focus_topic = str(topic or "").strip()
    resolved_difficulty, difficulty_rationale = adaptive_engine.resolve_adaptive_difficulty(db, student_id, course_id, difficulty)

    prompt = f"""
You are the assessment engine for an adaptive lifelong learning platform.
Generate exactly {max(5, min(int(count), 30))} high-quality multiple-choice questions.
Course: {course['title']}
Category: {course['category']}
Course level: {course['level']}
Course description: {course['description']}
Career target: {course['career_target']}
Focus topic / learning outcome: {focus_topic or 'General course coverage'}
Learner level: {student['skill_level']}
Learner career goal: {student['career_goal'] or 'Not specified'}
Previous scores: {history_text}
Weak topics to remediate: {', '.join(weak_topics) or 'Not established'}
Strong topics to extend: {', '.join(strong_topics) or 'Not established'}
Requested difficulty: {difficulty} (resolved target: {resolved_difficulty} — {difficulty_rationale})

Rules:
- Cover the course description and career target{f', prioritizing the focus topic: {focus_topic}' if focus_topic else ''}.
- Adapt difficulty to the learner; use more remediation questions for weak topics and a smaller number of stretch questions for strong topics.
- Every question must have exactly four plausible options and exactly one correct answer.
- Do not use trick wording, ambiguous answers, or duplicate questions.
- Include a concise explanation and a measurable learning objective for every question.
- Use difficulty values beginner, intermediate, or advanced.
- Return only the requested structured JSON object.
"""

    log_id = None
    t0 = time.perf_counter()
    try:
        cur = db.execute("""INSERT INTO ai_generation_logs(admin_id,student_id,course_id,model,question_count,prompt_context,status,request_type,created_at)
                            VALUES(?,?,?,?,?,?,?,?,?)""", (admin_id, student_id, course_id, GEMINI_MODEL, count, prompt[:4000], "started", "assessment", datetime.now().isoformat()))
        log_id = cur.lastrowid
        db.commit()
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config={"response_mime_type": "application/json", "response_schema": AIQuiz},
        )
        latency_ms = max(0, int((time.perf_counter() - t0) * 1000))
        usage = ai_engine._extract_usage_dict(response)
        quiz = response.parsed if getattr(response, "parsed", None) else AIQuiz.model_validate_json(response.text)
        if len(quiz.questions) < 5:
            raise RuntimeError("Gemini returned too few questions. Please regenerate the assessment.")
        if len(quiz.questions) > 30:
            quiz.questions = quiz.questions[:30]
        if log_id:
            db.execute(
                """UPDATE ai_generation_logs
                   SET status='success', latency_ms=?, input_tokens=?, output_tokens=?
                   WHERE id=?""",
                (latency_ms, usage.get("input_tokens"), usage.get("output_tokens"), log_id),
            )
            db.commit()
        return quiz
    except Exception as exc:
        latency_ms = max(0, int((time.perf_counter() - t0) * 1000))
        if log_id:
            db.execute(
                """UPDATE ai_generation_logs
                   SET status='failed', error_message=?, error_category=?, latency_ms=?
                   WHERE id=?""",
                (str(exc)[:1000], _classify_ai_error(exc), latency_ms, log_id),
            )
            db.commit()
        raise


def clean_option_text(text):
    if not text:
        return ""
    import re
    # Strip any redundant leading labels like "A)", "A.", "a:", "(A)", etc.
    cleaned = re.sub(r"^(\(?[A-Da-d0-9][\.\)\:\-]\s*)+", "", str(text).strip()).strip()
    return cleaned or str(text).strip()


@app.template_filter("clean_option")
def clean_option_filter(text):
    return clean_option_text(text)


def visible_assessment_sql(alias=""):
    """SQL filter: course-wide assessments plus the learner's own private ones."""
    p = f"{alias}." if alias else ""
    return f"({p}created_for IS NULL OR {p}created_for=?)"


def recalculate_skill_level(student_id, window=5):
    """Skill level follows the average of recent assessments, so one bad day doesn't reset a learner."""
    rows = get_db().execute("SELECT score FROM assessment_attempts WHERE student_id=? ORDER BY completed_at DESC, id DESC LIMIT ?",
                            (student_id, window)).fetchall()
    if not rows:
        return "beginner"
    return calculate_level(sum(r["score"] for r in rows) / len(rows))


def save_assessment(course_id, quiz, difficulty="adaptive", created_for=None):
    db = get_db()
    cur = db.execute("""INSERT INTO assessments(course_id,title,instructions,difficulty,question_count,generated_by,status,created_at,created_for)
                       VALUES(?,?,?,?,?,'gemini','published',?,?)""",
                     (course_id, quiz.title, quiz.instructions, difficulty, len(quiz.questions), datetime.now().isoformat(), created_for))
    assessment_id = cur.lastrowid
    for q in quiz.questions:
        answer = str(q.correct_answer).strip().upper()
        if answer not in {"A", "B", "C", "D"}:
            answer = "A"
        db.execute("""INSERT INTO assessment_questions(assessment_id,question,option_a,option_b,option_c,option_d,
                    correct_answer,explanation,difficulty,topic,learning_objective)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (assessment_id, q.question, clean_option_text(q.option_a), clean_option_text(q.option_b), clean_option_text(q.option_c),
                    clean_option_text(q.option_d), answer, q.explanation or "", q.difficulty or "intermediate", q.topic or "General", q.learning_objective or ""))
    db.commit()
    return assessment_id


@app.route("/")
def index():
    if session.get("role") == "admin":
        return redirect(url_for("admin_dashboard"))
    if session.get("role") == "student":
        return redirect(url_for("student_dashboard"))
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    form = {"name": "", "email": "", "career_goal": ""}
    if request.method == "POST":
        if not _check_rate_limit("register", _client_ip(), 5, 900):
            flash("Too many registration attempts. Please try again in a few minutes.", "danger")
            return render_template("register.html", form=form), 429
        form["name"] = request.form.get("name", "").strip()
        form["email"] = request.form.get("email", "").strip().lower()
        form["career_goal"] = request.form.get("career_goal", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(form["name"]) < 2:
            flash("Please enter your full name.", "danger")
            return render_template("register.html", form=form)
        email_pattern = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
        if not re.match(email_pattern, form["email"]):
            flash("Please enter a valid email address.", "danger")
            return render_template("register.html", form=form)
        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "danger")
            return render_template("register.html", form=form)
        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("register.html", form=form)

        try:
            db = get_db()
            db.execute(
                """INSERT INTO users(name,email,password_hash,role,career_goal,created_at)
                   VALUES(?,?,?,?,?,?)""",
                (form["name"], form["email"], generate_password_hash(password),
                 "student", form["career_goal"], datetime.now().isoformat())
            )
            db.commit()
            flash("Account created successfully. Sign in to begin your personalized learning path.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("That email is already registered. Please sign in or use another email.", "danger")
    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    form = {"email": ""}
    if request.method == "POST":
        form["email"] = request.form.get("email", "").strip().lower()
        rl_key = f"{_client_ip()}:{form['email'] or 'anon'}"
        if not _check_rate_limit("login", rl_key, 10, 900):
            flash("Too many sign-in attempts. Please wait a few minutes before trying again.", "danger")
            return render_template("login.html", form=form), 429
        password = request.form.get("password", "")
        if not form["email"] or not password:
            flash("Enter your email and password.", "danger")
            return render_template("login.html", form=form)

        user = get_db().execute("SELECT * FROM users WHERE email=?", (form["email"],)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session.permanent = True
            session["user_id"] = user["id"]
            session["role"] = user["role"]
            update_streak(user["id"])
            return redirect(url_for("index"))
        flash("Invalid email or password. Please check your credentials and try again.", "danger")
    return render_template("login.html", form=form)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


def get_student_achievements(student_id, user=None):
    """Return live achievement status and progress for the student dashboard."""
    db = get_db()
    user = user or db.execute("SELECT * FROM users WHERE id=?", (student_id,)).fetchone()
    if not user:
        return []
    checkpoint_count = db.execute(
        "SELECT COUNT(*) AS n FROM checkpoint_attempts WHERE student_id=? AND correct=1",
        (student_id,)
    ).fetchone()["n"]
    assessment_count = db.execute(
        "SELECT COUNT(*) AS n FROM assessment_attempts WHERE student_id=?", (student_id,)
    ).fetchone()["n"]
    topic_count = db.execute(
        "SELECT COUNT(*) AS n FROM learner_topic_performance WHERE student_id=?", (student_id,)
    ).fetchone()["n"]
    completed_courses = db.execute(
        "SELECT COUNT(*) AS n FROM enrollments WHERE student_id=? AND completed=1", (student_id,)
    ).fetchone()["n"]

    streak = int(user["streak"] or 0)
    skill = (user["skill_level"] or "beginner").lower()
    analytics_ready = (assessment_count + topic_count + completed_courses) > 0

    return [
        {"key":"streak_builder", "icon":"bi-fire", "title":"Streak Builder",
         "description":"Maintain a daily learning habit", "unlocked":streak >= 3,
         "progress":min(streak,3), "target":3, "progress_text":f"{min(streak,3)}/3 learning days"},
        {"key":"fast_learner", "icon":"bi-lightning-charge-fill", "title":"Fast Learner",
         "description":"Complete checkpoints actively", "unlocked":checkpoint_count >= 3,
         "progress":min(checkpoint_count,3), "target":3, "progress_text":f"{min(checkpoint_count,3)}/3 checkpoints"},
        {"key":"progress_tracker", "icon":"bi-bar-chart-fill", "title":"Progress Tracker",
         "description":"Monitor your learning analytics", "unlocked":analytics_ready,
         "progress":1 if analytics_ready else 0, "target":1,
         "progress_text":"Analytics data available" if analytics_ready else "Complete a learning activity"},
        {"key":"skill_growth", "icon":"bi-award-fill", "title":"Skill Growth",
         "description":"Advance your learning level", "unlocked":skill in {"intermediate","advanced"},
         "progress":2 if skill == "advanced" else 1 if skill == "intermediate" else 0, "target":2,
         "progress_text":"Advanced level" if skill == "advanced" else "Intermediate level" if skill == "intermediate" else "Beginner → Intermediate"}
    ]



def create_notification(recipient_id, title, message, notification_type="info"):
    """Create an in-app notification for a student or admin."""
    db = get_db()
    db.execute(
        """INSERT INTO notifications(recipient_id,title,message,notification_type,is_read,created_at)
           VALUES(?,?,?,?,0,?)""",
        (recipient_id, title, message, notification_type, datetime.now().isoformat())
    )
    db.commit()


def create_broadcast_notification(sender_id, title, message, notification_type="announcement"):
    """Send an in-app notification to every user except the sender."""
    db = get_db()
    rows = db.execute("SELECT id FROM users WHERE id<>?", (sender_id,)).fetchall()
    now = datetime.now().isoformat()
    db.executemany(
        """INSERT INTO notifications(recipient_id,title,message,notification_type,is_read,created_at)
           VALUES(?,?,?,?,0,?)""",
        [(r["id"], title, message, notification_type, now) for r in rows]
    )
    db.commit()
    return len(rows)


def get_notifications(user_id, limit=8):
    db = get_db()
    return db.execute(
        """SELECT * FROM notifications
           WHERE recipient_id=?
           ORDER BY is_read ASC, created_at DESC
           LIMIT ?""",
        (user_id, limit)
    ).fetchall()


def get_notification_count(user_id):
    return get_db().execute(
        "SELECT COUNT(*) AS n FROM notifications WHERE recipient_id=? AND is_read=0",
        (user_id,)
    ).fetchone()["n"]


@app.route("/api/notifications")
@login_required
def api_notifications():
    user_id=session["user_id"]
    rows=get_notifications(user_id, 8)
    return jsonify({
        "unread": get_notification_count(user_id),
        "notifications": [dict(r) for r in rows]
    })


@app.route("/api/search")
@login_required
def api_search():
    """Search courses, assessments, or learners (role-scoped) for the topbar search input."""
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify({"ok": True, "results": []})
    like = f"%{q[:80]}%"
    db = get_db()
    role = session.get("role")
    results = []
    if role == "admin":
        courses = db.execute(
            "SELECT id, title, category, level FROM courses WHERE title LIKE ? OR category LIKE ? OR description LIKE ? ORDER BY id DESC LIMIT 5",
            (like, like, like)
        ).fetchall()
        for c in courses:
            results.append({
                "type": "Course",
                "title": c["title"],
                "subtitle": f"{c['category']} · {c['level']}",
                "url": url_for("admin_course_edit", course_id=c["id"]),
            })
        students = db.execute(
            "SELECT id, name, email, skill_level FROM users WHERE role='student' AND (name LIKE ? OR email LIKE ? OR career_goal LIKE ?) ORDER BY id DESC LIMIT 5",
            (like, like, like)
        ).fetchall()
        for s in students:
            results.append({
                "type": "Learner",
                "title": s["name"],
                "subtitle": f"{s['email']} · {s['skill_level']}",
                "url": url_for("admin_student_detail", student_id=s["id"]),
            })
    else:
        uid = session["user_id"]
        enrolled_ids = {r["course_id"] for r in db.execute("SELECT course_id FROM enrollments WHERE student_id=?", (uid,)).fetchall()}
        courses = db.execute(
            "SELECT id, title, category, level FROM courses WHERE published=1 AND (title LIKE ? OR category LIKE ? OR description LIKE ?) ORDER BY id DESC LIMIT 6",
            (like, like, like)
        ).fetchall()
        for c in courses:
            results.append({
                "type": "Enrolled" if c["id"] in enrolled_ids else "Course",
                "title": c["title"],
                "subtitle": f"{c['category']} · {c['level']}",
                "url": url_for("learn_course", course_id=c["id"]) if c["id"] in enrolled_ids else url_for("course_catalog"),
            })
        assessments = db.execute(
            f"""SELECT a.id, a.title, c.title AS course_title FROM assessments a
                JOIN courses c ON c.id=a.course_id
                JOIN enrollments e ON e.course_id=c.id AND e.student_id=?
                WHERE a.status='published' AND {visible_assessment_sql('a')} AND a.title LIKE ?
                ORDER BY a.created_at DESC LIMIT 4""",
            (uid, uid, like)
        ).fetchall()
        for a in assessments:
            results.append({
                "type": "Assessment",
                "title": a["title"],
                "subtitle": a["course_title"],
                "url": url_for("take_assessment", assessment_id=a["id"]),
            })
    return jsonify({"ok": True, "results": results[:10]})


def sync_daily_goal(student_id):
    """Create today's adaptive micro-goal and update its checkpoint count."""
    db = get_db()
    today = date.today().isoformat()
    db.execute(
        """INSERT OR IGNORE INTO daily_learning_goals
           (student_id,goal_date,target_minutes,completed_minutes,target_checkpoints,completed_checkpoints)
           VALUES(?,?,30,0,1,0)""",
        (student_id, today)
    )
    cp = db.execute(
        """SELECT COUNT(*) AS n
           FROM checkpoint_attempts ca JOIN checkpoints c ON c.id=ca.checkpoint_id
           WHERE ca.student_id=? AND ca.correct=1 AND date(ca.attempted_at)=?""",
        (student_id, today)
    ).fetchone()["n"]
    db.execute(
        "UPDATE daily_learning_goals SET completed_checkpoints=? WHERE student_id=? AND goal_date=?",
        (cp, student_id, today)
    )
    db.commit()
    return db.execute(
        "SELECT * FROM daily_learning_goals WHERE student_id=? AND goal_date=?",
        (student_id, today)
    ).fetchone()


def build_personalized_recommendations(student_id, limit=6):
    """Explainable multi-factor recommendation engine delegated to adaptive_engine."""
    return adaptive_engine.build_recommendations(get_db(), student_id, limit)


def award_points(student_id, points, event_type, description):
    db = get_db()
    db.execute(
        "INSERT INTO gamification_events(student_id,event_type,points,description,created_at) VALUES(?,?,?,?,?)",
        (student_id, event_type, points, description, datetime.now().isoformat())
    )
    db.commit()


def get_gamification_summary(student_id):
    db = get_db()
    total = db.execute(
        "SELECT COALESCE(SUM(points),0) AS n FROM gamification_events WHERE student_id=?",
        (student_id,)
    ).fetchone()["n"]
    return {
        "points": int(total),
        "level": 1 + int(total // 100),
        "next_level": int(((total // 100) + 1) * 100),
        "progress": int(total % 100)
    }


@app.context_processor
def inject_notification_globals():
    user = current_user()
    if not user:
        return {"notifications": [], "notification_count": 0}
    return {
        "notifications": get_notifications(user["id"], 8),
        "notification_count": get_notification_count(user["id"])
    }


@app.route("/notifications/read/<int:notification_id>", methods=["POST"])
@login_required
def notification_read(notification_id):
    db = get_db()
    db.execute(
        "UPDATE notifications SET is_read=1 WHERE id=? AND recipient_id=?",
        (notification_id, session["user_id"])
    )
    db.commit()
    return jsonify({"ok": True, "unread": get_notification_count(session["user_id"])})


@app.route("/notifications/read-all", methods=["POST"])
@login_required
def notifications_read_all():
    db = get_db()
    db.execute("UPDATE notifications SET is_read=1 WHERE recipient_id=?", (session["user_id"],))
    db.commit()
    return jsonify({"ok": True})


@app.route("/notifications/send", methods=["POST"])
@login_required
@role_required("admin")
def admin_send_notification():
    title = request.form.get("title", "").strip()
    message = request.form.get("message", "").strip()
    target = (request.form.get("target", "students") or "students").strip().lower()
    kind = request.form.get("notification_type", "announcement")
    if not title or not message:
        flash("Notification title and message are required.", "danger")
        return redirect(url_for("admin_dashboard"))

    db = get_db()
    if target in {"all", "everyone_except_me", "everyone except me", "except_me"}:
        # Explicitly exclude the sender and deliver to every other account.
        rows = db.execute("SELECT id FROM users WHERE id <> ?", (session["user_id"],)).fetchall()
    else:
        # All students means students only, never other administrators.
        rows = db.execute("SELECT id FROM users WHERE role='student'").fetchall()

    now = datetime.now().isoformat()
    db.executemany(
        """INSERT INTO notifications(recipient_id,title,message,notification_type,is_read,created_at)
           VALUES(?,?,?,?,0,?)""",
        [(r["id"], title, message, kind, now) for r in rows]
    )
    db.commit()
    flash(f"Notification sent to {len(rows)} user(s).", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/notifications/clear", methods=["POST"])
@login_required
@role_required("admin")
def admin_notifications_clear():
    db = get_db()
    db.execute(
        """DELETE FROM notifications
           WHERE recipient_id=? AND is_read=1""",
        (session["user_id"],)
    )
    db.commit()
    flash("Read notifications cleared.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/student/learning-path")
@login_required
@role_required("student")
def student_learning_path():
    db = get_db()
    student_id = session["user_id"]
    goal = sync_daily_goal(student_id)
    recommendations = build_personalized_recommendations(student_id, 12)
    adaptive_summary = adaptive_engine.analyze_learner_performance(db, student_id)
    skill_gaps = adaptive_engine.analyze_skill_gaps(db, student_id)
    roadmap = adaptive_engine.build_career_roadmap(db, student_id)
    return render_template(
        "learning_path.html",
        user=current_user(), goal=goal, recommendations=recommendations,
        adaptive_summary=adaptive_summary,
        skill_gaps=skill_gaps, roadmap=roadmap,
        gamification=get_gamification_summary(student_id)
    )


@app.route("/student/profile", methods=["GET", "POST"])
@login_required
@role_required("student")
def student_profile():
    db = get_db()
    user = current_user()
    skill_gaps = adaptive_engine.analyze_skill_gaps(db, user["id"])
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        career_goal = request.form.get("career_goal", "").strip()[:160]
        learning_interests = request.form.get("learning_interests", "").strip()[:300]
        preferred_level = request.form.get("preferred_level", "").strip().lower()
        if len(name) < 2:
            flash("Please enter your full name (at least 2 characters).", "danger")
            return render_template("student_profile.html", user=user, skill_gaps=skill_gaps), 400
        if preferred_level and preferred_level not in LEVELS:
            flash("Choose a valid preferred learning level.", "danger")
            return render_template("student_profile.html", user=user, skill_gaps=skill_gaps), 400
        db.execute(
            """UPDATE users SET name=?, career_goal=?, learning_interests=?, preferred_level=?
               WHERE id=?""",
            (name, career_goal, learning_interests, preferred_level, user["id"]),
        )
        db.commit()
        flash("Learning profile and career preferences updated.", "success")
        return redirect(url_for("student_profile"))
    return render_template("student_profile.html", user=user, skill_gaps=skill_gaps)


@app.route("/api/preferences", methods=["POST"])
def api_preferences():
    data = request.get_json(silent=True) or {}
    user = current_user()
    current = get_user_preferences(user)
    if "font_scale" in data:
        fs = str(data["font_scale"]).strip().lower()
        if fs not in {"normal", "large", "xlarge"}:
            return jsonify({"error": "Invalid font_scale value."}), 400
        current["font_scale"] = fs
    if "high_contrast" in data:
        current["high_contrast"] = bool(data["high_contrast"])
    if "reduced_motion" in data:
        current["reduced_motion"] = bool(data["reduced_motion"])
    if "lang" in data:
        lang_code = str(data["lang"]).strip().lower()
        if lang_code not in i18n.SUPPORTED_LANGUAGES:
            return jsonify({"error": "Unsupported language."}), 400
        current["lang"] = lang_code

    normalized = normalize_user_preferences(current)
    session["ui_preferences"] = normalized
    if user is not None:
        db = get_db()
        db.execute(
            "UPDATE users SET preferences_json=? WHERE id=?",
            (json.dumps(normalized), user["id"]),
        )
        db.commit()
    return jsonify({"ok": True, "preferences": normalized})



@app.route("/student/dashboard")
@login_required
@role_required("student")
def student_dashboard():
    db = get_db(); user = current_user()
    enrollments = db.execute("""SELECT e.*,c.title,c.category,c.level,c.description,c.video_url
        FROM enrollments e JOIN courses c ON c.id=e.course_id WHERE e.student_id=? ORDER BY e.enrolled_at DESC""", (user["id"],)).fetchall()
    recommendations = build_personalized_recommendations(user["id"], 6)
    adaptive_summary = adaptive_engine.analyze_learner_performance(db, user["id"])
    goal = sync_daily_goal(user["id"])
    gamification = get_gamification_summary(user["id"])
    weak_topics = db.execute(
        """SELECT topic,accuracy,strength_level FROM learner_topic_performance
           WHERE student_id=? ORDER BY accuracy ASC LIMIT 4""",
        (user["id"],)
    ).fetchall()
    stats = db.execute("""SELECT
        (SELECT COUNT(*) FROM enrollments WHERE student_id=?) enrolled,
        (SELECT COUNT(*) FROM enrollments WHERE student_id=? AND completed=1) completed,
        (SELECT COALESCE(AVG(score),0) FROM assessment_attempts WHERE student_id=?) avg_score,
        (SELECT COUNT(*) FROM attendance WHERE student_id=? AND status='present') attendance_count,
        (SELECT COUNT(*) FROM assessment_attempts WHERE student_id=?) assessments""",
        (user["id"], user["id"], user["id"], user["id"], user["id"])).fetchone()
    achievements = get_student_achievements(user["id"], user)
    unlocked_achievements = sum(1 for a in achievements if a["unlocked"])
    review_summary = spaced_repetition.get_review_summary(db, user["id"])
    return render_template("student_dashboard.html", user=user, enrollments=enrollments,
                           recommendations=recommendations, adaptive_summary=adaptive_summary,
                           stats=stats, goal=goal,
                           gamification=gamification, weak_topics=weak_topics,
                           review_summary=review_summary,
                           achievements=achievements, unlocked_achievements=unlocked_achievements)

@app.route("/analytics")
@login_required
@role_required("student")
def analytics():
    """Personal learning analytics for the authenticated student."""
    db = get_db()
    student_id = session["user_id"]
    results = db.execute("""
        SELECT aa.score, aa.completion_seconds, aa.completed_at AS taken_at, c.title AS course_title
        FROM assessment_attempts aa
        JOIN assessments a ON a.id = aa.assessment_id
        JOIN courses c ON c.id = a.course_id
        WHERE aa.student_id = ?
        ORDER BY aa.completed_at DESC
        LIMIT 20
    """, (student_id,)).fetchall()
    if not results:
        results = db.execute("""
            SELECT qr.score, qr.completion_seconds, qr.taken_at, c.title AS course_title
            FROM quiz_results qr
            JOIN courses c ON c.id = qr.course_id
            WHERE qr.student_id = ?
            ORDER BY qr.taken_at DESC
            LIMIT 20
        """, (student_id,)).fetchall()
    attendance = db.execute("""
        SELECT a.attendance_date, a.status, c.title
        FROM attendance a
        JOIN courses c ON c.id = a.course_id
        WHERE a.student_id = ?
        ORDER BY a.attendance_date DESC
        LIMIT 50
    """, (student_id,)).fetchall()
    topics = db.execute("""
        SELECT topic, accuracy, strength_level
        FROM learner_topic_performance
        WHERE student_id = ?
        ORDER BY accuracy ASC
    """, (student_id,)).fetchall()
    review_summary = spaced_repetition.get_review_summary(db, student_id)
    since_14d = (datetime.now() - timedelta(days=14)).isoformat()
    review_logs_recent = db.execute(
        """SELECT substr(reviewed_at, 1, 10) AS review_date,
                  COUNT(*) AS count,
                  SUM(CASE WHEN quality >= 3 THEN 1 ELSE 0 END) AS remembered
           FROM review_logs
           WHERE student_id=? AND reviewed_at >= ?
           GROUP BY substr(reviewed_at, 1, 10)
           ORDER BY review_date ASC""",
        (student_id, since_14d),
    ).fetchall()
    return render_template(
        "analytics.html",
        user=current_user(),
        results=results,
        attendance=attendance,
        topics=topics,
        review_summary=review_summary,
        review_activity=[dict(r) for r in review_logs_recent],
    )


@app.route("/courses")
@login_required
@role_required("student")
def course_catalog():
    courses = get_db().execute("SELECT * FROM courses WHERE published=1 ORDER BY id DESC").fetchall()
    return render_template("courses.html", courses=courses)


@app.route("/student/enroll/<int:course_id>", methods=["POST"])
@login_required
@role_required("student")
def enroll(course_id):
    db = get_db(); course = db.execute("SELECT * FROM courses WHERE id=? AND published=1", (course_id,)).fetchone()
    if not course:
        flash("Course not available.", "danger"); return redirect(url_for("course_catalog"))
    try:
        db.execute("INSERT INTO enrollments(student_id,course_id,enrolled_at) VALUES(?,?,?)", (session["user_id"], course_id, datetime.now().isoformat()))
        db.commit(); update_streak(session["user_id"]); record_learning_action(session["user_id"]); flash("Course added to your learning plan.", "success")
    except sqlite3.IntegrityError:
        flash("You are already enrolled in this course.", "info")
    return redirect(url_for("student_dashboard"))


def extract_youtube_id(url: str) -> str | None:
    """Return the 11-character YouTube video ID if url points to YouTube, else None."""
    if not url:
        return None
    m = re.search(
        r"(?:youtube\.com/(?:watch\?v=|embed/|shorts/)|youtu\.be/)([A-Za-z0-9_-]{11})",
        str(url).strip(),
        re.I,
    )
    return m.group(1) if m else None


@app.route("/student/course/<int:course_id>")
@login_required
@role_required("student")
def learn_course(course_id):
    db = get_db()
    # Select course columns explicitly: `e.*,c.*` made course['id'] resolve to the enrollment id.
    enrollment = db.execute("""SELECT c.*, e.progress, e.completed, e.last_watched, e.enrolled_at
                               FROM enrollments e JOIN courses c ON c.id=e.course_id
                               WHERE e.student_id=? AND e.course_id=?""", (session["user_id"], course_id)).fetchone()
    if not enrollment:
        flash("Enroll in this course first.", "warning"); return redirect(url_for("course_catalog"))
    checkpoints = db.execute("SELECT * FROM checkpoints WHERE course_id=? ORDER BY timestamp_seconds", (course_id,)).fetchall()
    attempts = db.execute("""SELECT ca.*,cp.timestamp_seconds FROM checkpoint_attempts ca JOIN checkpoints cp ON cp.id=ca.checkpoint_id
                            WHERE ca.student_id=? AND cp.course_id=?""", (session["user_id"], course_id)).fetchall()
    passed_ids = [a["checkpoint_id"] for a in attempts if a["correct"]]
    assessments = db.execute(f"""SELECT * FROM assessments WHERE course_id=? AND status='published'
                                AND {visible_assessment_sql()} ORDER BY created_at DESC""",
                             (course_id, session["user_id"])).fetchall()
    youtube_id = extract_youtube_id(enrollment["video_url"] or "")
    return render_template("learn.html", course=enrollment, checkpoints=checkpoints, attempts=attempts,
                           passed_ids=passed_ids, assessments=assessments, youtube_id=youtube_id)


@app.route("/api/checkpoint", methods=["POST"])
@login_required
@role_required("student")
def checkpoint():
    data = request.get_json(silent=True) or {}; checkpoint_id = data.get("checkpoint_id"); answer = str(data.get("answer", "")).upper()
    try:
        raw_ms = data.get("response_ms")
        response_ms = max(0, min(600000, int(raw_ms))) if raw_ms is not None else None
    except (TypeError, ValueError):
        response_ms = None
    db = get_db(); cp = db.execute("SELECT * FROM checkpoints WHERE id=?", (checkpoint_id,)).fetchone()
    if not cp: return jsonify({"ok": False, "message": "Checkpoint not found."}), 404
    student_id = session["user_id"]
    if not db.execute("SELECT 1 FROM enrollments WHERE student_id=? AND course_id=?", (student_id, cp["course_id"])).fetchone():
        return jsonify({"ok": False, "message": "Enroll in this course first."}), 403
    existing = db.execute("SELECT * FROM checkpoint_attempts WHERE student_id=? AND checkpoint_id=?", (student_id, cp["id"])).fetchone()
    already_passed = bool(existing and existing["correct"])
    correct = already_passed or answer == cp["correct_option"].upper()
    now = datetime.now().isoformat()
    # Only the first correct answer counts as "newly passed"; wrong answers can be retried.
    newly_passed = correct and not already_passed
    if existing is None:
        db.execute("INSERT INTO checkpoint_attempts(student_id,checkpoint_id,correct,attempted_at,response_ms) VALUES(?,?,?,?,?)",
                   (student_id, cp["id"], int(correct), now, response_ms))
    elif newly_passed:
        db.execute("UPDATE checkpoint_attempts SET correct=1, attempted_at=?, response_ms=COALESCE(?, response_ms) WHERE id=?",
                   (now, response_ms, existing["id"]))
    if newly_passed:
        # Gamification + automated attendance: a verified checkpoint is both
        # a learning event and the attendance trigger. Points are awarded once per checkpoint.
        award_points(student_id, 10, "checkpoint", f"Completed video checkpoint #{cp['id']} successfully.")
        sync_daily_goal(student_id)
    if correct:
        db.execute("INSERT OR IGNORE INTO attendance(student_id,course_id,attendance_date,status) VALUES(?,?,?,'present')", (student_id, cp["course_id"], date.today().isoformat()))
        update_streak(student_id)
    record_learning_action(student_id)
    db.commit()
    completed = db.execute("""SELECT COUNT(*) n FROM checkpoint_attempts ca JOIN checkpoints cp ON cp.id=ca.checkpoint_id
                              WHERE ca.student_id=? AND cp.course_id=? AND ca.correct=1""", (session["user_id"], cp["course_id"])).fetchone()["n"]
    total = db.execute("SELECT COUNT(*) n FROM checkpoints WHERE course_id=?", (cp["course_id"],)).fetchone()["n"]
    return jsonify({"ok": correct, "message": "Correct! You may continue." if correct else "Incorrect answer. Try again.", "attendance_marked": bool(correct), "completed_checkpoints": completed, "total_checkpoints": total})


@app.route("/api/progress/<int:course_id>", methods=["POST"])
@login_required
@role_required("student")
def update_progress(course_id):
    data = request.get_json(silent=True) or {}
    try:
        progress = max(0.0, min(100.0, float(data.get("progress", 0))))
        watched = max(0.0, float(data.get("watched_seconds", 0)))
        # Real playback time since the last report (seeking is not counted by the client).
        played = max(0.0, min(MAX_PLAYBACK_REPORT_SECONDS, float(data.get("played_seconds", 0))))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "message": "Invalid progress data."}), 400
    student_id = session["user_id"]
    db = get_db()
    enrollment = db.execute("SELECT progress, completed FROM enrollments WHERE student_id=? AND course_id=?", (student_id, course_id)).fetchone()
    if not enrollment:
        return jsonify({"ok": False, "message": "Enroll in this course first."}), 403
    # Progress never goes backwards when a learner rewatches earlier parts.
    progress = max(progress, enrollment["progress"] or 0)
    was_completed = bool(enrollment["completed"])
    total_cp = db.execute("SELECT COUNT(*) n FROM checkpoints WHERE course_id=?", (course_id,)).fetchone()["n"]
    passed_cp = db.execute("""SELECT COUNT(*) n FROM checkpoint_attempts ca JOIN checkpoints cp ON cp.id=ca.checkpoint_id
                              WHERE ca.student_id=? AND cp.course_id=? AND ca.correct=1""", (student_id, course_id)).fetchone()["n"]
    # Verified learning: watching to the end is not enough; every checkpoint must be passed.
    completed = progress >= 95 and passed_cp >= total_cp
    db.execute("UPDATE enrollments SET progress=?,last_watched=?,completed=MAX(completed,?) WHERE student_id=? AND course_id=?",
               (progress, watched, int(completed), student_id, course_id))
    if played > 0:
        sync_daily_goal(student_id)
        db.execute("""UPDATE daily_learning_goals SET completed_seconds=completed_seconds+?,
                      completed_minutes=CAST((completed_seconds+?)/60 AS INTEGER)
                      WHERE student_id=? AND goal_date=?""", (played, played, student_id, date.today().isoformat()))
    if completed and not was_completed:
        award_points(student_id, 50, "course_complete", f"Completed course #{course_id} with all checkpoints verified.")
        create_notification(student_id, "Course completed", "You finished the course and passed every checkpoint. Great work!", "success")
    db.commit(); update_streak(student_id)
    if played > 0:
        record_learning_action(student_id)
    return jsonify({"ok": True, "progress": progress, "completed": bool(completed or was_completed),
                    "checkpoints_passed": passed_cp, "checkpoints_total": total_cp})


# ---------------- AI ASSESSMENTS ----------------

@app.route("/api/student/course/<int:course_id>/generate-assessment", methods=["POST"])
@login_required
@role_required("student")
def student_generate_assessment(course_id):
    db = get_db(); student_id = session["user_id"]
    enrolled = db.execute("SELECT 1 FROM enrollments WHERE student_id=? AND course_id=?", (student_id, course_id)).fetchone()
    if not enrolled:
        return jsonify({"ok": False, "message": "Enroll in this course first."}), 403
    data = request.get_json(silent=True) or {}
    try:
        count = max(5, min(30, int(data.get("question_count", 10))))
    except (TypeError, ValueError):
        count = 10
    difficulty = str(data.get("difficulty", "adaptive"))
    if difficulty not in DIFFICULTIES:
        difficulty = "adaptive"
    since = (datetime.now() - timedelta(days=1)).isoformat()
    used = db.execute("""SELECT COUNT(*) n FROM ai_generation_logs
                         WHERE student_id=? AND admin_id IS NULL AND status<>'failed' AND created_at>=?
                           AND (prompt_context IS NULL OR prompt_context NOT LIKE '[TUTOR%')""",
                      (student_id, since)).fetchone()["n"]
    if used >= STUDENT_AI_DAILY_LIMIT:
        return jsonify({"ok": False, "message": f"You've reached today's limit of {STUDENT_AI_DAILY_LIMIT} AI quizzes. Retake an existing quiz or try again tomorrow."}), 429
    try:
        quiz = generate_ai_quiz(student_id, course_id, count, difficulty)
        assessment_id = save_assessment(course_id, quiz, difficulty, created_for=student_id)
        return jsonify({"ok": True, "assessment_id": assessment_id, "question_count": len(quiz.questions)})
    except (ValueError, RuntimeError) as exc:
        return jsonify({"ok": False, "message": str(exc)}), 500
    except Exception:
        app.logger.exception("Unexpected error during student AI assessment generation")
        return jsonify({"ok": False, "message": "Unable to generate AI assessment right now. Please try again later."}), 500


def generate_tutor_reply(context, history, user_message, style="balanced"):
    """Wrapper around ai_engine.generate_tutor_reply for clean testing and model wiring."""
    return ai_engine.generate_tutor_reply(
        genai_module=genai,
        sdk_available=GEMINI_SDK_AVAILABLE,
        model_name=GEMINI_MODEL,
        context=context,
        history=history,
        user_message=user_message,
        style=style,
    )


def _tutor_usage_last_24h(db, student_id):
    since = (datetime.now() - timedelta(days=1)).isoformat()
    return db.execute(
        """SELECT COUNT(*) n FROM ai_generation_logs
           WHERE student_id=? AND admin_id IS NULL AND status<>'failed'
             AND prompt_context LIKE '[TUTOR%' AND created_at>=?""",
        (student_id, since),
    ).fetchone()["n"]


@app.route("/api/student/course/<int:course_id>/tutor", methods=["GET", "POST", "DELETE"])
@login_required
@role_required("student")
def student_course_tutor(course_id):
    """Course-aware conversational AI Tutor isolated per student and enrolled course."""
    db = get_db()
    student_id = session["user_id"]
    course = db.execute("SELECT id, title, lesson_notes FROM courses WHERE id=?", (course_id,)).fetchone()
    if not course:
        return jsonify({"ok": False, "message": "Course not found."}), 404
    enrolled = db.execute("SELECT 1 FROM enrollments WHERE student_id=? AND course_id=?", (student_id, course_id)).fetchone()
    if not enrolled:
        return jsonify({"ok": False, "message": "Enroll in this course first."}), 403

    if request.method == "GET":
        rows = db.execute(
            """SELECT id, role, style, content, created_at FROM tutor_messages
               WHERE student_id=? AND course_id=? ORDER BY id ASC LIMIT 50""",
            (student_id, course_id),
        ).fetchall()
        used = _tutor_usage_last_24h(db, student_id)
        return jsonify({
            "ok": True,
            "messages": [dict(r) for r in rows],
            "remaining_today": max(0, STUDENT_TUTOR_DAILY_LIMIT - used),
            "daily_limit": STUDENT_TUTOR_DAILY_LIMIT,
            "has_lesson_notes": bool((course["lesson_notes"] or "").strip()),
        })

    if request.method == "DELETE":
        db.execute("DELETE FROM tutor_messages WHERE student_id=? AND course_id=?", (student_id, course_id))
        db.commit()
        return jsonify({"ok": True})

    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()
    if not message:
        return jsonify({"ok": False, "message": "Please enter a question for the AI Tutor."}), 400
    if len(message) > 2000:
        return jsonify({"ok": False, "message": "Question is too long (maximum 2000 characters)."}), 400

    style = str(data.get("style", "balanced")).strip().lower()
    if style not in ai_engine.TUTOR_STYLES:
        style = "balanced"

    used = _tutor_usage_last_24h(db, student_id)
    if used >= STUDENT_TUTOR_DAILY_LIMIT:
        return jsonify({
            "ok": False,
            "message": f"You have reached today's AI Tutor limit of {STUDENT_TUTOR_DAILY_LIMIT} messages. Try again tomorrow.",
        }), 429

    history = [dict(r) for r in db.execute(
        """SELECT role, content FROM tutor_messages
           WHERE student_id=? AND course_id=? ORDER BY id DESC LIMIT 12""",
        (student_id, course_id),
    ).fetchall()][::-1]
    context = ai_engine.build_tutor_context(db, student_id, course_id)

    log_id = None
    now = datetime.now().isoformat()
    t0 = time.perf_counter()
    try:
        cur = db.execute(
            """INSERT INTO ai_generation_logs(admin_id,student_id,course_id,model,question_count,prompt_context,status,request_type,created_at)
               VALUES(NULL,?,?,?,?,?,?,?,?)""",
            (student_id, course_id, GEMINI_MODEL, 1, f"[TUTOR:{style}] {message[:500]}", "started", "tutor", now),
        )
        log_id = cur.lastrowid
        db.commit()

        reply_text = generate_tutor_reply(context, history, message, style=style)
        latency_ms = max(0, int((time.perf_counter() - t0) * 1000))
        usage = getattr(reply_text, "usage", None) or {}

        u_cur = db.execute(
            """INSERT INTO tutor_messages(student_id,course_id,role,style,content,created_at)
               VALUES(?,?,'user',?,?,?)""",
            (student_id, course_id, style, message, now),
        )
        reply_time = datetime.now().isoformat()
        a_cur = db.execute(
            """INSERT INTO tutor_messages(student_id,course_id,role,style,content,created_at)
               VALUES(?,?,'assistant',?,?,?)""",
            (student_id, course_id, style, str(reply_text), reply_time),
        )
        db.execute(
            """UPDATE ai_generation_logs
               SET status='success', latency_ms=?, input_tokens=?, output_tokens=?
               WHERE id=?""",
            (latency_ms, usage.get("input_tokens"), usage.get("output_tokens"), log_id),
        )
        db.commit()
        update_streak(student_id)
        record_learning_action(student_id)

        return jsonify({
            "ok": True,
            "user_message": {"id": u_cur.lastrowid, "role": "user", "style": style, "content": message, "created_at": now},
            "assistant_message": {"id": a_cur.lastrowid, "role": "assistant", "style": style, "content": str(reply_text), "created_at": reply_time},
            "remaining_today": max(0, STUDENT_TUTOR_DAILY_LIMIT - (used + 1)),
        })
    except (ValueError, RuntimeError) as exc:
        latency_ms = max(0, int((time.perf_counter() - t0) * 1000))
        if log_id:
            db.execute(
                """UPDATE ai_generation_logs
                   SET status='failed', error_message=?, error_category=?, latency_ms=?
                   WHERE id=?""",
                (str(exc)[:1000], _classify_ai_error(exc), latency_ms, log_id),
            )
            db.commit()
        return jsonify({"ok": False, "message": str(exc)}), 500
    except Exception as exc:
        latency_ms = max(0, int((time.perf_counter() - t0) * 1000))
        if log_id:
            db.execute(
                """UPDATE ai_generation_logs
                   SET status='failed', error_message=?, error_category=?, latency_ms=?
                   WHERE id=?""",
                (str(exc)[:1000], _classify_ai_error(exc), latency_ms, log_id),
            )
            db.commit()
        app.logger.exception("Unexpected AI Tutor error")
        return jsonify({"ok": False, "message": "AI Tutor is temporarily unavailable. Please try again later."}), 500


@app.route("/student/assessments/<int:course_id>")
@login_required
@role_required("student")
def student_assessments(course_id):
    db = get_db(); student_id = session["user_id"]
    enrolled = db.execute("SELECT 1 FROM enrollments WHERE student_id=? AND course_id=?", (student_id, course_id)).fetchone()
    if not enrolled: flash("Enroll in the course before taking an assessment.", "warning"); return redirect(url_for("course_catalog"))
    course = db.execute("SELECT * FROM courses WHERE id=?", (course_id,)).fetchone()
    assessments = db.execute(f"SELECT * FROM assessments WHERE course_id=? AND status='published' AND {visible_assessment_sql()} ORDER BY created_at DESC",
                             (course_id, student_id)).fetchall()
    attempts = db.execute("SELECT * FROM assessment_attempts WHERE student_id=? AND assessment_id IN (SELECT id FROM assessments WHERE course_id=?) ORDER BY completed_at DESC", (student_id, course_id)).fetchall()
    return render_template("student_assessments.html", course=course, assessments=assessments, attempts=attempts, user=current_user())


@app.route("/student/assessment/<int:assessment_id>")
@login_required
@role_required("student")
def take_assessment(assessment_id):
    db = get_db(); student_id = session["user_id"]
    assessment = db.execute(f"""SELECT a.*,c.title course_title,c.id course_id FROM assessments a JOIN courses c ON c.id=a.course_id
                               WHERE a.id=? AND a.status='published' AND {visible_assessment_sql('a')}""", (assessment_id, student_id)).fetchone()
    if not assessment or not db.execute("SELECT 1 FROM enrollments WHERE student_id=? AND course_id=?", (student_id, assessment["course_id"])).fetchone():
        flash("Assessment unavailable.", "danger"); return redirect(url_for("student_dashboard"))
    questions = db.execute("SELECT id,question,option_a,option_b,option_c,option_d,difficulty,topic FROM assessment_questions WHERE assessment_id=? ORDER BY id", (assessment_id,)).fetchall()
    starts = session.get("assessment_starts", {})
    starts[str(assessment_id)] = datetime.now().isoformat()
    session["assessment_starts"] = starts
    session.modified = True
    return render_template("take_assessment.html", assessment=assessment, questions=questions)


@app.route("/api/assessment/<int:assessment_id>/submit", methods=["POST"])
@login_required
@role_required("student")
def submit_assessment(assessment_id):
    data = request.get_json(silent=True) or {}
    answers = data.get("answers", {})
    if not isinstance(answers, dict):
        return jsonify({"ok": False, "message": "Invalid answers."}), 400
    try:
        client_seconds = max(0.0, min(14400.0, float(data.get("completion_seconds", 0))))
    except (TypeError, ValueError):
        client_seconds = 0.0
    starts = session.get("assessment_starts", {})
    started_at_iso = starts.pop(str(assessment_id), None)
    if started_at_iso is not None:
        session["assessment_starts"] = starts
        session.modified = True
    now_dt = datetime.now()
    completion_seconds = client_seconds
    if started_at_iso:
        try:
            server_seconds = max(0.0, min(14400.0, (now_dt - datetime.fromisoformat(started_at_iso)).total_seconds()))
            completion_seconds = round(server_seconds, 1)
        except ValueError:
            pass
    db = get_db()
    assessment = db.execute(f"SELECT * FROM assessments WHERE id=? AND status='published' AND {visible_assessment_sql()}",
                            (assessment_id, session["user_id"])).fetchone()
    if not assessment: return jsonify({"ok": False, "message": "Assessment not found."}), 404
    if not db.execute("SELECT 1 FROM enrollments WHERE student_id=? AND course_id=?", (session["user_id"], assessment["course_id"])).fetchone():
        return jsonify({"ok": False, "message": "Enroll in this course first."}), 403
    questions = db.execute("SELECT * FROM assessment_questions WHERE assessment_id=? ORDER BY id", (assessment_id,)).fetchall()
    if not questions: return jsonify({"ok": False, "message": "This assessment has no questions."}), 400
    correct_count = 0; answer_rows = []; sm2_items = []
    topic_stats = {}
    for q in questions:
        selected = str(answers.get(str(q["id"])) or answers.get(q["id"]) or "").upper()
        is_correct = selected == q["correct_answer"].upper()
        correct_count += int(is_correct)
        answer_rows.append((q["id"], selected or "-", int(is_correct)))
        topic = q["topic"] or "General"
        sm2_items.append((q["id"], topic, is_correct))
        topic_stats.setdefault(topic, [0, 0]); topic_stats[topic][0] += 1; topic_stats[topic][1] += int(is_correct)
    score = round(correct_count / len(questions) * 100, 2)
    now = now_dt.isoformat()
    cur = db.execute("""INSERT INTO assessment_attempts(assessment_id,student_id,score,correct_answers,total_questions,completion_seconds,started_at,completed_at)
                       VALUES(?,?,?,?,?,?,?,?)""", (assessment_id, session["user_id"], score, correct_count, len(questions), completion_seconds, started_at_iso, now))
    attempt_id = cur.lastrowid
    for qid, selected, ok in answer_rows:
        db.execute("INSERT INTO assessment_answers(attempt_id,question_id,selected_answer,is_correct) VALUES(?,?,?,?)", (attempt_id, qid, selected, ok))
    for topic, (attempts_n, correct_n) in topic_stats.items():
        accuracy = round(correct_n / attempts_n * 100, 2)
        strength = "strong" if accuracy >= 80 else "developing" if accuracy >= 60 else "needs_focus"
        existing = db.execute("SELECT id,attempts,correct_answers FROM learner_topic_performance WHERE student_id=? AND course_id=? AND topic=?", (session["user_id"], assessment["course_id"], topic)).fetchone()
        if existing:
            total_attempts = existing["attempts"] + attempts_n; total_correct = existing["correct_answers"] + correct_n; total_accuracy = round(total_correct / total_attempts * 100, 2)
            db.execute("UPDATE learner_topic_performance SET attempts=?,correct_answers=?,accuracy=?,strength_level=?,last_updated=? WHERE id=?", (total_attempts,total_correct,total_accuracy,"strong" if total_accuracy>=80 else "developing" if total_accuracy>=60 else "needs_focus",now,existing["id"]))
        else:
            db.execute("INSERT INTO learner_topic_performance(student_id,course_id,topic,attempts,correct_answers,accuracy,strength_level,last_updated) VALUES(?,?,?,?,?,?,?,?)", (session["user_id"],assessment["course_id"],topic,attempts_n,correct_n,accuracy,strength,now))
    db.execute("INSERT INTO quiz_results(student_id,course_id,score,completion_seconds,taken_at) VALUES(?,?,?,?,?)", (session["user_id"], assessment["course_id"], score, completion_seconds, now))
    spaced_repetition.enqueue_from_assessment(db, session["user_id"], assessment["course_id"], sm2_items)
    new_level = recalculate_skill_level(session["user_id"])
    db.execute("UPDATE users SET skill_level=? WHERE id=?", (new_level, session["user_id"]))
    award_points(session["user_id"], max(5, int(score // 10)), "assessment", f"Completed an AI assessment with a {score:.0f}% score.")
    create_notification(session["user_id"], "Assessment analyzed", f"Your latest score is {score:.0f}%. Your personalized learning path has been refreshed.", "success")
    db.commit(); update_streak(session["user_id"]); record_learning_action(session["user_id"])
    return jsonify({"ok": True, "score": score, "correct": correct_count, "total": len(questions), "skill_level": new_level, "attempt_id": attempt_id})


@app.route("/student/assessment/result/<int:attempt_id>")
@login_required
@role_required("student")
def assessment_result(attempt_id):
    db = get_db(); attempt = db.execute("""SELECT aa.*,a.title,a.course_id,c.title course_title FROM assessment_attempts aa
        JOIN assessments a ON a.id=aa.assessment_id JOIN courses c ON c.id=a.course_id WHERE aa.id=? AND aa.student_id=?""", (attempt_id,session["user_id"])).fetchone()
    if not attempt: flash("Result not found.", "danger"); return redirect(url_for("student_dashboard"))
    answers = db.execute("""SELECT aq.question,aq.option_a,aq.option_b,aq.option_c,aq.option_d,aq.correct_answer,aq.explanation,aq.topic,aq.learning_objective,asw.selected_answer,asw.is_correct
        FROM assessment_answers asw JOIN assessment_questions aq ON aq.id=asw.question_id WHERE asw.attempt_id=? ORDER BY aq.id""", (attempt_id,)).fetchall()
    topics = db.execute("SELECT topic,accuracy,strength_level FROM learner_topic_performance WHERE student_id=? AND course_id=? ORDER BY accuracy ASC", (session["user_id"],attempt["course_id"])).fetchall()
    return render_template("assessment_result.html", attempt=attempt, answers=answers, topics=topics, user=current_user())


@app.route("/student/reviews")
@login_required
@role_required("student")
def student_reviews():
    db = get_db()
    student_id = session["user_id"]
    due_raw = spaced_repetition.get_due_reviews(db, student_id)
    # Strip answer keys before sending to client; verification occurs via POST /check
    due_items = [
        {
            "id": r["id"],
            "course_id": r["course_id"],
            "course_title": r["course_title"],
            "topic": r["topic"],
            "difficulty": r["difficulty"],
            "question": r["question"],
            "option_a": r["option_a"],
            "option_b": r["option_b"],
            "option_c": r["option_c"],
            "option_d": r["option_d"],
            "repetitions": r["repetitions"],
            "ease_factor": r["ease_factor"],
            "interval_days": r["interval_days"],
            "next_review_date": r["next_review_date"],
        }
        for r in due_raw
    ]
    upcoming = spaced_repetition.get_upcoming_reviews(db, student_id)
    summary = spaced_repetition.get_review_summary(db, student_id)
    return render_template("reviews.html", due_items=due_items, upcoming=upcoming, summary=summary)


@app.route("/api/student/reviews/<int:item_id>/check", methods=["POST"])
@login_required
@role_required("student")
def student_review_check(item_id):
    data = request.get_json(silent=True) or {}
    answer = str(data.get("answer", "")).strip().upper()
    if answer not in {"A", "B", "C", "D"}:
        return jsonify({"ok": False, "message": "Choose option A, B, C, or D."}), 400
    db = get_db()
    row = db.execute(
        """SELECT ri.id, aq.correct_answer, aq.explanation
           FROM review_items ri
           JOIN assessment_questions aq ON aq.id = ri.question_id
           WHERE ri.id=? AND ri.student_id=?""",
        (item_id, session["user_id"]),
    ).fetchone()
    if not row:
        return jsonify({"ok": False, "message": "Review item not found."}), 404
    is_correct = answer == str(row["correct_answer"]).strip().upper()
    return jsonify({
        "ok": True,
        "is_correct": is_correct,
        "correct_answer": row["correct_answer"],
        "explanation": row["explanation"] or "",
        "suggested_quality": 4 if is_correct else 1,
    })


@app.route("/api/student/reviews/<int:item_id>", methods=["POST"])
@login_required
@role_required("student")
def student_review_submit(item_id):
    data = request.get_json(silent=True) or {}
    try:
        quality = int(data.get("quality"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "message": "Recall quality must be an integer between 0 and 5."}), 400
    if quality < 0 or quality > 5:
        return jsonify({"ok": False, "message": "Recall quality must be between 0 and 5."}), 400
    db = get_db()
    student_id = session["user_id"]
    updated = spaced_repetition.record_review(db, student_id, item_id, quality)
    if not updated:
        return jsonify({"ok": False, "message": "Review item not found."}), 404
    award_points(student_id, 5, "revision", f"Completed SM-2 spaced repetition review on {updated['topic']}.")
    db.commit()
    update_streak(student_id)
    record_learning_action(student_id)
    return jsonify({"ok": True, "item": updated, "summary": spaced_repetition.get_review_summary(db, student_id)})


@app.route("/contact-admin", methods=["GET", "POST"])
@login_required
@role_required("student")
def contact_admin():
    db = get_db()
    admin = db.execute("SELECT id, name, email FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
    if not admin:
        flash("No administrator account is available.", "danger")
        return redirect(url_for("student_dashboard"))
    if request.method == "POST":
        subject = request.form.get("subject", "Student Query").strip() or "Student Query"
        message = request.form.get("message", "").strip()
        if not message:
            flash("Please enter your query before sending.", "danger")
            return redirect(url_for("contact_admin"))
        now = datetime.now().isoformat()
        db.execute("INSERT INTO messages(sender_id,recipient_id,subject,message,is_read,created_at) VALUES(?,?,?,?,0,?)",
                   (session["user_id"], admin["id"], subject, message, now))
        db.execute("INSERT INTO notifications(recipient_id,title,message,notification_type,is_read,created_at) VALUES(?,?,?,?,0,?)",
                   (admin["id"], "New student query", f"{current_user()['name']}: {subject}", "info", now))
        db.commit()
        flash("Your query was sent to the administrator.", "success")
        return redirect(url_for("contact_admin"))
    history = db.execute("""SELECT m.*, s.name AS sender_name, r.name AS recipient_name
        FROM messages m JOIN users s ON s.id=m.sender_id JOIN users r ON r.id=m.recipient_id
        WHERE m.sender_id=? OR m.recipient_id=? ORDER BY m.created_at DESC LIMIT 30""",
        (session["user_id"], session["user_id"])).fetchall()
    return render_template("contact_admin.html", admin=admin, history=history)


@app.route("/admin/messages/<int:message_id>/read", methods=["POST"])
@login_required
@role_required("admin")
def admin_message_read(message_id):
    db=get_db()
    db.execute("""UPDATE messages SET is_read=1 WHERE id=? AND
                  (recipient_id=? OR recipient_id IN (SELECT id FROM users WHERE role='admin'))""",
               (message_id, session["user_id"]))
    db.commit()
    return redirect(url_for("admin_dashboard") + "#student-messages")


@app.route("/admin/messages/<int:message_id>/reply", methods=["POST"])
@login_required
@role_required("admin")
def admin_message_reply(message_id):
    db=get_db()
    original=db.execute("""SELECT * FROM messages WHERE id=? AND
                           (recipient_id=? OR recipient_id IN (SELECT id FROM users WHERE role='admin'))""",
                        (message_id, session["user_id"])).fetchone()
    if not original:
        flash("Message not found.", "danger")
        return redirect(url_for("admin_dashboard"))
    reply=request.form.get("message", "").strip()
    if not reply:
        flash("Reply cannot be empty.", "danger")
        return redirect(url_for("admin_dashboard") + "#student-messages")
    now=datetime.now().isoformat()
    subject="Re: " + (original["subject"] or "Student Query")
    # The SQL statements below hard-code is_read=0, so only five values
    # must be supplied for each INSERT.
    db.execute("INSERT INTO messages(sender_id,recipient_id,subject,message,is_read,created_at) VALUES(?,?,?,?,0,?)",
               (session["user_id"], original["sender_id"], subject, reply, now))
    db.execute("INSERT INTO notifications(recipient_id,title,message,notification_type,is_read,created_at) VALUES(?,?,?,?,0,?)",
               (original["sender_id"], "Administrator replied", reply[:180], "success", now))
    db.execute("UPDATE messages SET is_read=1 WHERE id=?", (message_id,))
    db.commit()
    flash("Reply sent to the student.", "success")
    return redirect(url_for("admin_dashboard") + "#student-messages")


# ---------------- ADMIN ----------------

@app.route("/admin")
@login_required
@role_required("admin")
def admin_dashboard():
    db = get_db()
    stats = db.execute("""SELECT
        (SELECT COUNT(*) FROM users WHERE role='student') students,
        (SELECT COUNT(*) FROM courses) courses,
        (SELECT COUNT(*) FROM courses WHERE published=1) published,
        (SELECT COUNT(*) FROM enrollments) enrollments,
        (SELECT COUNT(*) FROM assessment_attempts) attempts,
        (SELECT COALESCE(AVG(score),0) FROM assessment_attempts) avg_score""").fetchone()
    courses = db.execute("SELECT c.*, (SELECT COUNT(*) FROM enrollments e WHERE e.course_id=c.id) learners, (SELECT COUNT(*) FROM assessments a WHERE a.course_id=c.id) assessments FROM courses c ORDER BY c.id DESC").fetchall()
    messages = db.execute("""SELECT m.*, u.name AS sender_name, u.email AS sender_email
        FROM messages m JOIN users u ON u.id=m.sender_id
        WHERE (m.recipient_id=? OR m.recipient_id IN (SELECT id FROM users WHERE role='admin'))
        ORDER BY m.is_read ASC, m.created_at DESC LIMIT 20""", (session["user_id"],)).fetchall()
    unread_messages = db.execute("""SELECT COUNT(*) AS n FROM messages
        WHERE (recipient_id=? OR recipient_id IN (SELECT id FROM users WHERE role='admin')) AND is_read=0""",
        (session["user_id"],)).fetchone()["n"]
    risks = engagement.evaluate_all(db)
    risk_summary = {"high": sum(r["level"] == "high" for r in risks), "medium": sum(r["level"] == "medium" for r in risks),
                    "top": risks[:3], "effectiveness": engagement.nudge_effectiveness(db)}
    course_analytics = db.execute(
        """SELECT c.id, c.title,
                  COUNT(DISTINCT e.student_id) AS enrolled_count,
                  SUM(CASE WHEN e.completed=1 THEN 1 ELSE 0 END) AS completed_count,
                  COALESCE(AVG(aa.score), 0) AS avg_score
           FROM courses c
           LEFT JOIN enrollments e ON e.course_id = c.id
           LEFT JOIN assessments a ON a.course_id = c.id
           LEFT JOIN assessment_attempts aa ON aa.assessment_id = a.id
           GROUP BY c.id
           ORDER BY enrolled_count DESC, c.id DESC"""
    ).fetchall()
    ai_obs = db.execute(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN status='success' THEN 1 ELSE 0 END) AS succeeded,
                  SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed,
                  AVG(CASE WHEN latency_ms IS NOT NULL THEN latency_ms END) AS avg_latency_ms,
                  SUM(COALESCE(input_tokens, 0)) AS total_input_tokens,
                  SUM(COALESCE(output_tokens, 0)) AS total_output_tokens
           FROM ai_generation_logs"""
    ).fetchone()
    return render_template("admin_dashboard.html", stats=stats, courses=courses, messages=messages, unread_messages=unread_messages,
                           risk_summary=risk_summary, course_analytics=course_analytics, ai_obs=ai_obs)


@app.route("/admin/ai-observability")
@login_required
@role_required("admin")
def admin_ai_observability():
    """Admin diagnostics for AI latency, token usage (real usage_metadata only), and errors."""
    db = get_db()
    summary = db.execute(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN status='success' THEN 1 ELSE 0 END) AS succeeded,
                  SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed,
                  SUM(CASE WHEN request_type='tutor' THEN 1 ELSE 0 END) AS tutor_calls,
                  SUM(CASE WHEN request_type!='tutor' OR request_type IS NULL THEN 1 ELSE 0 END) AS assessment_calls,
                  AVG(CASE WHEN latency_ms IS NOT NULL THEN latency_ms END) AS avg_latency_ms,
                  SUM(input_tokens) AS total_input_tokens,
                  SUM(output_tokens) AS total_output_tokens
           FROM ai_generation_logs"""
    ).fetchone()
    recent_logs = db.execute(
        """SELECT l.id, l.model, l.request_type, l.question_count, l.status,
                  l.latency_ms, l.input_tokens, l.output_tokens, l.error_category,
                  l.error_message, l.created_at, c.title AS course_title
           FROM ai_generation_logs l
           LEFT JOIN courses c ON c.id = l.course_id
           ORDER BY l.id DESC LIMIT 60"""
    ).fetchall()
    topic_difficulty = db.execute(
        """SELECT topic, COUNT(*) AS learner_count, AVG(accuracy) AS avg_accuracy
           FROM learner_topic_performance
           GROUP BY topic
           HAVING learner_count >= 1
           ORDER BY avg_accuracy ASC LIMIT 12"""
    ).fetchall()
    return render_template(
        "admin_ai_observability.html",
        summary=summary,
        recent_logs=recent_logs,
        topic_difficulty=topic_difficulty,
    )


def _has_prerequisite_cycle(db, course_id: int, prereq_id: int) -> bool:
    """Detect whether setting course_id.prerequisite_course_id = prereq_id creates a cycle."""
    visited = {course_id}
    curr = prereq_id
    while curr:
        if curr in visited:
            return True
        visited.add(curr)
        row = db.execute("SELECT prerequisite_course_id FROM courses WHERE id=?", (curr,)).fetchone()
        curr = row["prerequisite_course_id"] if row else None
    return False


def parse_course_form(form, db=None, course_id=None):
    """Validate the course form. Returns (values_tuple, error_message)."""
    title = form.get("title", "").strip()
    description = form.get("description", "").strip()
    level = form.get("level", "beginner").strip().lower()
    video_url = form.get("video_url", "").strip()
    if len(title) < 3:
        return None, "Course title must contain at least 3 characters."
    if not description:
        return None, "Course description is required."
    if level not in LEVELS:
        return None, "Choose a valid course level."
    if video_url:
        if video_url.startswith("static/"):
            video_url = "/" + video_url
        if not re.match(r"^(https?://|/static/)", video_url, re.I):
            return None, "Video URL must start with http://, https:// or /static/."
    captions_url = form.get("captions_url", "").strip()
    if captions_url:
        if captions_url.startswith("static/"):
            captions_url = "/" + captions_url
        if not re.match(r"^(https?://|/static/)", captions_url, re.I):
            return None, "Captions URL must start with http://, https:// or /static/."
    transcript = form.get("transcript", "").strip()
    skills_covered = form.get("skills_covered", "").strip()
    raw_prereq = (form.get("prerequisite_course_id") or "").strip()
    prereq_id = None
    if raw_prereq:
        try:
            prereq_id = int(raw_prereq)
        except ValueError:
            return None, "Invalid prerequisite course selection."
        if db is not None:
            if not db.execute("SELECT 1 FROM courses WHERE id=?", (prereq_id,)).fetchone():
                return None, "Selected prerequisite course does not exist."
            if course_id is not None and _has_prerequisite_cycle(db, course_id, prereq_id):
                return None, "Prerequisite selection would create a circular dependency."
    return (title, description, form.get("category", "General").strip() or "General", level,
            form.get("career_target", "").strip(), video_url, int(form.get("published") == "1"),
            form.get("lesson_notes", "").strip(), skills_covered, prereq_id, captions_url, transcript), None


@app.route("/admin/course/new", methods=["GET","POST"])
@login_required
@role_required("admin")
def admin_course_new():
    db = get_db()
    all_courses = db.execute("SELECT id, title, level FROM courses ORDER BY title COLLATE NOCASE").fetchall()
    if request.method == "POST":
        values, error = parse_course_form(request.form, db=db)
        if error:
            flash(error, "danger"); return render_template("course_form.html", course=None, all_courses=all_courses)
        cur = db.execute("""INSERT INTO courses(title,description,category,level,career_target,video_url,published,lesson_notes,skills_covered,prerequisite_course_id,captions_url,transcript,created_at)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", values + (datetime.now().isoformat(),)); db.commit(); flash("Course created.","success"); return redirect(url_for("admin_course_edit",course_id=cur.lastrowid))
    return render_template("course_form.html", course=None, all_courses=all_courses)


@app.route("/admin/course/<int:course_id>/edit", methods=["GET","POST"])
@login_required
@role_required("admin")
def admin_course_edit(course_id):
    db=get_db(); course=db.execute("SELECT * FROM courses WHERE id=?",(course_id,)).fetchone()
    if not course: flash("Course not found.","danger"); return redirect(url_for("admin_dashboard"))
    if request.method=="POST":
        values, error = parse_course_form(request.form, db=db, course_id=course_id)
        if error:
            flash(error, "danger"); return redirect(url_for("admin_course_edit", course_id=course_id))
        db.execute("UPDATE courses SET title=?,description=?,category=?,level=?,career_target=?,video_url=?,published=?,lesson_notes=?,skills_covered=?,prerequisite_course_id=?,captions_url=?,transcript=? WHERE id=?", values + (course_id,)); db.commit(); flash("Course updated.","success"); return redirect(url_for("admin_course_edit",course_id=course_id))
    checkpoints=db.execute("SELECT * FROM checkpoints WHERE course_id=? ORDER BY timestamp_seconds",(course_id,)).fetchall(); assessments=db.execute("SELECT * FROM assessments WHERE course_id=? ORDER BY created_at DESC",(course_id,)).fetchall()
    all_courses=db.execute("SELECT id, title, level FROM courses WHERE id<>? ORDER BY title COLLATE NOCASE",(course_id,)).fetchall()
    return render_template("course_form.html",course=course,checkpoints=checkpoints,assessments=assessments,all_courses=all_courses)


@app.route("/admin/course/<int:course_id>/delete",methods=["POST"])
@login_required
@role_required("admin")
def admin_course_delete(course_id):
    db=get_db(); db.execute("DELETE FROM courses WHERE id=?",(course_id,)); db.commit(); flash("Course deleted.","success"); return redirect(url_for("admin_dashboard"))


@app.route("/admin/course/<int:course_id>/checkpoint/add",methods=["POST"])
@login_required
@role_required("admin")
def admin_checkpoint_add(course_id):
    db=get_db()
    if not db.execute("SELECT 1 FROM courses WHERE id=?", (course_id,)).fetchone():
        flash("Course not found.","danger"); return redirect(url_for("admin_dashboard"))
    f = request.form
    fields = [f.get(k, "").strip() for k in ("question","option_a","option_b","option_c","option_d")]
    correct = f.get("correct_option", "").strip().upper()
    try:
        ts = float(f.get("timestamp_seconds", ""))
    except ValueError:
        ts = -1
    raw_limit = (f.get("time_limit_seconds") or "30").strip()
    try:
        time_limit = max(0, min(300, int(raw_limit)))
    except ValueError:
        time_limit = 30
    if ts < 0:
        flash("Checkpoint time must be a number of seconds (0 or more).","danger")
    elif not all(fields):
        flash("The checkpoint question and all four options are required.","danger")
    elif correct not in {"A","B","C","D"}:
        flash("Choose the correct option (A, B, C or D).","danger")
    else:
        db.execute("INSERT INTO checkpoints(course_id,timestamp_seconds,question,option_a,option_b,option_c,option_d,correct_option,time_limit_seconds) VALUES(?,?,?,?,?,?,?,?,?)",(course_id,ts,*fields,correct,time_limit)); db.commit(); flash("Checkpoint added.","success")
    return redirect(url_for("admin_course_edit",course_id=course_id))


@app.route("/admin/checkpoint/<int:checkpoint_id>/delete",methods=["POST"])
@login_required
@role_required("admin")
def admin_checkpoint_delete(checkpoint_id):
    db=get_db(); cp=db.execute("SELECT course_id FROM checkpoints WHERE id=?",(checkpoint_id,)).fetchone()
    if cp: db.execute("DELETE FROM checkpoints WHERE id=?",(checkpoint_id,)); db.commit(); return redirect(url_for("admin_course_edit",course_id=cp["course_id"]))
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/course/<int:course_id>/ai-generate",methods=["POST"])
@login_required
@role_required("admin")
def admin_ai_generate(course_id):
    if not _check_rate_limit("admin_ai", str(session["user_id"]), 30, 3600):
        flash("Hourly AI generation limit reached. Please try again shortly.", "danger")
        return redirect(url_for("admin_course_edit", course_id=course_id))
    count=max(5,min(30,request.form.get("question_count",type=int) or 10))
    difficulty=request.form.get("difficulty","adaptive")
    if difficulty not in DIFFICULTIES: difficulty="adaptive"
    # Use an admin's context while generating a course-level assessment. The generator uses a real learner profile only if available.
    student_id=request.form.get("student_id",type=int)
    # Course-level generation intentionally works without an enrolled learner.
    try:
        quiz=generate_ai_quiz(student_id,course_id,count,difficulty,admin_id=session["user_id"]); aid=save_assessment(course_id,quiz,difficulty); flash(f"AI assessment generated with {len(quiz.questions)} questions.","success")
    except (ValueError, RuntimeError) as exc:
        flash(str(exc),"danger")
    except Exception:
        app.logger.exception("Unexpected error during admin_ai_generate")
        flash("AI assessment generation failed. Please try again later.","danger")
    return redirect(url_for("admin_course_edit",course_id=course_id))


@app.route("/admin/assessment/<int:assessment_id>/delete",methods=["POST"])
@login_required
@role_required("admin")
def admin_assessment_delete(assessment_id):
    db=get_db(); row=db.execute("SELECT course_id FROM assessments WHERE id=?",(assessment_id,)).fetchone()
    if row: db.execute("DELETE FROM assessments WHERE id=?",(assessment_id,)); db.commit(); flash("Assessment deleted.","success"); return redirect(url_for("admin_course_edit",course_id=row["course_id"]))
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/students")
@login_required
@role_required("admin")
def admin_students():
    students=get_db().execute("""SELECT u.*,(SELECT COUNT(*) FROM enrollments e WHERE e.student_id=u.id) enrolled_count,
      (SELECT COALESCE(AVG(score),0) FROM assessment_attempts q WHERE q.student_id=u.id) avg_score,
      (SELECT COUNT(*) FROM assessment_attempts q WHERE q.student_id=u.id) attempts FROM users u WHERE role='student' ORDER BY u.id DESC""").fetchall()
    risks = {r["student"]["id"]: r for r in engagement.evaluate_all(get_db())}
    return render_template("admin_students.html",students=students,risks=risks)


@app.route("/admin/student/<int:student_id>")
@login_required
@role_required("admin")
def admin_student_detail(student_id):
    db=get_db(); student=db.execute("SELECT * FROM users WHERE id=? AND role='student'",(student_id,)).fetchone()
    if not student: flash("Student not found.","danger"); return redirect(url_for("admin_students"))
    courses=db.execute("SELECT c.title,e.progress,e.completed,e.enrolled_at FROM enrollments e JOIN courses c ON c.id=e.course_id WHERE e.student_id=?",(student_id,)).fetchall()
    quizzes=db.execute("""SELECT c.title,aa.score,aa.completion_seconds,aa.completed_at AS taken_at
                          FROM assessment_attempts aa JOIN assessments a ON a.id=aa.assessment_id
                          JOIN courses c ON c.id=a.course_id WHERE aa.student_id=? ORDER BY aa.completed_at DESC""",(student_id,)).fetchall()
    if not quizzes:
        quizzes=db.execute("SELECT c.title,q.score,q.completion_seconds,q.taken_at FROM quiz_results q JOIN courses c ON c.id=q.course_id WHERE q.student_id=? ORDER BY q.taken_at DESC",(student_id,)).fetchall()
    topics=db.execute("SELECT c.title,t.topic,t.accuracy,t.strength_level FROM learner_topic_performance t JOIN courses c ON c.id=t.course_id WHERE t.student_id=? ORDER BY t.accuracy",(student_id,)).fetchall()
    risk=engagement.compute_risk(db,student); engagement.save_snapshot(db,student_id,risk); db.commit()
    nudges=db.execute("SELECT * FROM nudges WHERE student_id=? ORDER BY sent_at DESC LIMIT 10",(student_id,)).fetchall()
    return render_template("admin_student_detail.html",student=student,courses=courses,quizzes=quizzes,topics=topics,
                           risk=risk,risk_history=engagement.risk_history(db,student_id),nudges=nudges,
                           suggested=engagement.compose_nudge(db,student,risk))


# ---------------- ENGAGEMENT RISK & NUDGES ----------------

def email_sender():
    """Return an email function when SMTP is configured in .env, otherwise None (in-app only)."""
    host = os.environ.get("SMTP_HOST")
    if not host:
        return None

    def send(to, subject, body):
        import smtplib
        from email.message import EmailMessage
        msg = EmailMessage()
        msg["Subject"] = f"AdaptiveLearn: {subject}"
        msg["From"] = os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER", "")
        msg["To"] = to
        msg.set_content(f"{body}\n\nOpen AdaptiveLearn to continue learning.")
        try:
            with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=10) as smtp:
                if os.environ.get("SMTP_STARTTLS", "1") == "1":
                    smtp.starttls()
                if os.environ.get("SMTP_USER"):
                    smtp.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
                smtp.send_message(msg)
            return True
        except (OSError, smtplib.SMTPException) as exc:
            app.logger.warning("Nudge email to %s failed: %s", to, exc)
            return False
    return send


def last_nudges_by_student(db):
    rows = db.execute("""SELECT n.* FROM nudges n
                         JOIN (SELECT student_id, MAX(id) id FROM nudges GROUP BY student_id) m ON m.id=n.id""").fetchall()
    return {r["student_id"]: r for r in rows}


@app.route("/admin/at-risk")
@login_required
@role_required("admin")
def admin_at_risk():
    db = get_db()
    results = engagement.evaluate_all(db)
    for r in results:  # keep today's snapshot current so the trend chart reflects what the admin sees
        engagement.save_snapshot(db, r["student"]["id"], r)
    db.commit()
    level = request.args.get("level", "all")
    shown = [r for r in results if level == "all" or r["level"] == level]
    counts = {k: sum(r["level"] == k for r in results) for k in ("high", "medium", "low")}
    return render_template("admin_at_risk.html", results=shown, counts=counts, level=level,
                           last_nudges=last_nudges_by_student(db),
                           effectiveness=engagement.nudge_effectiveness(db),
                           history=engagement.risk_history(db),
                           auto_level=AUTO_NUDGE_LEVEL, email_enabled=email_sender() is not None,
                           thresholds=(engagement.MEDIUM_RISK, engagement.HIGH_RISK),
                           cooldown=engagement.NUDGE_COOLDOWN_DAYS, return_hours=engagement.NUDGE_RETURN_HOURS)


@app.route("/admin/at-risk/<int:student_id>/nudge", methods=["POST"])
@login_required
@role_required("admin")
def admin_nudge_student(student_id):
    db = get_db()
    student = db.execute("SELECT * FROM users WHERE id=? AND role='student'", (student_id,)).fetchone()
    if not student:
        flash("Learner not found.", "danger"); return redirect(url_for("admin_at_risk"))
    risk = engagement.compute_risk(db, student)
    engagement.send_nudge(db, student, risk, sent_by=session["user_id"], email_sender=email_sender())
    db.commit()
    flash(f"Nudge sent to {student['name']}.", "success")
    nxt = request.form.get("next", "")
    # Only allow returning to our own admin pages (prevents open redirects).
    return redirect(nxt if nxt.startswith("/admin") and "//" not in nxt else url_for("admin_at_risk"))


@app.route("/admin/at-risk/nudge-high", methods=["POST"])
@login_required
@role_required("admin")
def admin_nudge_high_risk():
    """Nudge every high-risk learner who hasn't been nudged within the cooldown period."""
    db = get_db(); sender = email_sender(); sent = skipped = 0
    for r in engagement.evaluate_all(db):
        if r["level"] != "high":
            continue
        if engagement.recently_nudged(db, r["student"]["id"]):
            skipped += 1; continue
        engagement.send_nudge(db, r["student"], r, sent_by=session["user_id"], email_sender=sender)
        sent += 1
    db.commit()
    flash(f"Nudged {sent} high-risk learner(s)." + (f" Skipped {skipped} nudged in the last {engagement.NUDGE_COOLDOWN_DAYS} days." if skipped else ""), "success")
    return redirect(url_for("admin_at_risk"))


@app.cli.command("engagement-cycle")
def engagement_cycle_command():
    """Score all learners, save snapshots and auto-nudge. Schedule it daily (cron / Task Scheduler)."""
    summary = engagement.run_cycle(get_db(), auto_nudge_level=AUTO_NUDGE_LEVEL, email_sender=email_sender())
    print(f"Evaluated {summary['evaluated']} learners: {summary['high']} high, {summary['medium']} medium, "
          f"{summary['low']} low risk. Nudged {summary['nudged']}.")


@app.cli.command("init-db")
def init_db_command():
    init_db(); print(f"Database initialized at {DB_PATH}")



@app.route("/admin/ai-assessment", methods=["GET", "POST"], endpoint="admin_ai_assessment")
@login_required
@role_required("admin")
def admin_ai_assessment():
    """Generate and persist course-specific MCQ assessments with Gemini."""
    db = get_db()
    courses = db.execute("SELECT * FROM courses ORDER BY title COLLATE NOCASE").fetchall()
    questions = []
    selected_course = None
    selected_topic = ""
    difficulty = "adaptive"

    if request.method == "POST":
        if not _check_rate_limit("admin_ai", str(session["user_id"]), 30, 3600):
            flash("Hourly AI generation limit reached. Please try again shortly.", "danger")
            return render_template("admin_ai_assessment.html", courses=courses, questions=[],
                                   selected_course=None, selected_topic=selected_topic,
                                   difficulty=difficulty), 429
        course_id = request.form.get("course_id", type=int)
        selected_topic = request.form.get("topic", "").strip()
        difficulty = request.form.get("difficulty", "adaptive").strip().lower()
        if difficulty not in DIFFICULTIES:
            difficulty = "adaptive"
        count = max(5, min(request.form.get("question_count", type=int) or 10, 30))

        selected_course = db.execute("SELECT * FROM courses WHERE id=?", (course_id,)).fetchone()
        if not selected_course:
            flash("Please select a valid course.", "danger")
            return render_template("admin_ai_assessment.html", courses=courses, questions=[],
                                   selected_course=None, selected_topic=selected_topic,
                                   difficulty=difficulty)

        try:
            # Use the same validated generator as the rest of the platform so
            # AI assessments have one consistent database schema and workflow.
            quiz = generate_ai_quiz(None, course_id, count, difficulty, admin_id=session["user_id"], topic=selected_topic)
            assessment_id = save_assessment(course_id, quiz, difficulty)
            questions = [
                {
                    "question": q.question,
                    "options": [q.option_a, q.option_b, q.option_c, q.option_d],
                    "answer": q.correct_answer,
                    "explanation": q.explanation,
                    "topic": q.topic,
                    "difficulty": q.difficulty,
                }
                for q in quiz.questions
            ]
            flash(f"AI assessment created successfully with {len(questions)} questions (Assessment #{assessment_id}).", "success")
        except (ValueError, RuntimeError) as exc:
            flash(f"AI assessment generation failed: {exc}", "danger")
        except Exception:
            app.logger.exception("Unexpected error during admin_ai_assessment")
            flash("AI assessment generation failed due to an unexpected error.", "danger")

    return render_template("admin_ai_assessment.html", courses=courses,
                           questions=questions, selected_course=selected_course,
                           selected_topic=selected_topic, difficulty=difficulty)


if __name__ == "__main__":
    with app.app_context():
        init_db()
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1", host="127.0.0.1", port=5000)

