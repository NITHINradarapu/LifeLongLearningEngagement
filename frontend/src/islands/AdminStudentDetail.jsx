import React, { useMemo, useState } from 'react';
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Filler,
  Tooltip,
  Legend,
} from 'chart.js';
import { Line } from 'react-chartjs-2';
import { getCsrfToken } from '../utils/api';

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Filler, Tooltip, Legend);

/**
 * Interactive learner profile & intervention workspace for administrators.
 */
export default function AdminStudentDetail({ payload }) {
  const { student, courses, quizzes, topics, risk, riskHistory, nudges, suggested, urls } = payload;
  const [activeTab, setActiveTab] = useState('courses');
  const csrfToken = getCsrfToken();

  const chartData = useMemo(
    () => ({
      labels: riskHistory.map((h) => String(h.snapshot_date || '').slice(5)),
      datasets: [
        {
          label: 'Risk score',
          data: riskHistory.map((h) => h.score),
          borderColor: '#ef476f',
          backgroundColor: '#ef476f18',
          fill: true,
          tension: 0.35,
          pointRadius: 3,
        },
      ],
    }),
    [riskHistory]
  );

  const chartOptions = useMemo(
    () => ({
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        y: { min: 0, max: 100 },
        x: { grid: { display: false } },
      },
      plugins: { legend: { display: false } },
    }),
    []
  );

  return (
    <>
      <a href={urls.students} className="muted small text-decoration-none">
        <i className="bi bi-arrow-left"></i> Back to students
      </a>

      <div className="dashboard-head mt-3">
        <div>
          <div className="eyebrow">LEARNER PROFILE</div>
          <h1>{student.name}</h1>
          <p className="muted">
            {student.email} · Career: {student.career_goal || 'Not specified'}
          </p>
        </div>
        <span className="badge-soft">{String(student.skill_level || 'beginner').toUpperCase()} LEVEL</span>
      </div>

      <div className="row g-4 mb-4">
        <div className="col-xl-7">
          <div className="chart-card h-100">
            <div className="d-flex justify-content-between align-items-start gap-3">
              <div>
                <div className="eyebrow">ENGAGEMENT RISK</div>
                <div className="d-flex align-items-center gap-2 mt-2">
                  <span className="risk-score" style={{ fontSize: '40px' }}>
                    {risk.score}
                  </span>
                  <span className={`risk-pill risk-${risk.level}`}>{risk.level} risk</span>
                </div>
                <div className="risk-bar" style={{ width: '220px' }}>
                  <span className={risk.level} style={{ width: `${risk.score}%` }}></span>
                </div>
              </div>
              <form method="post" action={urls.nudgeStudent}>
                <input type="hidden" name="_csrf_token" value={csrfToken} />
                <input type="hidden" name="next" value={urls.self} />
                <button className="btn btn-gradient">
                  <i className="bi bi-send-fill me-1"></i>Send nudge
                </button>
              </form>
            </div>

            <h5 className="mt-4 mb-2" style={{ fontSize: '14px' }}>
              Why this score
            </h5>
            {risk.reasons && risk.reasons.length > 0 ? (
              risk.reasons.map((r, idx) => (
                <div className="mini-row border-bottom pb-2" key={`${r.key}-${idx}`}>
                  <span>
                    <strong style={{ color: 'var(--ink)' }}>{r.label}</strong>
                    <br />
                    {r.detail}
                  </span>
                  <strong className="text-danger">+{r.points}</strong>
                </div>
              ))
            ) : (
              <p className="small muted">No risk signals: this learner is on track.</p>
            )}

            <div className="nudge-preview mt-3">
              <div className="small fw-bold mb-1">Suggested nudge</div>
              <strong>{suggested[0]}</strong> {suggested[1]}
            </div>
          </div>
        </div>

        <div className="col-xl-5">
          <div className="chart-card h-100">
            <h3>Risk history</h3>
            {riskHistory.length > 1 ? (
              <div style={{ height: '150px' }}>
                <Line data={chartData} options={chartOptions} />
              </div>
            ) : (
              <p className="small muted">History builds as daily snapshots are recorded.</p>
            )}

            <h5 className="mt-3 mb-2" style={{ fontSize: '14px' }}>
              Nudges
            </h5>
            {nudges.length > 0 ? (
              nudges.map((n) => (
                <div className="mini-notification" key={n.id}>
                  <i className="bi bi-heart-pulse"></i>
                  <div>
                    <strong>{n.title}</strong>
                    <p>
                      {String(n.sent_at || '').slice(0, 16).replace('T', ' ')} ·{' '}
                      {n.sent_by === null ? 'auto' : 'manual'} · {n.channel} · risk {n.risk_score}
                    </p>
                    <p className={n.returned_at ? 'text-success' : ''}>
                      {n.returned_at
                        ? `Returned ${String(n.returned_at).slice(0, 16).replace('T', ' ')}`
                        : 'No return yet'}
                    </p>
                  </div>
                </div>
              ))
            ) : (
              <p className="small muted">No nudges sent yet.</p>
            )}
          </div>
        </div>
      </div>

      {/* Interactive learner activity tabs */}
      <div className="chart-card">
        <div className="d-flex justify-content-between align-items-center flex-wrap gap-2 mb-3">
          <h3 className="mb-0">Learner performance breakdown</h3>
          <div className="btn-group btn-group-sm" role="group">
            {[
              ['courses', `Courses (${courses.length})`],
              ['quizzes', `Quizzes (${quizzes.length})`],
              ['topics', `Topic Mastery (${topics.length})`],
            ].map(([key, label]) => (
              <button
                key={key}
                type="button"
                className={`btn ${activeTab === key ? 'btn-primary' : 'btn-outline-secondary'}`}
                onClick={() => setActiveTab(key)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {activeTab === 'courses' && (
          <div className="admin-table">
            <table className="table">
              <thead>
                <tr>
                  <th>Course</th>
                  <th>Progress</th>
                  <th>Completion</th>
                </tr>
              </thead>
              <tbody>
                {courses.length > 0 ? (
                  courses.map((c, idx) => (
                    <tr key={`${c.title}-${idx}`}>
                      <td>{c.title}</td>
                      <td style={{ minWidth: '170px' }}>
                        <div className="progress">
                          <div className="progress-bar" style={{ width: `${c.progress}%` }}></div>
                        </div>
                        <small className="muted">{Math.round(c.progress)}%</small>
                      </td>
                      <td>
                        {c.completed ? (
                          <span className="text-success">Completed</span>
                        ) : (
                          <span className="muted">In progress</span>
                        )}
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan="3" className="empty-state">
                      No enrollments.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}

        {activeTab === 'quizzes' && (
          <div>
            {quizzes.length > 0 ? (
              quizzes.map((q, idx) => (
                <div
                  key={`${q.title}-${q.taken_at}-${idx}`}
                  className="d-flex justify-content-between align-items-center border-bottom py-3"
                >
                  <div>
                    <strong>{q.title}</strong>
                    <div className="small muted">{String(q.taken_at || '').slice(0, 10)}</div>
                  </div>
                  <div className="text-end">
                    <strong className="text-primary">{Number(q.score).toFixed(1)}%</strong>
                    <div className="small muted">{Math.round(q.completion_seconds || 0)} sec</div>
                  </div>
                </div>
              ))
            ) : (
              <div className="empty-state">No quiz results.</div>
            )}
          </div>
        )}

        {activeTab === 'topics' && (
          <div className="row g-3">
            {topics.length > 0 ? (
              topics.map((t, idx) => (
                <div className="col-md-6" key={`${t.topic}-${idx}`}>
                  <div className="border rounded-4 p-3">
                    <div className="mini-row mb-1">
                      <span className="fw-semibold">
                        {t.topic} <small className="muted">({t.title})</small>
                      </span>
                      <strong className="text-primary">{Math.round(t.accuracy)}%</strong>
                    </div>
                    <div className="progress mb-2" style={{ height: '8px' }}>
                      <div className="progress-bar" style={{ width: `${t.accuracy}%` }}></div>
                    </div>
                    <span className="badge bg-light text-dark border">
                      {String(t.strength_level || 'developing')
                        .replace(/_/g, ' ')
                        .replace(/^./, (c) => c.toUpperCase())}
                    </span>
                  </div>
                </div>
              ))
            ) : (
              <div className="col-12">
                <div className="empty-state">No topic mastery diagnostics yet.</div>
              </div>
            )}
          </div>
        )}
      </div>
    </>
  );
}
