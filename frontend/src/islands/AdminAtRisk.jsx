import React, { useMemo, useState } from 'react';
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  BarElement,
  BarController,
  PointElement,
  LineElement,
  LineController,
  Tooltip,
  Legend,
} from 'chart.js';
import { Chart } from 'react-chartjs-2';
import { getCsrfToken } from '../utils/api';

ChartJS.register(
  CategoryScale,
  LinearScale,
  BarElement,
  BarController,
  PointElement,
  LineElement,
  LineController,
  Tooltip,
  Legend
);

/**
 * Interactive Admin At-Risk Intelligence Dashboard:
 * - Risk overview stats & 48h nudge effectiveness
 * - 14-day mixed stacked bar + average risk trend chart
 * - Instant client-side level filtering & learner search
 * - CSRF-protected manual & bulk nudge triggers
 */
export default function AdminAtRisk({ payload }) {
  const {
    results,
    counts,
    level: initialLevel,
    lastNudges,
    effectiveness,
    history,
    autoLevel,
    emailEnabled,
    thresholds,
    cooldown,
    returnHours,
    urls,
  } = payload;

  const [levelFilter, setLevelFilter] = useState(initialLevel || 'all');
  const [searchQuery, setSearchQuery] = useState('');
  const csrfToken = getCsrfToken();

  const filteredResults = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return results.filter((r) => {
      if (levelFilter !== 'all' && r.level !== levelFilter) return false;
      if (!q) return true;
      const name = (r.student?.name || '').toLowerCase();
      const email = (r.student?.email || '').toLowerCase();
      return name.includes(q) || email.includes(q);
    });
  }, [results, levelFilter, searchQuery]);

  const handleLevelClick = (key) => {
    // If initial server payload was already pre-filtered to a subset, navigate to fetch full set
    if (initialLevel !== 'all' && key !== initialLevel) {
      window.location.href = `${urls.atRisk}?level=${encodeURIComponent(key)}`;
      return;
    }
    setLevelFilter(key);
    const nextUrl = key === 'all' ? urls.atRisk : `${urls.atRisk}?level=${encodeURIComponent(key)}`;
    if (window.history?.replaceState) {
      window.history.replaceState(null, '', nextUrl);
    }
  };

  const chartData = useMemo(
    () => ({
      labels: history.map((h) => String(h.snapshot_date || '').slice(5)),
      datasets: [
        {
          type: 'bar',
          label: 'High',
          data: history.map((h) => h.high),
          backgroundColor: '#ef476fcc',
          stack: 'n',
          yAxisID: 'y',
        },
        {
          type: 'bar',
          label: 'Medium',
          data: history.map((h) => h.medium),
          backgroundColor: '#f59e0bcc',
          stack: 'n',
          yAxisID: 'y',
        },
        {
          type: 'bar',
          label: 'Low',
          data: history.map((h) => h.low),
          backgroundColor: '#18b77bcc',
          stack: 'n',
          yAxisID: 'y',
        },
        {
          type: 'line',
          label: 'Average score',
          data: history.map((h) => h.avg_score),
          borderColor: '#635bff',
          backgroundColor: '#635bff',
          tension: 0.35,
          yAxisID: 'y1',
        },
      ],
    }),
    [history]
  );

  const chartOptions = useMemo(
    () => ({
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        x: { stacked: true, grid: { display: false } },
        y: {
          stacked: true,
          beginAtZero: true,
          ticks: { precision: 0 },
          title: { display: true, text: 'Learners' },
        },
        y1: {
          position: 'right',
          min: 0,
          max: 100,
          grid: { display: false },
          title: { display: true, text: 'Avg risk' },
        },
      },
      plugins: { legend: { position: 'bottom' } },
    }),
    []
  );

  const handleBulkConfirm = (e) => {
    if (
      !window.confirm(
        `Send a personalised nudge to every high-risk learner not nudged in the last ${cooldown} days?`
      )
    ) {
      e.preventDefault();
    }
  };

  return (
    <>
      <div className="dashboard-head">
        <div>
          <div className="eyebrow">ENGAGEMENT INTELLIGENCE</div>
          <h1>At-risk learners</h1>
          <p className="muted mb-0">
            Explainable dropout-risk scores from real learning activity, with personalised nudges and
            measured return rates.
          </p>
        </div>
        <form method="post" action={urls.nudgeHigh} onSubmit={handleBulkConfirm}>
          <input type="hidden" name="_csrf_token" value={csrfToken} />
          <button className="btn btn-gradient" disabled={!counts.high}>
            <i className="bi bi-send-fill me-1"></i> Nudge all high-risk
          </button>
        </form>
      </div>

      <div className="row g-3">
        <div className="col-6 col-lg-3">
          <div className="stat-card">
            <div className="stat-icon" style={{ background: '#ef476f14', color: '#d6335c' }}>
              <i className="bi bi-exclamation-octagon-fill"></i>
            </div>
            <div className="stat-value">{counts.high}</div>
            <div className="stat-label">High risk (score ≥ {thresholds[1]})</div>
          </div>
        </div>

        <div className="col-6 col-lg-3">
          <div className="stat-card">
            <div className="stat-icon" style={{ background: '#f59e0b18', color: '#b86e00' }}>
              <i className="bi bi-exclamation-triangle-fill"></i>
            </div>
            <div className="stat-value">{counts.medium}</div>
            <div className="stat-label">
              Medium risk ({thresholds[0]}–{thresholds[1] - 1})
            </div>
          </div>
        </div>

        <div className="col-6 col-lg-3">
          <div className="stat-card">
            <div className="stat-icon">
              <i className="bi bi-send-check-fill"></i>
            </div>
            <div className="stat-value">{effectiveness.sent}</div>
            <div className="stat-label">
              Nudges sent (30 days) · {effectiveness.automatic} automatic
            </div>
          </div>
        </div>

        <div className="col-6 col-lg-3">
          <div className="stat-card">
            <div className="stat-icon" style={{ background: '#18b77b14', color: '#11895b' }}>
              <i className="bi bi-arrow-return-left"></i>
            </div>
            <div className="stat-value">
              {effectiveness.return_rate !== null && effectiveness.return_rate !== undefined
                ? `${Math.round(effectiveness.return_rate)}%`
                : '—'}
            </div>
            <div className="stat-label">
              Returned within {returnHours} h ({effectiveness.returned}/{effectiveness.evaluable})
              {effectiveness.avg_hours_to_return !== null &&
              effectiveness.avg_hours_to_return !== undefined
                ? ` · avg ${effectiveness.avg_hours_to_return} h`
                : ''}
            </div>
          </div>
        </div>
      </div>

      <div className="row g-4 mt-1">
        <div className="col-xl-8">
          <div className="chart-card h-100">
            <div className="section-title mt-0">
              <h3>Risk trend (14 days)</h3>
              <span className="badge-soft">Daily snapshots</span>
            </div>
            {history.length > 0 ? (
              <div className="chart-wrap">
                <Chart type="bar" data={chartData} options={chartOptions} />
              </div>
            ) : (
              <div className="empty-state">The trend builds as daily snapshots are recorded.</div>
            )}
          </div>
        </div>

        <div className="col-xl-4">
          <div className="chart-card h-100">
            <h3 className="mb-3">How the score works</h3>
            <ul className="method-list">
              <li>
                <strong>Inactivity</strong> (up to 35): days since the last learning action
              </li>
              <li>
                <strong>Weekly activity</strong> (up to 15): active days vs a target of 3 per week
              </li>
              <li>
                <strong>Quiz performance</strong> (up to 25): recent average below 60% or a sharp drop
              </li>
              <li>
                <strong>Checkpoint struggle</strong> (up to 10): checkpoints tried but not passed
              </li>
              <li>
                <strong>Stalled progress</strong> (up to 15): old enrolments under 50%, or no course
                started
              </li>
            </ul>
            <hr />
            <p className="small muted mb-1">
              <i className="bi bi-robot me-1"></i>Automatic nudges:{' '}
              <strong>
                {autoLevel === 'high' || autoLevel === 'medium' ? autoLevel : 'off'}
              </strong>
              {(autoLevel === 'high' || autoLevel === 'medium') &&
                ` risk, at most one per learner every ${cooldown} days`}
              .
            </p>
            <p className="small muted mb-0">
              <i className="bi bi-envelope me-1"></i>Email delivery:{' '}
              <strong>
                {emailEnabled ? 'on' : 'off (in-app only; set SMTP_* in .env)'}
              </strong>
              .
            </p>
            {effectiveness.by_reason && Object.keys(effectiveness.by_reason).length > 0 && (
              <>
                <hr />
                <div className="small fw-bold mb-2">Return rate by trigger</div>
                {Object.entries(effectiveness.by_reason).map(([reason, b]) => (
                  <div className="mini-row" key={reason}>
                    <span>
                      {reason.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())}
                    </span>
                    <strong>
                      {b.returned}/{b.sent}
                    </strong>
                  </div>
                ))}
              </>
            )}
          </div>
        </div>
      </div>

      <div className="section-title flex-wrap gap-2">
        <h3>Learners by risk</h3>
        <div className="d-flex align-items-center gap-2 flex-wrap">
          <input
            type="search"
            className="form-control form-control-sm"
            style={{ width: '220px', minHeight: '34px' }}
            placeholder="Filter by learner name or email..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          <div className="risk-filter btn-group" role="group">
            {[
              ['all', 'All'],
              ['high', 'High'],
              ['medium', 'Medium'],
              ['low', 'Low'],
            ].map(([key, label]) => (
              <button
                key={key}
                type="button"
                className={`btn btn-sm ${
                  levelFilter === key ? 'btn-primary' : 'btn-outline-secondary'
                }`}
                onClick={() => handleLevelClick(key)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="admin-table">
        <div className="table-responsive">
          <table className="table">
            <thead>
              <tr>
                <th>Learner</th>
                <th>Risk</th>
                <th>Why</th>
                <th>Last activity</th>
                <th>Last nudge</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {filteredResults.length > 0 ? (
                filteredResults.map((r) => {
                  const s = r.student;
                  const n = lastNudges[String(s.id)];
                  const detailUrl = urls.studentDetailBase.replace('/0', `/${s.id}`);
                  const nudgeUrl = urls.nudgeStudentBase.replace('/0/', `/${s.id}/`);

                  return (
                    <tr key={s.id}>
                      <td>
                        <div className="d-flex align-items-center gap-2">
                          <div className="avatar">{String(s.name || '?')[0].toUpperCase()}</div>
                          <div>
                            <a className="fw-bold text-decoration-none" href={detailUrl}>
                              {s.name}
                            </a>
                            <div className="small muted">{s.email}</div>
                          </div>
                        </div>
                      </td>

                      <td style={{ minWidth: '120px' }}>
                        <div className="d-flex align-items-center gap-2">
                          <span className="risk-score">{r.score}</span>
                          <span className={`risk-pill risk-${r.level}`}>{r.level}</span>
                        </div>
                        <div className="risk-bar">
                          <span className={r.level} style={{ width: `${r.score}%` }}></span>
                        </div>
                      </td>

                      <td>
                        <div className="reason-chips">
                          {r.reasons && r.reasons.length > 0 ? (
                            r.reasons.map((reason, idx) => (
                              <span
                                className="reason-chip"
                                title={reason.detail}
                                key={`${reason.key}-${idx}`}
                              >
                                {reason.label}
                                <b>+{reason.points}</b>
                              </span>
                            ))
                          ) : (
                            <span className="small muted">On track</span>
                          )}
                        </div>
                      </td>

                      <td className="small">
                        {r.signals.last_activity}
                        <div className="muted">{r.signals.days_inactive} day(s) ago</div>
                      </td>

                      <td className="small">
                        {n ? (
                          <>
                            {String(n.sent_at || '').slice(0, 16).replace('T', ' ')}
                            <div
                              className={`nudge-status ${n.returned_at ? 'text-success' : 'muted'}`}
                            >
                              {n.returned_at ? (
                                <>
                                  <i className="bi bi-check-circle-fill me-1"></i>Returned
                                </>
                              ) : (
                                'Awaiting return'
                              )}{' '}
                              · {n.sent_by === null ? 'auto' : 'manual'}
                            </div>
                          </>
                        ) : (
                          <span className="muted">Never</span>
                        )}
                      </td>

                      <td className="text-end">
                        <form method="post" action={nudgeUrl}>
                          <input type="hidden" name="_csrf_token" value={csrfToken} />
                          <input type="hidden" name="next" value={window.location.pathname + window.location.search} />
                          <button className="btn btn-sm btn-outline-primary rounded-3">
                            <i className="bi bi-send me-1"></i>Nudge
                          </button>
                        </form>
                      </td>
                    </tr>
                  );
                })
              ) : (
                <tr>
                  <td colSpan="6" className="empty-state">
                    No learners in this group.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
