# AdaptiveLearn — Complete Technical & Functional Investigation Report

**Official Project Title:** The Impact of Online Platforms on Lifelong Learning Engagement  
**Platform Name:** AdaptiveLearn  
**Investigation Scope:** Source-code-verified audit across `app.py`, `engagement.py`, `templates/`, `frontend/`, `static/`, `tests/`, `test_suite.py`, configuration, and documentation.  
**Evidence Labels Used Throughout This Report:**
- `VERIFIED`: Confirmed directly in source code or runtime command output.
- `PARTIALLY IMPLEMENTED`: Core mechanism exists, but claimed scope or required sub-capabilities are missing/incomplete.
- `NOT IMPLEMENTED`: No implementation exists in the codebase (even if mentioned in documentation).
- `UNVERIFIED`: Could not be established without external credentials/runtime conditions (e.g., live Gemini API key or live SMTP server).

---

## 1. Executive Summary

`AdaptiveLearn` is a monolithic **Flask 3.1.3 + SQLite 3** web application enhanced with a **React 18.3.1 + Vite 5.4.21 "Islands" layer** for its six most interactive learner and administrator views (`static/react/islands.js`), plus **Google Gemini (`google-genai 3.6.1`)** structured quiz generation and an explainable **5-signal engagement risk engine** (`engagement.py`).

### Key Verified Strengths
- **Relational Integrity & Security Foundations (`VERIFIED`):** 20-table SQLite schema (`PRAGMA foreign_keys = ON`, `ON DELETE CASCADE`), Werkzeug salted password hashing, per-session constant-time CSRF verification (`secrets.compare_digest`), HttpOnly/SameSite=Lax session cookies, role separation (`student` vs `admin`), enrollment gating on checkpoints/quizzes, and private quiz isolation (`assessments.created_for`).
- **Active Video Checkpoint Gatekeeping (`VERIFIED`):** `LearnRoom.jsx` + `POST /api/checkpoint` + `POST /api/progress/<id>` pause HTML5 `<video>` at predefined timestamps, roll back seeks past unpassed checkpoints, allow non-punitive unlimited retries, mark daily attendance on pass, and require both `progress >= 95` and `100%` checkpoint completion to mark a course complete.
- **Explainable Risk Engine & Closed-Loop Nudges (`VERIFIED`):** `engagement.py` computes a 0–100 score across 5 transparent signals, stores daily snapshots (`risk_snapshots`), enforces a 3-day cooldown, sends in-app (and optional SMTP) nudges, and credits 48-hour returns (`nudges.returned_at`) only upon actual learning actions.
- **Automated Test Baseline (`VERIFIED`):** 41/41 tests (plus 8 subtests) pass in `python -m pytest -v` using isolated temporary SQLite databases and mocked Gemini generation.

### Critical Findings & Gaps
- **Documentation Inflation (`VERIFIED`):** `README.md` and `Updated_Research_Paper.md` explicitly claim **SuperMemo-2 (SM-2) Spaced Repetition**, **Tabular Q-Learning ($\epsilon$-greedy)**, and **LLM token/latency telemetry**. **None of these exist in the source code** (`NOT IMPLEMENTED`). Recommendations use deterministic heuristic scoring; `ai_generation_logs` stores no token counts or latency.
- **No Conversational AI Tutor (`NOT IMPLEMENTED`):** Learners can generate structured multiple-choice quizzes (`POST /api/student/course/<cid>/generate-assessment`), **not** converse with an AI tutor.
- **Missing Capstone Timer/Latency Features (`PARTIALLY IMPLEMENTED` / `NOT IMPLEMENTED`):** There is **no visible countdown timer** anywhere; `TakeAssessment.jsx` shows an **upward-counting stopwatch** (`00:00`), and in-video checkpoints in `LearnRoom.jsx` have **no time limit or response-time tracking**.
- **Video URL Constraint (`VERIFIED`):** `LearnRoom.jsx` mounts a native HTML5 `<video>` tag. Non-direct stream URLs (such as YouTube watch URLs like `https://www.youtube.com/watch?v=sample`) fail to play or report `duration`.
- **Dead / Broken Helpers & UI Controls (`VERIFIED`):** `create_broadcast_notification()` (`app.py:810-821`) has a SQL binding mismatch bug (5 placeholders vs 6 values), `db_student_id_for_course()` (`app.py:1604-1606`) is unused, `admin_ai_assessment` ignores its `topic` form field (`app.py:1765-1779`), and `#globalSearch` (`templates/base.html:57`) has no JS/backend handler.

---

## 2. Project Structure

```text
LifelongLearningEngagement/
├── app.py                              # Core Flask server, DB schema/migrations, auth, CSRF, 39 routes, Gemini AI, CLI (1805 lines)
├── engagement.py                       # Pure-Python 5-signal dropout risk engine, snapshots, nudges, effectiveness (363 lines)
├── init_database.py                    # Standalone CLI wrapper invoking app.init_db() (4 lines)
├── learninglearning.db                 # SQLite database file (gitignored)
├── requirements.txt                    # Runtime Python dependencies
├── requirements-dev.txt                # Dev dependencies (-r requirements.txt, pytest>=8)
├── .env.example                        # Template of environment variables (no secrets)
├── .gitignore                          # Excludes venv/, __pycache__/, *.pyc, *.db, .env, .pytest_cache/, frontend/node_modules/, frontend/.vite/
├── test_suite.py                       # 7 unittest integration tests (184 lines)
├── tests/
│   ├── test_app.py                     # 20 pytest tests: checkpoints, progress, AI quizzes, CSRF, React island payloads (345 lines)
│   └── test_engagement.py              # 14 pytest tests: risk signals, cooldowns, 48h returns, autorun, RBAC (242 lines)
├── frontend/                           # Vite + React 18 workspace for interactive UI islands
│   ├── package.json                    # NPM dependencies & build scripts
│   ├── package-lock.json               # Locked NPM dependency tree
│   ├── vite.config.js                  # Builds src/main.jsx -> ../static/react/islands.js (IIFE bundle)
│   └── src/
│       ├── main.jsx                    # Mounts 6 React islands onto DOM roots using embedded JSON payloads
│       ├── utils/api.js                # getCsrfToken, readPayload, apiPost, cleanOptionText
│       └── islands/
│           ├── LearnRoom.jsx           # Video player + checkpoint gate + progress heartbeat
│           ├── TakeAssessment.jsx      # Quiz HUD, stopwatch, question palette, radio options, submit
│           ├── StudentAssessments.jsx  # AI quiz generator options, assessment list, attempts
│           ├── StudentAnalytics.jsx    # Chart.js score curve, topic mastery filters, attendance search
│           ├── AdminAtRisk.jsx         # Risk KPIs, 14-day mixed Chart.js, live filter/search, nudges
│           └── AdminStudentDetail.jsx  # Learner risk breakdown, history chart, nudges, tabbed breakdown
├── static/
│   ├── css/style.css                   # Unified custom styles & responsive rules (463 lines)
│   └── react/islands.js                # Production compiled React bundle (360.94 kB / 119.53 kB gzipped)
├── templates/                          # 19 Jinja2 HTML templates (13 pure SSR + 6 React island hosts)
│   ├── base.html                       # Global shell, sidebar, topbar, notification bell + polling, CSRF meta/macro
│   ├── index.html                      # Public landing page
│   ├── login.html / register.html      # Auth forms
│   ├── student_dashboard.html          # Student hub: enrollments, streak, adaptive path, micro-goal, achievements
│   ├── learning_path.html              # Full personalized course recommendations page
│   ├── courses.html                    # Published course catalog
│   ├── learn.html                      # Host template for LearnRoom.jsx
│   ├── student_assessments.html        # Host template for StudentAssessments.jsx
│   ├── take_assessment.html            # Host template for TakeAssessment.jsx
│   ├── assessment_result.html          # Post-quiz question breakdown & topic analytics (SSR)
│   ├── analytics.html                  # Host template for StudentAnalytics.jsx
│   ├── contact_admin.html              # Student-to-admin query form & conversation history (SSR)
│   ├── admin_dashboard.html            # Admin overview, stats, Doughnut Chart.js, notify form, student queries, courses
│   ├── course_form.html                # Course create/edit, inline AI generate, checkpoint manager
│   ├── admin_ai_assessment.html        # Dedicated AI Assessment Studio page
│   ├── admin_students.html             # Student roster with risk column
│   ├── admin_student_detail.html       # Host template for AdminStudentDetail.jsx
│   └── admin_at_risk.html              # Host template for AdminAtRisk.jsx
├── generate_review_guide_pdf.py        # Standalone ReportLab script -> Project_Review_Preparation_Guide.pdf (redundant at runtime)
├── generate_updated_paper_pdf.py       # Standalone ReportLab script -> Updated_Research_Paper.pdf (redundant at runtime)
└── README.md / Updated_Research_Paper.{md,tex,pdf} / Project_Review_Preparation_Guide.{html,pdf}
```

### Active vs. Redundant Files
- **Actively Used at Runtime:** `app.py`, `engagement.py`, `templates/*.html`, `static/css/style.css`, `static/react/islands.js`, `learninglearning.db`.
- **Development/Build Only:** `frontend/` (source code compiled into `static/react/islands.js`; Node is not needed to run `python app.py`), `tests/`, `test_suite.py`, `init_database.py`.
- **Academic Artifacts (Unused by App):** `generate_review_guide_pdf.py`, `generate_updated_paper_pdf.py`, `*.pdf`, `*.tex`, `Updated_Research_Paper.md`, `Project_Review_Preparation_Guide.html`.

---

## 3. Technology Stack and Versions

| Category | Technology / Package | Declared (`requirements.txt` / `package.json`) | Verified Installed Version | Purpose |
|---|---|---|---|---|
| **Language (Backend)** | Python | `3.9+` (README) | `3.15.2` (`VERIFIED`) | Backend runtime |
| **Web Framework** | `Flask` | `>=3.0,<4.0` | `3.1.3` (`VERIFIED`) | HTTP routing, Jinja2 SSR, signed sessions, CLI |
| **Security / WSGI** | `Werkzeug` | `>=3.0,<4.0` | `3.1.9` (`VERIFIED`) | Password hashing (`scrypt`/`pbkdf2`) & WSGI server |
| **AI SDK** | `google-genai` | `>=1.0.0` | `3.6.1` (`VERIFIED`) | Calls Google Gemini (`gemini-2.0-flash` default) |
| **Schema Validation** | `pydantic` | `>=2.0,<3.0` | `2.14.4` (`VERIFIED`) | Validates `AIQuiz` / `AIQuestion` structured JSON |
| **Config Loader** | `python-dotenv` | `>=1.0.0` | `1.2.4` (`VERIFIED`) | Loads `.env` beside `app.py` |
| **Database** | SQLite 3 (`sqlite3`) | stdlib | stdlib (`VERIFIED`) | File-backed RDBMS (`learninglearning.db`) |
| **Testing** | `pytest` / `unittest` | `>=8` (`requirements-dev.txt`) | `9.2.0` (`VERIFIED`) | 41 automated tests |
| **Frontend UI** | `react` / `react-dom` | `^18.3.1` | `18.3.1` (`VERIFIED`) | Component UI for 6 interactive islands |
| **Frontend Build** | `vite` / `@vitejs/plugin-react` | `^5.4.11` / `^4.3.4` | `5.4.21` / `4.7.0` (`VERIFIED`) | Bundles JSX into `static/react/islands.js` |
| **Charting** | `chart.js` / `react-chartjs-2` | `^4.4.4` / `^5.2.0` | `4.6.2` / `5.3.1` (`VERIFIED`) | Line & mixed bar/line charts (plus Chart.js 4.4.4 CDN in `base.html`) |
| **CSS / Icons** | Bootstrap & Bootstrap Icons | CDN `5.3.3` / `1.11.3` | CDN (`VERIFIED`) | Grid, cards, buttons, icons (`DM Sans` & `Space Grotesk` Google Fonts) |
| **Node Runtime** | Node.js / npm | N/A | `v26.13.1` / `11.20.0` (`VERIFIED`) | Frontend asset compilation |
| **PDF Gen (Docs only)** | `reportlab` | Not in `requirements.txt` | Used in `generate_*.py` | Generates PDF reports |

### Environment Variables & Configuration (`app.py` & `.env.example`)
- `SECRET_KEY`: Flask session signing key (falls back to hardcoded dev string if unset).
- `GEMINI_API_KEY` / `GOOGLE_API_KEY`: Gemini API credential (`app.py:563`).
- `GEMINI_MODEL` / `GOOGLE_GENAI_MODEL`: Model identifier, default `gemini-2.0-flash` (`app.py:45`).
- `ADMIN_EMAIL`, `ADMIN_NAME`, `ADMIN_PASSWORD`: Initial admin bootstrap (`app.py:327-337`).
- `SESSION_COOKIE_SECURE`: `"1"` sets Secure cookie flag (default `"0"`).
- `FLASK_DEBUG`: `"1"` enables Flask debug mode in `__main__` (default `"0"`).
- `STUDENT_AI_DAILY_LIMIT`: Max student-initiated AI quizzes per 24h (default `5`).
- `AUTO_NUDGE_LEVEL`: `"high"` (default), `"medium"`, or `"off"` (`app.py:55`).
- `ENGAGEMENT_AUTORUN`: `"1"` (default) enables hourly autorun on admin requests.
- `SMTP_HOST`, `SMTP_PORT` (`587`), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS` (`1`): Optional email nudge delivery (`app.py:1647-1672`).

### Deployment Configuration
- **Minimal / Local Only (`VERIFIED`):** Runs via `python app.py` (`127.0.0.1:5000`) or `flask --app app run`. There is **no** `Dockerfile`, `Procfile`, `gunicorn`/`waitress` configuration, or CI/CD workflow in the repository.

---

## 4. Application Architecture

AdaptiveLearn follows a **Server-Side Rendered Monolith with Progressive React Islands**:

```mermaid
flowchart TB
    Browser["Browser Client<br/>(Bootstrap 5 + Jinja2 HTML + React 18 Islands)"]
    subgraph FlaskApp["Flask Application (app.py)"]
        Before["@app.before_request<br/>1. startup_database()<br/>2. engagement_autorun() [admin only, 60m]<br/>3. csrf_protect() [mutating methods]"]
        Guards["Decorators<br/>@login_required<br/>@role_required('student'|'admin')"]
        Routes["39 Route Handlers<br/>(SSR Jinja Views + JSON /api/* Endpoints)"]
        Ctx["@app.context_processor<br/>csrf_token, current_user, notifications"]
        AI["generate_ai_quiz()<br/>Google GenAI SDK + Pydantic AIQuiz"]
    end
    Eng["engagement.py<br/>compute_risk(), evaluate_all(),<br/>run_cycle(), send_nudge(), mark_return()"]
    DB[("SQLite 3<br/>learninglearning.db<br/>20 tables, FK CASCADE")]
    Gemini["Google Gemini API<br/>(gemini-2.0-flash)"]
    SMTP["Optional SMTP Server"]

    Browser -- "HTTP GET (SSR HTML + JSON payload) / POST (Form or JSON + X-CSRF-Token)" --> Before
    Before --> Guards --> Routes
    Routes --> Ctx
    Routes --> AI --> Gemini
    Routes --> Eng
    Before -- "hourly on admin views" --> Eng
    Eng --> SMTP
    Routes --> DB
    Eng --> DB
```

### Key Request Lifecycle Details
1. **Frontend $\leftrightarrow$ Backend Communication (`VERIFIED`):**
   - **Standard Pages (13 templates):** Browser submits standard HTML `<form method="post">` with hidden `_csrf_token` or navigates via `<a href>`. Flask responds with `render_template(...)` or `302` redirects + `flash()`.
   - **React Island Pages (6 templates):** Flask queries SQLite and serializes row dicts directly into `<script id="...-payload" type="application/json">` using `|tojson`. `static/react/islands.js` parses the payload via `readPayload()` and mounts the React root. Interactive mutations (`LearnRoom`, `TakeAssessment`, `StudentAssessments`) call `fetch` via `apiPost()` (`frontend/src/utils/api.js`) with `X-CSRF-Token`.
   - **Notification Polling (`templates/base.html:129-141`):** Every 10 seconds, `fetch('/api/notifications')` refreshes the unread badge count.
2. **State Management (`VERIFIED`):** Server state lives in SQLite; session identity (`user_id`, `role`, `_csrf_token`) lives in Flask's signed cookie; transient React UI state (active quiz answers, stopwatch, search/filter inputs, modal state) lives in React `useState`/`useRef`.
3. **Database Access (`VERIFIED`):** Raw `sqlite3` SQL queries stored per-request on `flask.g.db` (`get_db()`, `timeout=30.0`, `sqlite3.Row` factory) and closed in `@app.teardown_appcontext` (`close_db()`). **No ORM is used.**
4. **Error Handling (`VERIFIED`):** JSON APIs return structured `{ok: false, message: ...}` with `400`/`403`/`404`/`429`/`500`. HTML routes use `flash(..., "danger")` + `redirect` or re-render templates; `csrf_protect()` returns JSON `403` for AJAX/JSON requests and `abort(403)` for standard forms (`app.py:455-458`).

### Request-Response Sequence: AI Quiz Generation & Submission
```mermaid
sequenceDiagram
    actor Student
    participant UI as StudentAssessments / TakeAssessment (React)
    participant Flask as app.py
    participant DB as SQLite (learninglearning.db)
    participant LLM as Gemini API

    Student->>UI: Click "Generate new AI quiz"
    UI->>Flask: POST /api/student/course/{cid}/generate-assessment (X-CSRF-Token)
    Flask->>DB: Check enrollment + count ai_generation_logs (last 24h < 5)
    Flask->>DB: Load learner profile, quiz_results (8), weak/strong topics
    Flask->>DB: INSERT ai_generation_logs (status='started')
    Flask->>LLM: generate_content(prompt, response_schema=AIQuiz)
    LLM-->>Flask: Structured JSON matching AIQuiz
    Flask->>DB: UPDATE ai_generation_logs ('success'), INSERT assessments + assessment_questions (created_for=student_id)
    Flask-->>UI: 200 {ok: true, assessment_id}
    UI->>Flask: Navigate GET /student/assessment/{aid}
    Flask-->>UI: SSR HTML + JSON payload
    Student->>UI: Answer questions & submit
    UI->>Flask: POST /api/assessment/{aid}/submit ({answers, completion_seconds})
    Flask->>DB: INSERT assessment_attempts, assessment_answers, quiz_results; UPSERT learner_topic_performance; UPDATE users.skill_level & streak; INSERT gamification_events, notifications; UPDATE nudges.returned_at
    Flask-->>UI: 200 {ok: true, score, attempt_id, skill_level}
```

---

## 5. Complete Existing Feature Inventory

| Feature | Role(s) | Frontend | Backend / Routes | DB Tables | Status & Key Limitations |
|---|---|---|---|---|---|
| **User Registration & Login** | Public | `register.html`, `login.html` | `/register`, `/login`, `/logout` (`app.py:689-752`) | `users` | **VERIFIED (Complete).** No password reset, no profile edit, no rate limiting. |
| **Course Authoring & Catalog** | Admin / Student | `course_form.html`, `admin_dashboard.html`, `courses.html` | `/admin/course/new`, `/edit`, `/delete`, `/courses`, `/student/enroll/<id>` | `courses`, `enrollments` | **VERIFIED (Complete).** Course `video_url` accepts `http(s)://` or `/static/`. |
| **In-Video Checkpoint Learning** | Student / Admin | `learn.html` + `LearnRoom.jsx`; `course_form.html` | `/student/course/<id>`, `/api/checkpoint`, `/api/progress/<id>`, `/admin/course/<id>/checkpoint/add`, `/delete` | `checkpoints`, `checkpoint_attempts`, `enrollments`, `attendance`, `daily_learning_goals`, `gamification_events` | **PARTIALLY IMPLEMENTED.** Works for direct `.mp4` videos; **YouTube URLs fail in `<video>`**. No checkpoint timer or response latency. |
| **AI Adaptive Assessments** | Admin / Student | `StudentAssessments.jsx`, `TakeAssessment.jsx`, `assessment_result.html`, `admin_ai_assessment.html`, `course_form.html` | `/api/student/course/<id>/generate-assessment`, `/student/assessments/<id>`, `/student/assessment/<id>`, `/api/assessment/<id>/submit`, `/student/assessment/result/<id>`, `/admin/ai-assessment`, `/admin/course/<id>/ai-generate`, `/admin/assessment/<id>/delete` | `assessments`, `assessment_questions`, `assessment_attempts`, `assessment_answers`, `learner_topic_performance`, `quiz_results`, `ai_generation_logs` | **VERIFIED (Mostly Complete).** `admin_ai_assessment` ignores `topic` input (`app.py:1765`). Assessment timer counts *up*, not *down*. |
| **Conversational AI Tutor** | — | None | None | None | **NOT IMPLEMENTED.** |
| **Personalized Learning Path** | Student | `student_dashboard.html`, `learning_path.html` | `build_personalized_recommendations()`, `/student/learning-path` | `courses`, `enrollments`, `learner_topic_performance`, `learning_path_items` | **VERIFIED (Heuristic).** Rule-based point scoring; **not** Q-Learning. |
| **Spaced Repetition (SM-2)** | — | None | None | None | **NOT IMPLEMENTED.** Claimed in docs only. |
| **Engagement Risk & Nudges** | Admin | `AdminAtRisk.jsx`, `AdminStudentDetail.jsx`, `admin_dashboard.html`, `admin_students.html` | `engagement.py`, `/admin/at-risk`, `/admin/at-risk/<id>/nudge`, `/admin/at-risk/nudge-high`, `flask engagement-cycle` | `risk_snapshots`, `nudges`, `notifications`, plus activity tables | **VERIFIED (Complete).** 5-signal score, 3-day cooldown, 48h return tracking, optional SMTP email. |
| **Gamification & Goals** | Student | `student_dashboard.html`, `learning_path.html` | `award_points()`, `update_streak()`, `sync_daily_goal()`, `get_student_achievements()` | `gamification_events`, `daily_learning_goals`, `users` | **VERIFIED (Complete).** Streaks are daily login/activity streaks, not intra-session focus streaks. |
| **Student Analytics** | Student | `analytics.html` + `StudentAnalytics.jsx` | `/analytics` (`app.py:1113-1142`) | `quiz_results`, `attendance`, `learner_topic_performance` | **VERIFIED (Complete).** |
| **Notifications & Messaging** | Both | `base.html`, `contact_admin.html`, `admin_dashboard.html` | `/api/notifications`, `/notifications/read/<id>`, `/notifications/read-all`, `/notifications/send`, `/admin/notifications/clear`, `/contact-admin`, `/admin/messages/<id>/read`, `/reply` | `notifications`, `messages` | **VERIFIED (Complete).** Broadcast helper `create_broadcast_notification()` is dead & buggy (`app.py:810`). |

---

## 6. Frontend Investigation

### A. React Islands (`frontend/src/`)
Compiled via `vite.config.js` into `static/react/islands.js` (`define: { 'process.env.NODE_ENV': '"production"' }`, Rollup IIFE output).
1. **`frontend/src/main.jsx` (`VERIFIED`):** Registers 6 DOM IDs (`react-learn-root`, `react-take-assessment-root`, `react-student-assessments-root`, `react-analytics-root`, `react-admin-at-risk-root`, `react-admin-student-detail-root`) and mounts components on `DOMContentLoaded` if both container and `<script type="application/json">` payload exist.
2. **`frontend/src/utils/api.js` (`VERIFIED`):** `getCsrfToken()`, `readPayload()`, `apiPost()` (attaches `credentials: 'same-origin'` and `X-CSRF-Token`), `cleanOptionText()` (strips duplicate `A)`/`1.` prefixes).
3. **`LearnRoom.jsx` (`334` lines, `VERIFIED`):**
   - Uses `videoRef`, `lastTimeRef`, `playedSinceReportRef`, `lastReportRef`, `reportedProgressRef`, `passedIdsRef`, `activeIdRef`.
   - `enforceGate()` blocks scrubbing past the first unpassed checkpoint (`video.currentTime > gate.timestamp_seconds + 1.5` snaps back to `gate.timestamp_seconds`), pauses video, and displays `#checkpointModal`.
   - `handleTimeUpdate()` accumulates playback delta only when `!paused && !seeking && delta > 0 && delta < 2`, throttling `POST /api/progress/<id>` to every 15s (also forced on `pause`, `ended`, `pagehide`, and checkpoint pass).
   - **Limitation (`VERIFIED`):** Never sets `video.currentTime = course.last_watched` on load; HTML5 `<video>` cannot play YouTube URLs.
4. **`TakeAssessment.jsx` (`306` lines, `VERIFIED`):**
   - Counts *up* elapsed seconds from `Date.now()` (`startedAtRef`).
   - Uses `IntersectionObserver` to highlight the visible question in `.assessment-nav-palette`.
   - Prompts `window.confirm` if unanswered questions remain, then `POST /api/assessment/<id>/submit`.
5. **`StudentAssessments.jsx` (`207` lines, `VERIFIED`):**
   - Lets students choose `difficulty` (`adaptive`, `beginner`, `intermediate`, `advanced`) and `question_count` (`5`, `10`, `15`, `20`), triggers `POST /api/student/course/<cid>/generate-assessment`, filters assessments client-side, and links to attempts (`Review`).
6. **`StudentAnalytics.jsx` (`241` lines, `VERIFIED`):**
   - Renders `react-chartjs-2` `<Line>` chart of `quiz_results`, average score, filterable `learner_topic_performance` bars (`All`/`Focus`/`Developing`/`Strong`), and searchable `attendance` table.
7. **`AdminAtRisk.jsx` (`388` lines, `VERIFIED`):**
   - Renders risk counts, 48h return rate, mixed Chart.js `<Chart type="bar">` (stacked risk tiers + average score line), client-side name/email search + risk level filter (falls back to server query redirect if initially pre-filtered), and CSRF forms for single/bulk nudges.
8. **`AdminStudentDetail.jsx` (`264` lines, `VERIFIED`):**
   - Renders learner risk gauge, reason breakdown, suggested nudge preview, 14-day `<Line>` chart, nudge log, and interactive tabs (`Courses`, `Quizzes`, `Topic Mastery`).

### B. Jinja2 SSR Templates (`templates/`)
- **`base.html`:** Sidebar + topbar + flash toasts + 10s `/api/notifications` polling. **Issue:** `#globalSearch` (`line 57`) has no JS handler; clicking single notification `.notification-read` or `#markAllRead` removes the `.unread` class/button in DOM (`lines 111-124`) **without updating** `.notification-dot` or the `"X unread"` counter immediately (waits up to 10s for the poll).
- **Incomplete/Mismatched Forms:** `admin_ai_assessment.html` caps HTML `question_count` at `max="20"` while backend allows `30`, and doesn't persist selected `difficulty` in the `<select>`.

---

## 7. Backend Investigation

### Architecture & Execution Flow (`app.py` & `engagement.py`)
- **Initialization:** `init_db()` (`app.py:93-387`) runs `executescript(...)`, adds backward-compatible columns (`users.created_at`, `assessments.created_for`, `daily_learning_goals.completed_seconds`), seeds the default admin, calls `engagement.init_schema(db)`, and commits.
- **Request Hooks:**
  1. `startup_database()` (`app.py:401-403`) calls `ensure_database()` once per process (`_db_ready_for != app.config["DATABASE"]`).
  2. `engagement_autorun()` (`app.py:409-426`) runs `engagement.run_cycle()` if `ENGAGEMENT_AUTORUN` is truthy, `session.get("role") == "admin"`, `endpoint != "static"`, and `>= 60` minutes since `_last_engagement_cycle`. Wraps execution in `except Exception`.
  3. `csrf_protect()` (`app.py:443-458`) checks all mutating methods except `CSRF_EXEMPT_ENDPOINTS = {"login", "register", "static"}`.
- **CLI Commands:** `flask --app app init-db` (`app.py:1745`) and `flask --app app engagement-cycle` (`app.py:1737`).
- **Context Processors:** `inject_csrf_token()`, `inject_globals()` (queries `current_user()`), and `inject_notification_globals()` (queries `current_user()`, `get_notifications()`, `get_notification_count()`).

---

## 8. Database Schema and ER Diagram

All 20 tables (`VERIFIED` in `app.py:96-312` and `engagement.py:34-62`):

```mermaid
erDiagram
    users ||--o{ enrollments : "enrolls"
    courses ||--o{ enrollments : "has"
    courses ||--o{ checkpoints : "contains"
    users ||--o{ checkpoint_attempts : "attempts"
    checkpoints ||--o{ checkpoint_attempts : "answered in"
    courses ||--o{ assessments : "has"
    users ||--o{ assessments : "private created_for"
    assessments ||--o{ assessment_questions : "contains"
    assessments ||--o{ assessment_attempts : "taken in"
    users ||--o{ assessment_attempts : "takes"
    assessment_attempts ||--o{ assessment_answers : "records"
    assessment_questions ||--o{ assessment_answers : "answered"
    users ||--o{ learner_topic_performance : "measured"
    courses ||--o{ learner_topic_performance : "scoped to"
    users ||--o{ quiz_results : "scores"
    courses ||--o{ quiz_results : "for"
    users ||--o{ attendance : "attends"
    courses ||--o{ attendance : "in"
    users ||--o{ notifications : "receives"
    users ||--o{ messages : "sends/receives"
    users ||--o{ learning_path_items : "recommended"
    courses ||--o{ learning_path_items : "target"
    users ||--o{ daily_learning_goals : "tracks"
    users ||--o{ gamification_events : "earns"
    users ||--o{ ai_generation_logs : "triggers"
    courses ||--o{ ai_generation_logs : "for"
    users ||--o{ risk_snapshots : "scored in"
    users ||--o{ nudges : "nudged"
```

### Complete Table & Constraint Summary
1. **`users`**: `id` PK, `name` NOT NULL, `email` UNIQUE NOT NULL, `password_hash` NOT NULL, `role` (`CHECK(role IN ('student','admin'))`), `skill_level` (default `'beginner'`), `career_goal`, `streak` (default 0), `last_active`, `created_at`.
2. **`courses`**: `id` PK, `title`, `description`, `category` (`'General'`), `level` (`'beginner'`), `career_target`, `video_url`, `published` (0/1), `created_at`.
3. **`enrollments`**: `id` PK, `student_id` FK CASCADE, `course_id` FK CASCADE, `enrolled_at`, `progress` REAL, `completed` INT, `last_watched` REAL, `UNIQUE(student_id, course_id)`.
4. **`checkpoints`**: `id` PK, `course_id` FK CASCADE, `timestamp_seconds` REAL, `question`, `option_a`..`option_d`, `correct_option`.
5. **`checkpoint_attempts`**: `id` PK, `student_id` FK CASCADE, `checkpoint_id` FK CASCADE, `correct` INT, `attempted_at`, `UNIQUE(student_id, checkpoint_id)`.
6. **`quiz_results`**: `id` PK, `student_id` FK CASCADE, `course_id` FK CASCADE, `score` REAL, `completion_seconds` REAL, `taken_at`.
7. **`attendance`**: `id` PK, `student_id` FK CASCADE, `course_id` FK CASCADE, `attendance_date`, `status` (`'present'`), `UNIQUE(student_id, course_id, attendance_date)`.
8. **`assessments`**: `id` PK, `course_id` FK CASCADE, `title`, `instructions`, `difficulty` (`'adaptive'`), `question_count`, `generated_by` (`'gemini'`), `status` (`'published'`), `created_at`, `created_for` FK(`users.id`) CASCADE.
9. **`assessment_questions`**: `id` PK, `assessment_id` FK CASCADE, `question`, `option_a`..`option_d`, `correct_answer`, `explanation`, `difficulty`, `topic`, `learning_objective`.
10. **`assessment_attempts`**: `id` PK, `assessment_id` FK CASCADE, `student_id` FK CASCADE, `score` REAL, `correct_answers` INT, `total_questions` INT, `completion_seconds` REAL, `started_at` (nullable, unused), `completed_at`.
11. **`assessment_answers`**: `id` PK, `attempt_id` FK CASCADE, `question_id` FK CASCADE, `selected_answer`, `is_correct`.
12. **`learner_topic_performance`**: `id` PK, `student_id` FK CASCADE, `course_id` FK CASCADE, `topic`, `attempts`, `correct_answers`, `accuracy` REAL, `strength_level`, `last_updated`, `UNIQUE(student_id, course_id, topic)`.
13. **`notifications`**: `id` PK, `recipient_id` FK CASCADE, `title`, `message`, `notification_type`, `is_read`, `created_at`. Index: `idx_notifications_recipient(recipient_id, is_read, created_at)`.
14. **`messages`**: `id` PK, `sender_id` FK CASCADE, `recipient_id` FK CASCADE, `subject`, `message`, `is_read`, `created_at`. Index: `idx_messages_recipient(recipient_id, is_read, created_at)`.
15. **`learning_path_items`**: `id` PK, `student_id` FK CASCADE, `course_id` FK CASCADE, `reason`, `priority`, `status`, `created_at`, `UNIQUE(student_id, course_id)`.
16. **`daily_learning_goals`**: `id` PK, `student_id` FK CASCADE, `goal_date`, `target_minutes` (30), `completed_minutes` (0), `target_checkpoints` (1), `completed_checkpoints` (0), `completed_seconds` REAL (0), `UNIQUE(student_id, goal_date)`.
17. **`gamification_events`**: `id` PK, `student_id` FK CASCADE, `event_type`, `points`, `description`, `created_at`.
18. **`ai_generation_logs`**: `id` PK, `admin_id` FK SET NULL, `student_id` FK SET NULL, `course_id` FK SET NULL, `model`, `question_count`, `prompt_context`, `status`, `error_message`, `created_at`.
19. **`risk_snapshots`**: `id` PK, `student_id` FK CASCADE, `snapshot_date`, `score`, `level`, `reasons` (JSON), `computed_at`, `UNIQUE(student_id, snapshot_date)`.
20. **`nudges`**: `id` PK, `student_id` FK CASCADE, `title`, `message`, `trigger_reason`, `risk_score`, `risk_level`, `channel`, `sent_by` FK SET NULL, `sent_at`, `returned_at`. Index: `idx_nudges_student(student_id, sent_at)`.

### Normalization & Scalability Issues (`VERIFIED`)
- **Duplicated Score Storage:** `submit_assessment()` writes scores to both `assessment_attempts` and `quiz_results`. If an assessment is deleted, `assessment_attempts` cascades away, leaving orphan history in `quiz_results`.
- **Missing Indexes on High-Frequency Lookups:** `enrollments(student_id)`, `checkpoint_attempts(student_id)`, `assessment_attempts(student_id, completed_at)`, and `ai_generation_logs(student_id, created_at)` rely on SQLite scans or implicit `UNIQUE` prefixes without dedicated composite indexes.
- **SQLite Write Concurrency:** Single-writer lock (`timeout=30.0`, default journal mode—WAL mode is not enabled).

---

## 9. API and Route Documentation

*(All 39 Flask routes in `app.py` verified via `Select-String` and `read_file`.)*

| Method(s) | Route (`app.py` line) | Auth / Role | Request Body / Params | Response | Caller |
|---|---|---|---|---|---|
| `GET` | `/` (680) | Public | — | `index.html` or `302` to role dashboard | Browser |
| `GET, POST` | `/register` (689) | Public (CSRF-exempt) | Form: `name, email, career_goal, password, confirm_password` | `register.html` / `302` `/login` | `register.html` |
| `GET, POST` | `/login` (729) | Public (CSRF-exempt) | Form: `email, password` | `login.html` / `302` `/` | `login.html` |
| `GET` | `/logout` (750) | Public | — | Clears session, `302` `/` | `base.html` |
| `GET` | `/api/notifications` (842) | Login | — | JSON `{unread, notifications[]}` | `base.html` JS |
| `POST` | `/notifications/read/<id>` (1002) | Login + CSRF | — | JSON `{ok, unread}` | `base.html` JS |
| `POST` | `/notifications/read-all` (1014) | Login + CSRF | — | JSON `{ok: true}` | `base.html` JS |
| `POST` | `/notifications/send` (1023) | Admin + CSRF | Form: `title, message, target, notification_type` | `302` `/admin` | `admin_dashboard.html` |
| `POST` | `/admin/notifications/clear` (1054) | Admin + CSRF | — | `302` `/admin` | `admin_dashboard.html` |
| `GET` | `/student/learning-path` (1069) | Student | — | `learning_path.html` | `base.html` / `student_dashboard.html` |
| `GET` | `/student/dashboard` (1084) | Student | — | `student_dashboard.html` | `base.html` |
| `GET` | `/analytics` (1113) | Student | — | `analytics.html` + JSON payload | `StudentAnalytics.jsx` |
| `GET` | `/courses` (1145) | Student | — | `courses.html` | `base.html` |
| `POST` | `/student/enroll/<cid>` (1153) | Student + CSRF | — | `302` `/student/dashboard` | `courses.html`, `student_dashboard.html`, `learning_path.html` |
| `GET` | `/student/course/<cid>` (1168) | Student (enrolled) | — | `learn.html` + JSON payload | `LearnRoom.jsx` |
| `POST` | `/api/checkpoint` (1190) | Student + CSRF | JSON `{checkpoint_id, answer}` | JSON `{ok, message, attendance_marked, completed_checkpoints, total_checkpoints}` (`403`/`404`) | `LearnRoom.jsx` |
| `POST` | `/api/progress/<cid>` (1229) | Student + CSRF | JSON `{progress, watched_seconds, played_seconds}` | JSON `{ok, progress, completed, checkpoints_passed, checkpoints_total}` (`400`/`403`) | `LearnRoom.jsx` |
| `POST` | `/api/student/course/<cid>/generate-assessment` (1273) | Student + CSRF | JSON `{question_count, difficulty}` | JSON `{ok, assessment_id, question_count}` (`403`/`429`/`500`) | `StudentAssessments.jsx` |
| `GET` | `/student/assessments/<cid>` (1303) | Student (enrolled) | — | `student_assessments.html` + payload | `StudentAssessments.jsx` |
| `GET` | `/student/assessment/<aid>` (1317) | Student (enrolled + visible) | — | `take_assessment.html` + payload | `TakeAssessment.jsx` |
| `POST` | `/api/assessment/<aid>/submit` (1330) | Student + CSRF | JSON `{answers, completion_seconds}` | JSON `{ok, score, correct, total, skill_level, attempt_id}` (`400`/`403`/`404`) | `TakeAssessment.jsx` |
| `GET` | `/student/assessment/result/<attempt_id>` (1384) | Student (owner) | — | `assessment_result.html` | `TakeAssessment.jsx`, `StudentAssessments.jsx` |
| `GET, POST` | `/contact-admin` (1397) | Student (+CSRF POST) | Form: `subject, message` | `contact_admin.html` / `302` | `contact_admin.html` |
| `POST` | `/admin/messages/<mid>/read` (1427) | Admin + CSRF | — | `302` `/admin#student-messages` | `admin_dashboard.html` |
| `POST` | `/admin/messages/<mid>/reply` (1439) | Admin + CSRF | Form: `message` | `302` `/admin#student-messages` | `admin_dashboard.html` |
| `GET` | `/admin` (1470) | Admin | — | `admin_dashboard.html` | `base.html` |
| `GET, POST` | `/admin/course/new` (1518) | Admin (+CSRF POST) | Form: `title, description, category, level, career_target, video_url, published` | `course_form.html` / `302` edit | `course_form.html` |
| `GET, POST` | `/admin/course/<cid>/edit` (1531) | Admin (+CSRF POST) | Same as new | `course_form.html` / `302` | `course_form.html` |
| `POST` | `/admin/course/<cid>/delete` (1546) | Admin + CSRF | — | `302` `/admin` | `admin_dashboard.html` |
| `POST` | `/admin/course/<cid>/checkpoint/add` (1553) | Admin + CSRF | Form: `timestamp_seconds, question, option_a..d, correct_option` | `302` edit course | `course_form.html` |
| `POST` | `/admin/checkpoint/<cp_id>/delete` (1578) | Admin + CSRF | — | `302` edit course / `/admin` | `course_form.html` |
| `POST` | `/admin/course/<cid>/ai-generate` (1587) | Admin + CSRF | Form: `question_count, difficulty, student_id` | `302` edit course | `course_form.html` JS |
| `POST` | `/admin/assessment/<aid>/delete` (1609) | Admin + CSRF | — | `302` edit course | `course_form.html` |
| `GET` | `/admin/students` (1618) | Admin | — | `admin_students.html` | `base.html` |
| `GET` | `/admin/student/<sid>` (1629) | Admin | — | `admin_student_detail.html` + payload | `AdminStudentDetail.jsx` |
| `GET` | `/admin/at-risk` (1681) | Admin | Query: `?level=all|high|medium|low` | `admin_at_risk.html` + payload | `AdminAtRisk.jsx` |
| `POST` | `/admin/at-risk/<sid>/nudge` (1702) | Admin + CSRF | Form: `next` | `302` validated `/admin*` | `AdminAtRisk.jsx`, `AdminStudentDetail.jsx` |
| `POST` | `/admin/at-risk/nudge-high` (1719) | Admin + CSRF | — | `302` `/admin/at-risk` | `AdminAtRisk.jsx` |
| `GET, POST` | `/admin/ai-assessment` (1751) | Admin (+CSRF POST) | Form: `course_id, topic, difficulty, question_count` | `admin_ai_assessment.html` | `admin_ai_assessment.html` |

### API Conventions & Redundancy Findings
- **Two Overlapping Admin AI Endpoints:** `/admin/course/<cid>/ai-generate` (`course_form.html`) and `/admin/ai-assessment` (`admin_ai_assessment.html`) both call `generate_ai_quiz()` + `save_assessment()`.
- **Unused Helpers:** `create_broadcast_notification()` (`app.py:810`) and `db_student_id_for_course()` (`app.py:1604`).
- **Missing Validation:** `admin_ai_assessment()` does not validate `difficulty in DIFFICULTIES`, and ignores `selected_topic`.

---

## 10. Authentication and Authorization

- **Registration (`app.py:689-725`):** Validates `len(name) >= 2`, regex `^[^@\s]+@[^@\s]+\.[^@\s]+$`, `len(password) >= 8`, matching `confirm_password`, hashes via `generate_password_hash()`, inserts with hardcoded `role='student'`.
- **Login (`app.py:729-747`):** Verifies `check_password_hash()`, calls `session.clear()` (prevents session fixation), sets `session["user_id"]` and `session["role"]`, updates daily streak.
- **Authorization (`app.py:467-500`):** `@login_required` verifies DB existence of `session["user_id"]` on every protected request; `@role_required(role)` enforces `session.get("role") == role`.
- **Resource-Level Isolation (`VERIFIED`):**
  - Student endpoints verify enrollment in `enrollments` before returning/accepting checkpoint, progress, or assessment actions.
  - `visible_assessment_sql()` (`app.py:647-650`) restricts student-generated quizzes (`created_for IS NOT NULL`) to the creator (`created_for = session["user_id"]`).
  - `assessment_result` checks `aa.student_id = session["user_id"]`.
  - `notification_read` checks `recipient_id = session["user_id"]`.

---

## 11. AI Integration Investigation

- **SDK & Model (`app.py:34-45, 560-630`):** Uses `google.genai.Client(api_key=api_key)` calling `client.models.generate_content(model=GEMINI_MODEL, contents=prompt, config={"response_mime_type": "application/json", "response_schema": AIQuiz})`. Default model: `gemini-2.0-flash`.
- **Prompt Construction (`app.py:580-603`):** Injects course metadata (`title`, `category`, `level`, `description`, `career_target`), learner context (`skill_level`, `career_goal`, last 8 `quiz_results` scores, up to 6 weak topics `< 70%`, up to 6 strong topics `>= 70%`), requested `difficulty`, and `count` clamped `[5, 30]`.
- **Structured Output Validation (`app.py:59-75, 617-621`):** Uses `response.parsed` or falls back to `AIQuiz.model_validate_json(response.text)`. Enforces `5 <= len(questions) <= 30`; `save_assessment()` normalizes `correct_answer` to `A/B/C/D` (defaulting invalid values to `"A"`, `app.py:669-671`) and strips duplicate option prefixes (`clean_option_text`).
- **Audit Logging & Rate Limiting (`app.py:607-630, 1285-1294`):** Logs `started` $\to$ `success`/`failed` in `ai_generation_logs` with `prompt_context[:4000]` and `error_message[:1000]`. Student generation is capped at `STUDENT_AI_DAILY_LIMIT` (`5` per rolling 24h excluding `'failed'`).
- **Token Usage / Cost Controls:** No token count or latency fields exist in `ai_generation_logs`. Admin generation has no rate limit.
- **Conversational AI Tutor:** `NOT IMPLEMENTED`. There is no chat endpoint, conversation history table, or tutor prompt.

---

## 12. Adaptive Learning Investigation

1. **Performance Collection (`VERIFIED`):** `submit_assessment()` (`app.py:1352-1375`) computes per-question correctness, updates `learner_topic_performance` (`attempts`, `correct_answers`, `accuracy`, `strength_level`), and inserts into `assessment_attempts` and `quiz_results`.
2. **Weak Topic Identification (`VERIFIED`):** Topics with `accuracy < 60%` are labeled `needs_focus`, `60–79.99%` `developing`, `>= 80%` `strong` (`app.py:1368`). `generate_ai_quiz()` treats `< 70%` as weak topics to remediate (`app.py:576`).
3. **Dynamic Skill Level Progression (`VERIFIED`):** `recalculate_skill_level()` (`app.py:653-659`) averages the last 5 `assessment_attempts.score` values: `>= 80` $\to$ `advanced`, `>= 50` $\to$ `intermediate`, else `beginner`.
4. **Course Recommendation Engine (`build_personalized_recommendations()`, `app.py:880-965`):**
   - Excludes already-enrolled courses; scores remaining published courses via deterministic heuristic points:
     - Same `skill_level`: `+45`; next tier up (`beginner->intermediate`, `intermediate->advanced`): `+22`.
     - Any whitespace/punctuation-split token of `career_goal` found as substring in course text: `+35`.
     - Weak topic (`accuracy < 70`) substring match in course text: `+35`.
     - `"project"`, `"practice"`, or `"hands-on"` in text (when `category` is truthy): `+4`.
     - Freshness tiebreaker: `min(course_id, 20) * 0.1`.
   - Upserts top `limit` results into `learning_path_items`.
5. **ML / RL Reality Check:** **No machine learning model, Q-table, epsilon-greedy policy, or SM-2 algorithm exists (`NOT IMPLEMENTED`).** All adaptivity is deterministic rule-based heuristics + Gemini prompt conditioning.

---

## 13. Engagement and Gamification Investigation

### A. Gamification & Habits (`app.py`)
- **XP & Levels (`app.py:967-987`):** Stored in `gamification_events`: `+10` XP per newly passed checkpoint, `+50` XP on course completion, `+max(5, int(score // 10))` XP on assessment submission. Level = `1 + (total // 100)`.
- **Achievements (`app.py:755-794`):** 4 computed badges (`Streak Builder`: `streak >= 3`; `Fast Learner`: `correct checkpoints >= 3`; `Progress Tracker`: `assessments + topics + completed_courses > 0`; `Skill Growth`: `skill_level in {'intermediate', 'advanced'}`).
- **Daily Micro-Goals (`sync_daily_goal()`, `app.py:853-877`):** Default target `30` minutes and `1` checkpoint/day. `completed_seconds` accumulates capped playback reports (`<= 60s` per report).
- **Streaks (`update_streak()`, `app.py:514-534`):** Increments if `last_active == yesterday`, resets to `1` otherwise. Tracks **daily return streaks**, not intra-session focus streaks.

### B. Engagement Risk Engine (`engagement.py`)
`compute_risk(db, student, now)` (`engagement.py:104-182`) sums 5 capped signals (max `100`):
1. **Inactivity (`max 35`):** `days_inactive >= 2` $\to$ `min(35, (days_inactive - 1) * 35 / 6)` (7+ days = 35 pts). Activity dates come from `checkpoint_attempts`, `assessment_attempts`, `attendance`, `daily_learning_goals` (`completed_seconds > 0` or `completed_checkpoints > 0`), `enrollments`, and `users.last_active`.
2. **Low Weekly Activity (`max 15`):** Active distinct days in last 7 days vs `expected = min(3, account_age + 1)` $\to$ `15 * (expected - active_days) / expected`.
3. **Assessment Performance (`max 25`):** Up to `20 * (60 - recent_avg) / 60` if average of last 3 attempts `< 60%`, plus `+5` if latest score dropped `>= 15` points below the prior 3 attempts' average.
4. **Checkpoint Struggle (`max 10`):** `min(10, 4 * failing)` for `checkpoint_attempts` with `correct=0` in the last 14 days.
5. **Stalled Progress / No Enrollment (`max 15`):** `15` pts if `enrolled == 0` and `account_age >= 3`; else `min(15, 8 * stalled)` for uncompleted courses `< 50%` progress enrolled `>= 7` days ago.
- **Thresholds:** `high >= 60`, `medium >= 30`, `low < 30`.
- **Nudges & Return Tracking (`engagement.py:220-344`):** `compose_nudge()` crafts copy based on top risk factor. `send_nudge()` inserts into `nudges` and `notifications` (plus optional email). `recently_nudged()` enforces a `3`-day cooldown. `mark_return()` sets `returned_at` on open nudges sent within `48` hours whenever `record_learning_action()` fires (enrolling, checkpoint, video playback `> 0`, submitting assessment). `nudge_effectiveness()` excludes fresh nudges still inside the 48h window without a return so they don't depress the rate.

---

## 14. Analytics Investigation

- **Student Dashboard (`app.py:1084-1109`):** Aggregates enrolled count, completed count, `AVG(assessment_attempts.score)`, `attendance` count (`status='present'`), and assessment attempt count.
- **Student Analytics (`/analytics`, `app.py:1113-1142` + `StudentAnalytics.jsx`):**
  - **Quiz Performance Chart:** Last 20 `quiz_results` ordered chronologically, plotted with Chart.js. Average score computed client-side in `StudentAnalytics.jsx` (and SSR fallback).
  - **Topic Mastery:** All `learner_topic_performance` rows for the student, filterable by `needs_focus` / `developing` / `strong`.
  - **Attendance History:** Last 50 `attendance` rows joined with `courses.title`.
- **Admin Dashboard (`/admin`, `app.py:1470-1494`):** Platform totals (`users`, `courses`, `published`, `enrollments`, `assessment_attempts`, `AVG(score)`), Chart.js doughnut chart, high/medium risk summary, top 3 at-risk learners, and 48h return rate.
- **Admin At-Risk (`/admin/at-risk` + `AdminAtRisk.jsx`):** Evaluates all students live, persists today's `risk_snapshots`, queries 14-day `risk_history()`, and displays per-trigger effectiveness (`by_reason`).

---

## 15. Career and Skill Development Investigation

- **Career Goals (`VERIFIED`):** Captured optionally at registration (`users.career_goal`) and displayed on `student_dashboard.html`. **Limitation:** No UI/route exists for a student to update `career_goal` after signup.
- **Skill Level Tracking (`VERIFIED`):** `users.skill_level` (`beginner`/`intermediate`/`advanced`) updates dynamically after every AI assessment via `recalculate_skill_level()`.
- **Skill-Gap Identification (`VERIFIED`):** `learner_topic_performance` classifies per-topic weaknesses (`needs_focus` / `developing`) and surfaces them on `student_dashboard.html` (`.focus-strip`), `assessment_result.html`, `StudentAnalytics.jsx`, and `AdminStudentDetail.jsx`.
- **Career-Aligned Recommendations & Roadmaps (`PARTIALLY IMPLEMENTED`):** `build_personalized_recommendations()` matches tokens in `career_goal` against course metadata (`+35` pts) and orders recommendations into `learning_path_items`, **but** courses have no prerequisite DAG/structured multi-course roadmap or industry skill taxonomy—only a flat ranked list using substring matching (e.g., short words like `"in"` or `"it"` could match accidentally via `re.split(r"[,;/ ]+", career)`).

---

## 16. Security Audit

| Severity | Finding | File & Location | Risk / Detail |
|---|---|---|---|
| **High** | Hardcoded insecure fallback `SECRET_KEY` | [app.py:25-27](file:///c:/Development/LifelongLearningEngagement/app.py#L25-L27) | If `SECRET_KEY` env var is absent, Flask uses `"dev-only-change-this-secret-key"`, enabling session cookie forgery & admin impersonation. |
| **Medium** | No rate limiting on `/login` or `/register` | [app.py:689-747](file:///c:/Development/LifelongLearningEngagement/app.py#L689-L747) | Allows unlimited brute-force password guessing or mass account creation. |
| **Medium** | CSRF exemption on `/login` and `/register`; `GET /logout` | [app.py:433, 750](file:///c:/Development/LifelongLearningEngagement/app.py#L433) | Login CSRF possible; any `<img>` or link to `/logout` forces user sign-out. |
| **Medium** | Client-trusted `progress` and `completion_seconds` | [app.py:1234, 1339](file:///c:/Development/LifelongLearningEngagement/app.py#L1234) | Student can POST `{"progress": 100}` (if checkpoints passed) or arbitrary `completion_seconds` to `submit_assessment` (`started_at` is unused `None`). |
| **Medium** | `admin_ai_generate` & `admin_ai_assessment` lack rate limits | [app.py:1587, 1751](file:///c:/Development/LifelongLearningEngagement/app.py#L1587) | Compromised admin session can trigger unbounded Gemini API calls. |
| **Low** | Raw exception string returned to client on AI failure | [app.py:1299-1300](file:///c:/Development/LifelongLearningEngagement/app.py#L1299-L1300) | `jsonify({"ok": False, "message": str(exc)}), 500` may expose internal SDK/network details. |
| **Low** | Potential XSS / injection review | Templates & React | **Mitigated (`VERIFIED`):** Jinja2 autoescaping + `|tojson` inside `<script type="application/json">` + React JSX escaping prevent reflected/stored XSS (`|safe`, `innerHTML`, `dangerouslySetInnerHTML` absent). Note: inline `onsubmit="return confirm(...)"` exists in `admin_dashboard.html:85` (safe static string). |
| **Low** | SQL injection review | `app.py`, `engagement.py` | **Mitigated (`VERIFIED`):** All SQL queries use `?` parameter bindings (dynamic SQL in `visible_assessment_sql()` only injects a hardcoded `alias` string). |
| **Low** | Open redirect review | [app.py:1714-1716](file:///c:/Development/LifelongLearningEngagement/app.py#L1714-L1716) | `admin_nudge_student` enforces `nxt.startswith("/admin") and "//" not in nxt` (tested in `test_engagement.py`). |
| **Informational** | No file upload handler | Codebase-wide | No `request.files` upload routes exist; `video_url` validates `http(s)://` or `/static/` (`app.py:1509-1513`). |
| **Informational** | CORS | Codebase-wide | No CORS headers/middleware configured; strictly same-origin. |

---

## 17. Testing and Code Quality

### Automated Test Execution (`VERIFIED`)
Executed `python -m pytest -v` (uses isolated `tempfile.TemporaryDirectory` / `tmp_path` SQLite DBs and fake quiz generators—does not alter `learninglearning.db`):
- **Result:** **`41 passed, 8 subtests passed in 21.75s`** (`test_suite.py`: 7 tests; `tests/test_app.py`: 20 tests; `tests/test_engagement.py`: 14 tests).

### Coverage & Untested Areas (`VERIFIED`)
- **Well-Tested:** Auth/registration, CSRF rejection, RBAC (`student` vs `admin`), checkpoint retries & XP, verified completion, progress monotonicity, daily goal initialization/minute cap, AI quiz privacy & daily quota, averaged `skill_level`, React island payload & bundle serving, 5-signal risk scoring, cooldowns, 48h nudge returns, email channel recording, open-redirect blocking.
- **Untested:**
  - Actual React DOM interaction & video playback in a real browser (Playwright/Vitest/RTL are not configured).
  - Live `generate_ai_quiz()` Gemini SDK call (`monkeypatch` replaces it in tests).
  - `/contact-admin`, `/admin/messages/.../read|reply`, `/notifications/send`, `/admin/notifications/clear`, `/admin/course/<id>/delete`, `/admin/checkpoint/<id>/delete`, `/admin/assessment/<id>/delete`, `email_sender()` SMTP flow, CLI commands (`init-db`, `engagement-cycle`).

### Code Quality & Maintainability
- **Monolithic `app.py` (1,805 lines):** Mixes DDL migrations, auth, business logic, AI integration, and 39 HTTP handlers without Flask Blueprints.
- **Code Duplication:**
  - `init_db()` (`app.py:338-386`) duplicates table creation already performed in `executescript()` (`lines 96-312`).
  - `admin_ai_generate()` and `admin_ai_assessment()` duplicate quiz generation flow.
  - `current_user()` runs 3 DB queries per authenticated page request (`login_required`, `inject_globals`, `inject_notification_globals`).
  - `admin_dashboard` (`app.py:1487`), `admin_students` (`app.py:1625`), `admin_at_risk` (`app.py:1686`) re-run `engagement.evaluate_all(db)` synchronously on page load.

---

## 18. Documentation Accuracy

Comparison of [README.md](file:///c:/Development/LifelongLearningEngagement/README.md) and [Updated_Research_Paper.md](file:///c:/Development/LifelongLearningEngagement/Updated_Research_Paper.md) against actual source code:

| Documented Claim | Actual Code Reality | Classification |
|---|---|---|
| **SuperMemo-2 (SM-2) Spaced Repetition** (`README.md:9,42,68`, `Updated_Research_Paper.md:15,47,69,188`) | Zero SM-2 code, ease factors, intervals, or review queues exist anywhere. | **NOT IMPLEMENTED** |
| **Tabular Q-Learning ($\epsilon$-greedy)** (`README.md:67`, `Updated_Research_Paper.md:14,46,93`) | `build_personalized_recommendations()` uses deterministic weighted point addition (`+45`, `+35`, `+22`, `+4`). | **NOT IMPLEMENTED** |
| **Logs LLM prompt tokens and latencies** (`README.md:70`, `Updated_Research_Paper.md:125`) | `ai_generation_logs` stores `model`, `question_count`, `prompt_context`, `status`, `error_message`, `created_at`—no token counts or execution latency. | **PARTIALLY IMPLEMENTED** |
| **Empirical Study Metrics (89.7% precision, 2.04x time, 78.5% SM-2 retention, 150+ questions)** (`README.md:105-113`, `Updated_Research_Paper.md:222-249`) | No evaluation dataset, precision/F1 calculation scripts, or experiment logs exist in the repository to verify these numbers from code. | **UNVERIFIED** |
| **In-Video Checkpoints, Gemini + Pydantic, Topic Diagnostics, Daily Goals, Streaks, 5-Signal Risk Engine, 48h Return Tracking** | All directly present and tested in `app.py`, `engagement.py`, and `frontend/src/`. | **VERIFIED** |
| **README Directory Tree (`README.md:178-197`)** | Outdated: omits `frontend/` and `static/react/islands.js` (added later) and lists `CAPSTONE (2).pdf` which is not in the workspace. | **PARTIALLY IMPLEMENTED** (stale docs) |

---

## 19. Capstone Objective Alignment

**Objective 1:** *Provide inclusive, technology-driven learning opportunities that promote reskilling, upskilling, and lifelong personal/professional growth.*
- **Supporting (`VERIFIED`):** Open student registration with `career_goal`, course catalog categorized by level (`beginner`/`intermediate`/`advanced`) and `career_target`, personalized upskilling progression (`beginner -> intermediate -> advanced` via `recalculate_skill_level()`), AI-tailored assessments, and adaptive learning paths.
- **Partially Implemented:** Career goal cannot be edited post-registration; recommendation matching relies on simple substring checks; no structured multi-course credential/roadmap milestones.
- **Missing:** Spaced repetition review queues, skill-gap diagnostic pre-assessment before enrolling, conversational AI tutor for self-paced support.

**Objective 2:** *Integrate digital tools for accessible, personalized, and sustainable education across all age groups.*
- **Supporting (`VERIFIED`):** Responsive CSS + Bootstrap 5 + React 18 interactive UIs, low-bandwidth SQLite single-process architecture, active video checkpoints preventing passive zoning out, daily micro-goals (`30 min / 1 checkpoint`), streaks, achievements, and automated 5-signal dropout risk nudges with 48h return measurement.
- **Partially Implemented:** Video player only supports direct `.mp4` streams (excluding YouTube/Vimeo links); no countdown timers or checkpoint response-latency metrics; topbar search (`#globalSearch`) is non-functional.
- **Missing:** Accessibility controls (video captions/transcripts, keyboard shortcut audit, high-contrast/font-size controls for diverse age groups), offline/PWA support, conversational AI study companion.

---

## 20. Existing Bugs and Limitations

1. **`create_broadcast_notification()` SQL Binding Crash (`app.py:810-821`):** 5 `?` placeholders with 6 tuple values (`0` passed both inline in SQL and in tuple). Fails with `sqlite3.ProgrammingError` if ever called.
2. **`admin_ai_assessment` Ignores `topic` Input (`app.py:1765-1780`):** Parses `selected_topic` from POST form, passes it back to template, but never forwards it to `generate_ai_quiz()`. Also lacks `difficulty in DIFFICULTIES` validation, and `admin_ai_assessment.html` caps `max="20"` vs backend `30` and resets `<select name="difficulty">` on reload.
3. **Topbar `#globalSearch` Non-Functional (`templates/base.html:57`):** Input renders on all authenticated pages with zero JS or backend search route.
4. **Notification Bell UI Desync (`templates/base.html:110-124`):** Clicking "Mark read" or "Mark all read" leaves `.notification-dot` and `"X unread"` stale until the 10-second polling interval fires.
5. **YouTube / External Video URL Incompatibility (`LearnRoom.jsx:209-224`, `test_suite.py:170`):** `parse_course_form()` accepts `https://www.youtube.com/watch?v=...`, but HTML5 `<video><source type="video/mp4">` cannot play YouTube watch pages.
6. **Video Position Does Not Resume from `last_watched` (`LearnRoom.jsx`):** `enrollments.last_watched` is persisted in SQLite (`app.py:1250`), yet `LearnRoom.jsx` never restores `video.currentTime` on load.
7. **Sequential Checkpoints Without Time Limits (`LearnRoom.jsx`):** Checkpoints have no countdown timer or response-time logging; `assessment_attempts.started_at` is always `NULL` (`app.py:1362`).
8. **Duplicate Daily Checkpoint Cap Logic (`app.py:1215-1217`):** `sync_daily_goal(student_id)` already recounts today's passed checkpoints (`cp`), and line 1216 immediately adds `+1` capped by `target_checkpoints` (which `sync_daily_goal` later resets on dashboard view).

---

## 21. Redundant or Unused Components

- **`create_broadcast_notification()` (`app.py:810-821`):** Unused (and broken); `admin_send_notification()` implements broadcasting inline instead.
- **`db_student_id_for_course()` (`app.py:1604-1606`):** Unused helper in `app.py`.
- **Duplicate `CREATE TABLE` blocks in `init_db()` (`app.py:338-386`):** Redundant with `executescript()` on lines 96-312.
- **`quiz_results` table (`app.py:154-163`):** Largely redundant with `assessment_attempts` (`app.py:201-213`), differing mainly by lacking `assessment_id` FK.
- **`assessment_attempts.started_at` column (`app.py:209`):** Always inserted as `None`.
- **`chart.js@4.4.4` CDN in `templates/base.html:14`:** Loaded globally on every page even though 3 of the 4 charts now bundle `chart.js@4.6.2` inside `static/react/islands.js` (only `admin_dashboard.html` still uses the global CDN `Chart`).

---

## 22. Technical Decisions Required

1. **Should we remove or actually implement the README's claimed SM-2 Spaced Repetition and Q-Learning features?**
   - *Why it matters:* Academic examiners comparing `Updated_Research_Paper.md`/`README.md` against the code will immediately flag missing algorithms.
   - *Discovered:* Neither algorithm exists; heuristic scoring and `learner_topic_performance` already provide clean foundations for SM-2.
   - *Recommendation:* Implement a real, lightweight **SM-2 review queue** on top of `learner_topic_performance` (high pedagogical value, feasible in SQLite), and either implement a simple contextual bandit/Q-table update or update the paper/README to accurately call the current path scorer a **Multi-Factor Heuristic Recommender** (keeping docs 100% honest).
2. **Should we keep the hybrid Jinja2 + React Islands architecture or migrate the remaining 13 templates to a full React SPA?**
   - *Why it matters:* Affects deployment complexity, authentication/CSRF, and all 41 existing Python tests.
   - *Discovered:* The current React Islands approach preserves single-command `python app.py` execution and 100% test compatibility while making the 6 complex pages reactive.
   - *Recommendation:* Keep the **React Islands** architecture for the capstone unless a decoupled SPA is explicitly required.
3. **Should we add a Conversational AI Tutor alongside AI Quiz Generation?**
   - *Why it matters:* Directly enhances *"AI-assisted learning"* and *"personalized education"* objectives.
   - *Discovered:* `google-genai 3.6.1` is already integrated (`app.py:35`), so adding a course-contextualized tutor endpoint (`POST /api/student/course/<id>/tutor`) requires no new external SDKs—only a new `tutor_messages` table and rate limiting.
   - *Recommendation:* Yes—build a scoped, course-aware Socratic AI tutor drawer inside `LearnRoom.jsx` with per-student daily rate limits.
4. **How should video hosting be handled for real course demos (local `.mp4` vs YouTube embeds)?**
   - *Why it matters:* Currently any YouTube link entered by an instructor fails silently in `<video>`.
   - *Recommendation:* Support both direct `.mp4`/`/static/` streams **and** YouTube links via the YouTube IFrame Player API inside `LearnRoom.jsx`.
5. **Should we unify `quiz_results` into `assessment_attempts` and add server-tracked `started_at`?**
   - *Why it matters:* Eliminates duplicate writes, prevents orphan analytics after assessment deletion, and prevents client-side timer tampering.
   - *Recommendation:* Yes—migrate `/analytics` and `get_adaptive_context()` to read `assessment_attempts` (keeping `quiz_results` populated or migrating cleanly via `init_db()`).
6. **Should we refactor `app.py` (1,805 lines) into Flask Blueprints before adding new modules?**
   - *Why it matters:* Adding a tutor, SM-2, and time-bound checkpoint telemetry into a single 1,805-line file increases regression risk.
   - *Recommendation:* Split into `db.py`, `auth.py`, `student.py`, `admin.py`, `ai_engine.py`, keeping `app.py` as the clean factory/entrypoint (preserving test imports).

---

## 23. Recommended Development Priorities

1. **Priority 1 — Close Capstone & Research Alignment Gaps (Highest Impact for Review):**
   - Add **visible countdown timers**, **time-bound checkpoints**, **checkpoint response latency (`response_ms`)**, and **intra-session focus streaks** (`visibilityState`/consecutive passes) to `LearnRoom.jsx` and `checkpoint_attempts`.
   - Restore playback from `enrollments.last_watched` and add **YouTube IFrame API** support in `LearnRoom.jsx`.
   - Wire `selected_topic` into `generate_ai_quiz()` in `admin_ai_assessment`, validate `difficulty`, and log Gemini token usage & latency in `ai_generation_logs`.
2. **Priority 2 — High-Value Capstone Differentiators:**
   - Implement **SM-2 Spaced Repetition** (`review_items` table + daily "Due for Review" card) driven by `learner_topic_performance` / assessment results.
   - Add a **Course-Contextualized Socratic AI Tutor** inside `LearnRoom.jsx` (using existing `google-genai` SDK + daily quota).
3. **Priority 3 — Bug Fixes, Security & Code Health:**
   - Cache `current_user()` on `flask.g`; fix `create_broadcast_notification()` (or remove dead code); implement or remove `#globalSearch`; fix notification badge sync in `base.html`.
   - Enforce non-default `SECRET_KEY` in production, add login rate limiting, move `started_at` server-side for assessments, and align `README.md` / `Updated_Research_Paper.md` strictly with verified code.

---

## 24. Files and Modules Likely to Require Changes (Next Stage)

- **[app.py](file:///c:/Development/LifelongLearningEngagement/app.py):** Schema extensions (SM-2, checkpoint `time_limit_seconds` / `response_ms`, tutor history), `admin_ai_assessment` `topic` fix, `ai_generation_logs` token/latency logging, `current_user()` `g` caching, `create_broadcast_notification` fix/removal, login rate limiting, Blueprint split (optional).
- **[engagement.py](file:///c:/Development/LifelongLearningEngagement/engagement.py):** Optional incorporation of focus streaks / SM-2 overdue reviews into risk signals; query batching if scaling.
- **[frontend/src/islands/LearnRoom.jsx](file:///c:/Development/LifelongLearningEngagement/frontend/src/islands/LearnRoom.jsx):** Checkpoint countdown timer, response-time capture, `last_watched` resume, YouTube IFrame support, AI tutor drawer.
- **[frontend/src/islands/TakeAssessment.jsx](file:///c:/Development/LifelongLearningEngagement/frontend/src/islands/TakeAssessment.jsx):** Optional countdown mode & per-question timing telemetry.
- **[templates/base.html](file:///c:/Development/LifelongLearningEngagement/templates/base.html):** Instant notification badge update on read/read-all; wire or remove `#globalSearch`.
- **[templates/admin_ai_assessment.html](file:///c:/Development/LifelongLearningEngagement/templates/admin_ai_assessment.html):** Align `max="30"` and persist `difficulty` selection.
- **[README.md](file:///c:/Development/LifelongLearningEngagement/README.md) & [Updated_Research_Paper.md](file:///c:/Development/LifelongLearningEngagement/Updated_Research_Paper.md):** Synchronize technical claims, architecture diagram (add React Islands), and directory tree with actual code.
- **[tests/test_app.py](file:///c:/Development/LifelongLearningEngagement/tests/test_app.py) & [tests/test_engagement.py](file:///c:/Development/LifelongLearningEngagement/tests/test_engagement.py):** Add tests for any new timer, SM-2, tutor, and topic-generation endpoints.

---

## 25. Final Technical Assessment

AdaptiveLearn has a **solid, working engineering foundation** that already surpasses standard CRUD student projects: strict relational cascades, enrollment-gated active video checkpoints, Pydantic-validated Gemini assessment generation, React 18 interactive islands, an explainable 5-signal dropout risk engine with closed-loop 48-hour return measurement, and 41 passing automated tests.

Its primary vulnerabilities before a final academic defense are **(1) unimplemented claims in the README/research paper (SM-2, Q-Learning, token/latency logs)**, **(2) missing visible countdown timers and checkpoint response-time / intra-session focus tracking**, and **(3) HTML5 `<video>` incompatibility with YouTube links plus minor dead/incomplete code paths (`admin_ai_assessment` topic, `#globalSearch`, `create_broadcast_notification`)**. Resolving these targeted gaps—without discarding the healthy existing core—will turn AdaptiveLearn into a cohesive, fully verifiable, defense-ready capstone system.
