import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiPost, cleanOptionText } from '../utils/api';
import AiTutorDrawer from '../components/AiTutorDrawer';

/**
 * Interactive video learning room with checkpoint gatekeeping and
 * verified playback time tracking.
 */
export default function LearnRoom({ payload }) {
  const { course, checkpoints: rawCheckpoints, passedIds: initialPassedIds, urls } = payload;

  const checkpoints = useMemo(
    () => [...(rawCheckpoints || [])].sort((a, b) => a.timestamp_seconds - b.timestamp_seconds),
    [rawCheckpoints]
  );

  const [passedIds, setPassedIds] = useState(() => new Set(initialPassedIds || []));
  const [progress, setProgress] = useState(Number(course.progress || 0));
  const [completed, setCompleted] = useState(Boolean(course.completed));
  const [activeCheckpoint, setActiveCheckpoint] = useState(null);
  const [tutorOpen, setTutorOpen] = useState(false);
  const [selectedOption, setSelectedOption] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState({
    text: 'Answer correctly to unlock the next part of the video.',
    tone: 'text-muted',
  });

  const videoRef = useRef(null);
  const lastTimeRef = useRef(0);
  const playedSinceReportRef = useRef(0);
  const lastReportRef = useRef(0);
  const reportedProgressRef = useRef(Number(course.progress || 0));
  const passedIdsRef = useRef(passedIds);
  const activeIdRef = useRef(null);
  const restoredResumeRef = useRef(false);

  useEffect(() => {
    passedIdsRef.current = passedIds;
  }, [passedIds]);

  const nextGate = useCallback(() => {
    return checkpoints.find((cp) => !passedIdsRef.current.has(cp.id)) || null;
  }, [checkpoints]);

  const openCheckpoint = useCallback((cp) => {
    activeIdRef.current = cp.id;
    setActiveCheckpoint(cp);
    setSelectedOption('');
    setFeedback({
      text: 'Answer correctly to unlock the next part of the video.',
      tone: 'text-muted',
    });
  }, []);

  const enforceGate = useCallback(() => {
    const video = videoRef.current;
    if (!video) return false;
    const gate = nextGate();
    if (gate && video.currentTime >= gate.timestamp_seconds) {
      if (video.currentTime > gate.timestamp_seconds + 1.5) {
        video.currentTime = gate.timestamp_seconds;
      }
      if (activeIdRef.current !== gate.id) {
        video.pause();
        openCheckpoint(gate);
      }
      return true;
    }
    return false;
  }, [nextGate, openCheckpoint]);

  const reportProgress = useCallback(
    async (force = false) => {
      const video = videoRef.current;
      if (!video || !video.duration) return;
      const now = Date.now();
      if (!force && now - lastReportRef.current < 15000) return;

      lastReportRef.current = now;
      const pct = Math.min(100, (video.currentTime / video.duration) * 100);
      const played = Math.round(playedSinceReportRef.current);
      playedSinceReportRef.current = 0;

      try {
        const { data } = await apiPost(urls.progress, {
          progress: pct,
          watched_seconds: video.currentTime,
          played_seconds: played,
        });
        if (data.ok) {
          reportedProgressRef.current = data.progress;
          setProgress(data.progress);
          setCompleted(Boolean(data.completed));
        }
      } catch {
        // Non-blocking heartbeat error
      }
    },
    [urls.progress]
  );

  useEffect(() => {
    const onPageHide = () => reportProgress(true);
    window.addEventListener('pagehide', onPageHide);
    return () => window.removeEventListener('pagehide', onPageHide);
  }, [reportProgress]);

  const handleTimeUpdate = () => {
    const video = videoRef.current;
    if (!video) return;
    const t = video.currentTime;
    const delta = t - lastTimeRef.current;
    lastTimeRef.current = t;

    if (!video.paused && !video.seeking && delta > 0 && delta < 2) {
      playedSinceReportRef.current += delta;
    }
    if (!video.duration) return;
    if (enforceGate()) return;

    setProgress(Math.max(reportedProgressRef.current, Math.min(100, (t / video.duration) * 100)));
    reportProgress(false);
  };

  const handleSeeked = () => {
    const video = videoRef.current;
    if (!video) return;
    lastTimeRef.current = video.currentTime;
    enforceGate();
  };

  const handleLoadedMetadata = () => {
    if (restoredResumeRef.current) return;
    restoredResumeRef.current = true;
    const video = videoRef.current;
    const lastWatched = Number(course.last_watched || 0);
    if (!video || !video.duration || lastWatched <= 1) return;
    let resumeAt = Math.min(lastWatched, Math.max(0, video.duration - 1));
    const gate = nextGate();
    if (gate && resumeAt >= gate.timestamp_seconds) {
      resumeAt = Math.max(0, gate.timestamp_seconds - 0.5);
    }
    if (resumeAt > 0) {
      video.currentTime = resumeAt;
      lastTimeRef.current = resumeAt;
    }
  };

  const handlePlay = () => {
    if (activeIdRef.current !== null && videoRef.current) {
      videoRef.current.pause();
    }
  };

  const handleAnswerCheckpoint = async (letter) => {
    if (!activeCheckpoint || submitting) return;
    setSelectedOption(letter);
    setSubmitting(true);
    try {
      const { status, data } = await apiPost(urls.checkpoint, {
        checkpoint_id: activeCheckpoint.id,
        answer: letter,
      });
      if (data.ok) {
        const nextSet = new Set(passedIdsRef.current);
        nextSet.add(activeCheckpoint.id);
        passedIdsRef.current = nextSet;
        setPassedIds(nextSet);
        setFeedback({
          text: '✓ Correct! Attendance checkpoint verified. Continuing…',
          tone: 'text-success fw-bold',
        });
        setTimeout(() => {
          activeIdRef.current = null;
          setActiveCheckpoint(null);
          setSubmitting(false);
          if (videoRef.current) {
            videoRef.current.play().catch(() => {});
          }
          reportProgress(true);
        }, 800);
      } else {
        setSubmitting(false);
        setFeedback({
          text: status !== 200 && data.message ? data.message : '✗ Not quite. Try again.',
          tone: 'text-danger fw-bold',
        });
      }
    } catch {
      setSubmitting(false);
      setFeedback({
        text: 'Network error while verifying checkpoint. Please try again.',
        tone: 'text-danger fw-bold',
      });
    }
  };

  return (
    <>
      <div className="chart-card mb-4">
        <div className="d-flex justify-content-between align-items-center flex-wrap gap-3">
          <div>
            <div className="eyebrow">AI ASSESSMENT</div>
            <h4 className="mb-1">Test what you actually learned</h4>
            <p className="muted mb-0">Generate or take adaptive Gemini assessments for this course.</p>
          </div>
          <div className="d-flex gap-2 flex-wrap">
            {urls.tutor && (
              <button
                type="button"
                className="btn btn-outline-primary"
                id="openAiTutorBtn"
                onClick={() => setTutorOpen(true)}
              >
                <i className="bi bi-chat-dots-fill me-1"></i> Ask AI Tutor
              </button>
            )}
            <a className="btn btn-gradient" href={urls.assessments}>
              <i className="bi bi-stars me-1"></i> Open AI assessments
            </a>
          </div>
        </div>
      </div>

      <div className="learn-shell">
        <a href={urls.dashboard} className="muted small text-decoration-none">
          <i className="bi bi-arrow-left"></i> Back to dashboard
        </a>

        <div className="dashboard-head mt-3">
          <div>
            <div className="eyebrow">
              {course.category} • {String(course.level || '').toUpperCase()}
            </div>
            <h1>{course.title}</h1>
            <p className="muted">{course.description}</p>
          </div>
          <div className="badge-soft">
            <i className="bi bi-shield-check me-1"></i>
            {completed ? 'Course completed' : 'Verified learning'}
          </div>
        </div>

        <div className="video-frame">
          <video
            ref={videoRef}
            id="learningVideo"
            controls
            preload="metadata"
            data-course-id={course.id}
            onLoadedMetadata={handleLoadedMetadata}
            onTimeUpdate={handleTimeUpdate}
            onSeeked={handleSeeked}
            onPlay={handlePlay}
            onPause={() => reportProgress(true)}
            onEnded={() => reportProgress(true)}
          >
            {course.video_url && <source src={course.video_url} type="video/mp4" />}
            Your browser does not support HTML5 video.
          </video>
        </div>

        <div className="chart-card mt-3">
          <div className="d-flex justify-content-between small align-items-center">
            <span className="muted">
              Course progress
              {checkpoints.length > 0 && (
                <span className="ms-2 badge bg-light text-dark border">
                  {passedIds.size} / {checkpoints.length} checkpoints verified
                </span>
              )}
            </span>
            <strong id="progressText">{Math.round(progress)}%</strong>
          </div>
          <div className="progress mt-2">
            <div id="progressBar" className="progress-bar" style={{ width: `${progress}%` }}></div>
          </div>
        </div>

        {checkpoints.length > 0 && (
          <>
            <div className="section-title">
              <h3>Interactive checkpoints</h3>
              <span className="muted small">{checkpoints.length} knowledge checks</span>
            </div>
            <div className="row g-2">
              {checkpoints.map((cp, idx) => {
                const isDone = passedIds.has(cp.id);
                return (
                  <div className="col-md-6" key={cp.id}>
                    <div className={`chart-card ${isDone ? 'border border-success-subtle' : ''}`}>
                      <div className="d-flex gap-3 align-items-center justify-content-between">
                        <div className="d-flex gap-3 align-items-center">
                          <div
                            className="stat-icon"
                            style={isDone ? { background: '#10b98118', color: '#059669' } : undefined}
                          >
                            <i className={`bi ${isDone ? 'bi-check-circle-fill' : 'bi-patch-question-fill'}`}></i>
                          </div>
                          <div>
                            <strong>Checkpoint {idx + 1}</strong>
                            <div className="small muted mt-1">
                              Pauses at {Math.round(cp.timestamp_seconds)} seconds
                            </div>
                          </div>
                        </div>
                        <span
                          className={`badge rounded-pill ${
                            isDone ? 'bg-success-subtle text-success' : 'bg-light text-muted border'
                          }`}
                        >
                          {isDone ? 'Verified' : 'Locked'}
                        </span>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </>
        )}
      </div>

      {activeCheckpoint && (
        <div className="checkpoint-modal show" id="checkpointModal" role="dialog" aria-modal="true">
          <div className="checkpoint-box">
            <div className="d-flex justify-content-between align-items-start">
              <div>
                <div className="eyebrow">KNOWLEDGE CHECK</div>
                <h2 className="mt-1">Stay engaged 🎯</h2>
              </div>
              <div className="stat-icon">
                <i className="bi bi-stars"></i>
              </div>
            </div>
            <p id="cpQuestion" className="fw-bold mt-3">
              {activeCheckpoint.question}
            </p>
            <div id="cpOptions">
              {[
                ['A', activeCheckpoint.option_a],
                ['B', activeCheckpoint.option_b],
                ['C', activeCheckpoint.option_c],
                ['D', activeCheckpoint.option_d],
              ].map(([letter, rawOpt]) => (
                <button
                  key={letter}
                  type="button"
                  disabled={submitting}
                  className={`option-btn ${selectedOption === letter ? 'border-primary bg-light' : ''}`}
                  onClick={() => handleAnswerCheckpoint(letter)}
                >
                  <strong>{letter}</strong> — {cleanOptionText(rawOpt)}
                </button>
              ))}
            </div>
            <div id="cpFeedback" className={`small mt-2 ${feedback.tone}`}>
              {feedback.text}
            </div>
          </div>
        </div>
      )}

      <AiTutorDrawer
        open={tutorOpen}
        onClose={() => setTutorOpen(false)}
        tutorUrl={urls.tutor}
        courseTitle={course.title}
      />
    </>
  );
}
