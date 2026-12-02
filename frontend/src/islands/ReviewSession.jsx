import React, { useState } from 'react';
import { apiPost, cleanOptionText } from '../utils/api';

const QUALITY_BUTTONS = [
  { q: 1, label: 'Hard / Forgot', hint: 'Reset to 1 day', cls: 'btn-outline-danger' },
  { q: 3, label: 'Recalled w/ Effort', hint: 'Short interval', cls: 'btn-outline-warning' },
  { q: 4, label: 'Good Recall', hint: 'Standard SM-2', cls: 'btn-outline-primary' },
  { q: 5, label: 'Effortless', hint: 'Longer interval', cls: 'btn-outline-success' },
];

/**
 * Interactive SuperMemo-2 (SM-2) Spaced Repetition Revision Session.
 */
export default function ReviewSession({ payload }) {
  const { dueItems: initialDue, upcoming: initialUpcoming, summary: initialSummary, urls } = payload;

  const [dueItems, setDueItems] = useState(initialDue || []);
  const [upcoming, setUpcoming] = useState(initialUpcoming || []);
  const [summary, setSummary] = useState(initialSummary || {});
  const [selected, setSelected] = useState('');
  const [checkResult, setCheckResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState('');
  const [error, setError] = useState('');

  const currentItem = dueItems[0] || null;

  const handleCheckAnswer = async (letter) => {
    if (!currentItem || busy || checkResult) return;
    setSelected(letter);
    setBusy(true);
    setError('');
    try {
      const checkUrl = urls.checkBase.replace('/0/check', `/${currentItem.id}/check`);
      const { ok, data } = await apiPost(checkUrl, { answer: letter });
      if (ok && data.ok) {
        setCheckResult(data);
      } else {
        setError(data.message || 'Could not verify answer.');
      }
    } catch {
      setError('Network error verifying answer.');
    } finally {
      setBusy(false);
    }
  };

  const handleRateRecall = async (quality) => {
    if (!currentItem || busy) return;
    setBusy(true);
    setError('');
    try {
      const submitUrl = urls.submitBase.replace('/0', `/${currentItem.id}`);
      const { ok, data } = await apiPost(submitUrl, { quality });
      if (ok && data.ok) {
        const scheduled = data.item;
        setStatusMsg(
          `Scheduled "${currentItem.topic}" for ${scheduled.next_review_date} (interval: ${scheduled.interval_days} day${scheduled.interval_days === 1 ? '' : 's'}, EF: ${scheduled.ease_factor}).`
        );
        setUpcoming((prev) => [
          {
            id: currentItem.id,
            topic: currentItem.topic,
            course_title: currentItem.course_title,
            question: currentItem.question,
            repetitions: scheduled.repetitions,
            ease_factor: scheduled.ease_factor,
            interval_days: scheduled.interval_days,
            next_review_date: scheduled.next_review_date,
          },
          ...prev.filter((x) => x.id !== currentItem.id),
        ]);
        setDueItems((prev) => prev.slice(1));
        if (data.summary) setSummary(data.summary);
        setSelected('');
        setCheckResult(null);
      } else {
        setError(data.message || 'Unable to save SM-2 schedule.');
      }
    } catch {
      setError('Network error saving revision schedule.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="dashboard-head">
        <div>
          <div className="eyebrow">SM-2 SPACED REPETITION</div>
          <h1>Revision Queue</h1>
          <p className="muted mb-0">
            Strengthen long-term retention with SuperMemo-2 adaptive review intervals.
          </p>
        </div>
        <a href={urls.dashboard} className="btn btn-outline-light">
          <i className="bi bi-arrow-left me-1"></i> Dashboard
        </a>
      </div>

      <div className="row g-3 mb-4">
        <div className="col-md-4">
          <div className="stat-card">
            <div className="stat-icon">
              <i className="bi bi-calendar-check-fill"></i>
            </div>
            <div className="stat-value">{dueItems.length}</div>
            <div className="stat-label">Due for review today</div>
          </div>
        </div>
        <div className="col-md-4">
          <div className="stat-card">
            <div className="stat-icon" style={{ background: '#18b77b14', color: '#11895b' }}>
              <i className="bi bi-check2-all"></i>
            </div>
            <div className="stat-value">{summary.completed_reviews || 0}</div>
            <div className="stat-label">Completed SM-2 reviews</div>
          </div>
        </div>
        <div className="col-md-4">
          <div className="stat-card">
            <div className="stat-icon" style={{ background: '#f59e0b18', color: '#b86e00' }}>
              <i className="bi bi-layers-fill"></i>
            </div>
            <div className="stat-value">{summary.total_items || 0}</div>
            <div className="stat-label">Total flashcards tracked</div>
          </div>
        </div>
      </div>

      {statusMsg && (
        <div className="alert alert-success rounded-4 mb-3">
          <i className="bi bi-calendar2-plus me-2"></i>
          {statusMsg}
        </div>
      )}
      {error && (
        <div className="alert alert-danger rounded-4 mb-3">
          <i className="bi bi-exclamation-triangle-fill me-2"></i>
          {error}
        </div>
      )}

      <div className="row g-4">
        <div className="col-lg-7">
          {currentItem ? (
            <div className="chart-card p-4">
              <div className="d-flex justify-content-between align-items-center flex-wrap gap-2 mb-3">
                <span className="badge-soft">
                  {currentItem.course_title} · {currentItem.topic}
                </span>
                <span className="small muted">
                  Rep #{currentItem.repetitions} · EF {currentItem.ease_factor} · Due{' '}
                  {currentItem.next_review_date}
                </span>
              </div>

              <h4 className="mb-3">{currentItem.question}</h4>

              <div className="assessment-options-list">
                {[
                  ['A', currentItem.option_a],
                  ['B', currentItem.option_b],
                  ['C', currentItem.option_c],
                  ['D', currentItem.option_d],
                ].map(([letter, rawOpt]) => {
                  const isSel = selected === letter;
                  const isCorrectOpt = checkResult && checkResult.correct_answer === letter;
                  const isWrongSel = checkResult && isSel && !checkResult.is_correct;

                  return (
                    <button
                      key={letter}
                      type="button"
                      disabled={busy || Boolean(checkResult)}
                      className={`assessment-option-card text-start ${isSel ? 'selected' : ''}`}
                      style={
                        isCorrectOpt
                          ? { borderColor: '#10b981', background: '#ecfdf5' }
                          : isWrongSel
                          ? { borderColor: '#ef4444', background: '#fef2f2' }
                          : undefined
                      }
                      onClick={() => handleCheckAnswer(letter)}
                    >
                      <div className="option-letter-badge">{letter}</div>
                      <div className="option-text-content">{cleanOptionText(rawOpt)}</div>
                    </button>
                  );
                })}
              </div>

              {checkResult && (
                <div className="mt-4 p-3 rounded-4 bg-light border">
                  <div
                    className={`fw-bold mb-1 ${
                      checkResult.is_correct ? 'text-success' : 'text-danger'
                    }`}
                  >
                    {checkResult.is_correct
                      ? '✓ Correct recall!'
                      : `✗ Correct answer: ${checkResult.correct_answer}`}
                  </div>
                  {checkResult.explanation && (
                    <p className="small text-muted mb-3">{checkResult.explanation}</p>
                  )}
                  <div className="small fw-semibold mb-2">
                    Rate how well you remembered this concept (SM-2 interval update):
                  </div>
                  <div className="d-flex flex-wrap gap-2">
                    {QUALITY_BUTTONS.map((btn) => (
                      <button
                        key={btn.q}
                        type="button"
                        disabled={busy}
                        className={`btn btn-sm ${btn.cls}`}
                        onClick={() => handleRateRecall(btn.q)}
                      >
                        <strong>{btn.label}</strong>{' '}
                        <span className="opacity-75">({btn.hint})</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="empty-state chart-card text-center py-5">
              <i className="bi bi-check2-circle display-4 text-success mb-3 d-block"></i>
              <h4>You&apos;re caught up for today!</h4>
              <p className="muted mb-3">
                All due SM-2 spaced repetition items are completed. Complete AI assessments to add
                more questions to your revision schedule.
              </p>
              <a href={urls.courses} className="btn btn-gradient">
                Explore courses
              </a>
            </div>
          )}
        </div>

        <div className="col-lg-5">
          <div className="chart-card h-100">
            <h4 className="mb-3">Upcoming SM-2 Schedule</h4>
            {upcoming.length > 0 ? (
              upcoming.map((u) => (
                <div
                  key={u.id}
                  className="d-flex justify-content-between align-items-start gap-2 border-bottom py-3"
                >
                  <div>
                    <strong className="small d-block">{u.topic}</strong>
                    <div className="muted" style={{ fontSize: '12px' }}>
                      {u.course_title}
                    </div>
                  </div>
                  <div className="text-end flex-shrink-0">
                    <span className="badge-soft">{u.next_review_date}</span>
                    <div className="muted mt-1" style={{ fontSize: '11px' }}>
                      {u.interval_days}d · EF {u.ease_factor}
                    </div>
                  </div>
                </div>
              ))
            ) : (
              <p className="muted small">
                Upcoming revision dates will appear here once you complete assessments or reviews.
              </p>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
