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

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Filler, Tooltip, Legend);

/**
 * Interactive student learning analytics: Chart.js score curve,
 * filterable cognitive topic mastery, and searchable attendance logs.
 */
export default function StudentAnalytics({ payload }) {
  const { results, attendance, topics, review_summary = {}, review_activity = [] } = payload;

  const [topicFilter, setTopicFilter] = useState('all');
  const [attendanceQuery, setAttendanceQuery] = useState('');

  const avgScore = useMemo(() => {
    if (!results.length) return 0;
    const sum = results.reduce((acc, r) => acc + Number(r.score || 0), 0);
    return Math.round(sum / results.length);
  }, [results]);

  const totalRecentReviews = useMemo(
    () => review_activity.reduce((acc, r) => acc + Number(r.count || 0), 0),
    [review_activity]
  );

  const chartData = useMemo(() => {
    const ordered = [...results].reverse();
    return {
      labels: ordered.map((r) => String(r.taken_at || '').slice(0, 10)),
      datasets: [
        {
          label: 'Quiz score',
          data: ordered.map((r) => Number(r.score || 0)),
          borderColor: '#635bff',
          backgroundColor: '#635bff18',
          fill: true,
          tension: 0.4,
          pointRadius: 4,
          pointHoverRadius: 6,
        },
      ],
    };
  }, [results]);

  const chartOptions = useMemo(
    () => ({
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        y: {
          min: 0,
          max: 100,
          ticks: { callback: (v) => `${v}%` },
        },
        x: {
          grid: { display: false },
        },
      },
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (ctx) => `Score: ${ctx.parsed.y}%`,
          },
        },
      },
    }),
    []
  );

  const filteredTopics = useMemo(() => {
    if (topicFilter === 'all') return topics;
    return topics.filter((t) => t.strength_level === topicFilter);
  }, [topics, topicFilter]);

  const filteredAttendance = useMemo(() => {
    const q = attendanceQuery.trim().toLowerCase();
    if (!q) return attendance;
    return attendance.filter(
      (a) =>
        (a.title || '').toLowerCase().includes(q) ||
        (a.attendance_date || '').toLowerCase().includes(q)
    );
  }, [attendance, attendanceQuery]);

  return (
    <>
      <div
        className="feature-image page-feature mb-4"
        style={{
          backgroundImage:
            "linear-gradient(100deg,rgba(35,28,92,.70),rgba(7,75,91,.35)),url('https://images.unsplash.com/photo-1551288049-bebda4e38f71?auto=format&fit=crop&w=1400&q=80')",
        }}
      ></div>

      <div className="dashboard-head">
        <div>
          <div className="eyebrow">DATA-DRIVEN LEARNING</div>
          <h1>Your learning analytics</h1>
          <p className="muted">Turn your performance data into better learning decisions.</p>
        </div>
      </div>

      <div className="row g-4 mb-4">
        <div className="col-xl-8">
          <div className="chart-card">
            <div className="section-title mt-0">
              <h3>Quiz performance</h3>
              <span className="badge-soft">Recent attempts ({results.length})</span>
            </div>
            <div className="chart-wrap">
              {results.length > 0 ? (
                <Line data={chartData} options={chartOptions} />
              ) : (
                <div className="empty-state h-100 d-flex flex-column justify-content-center">
                  <p className="muted mb-0">Complete an assessment to view your score trajectory.</p>
                </div>
              )}
            </div>
          </div>
        </div>

        <div className="col-xl-4">
          <div className="chart-card h-100">
            <div className="section-title mt-0">
              <h3>Performance snapshot</h3>
            </div>
            <div className="text-center py-3">
              <div className="display-3 fw-bold text-primary">{avgScore}%</div>
              <p className="muted mb-2">Average recorded quiz score</p>
              <i className="bi bi-graph-up-arrow fs-2 text-success"></i>
              <div className="row g-2 mt-3 text-start">
                <div className="col-4">
                  <div className="p-2 rounded-3 bg-light text-center">
                    <div className="fw-bold text-primary">{review_summary.due_count || 0}</div>
                    <div className="text-muted" style={{ fontSize: '11px' }}>SM-2 Due</div>
                  </div>
                </div>
                <div className="col-4">
                  <div className="p-2 rounded-3 bg-light text-center">
                    <div className="fw-bold text-success">{review_summary.mastered_count || 0}</div>
                    <div className="text-muted" style={{ fontSize: '11px' }}>Mastered</div>
                  </div>
                </div>
                <div className="col-4">
                  <div className="p-2 rounded-3 bg-light text-center">
                    <div className="fw-bold text-dark">{totalRecentReviews}</div>
                    <div className="text-muted" style={{ fontSize: '11px' }}>14d Reviews</div>
                  </div>
                </div>
              </div>
              <p className="small muted mt-3 mb-0">
                Your quiz scores, response pace, and SM-2 spaced repetition intervals guide recommendations.
              </p>
            </div>
          </div>
        </div>
      </div>

      <div className="row g-4 mb-4">
        <div className="col-xl-6">
          <div className="chart-card h-100">
            <div className="section-title mt-0 flex-wrap gap-2">
              <div>
                <h3>Topic mastery</h3>
                <p className="muted small mb-0">Cognitive diagnostics across assessed learning topics.</p>
              </div>
              {topics.length > 0 && (
                <div className="btn-group btn-group-sm" role="group">
                  {[
                    ['all', 'All'],
                    ['needs_focus', 'Focus'],
                    ['developing', 'Developing'],
                    ['strong', 'Strong'],
                  ].map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      className={`btn ${topicFilter === key ? 'btn-primary' : 'btn-outline-secondary'}`}
                      onClick={() => setTopicFilter(key)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {filteredTopics.length > 0 ? (
              filteredTopics.map((t, i) => {
                const mastery = String(t.strength_level || 'developing')
                  .replace(/_/g, ' ')
                  .replace(/^./, (c) => c.toUpperCase());
                return (
                  <div className="mb-3" key={`${t.topic}-${i}`}>
                    <div className="mini-row mb-1">
                      <span className="fw-semibold">{t.topic}</span>
                      <strong className="text-primary">{Math.round(t.accuracy)}%</strong>
                    </div>
                    <div className="progress mb-1" style={{ height: '8px' }}>
                      <div className="progress-bar" style={{ width: `${t.accuracy}%` }}></div>
                    </div>
                    <div className="d-flex justify-content-between small text-muted">
                      <span>
                        Mastery: <span className="badge bg-light text-dark border">{mastery}</span>
                      </span>
                    </div>
                  </div>
                );
              })
            ) : (
              <div className="empty-state py-4 text-center">
                <i className="bi bi-cpu fs-2 text-muted mb-2 d-block"></i>
                <p className="muted mb-0">
                  {topics.length === 0
                    ? 'Complete AI assessments to track micro-topic mastery.'
                    : 'No topics match the selected filter.'}
                </p>
              </div>
            )}
          </div>
        </div>

        <div className="col-xl-6">
          <div className="chart-card h-100">
            <div className="section-title mt-0 flex-wrap gap-2">
              <div>
                <h3>Attendance history</h3>
                <p className="muted small mb-0">Verified learning checkpoints recorded as attendance.</p>
              </div>
              {attendance.length > 0 && (
                <input
                  type="search"
                  className="form-control form-control-sm"
                  style={{ maxWidth: '210px', minHeight: '34px' }}
                  placeholder="Search course or date..."
                  value={attendanceQuery}
                  onChange={(e) => setAttendanceQuery(e.target.value)}
                />
              )}
            </div>

            <div className="admin-table">
              <table className="table">
                <thead>
                  <tr>
                    <th>Course</th>
                    <th>Date</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredAttendance.length > 0 ? (
                    filteredAttendance.map((a, idx) => (
                      <tr key={`${a.title}-${a.attendance_date}-${idx}`}>
                        <td>{a.title}</td>
                        <td>{a.attendance_date}</td>
                        <td>
                          <span className="badge bg-success-subtle text-success">Verified</span>
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan="3" className="text-center py-4 muted">
                        {attendance.length === 0
                          ? 'No verified attendance yet.'
                          : 'No attendance records match your search.'}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
