import React, { useMemo, useState } from 'react';
import { apiPost } from '../utils/api';

/**
 * Interactive AI assessment studio & attempt history for an enrolled course.
 */
export default function StudentAssessments({ payload }) {
  const { course, assessments, attempts, urls } = payload;

  const [questionCount, setQuestionCount] = useState(10);
  const [difficulty, setDifficulty] = useState('adaptive');
  const [generating, setGenerating] = useState(false);
  const [status, setStatus] = useState({ message: '', isError: false });
  const [search, setSearch] = useState('');

  const filteredAssessments = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return assessments;
    return assessments.filter(
      (a) =>
        (a.title || '').toLowerCase().includes(q) ||
        (a.difficulty || '').toLowerCase().includes(q)
    );
  }, [assessments, search]);

  const handleGenerate = async () => {
    if (generating) return;
    setGenerating(true);
    setStatus({
      message: 'Analyzing your learning history and generating adaptive questions…',
      isError: false,
    });

    try {
      const { data } = await apiPost(urls.generate, {
        question_count: Number(questionCount),
        difficulty,
      });
      if (data.ok) {
        window.location = urls.takeBase.replace('/0', `/${data.assessment_id}`);
      } else {
        setStatus({ message: data.message || 'Generation failed.', isError: true });
        setGenerating(false);
      }
    } catch (err) {
      setStatus({ message: err.message || 'Network error.', isError: true });
      setGenerating(false);
    }
  };

  return (
    <>
      <div
        className="feature-image page-feature mb-4"
        style={{
          backgroundImage:
            "linear-gradient(100deg,rgba(35,28,92,.70),rgba(7,75,91,.35)),url('https://images.unsplash.com/photo-1434030216411-0b793f4b4173?auto=format&fit=crop&w=1400&q=80')",
        }}
      ></div>

      <div className="dashboard-head">
        <div>
          <div className="eyebrow">ADAPTIVE ASSESSMENTS</div>
          <h1>{course.title}</h1>
          <p className="muted">
            Assessments adapt to your skill level, previous scores, weak topics, and career goal.
          </p>
        </div>
        <a href={urls.learnCourse} className="btn btn-outline-light">
          <i className="bi bi-arrow-left me-1"></i> Back to course
        </a>
      </div>

      <div className="row g-4">
        <div className="col-lg-7">
          <div className="chart-card">
            <div className="d-flex justify-content-between align-items-start flex-wrap gap-3 mb-3">
              <div>
                <h4 className="mb-1">Available assessments</h4>
                <p className="muted small mb-0">Every new AI assessment is tailored dynamically.</p>
              </div>
              <button
                type="button"
                className="btn btn-gradient"
                id="generateStudentAI"
                disabled={generating}
                onClick={handleGenerate}
              >
                {generating ? (
                  <>
                    <span className="spinner-border spinner-border-sm me-2"></span>
                    Generating…
                  </>
                ) : (
                  <>
                    <i className="bi bi-stars me-1"></i> Generate new AI quiz
                  </>
                )}
              </button>
            </div>

            {/* Interactive generation options */}
            <div className="row g-2 mb-3 p-3 rounded-4 bg-light border">
              <div className="col-sm-6">
                <label className="form-label small fw-semibold mb-1">Difficulty</label>
                <select
                  className="form-select form-select-sm"
                  value={difficulty}
                  onChange={(e) => setDifficulty(e.target.value)}
                  disabled={generating}
                >
                  <option value="adaptive">Adaptive (Recommended)</option>
                  <option value="beginner">Beginner</option>
                  <option value="intermediate">Intermediate</option>
                  <option value="advanced">Advanced</option>
                </select>
              </div>
              <div className="col-sm-6">
                <label className="form-label small fw-semibold mb-1">Question count</label>
                <select
                  className="form-select form-select-sm"
                  value={questionCount}
                  onChange={(e) => setQuestionCount(Number(e.target.value))}
                  disabled={generating}
                >
                  <option value={5}>5 questions (Quick check)</option>
                  <option value={10}>10 questions (Standard)</option>
                  <option value={15}>15 questions (Deep dive)</option>
                  <option value={20}>20 questions (Comprehensive)</option>
                </select>
              </div>
            </div>

            {status.message && (
              <div
                id="genStatus"
                className={`small mb-3 p-3 rounded-3 border ${
                  status.isError
                    ? 'bg-danger-subtle text-danger border-danger-subtle'
                    : 'bg-primary-subtle text-primary border-primary-subtle'
                }`}
              >
                {status.message}
              </div>
            )}

            {assessments.length > 3 && (
              <div className="mb-3">
                <input
                  type="search"
                  className="form-control form-control-sm"
                  placeholder="Filter assessments by title or difficulty..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>
            )}

            {filteredAssessments.length > 0 ? (
              filteredAssessments.map((a) => (
                <div
                  key={a.id}
                  className="border rounded-4 p-3 mb-3 d-flex justify-content-between align-items-center gap-3"
                >
                  <div>
                    <strong>{a.title}</strong>
                    <div className="muted small mt-1">
                      {a.question_count} questions ·{' '}
                      {String(a.difficulty || 'adaptive').replace(/^./, (c) => c.toUpperCase())} ·{' '}
                      {String(a.created_at || '').slice(0, 16).replace('T', ' ')}
                    </div>
                  </div>
                  <a
                    href={urls.takeBase.replace('/0', `/${a.id}`)}
                    className="btn btn-gradient flex-shrink-0"
                  >
                    Start
                  </a>
                </div>
              ))
            ) : (
              <div className="empty-state">
                {assessments.length === 0
                  ? 'No assessments published for this course yet.'
                  : 'No assessments match your filter.'}
              </div>
            )}
          </div>
        </div>

        <div className="col-lg-5">
          <div className="chart-card h-100">
            <div className="d-flex justify-content-between align-items-center mb-2">
              <h4 className="mb-0">Your recent attempts</h4>
              {attempts.length > 0 && (
                <span className="badge-soft">{attempts.length} recorded</span>
              )}
            </div>
            {attempts.length > 0 ? (
              attempts.map((att) => (
                <div
                  key={att.id}
                  className="d-flex justify-content-between align-items-center border-bottom py-3"
                >
                  <div>
                    <div className="small fw-semibold">
                      {String(att.completed_at || '').slice(0, 16).replace('T', ' ')}
                    </div>
                    <div className="muted" style={{ fontSize: '11px' }}>
                      {att.correct_answers}/{att.total_questions} correct ·{' '}
                      {Math.round(att.completion_seconds || 0)}s
                    </div>
                  </div>
                  <div className="d-flex align-items-center gap-2">
                    <strong className="text-primary">{Math.round(att.score)}%</strong>
                    <a
                      href={urls.resultBase.replace('/0', `/${att.id}`)}
                      className="btn btn-sm btn-outline-secondary rounded-3"
                    >
                      Review
                    </a>
                  </div>
                </div>
              ))
            ) : (
              <p className="muted mt-3">Your completed assessments will appear here.</p>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
