import React, { useEffect, useMemo, useRef, useState } from 'react';
import { apiPost, cleanOptionText } from '../utils/api';

/**
 * Interactive AI assessment workspace with sticky HUD, live timer,
 * clickable question navigator, and async evaluation submission.
 */
export default function TakeAssessment({ payload }) {
  const { assessment, questions, urls } = payload;
  const totalQuestions = questions.length;

  const [answers, setAnswers] = useState({});
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [activeIndex, setActiveIndex] = useState(1);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const startedAtRef = useRef(Date.now());
  const cardRefs = useRef({});

  useEffect(() => {
    const id = setInterval(() => {
      setElapsedSeconds(Math.floor((Date.now() - startedAtRef.current) / 1000));
    }, 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    if (!('IntersectionObserver' in window) || totalQuestions === 0) return;
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            const idx = Number(entry.target.dataset.qidx);
            if (idx) setActiveIndex(idx);
          }
        });
      },
      { rootMargin: '-20% 0px -70% 0px' }
    );
    Object.values(cardRefs.current).forEach((el) => {
      if (el) observer.observe(el);
    });
    return () => observer.disconnect();
  }, [totalQuestions]);

  const answeredCount = useMemo(() => Object.keys(answers).length, [answers]);
  const completionPct = totalQuestions > 0 ? Math.round((answeredCount / totalQuestions) * 100) : 0;

  const formattedTime = useMemo(() => {
    const mins = Math.floor(elapsedSeconds / 60);
    const secs = elapsedSeconds % 60;
    return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
  }, [elapsedSeconds]);

  const handleSelectOption = (questionId, letter) => {
    setAnswers((prev) => ({ ...prev, [String(questionId)]: letter }));
    setErrorMsg('');
  };

  const scrollToQuestion = (idx) => {
    const el = cardRefs.current[idx];
    if (!el) return;
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    setActiveIndex(idx);
    el.style.transition = 'box-shadow 0.3s ease, border-color 0.3s ease';
    el.style.borderColor = '#635bff';
    el.style.boxShadow = '0 0 0 4px rgba(99, 91, 255, 0.15)';
    setTimeout(() => {
      el.style.borderColor = '';
      el.style.boxShadow = '';
    }, 1200);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (submitting) return;

    if (answeredCount < totalQuestions) {
      const unanswered = totalQuestions - answeredCount;
      const confirmed = window.confirm(
        `You have ${unanswered} unanswered question${unanswered > 1 ? 's' : ''}.\n\nAre you sure you want to submit your assessment now?`
      );
      if (!confirmed) {
        const firstMissingIdx = questions.findIndex((q) => !answers[String(q.id)]) + 1;
        if (firstMissingIdx > 0) scrollToQuestion(firstMissingIdx);
        return;
      }
    }

    setSubmitting(true);
    setErrorMsg('');
    const seconds = Math.floor((Date.now() - startedAtRef.current) / 1000);

    try {
      const { data } = await apiPost(urls.submit, {
        answers,
        completion_seconds: seconds,
      });
      if (data.ok) {
        window.location = urls.resultBase.replace('/0', `/${data.attempt_id}`);
      } else {
        setErrorMsg(data.message || 'Unable to submit assessment.');
        setSubmitting(false);
      }
    } catch (err) {
      setErrorMsg('Network or submission error: ' + err.message);
      setSubmitting(false);
    }
  };

  return (
    <div className="assessment-container">
      <div className="dashboard-head mb-4">
        <div>
          <div className="eyebrow">
            <i className="bi bi-stars me-1"></i> AI-ADAPTIVE ASSESSMENT
          </div>
          <h1>{assessment.title}</h1>
          <p className="muted mb-0">{assessment.instructions}</p>
        </div>
        <div className="d-flex align-items-center gap-2">
          <a href={urls.backToCourseAssessments} className="btn btn-sm btn-outline-light">
            <i className="bi bi-arrow-left me-1"></i> Course Quizzes
          </a>
        </div>
      </div>

      {/* Sticky HUD */}
      <div className="assessment-hud shadow-sm">
        <div className="assessment-hud-top">
          <div className="d-flex align-items-center gap-3">
            <div className="assessment-timer-badge">
              <i className="bi bi-stopwatch-fill"></i>
              <span id="timerDisplay">{formattedTime}</span>
            </div>
            <div className="assessment-progress-count">
              <span id="answeredCount">{answeredCount}</span> of {totalQuestions} answered
            </div>
          </div>
          <div className="d-none d-md-block text-muted small fw-medium" id="completionPercentText">
            {completionPct}% completed
          </div>
        </div>

        <div className="assessment-progress-bar-wrap mb-2">
          <div
            className="assessment-progress-bar-fill"
            id="progressBar"
            style={{ width: `${completionPct}%` }}
          ></div>
        </div>

        <div className="assessment-nav-palette">
          {questions.map((q, i) => {
            const idx = i + 1;
            const isAnswered = Boolean(answers[String(q.id)]);
            const isActive = activeIndex === idx;
            return (
              <button
                key={q.id}
                type="button"
                id={`nav-dot-${idx}`}
                className={`nav-dot ${isAnswered ? 'answered' : ''} ${isActive ? 'active-target' : ''}`}
                title={`Jump to question ${idx}`}
                onClick={() => scrollToQuestion(idx)}
              >
                {idx}
              </button>
            );
          })}
        </div>
      </div>

      {errorMsg && (
        <div className="alert alert-danger rounded-4 mb-4" role="alert">
          <i className="bi bi-exclamation-triangle-fill me-2"></i>
          {errorMsg}
        </div>
      )}

      <form id="assessmentForm" onSubmit={handleSubmit} noValidate>
        {questions.map((q, i) => {
          const qIdx = i + 1;
          const selected = answers[String(q.id)] || '';
          const diff = String(q.difficulty || 'intermediate').toLowerCase();
          const options = [
            ['A', q.option_a],
            ['B', q.option_b],
            ['C', q.option_c],
            ['D', q.option_d],
          ];

          return (
            <div
              key={q.id}
              ref={(el) => {
                cardRefs.current[qIdx] = el;
              }}
              data-qidx={qIdx}
              className="assessment-q-card"
              id={`q-card-${qIdx}`}
            >
              <div className="assessment-q-header">
                <div className="assessment-q-badges">
                  <span className="badge-q-number">
                    <i className="bi bi-patch-question-fill me-1"></i> QUESTION {qIdx} / {totalQuestions}
                  </span>
                  {q.topic && (
                    <span className="badge-q-topic">
                      <i className="bi bi-tag-fill"></i> {q.topic}
                    </span>
                  )}
                  <span className={`badge-q-difficulty difficulty-${diff}`}>
                    {diff.charAt(0).toUpperCase() + diff.slice(1)}
                  </span>
                </div>
                <span
                  className={`badge-q-status ${selected ? 'answered' : 'unanswered'}`}
                  id={`status-badge-${q.id}`}
                >
                  <i className={`bi ${selected ? 'bi-check-circle-fill' : 'bi-circle'}`}></i>{' '}
                  {selected ? 'Answered' : 'Unanswered'}
                </span>
              </div>

              <h3 className="assessment-q-text">{q.question}</h3>

              <div className="assessment-options-list">
                {options.map(([letter, rawOpt]) => {
                  const isChecked = selected === letter;
                  return (
                    <label
                      key={letter}
                      className={`assessment-option-card ${isChecked ? 'selected' : ''}`}
                      htmlFor={`opt-${q.id}-${letter}`}
                    >
                      <input
                        type="radio"
                        name={`q${q.id}`}
                        id={`opt-${q.id}-${letter}`}
                        value={letter}
                        checked={isChecked}
                        onChange={() => handleSelectOption(q.id, letter)}
                      />
                      <div className="option-check-circle">
                        <i className="bi bi-check-lg"></i>
                      </div>
                      <div className="option-letter-badge">{letter}</div>
                      <div className="option-text-content">{cleanOptionText(rawOpt)}</div>
                    </label>
                  );
                })}
              </div>
            </div>
          );
        })}

        <div className="assessment-footer-bar">
          <div className="assessment-footer-info">
            <strong>Assessment completion status</strong>
            <p
              id="footerStatusText"
              className={answeredCount === totalQuestions ? 'text-success' : ''}
            >
              {answeredCount === totalQuestions
                ? `All ${totalQuestions} questions answered! Ready to submit.`
                : `You have answered ${answeredCount} of ${totalQuestions} questions (${
                    totalQuestions - answeredCount
                  } remaining).`}
            </p>
          </div>
          <button
            type="submit"
            className="btn btn-gradient btn-lg px-4"
            id="submitAssessmentBtn"
            disabled={submitting}
          >
            {submitting ? (
              <>
                <span className="spinner-border spinner-border-sm me-2"></span>
                Submitting &amp; evaluating answers…
              </>
            ) : (
              <>
                <span>Submit assessment</span>
                <i className="bi bi-arrow-right ms-2"></i>
              </>
            )}
          </button>
        </div>
      </form>
    </div>
  );
}
