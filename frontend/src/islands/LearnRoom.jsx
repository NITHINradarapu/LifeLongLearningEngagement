import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiPost, cleanOptionText } from '../utils/api';
import AiTutorDrawer from '../components/AiTutorDrawer';

/**
 * Interactive video learning room supporting HTML5 MP4/static streams and
 * official YouTube IFrame Player embeds, with verified checkpoint gatekeeping,
 * visible countdown timers, response-latency tracking, captions, and AI Tutor.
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
  const [countdown, setCountdown] = useState(null);
  const [timerExpired, setTimerExpired] = useState(false);
  const [tutorOpen, setTutorOpen] = useState(false);
  const [showTranscript, setShowTranscript] = useState(false);
  const [selectedOption, setSelectedOption] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [videoError, setVideoError] = useState('');
  const [feedback, setFeedback] = useState({
    text: 'Answer correctly to unlock the next part of the video.',
    tone: 'text-muted',
  });

  const videoRef = useRef(null);
  const ytContainerRef = useRef(null);
  const ytPlayerRef = useRef(null);
  const lastTimeRef = useRef(0);
  const playedSinceReportRef = useRef(0);
  const lastReportRef = useRef(0);
  const reportedProgressRef = useRef(Number(course.progress || 0));
  const passedIdsRef = useRef(passedIds);
  const activeIdRef = useRef(null);
  const restoredResumeRef = useRef(false);
  const cpOpenedAtRef = useRef(null);

  const isYouTube = Boolean(course.youtube_id);

  useEffect(() => {
    passedIdsRef.current = passedIds;
  }, [passedIds]);

  const getPlaybackState = useCallback(() => {
    if (isYouTube && ytPlayerRef.current && typeof ytPlayerRef.current.getCurrentTime === 'function') {
      const yt = ytPlayerRef.current;
      const state = typeof yt.getPlayerState === 'function' ? yt.getPlayerState() : -1;
      return {
        currentTime: Number(yt.getCurrentTime() || 0),
        duration: Number(yt.getDuration() || 0),
        isPlaying: state === 1, // YT.PlayerState.PLAYING
      };
    }
    const v = videoRef.current;
    if (!v) return { currentTime: 0, duration: 0, isPlaying: false };
    return {
      currentTime: Number(v.currentTime || 0),
      duration: Number(v.duration || 0),
      isPlaying: !v.paused && !v.seeking,
    };
  }, [isYouTube]);

  const seekToTime = useCallback(
    (seconds) => {
      if (isYouTube && ytPlayerRef.current && typeof ytPlayerRef.current.seekTo === 'function') {
        ytPlayerRef.current.seekTo(seconds, true);
      } else if (videoRef.current) {
        videoRef.current.currentTime = seconds;
      }
    },
    [isYouTube]
  );

  const pausePlayback = useCallback(() => {
    if (isYouTube && ytPlayerRef.current && typeof ytPlayerRef.current.pauseVideo === 'function') {
      ytPlayerRef.current.pauseVideo();
    } else if (videoRef.current) {
      videoRef.current.pause();
    }
  }, [isYouTube]);

  const resumePlayback = useCallback(() => {
    if (isYouTube && ytPlayerRef.current && typeof ytPlayerRef.current.playVideo === 'function') {
      ytPlayerRef.current.playVideo();
    } else if (videoRef.current) {
      videoRef.current.play().catch(() => {});
    }
  }, [isYouTube]);

  const nextGate = useCallback(() => {
    return checkpoints.find((cp) => !passedIdsRef.current.has(cp.id)) || null;
  }, [checkpoints]);

  const openCheckpoint = useCallback((cp) => {
    activeIdRef.current = cp.id;
    cpOpenedAtRef.current = Date.now();
    const limit = Number(cp.time_limit_seconds ?? 30);
    setActiveCheckpoint(cp);
    setCountdown(limit > 0 ? limit : null);
    setTimerExpired(false);
    setSelectedOption('');
    setFeedback({
      text: 'Answer correctly to unlock the next part of the video.',
      tone: 'text-muted',
    });
  }, []);

  // Visible countdown timer while checkpoint modal is open
  useEffect(() => {
    if (!activeCheckpoint || countdown === null || countdown <= 0) return;
    const id = setInterval(() => {
      setCountdown((prev) => {
        if (prev === null) return null;
        if (prev <= 1) {
          setTimerExpired(true);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(id);
  }, [activeCheckpoint, countdown]);

  const enforceGate = useCallback(
    (currentTime) => {
      const gate = nextGate();
      if (gate && currentTime >= gate.timestamp_seconds) {
        if (currentTime > gate.timestamp_seconds + 1.5) {
          seekToTime(gate.timestamp_seconds);
        }
        if (activeIdRef.current !== gate.id) {
          pausePlayback();
          openCheckpoint(gate);
        }
        return true;
      }
      return false;
    },
    [nextGate, openCheckpoint, pausePlayback, seekToTime]
  );

  const reportProgress = useCallback(
    async (force = false) => {
      const { currentTime, duration } = getPlaybackState();
      if (!duration) return;
      const now = Date.now();
      if (!force && now - lastReportRef.current < 15000) return;

      lastReportRef.current = now;
      const pct = Math.min(100, (currentTime / duration) * 100);
      const played = Math.round(playedSinceReportRef.current);
      playedSinceReportRef.current = 0;

      try {
        const { data } = await apiPost(urls.progress, {
          progress: pct,
          watched_seconds: currentTime,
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
    [getPlaybackState, urls.progress]
  );

  const restoreLastWatched = useCallback(
    (duration) => {
      if (restoredResumeRef.current) return;
      restoredResumeRef.current = true;
      const lastWatched = Number(course.last_watched || 0);
      if (!duration || lastWatched <= 1) return;
      let resumeAt = Math.min(lastWatched, Math.max(0, duration - 1));
      const gate = nextGate();
      if (gate && resumeAt >= gate.timestamp_seconds) {
        resumeAt = Math.max(0, gate.timestamp_seconds - 0.5);
      }
      if (resumeAt > 0) {
        seekToTime(resumeAt);
        lastTimeRef.current = resumeAt;
      }
    },
    [course.last_watched, nextGate, seekToTime]
  );

  useEffect(() => {
    const onPageHide = () => reportProgress(true);
    window.addEventListener('pagehide', onPageHide);
    return () => window.removeEventListener('pagehide', onPageHide);
  }, [reportProgress]);

  // YouTube IFrame Player API integration
  useEffect(() => {
    if (!isYouTube || !course.youtube_id) return;

    let pollId = null;
    let destroyed = false;

    const initPlayer = () => {
      if (destroyed || !ytContainerRef.current || !window.YT || !window.YT.Player) return;
      ytPlayerRef.current = new window.YT.Player(ytContainerRef.current, {
        videoId: course.youtube_id,
        width: '100%',
        height: '440',
        playerVars: { rel: 0, modestbranding: 1 },
        events: {
          onReady: (e) => {
            const dur = Number(e.target.getDuration() || 0);
            restoreLastWatched(dur);
          },
          onStateChange: (e) => {
            if (e.data === 1 && activeIdRef.current !== null) {
              e.target.pauseVideo();
            } else if (e.data === 2 || e.data === 0) {
              reportProgress(true);
            }
          },
          onError: () => {
            setVideoError('This YouTube video could not be loaded (it may be private or embedding disabled).');
          },
        },
      });

      pollId = setInterval(() => {
        const { currentTime, duration, isPlaying } = getPlaybackState();
        if (!duration) return;
        const delta = currentTime - lastTimeRef.current;
        lastTimeRef.current = currentTime;
        if (isPlaying && delta > 0 && delta < 2) {
          playedSinceReportRef.current += delta;
        }
        if (enforceGate(currentTime)) return;
        setProgress(Math.max(reportedProgressRef.current, Math.min(100, (currentTime / duration) * 100)));
        reportProgress(false);
      }, 500);
    };

    if (window.YT && window.YT.Player) {
      initPlayer();
    } else {
      const existingScript = document.querySelector('script[src="https://www.youtube.com/iframe_api"]');
      if (!existingScript) {
        const tag = document.createElement('script');
        tag.src = 'https://www.youtube.com/iframe_api';
        document.head.appendChild(tag);
      }
      const prevReady = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = () => {
        if (typeof prevReady === 'function') prevReady();
        initPlayer();
      };
    }

    return () => {
      destroyed = true;
      if (pollId) clearInterval(pollId);
      if (ytPlayerRef.current && typeof ytPlayerRef.current.destroy === 'function') {
        ytPlayerRef.current.destroy();
      }
    };
  }, [isYouTube, course.youtube_id, enforceGate, getPlaybackState, reportProgress, restoreLastWatched]);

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
    if (enforceGate(t)) return;

    setProgress(Math.max(reportedProgressRef.current, Math.min(100, (t / video.duration) * 100)));
    reportProgress(false);
  };

  const handleSeeked = () => {
    const video = videoRef.current;
    if (!video) return;
    lastTimeRef.current = video.currentTime;
    enforceGate(video.currentTime);
  };

  const handleLoadedMetadata = () => {
    if (videoRef.current) {
      restoreLastWatched(videoRef.current.duration);
    }
  };

  const handlePlay = () => {
    if (activeIdRef.current !== null && videoRef.current) {
      videoRef.current.pause();
    }
  };

  const handleRestartTimer = () => {
    if (!activeCheckpoint) return;
    const limit = Number(activeCheckpoint.time_limit_seconds ?? 30);
    cpOpenedAtRef.current = Date.now();
    setTimerExpired(false);
    setCountdown(limit > 0 ? limit : null);
  };

  const handleAnswerCheckpoint = async (letter) => {
    if (!activeCheckpoint || submitting) return;
    setSelectedOption(letter);
    setSubmitting(true);
    const responseMs = cpOpenedAtRef.current ? Math.max(0, Date.now() - cpOpenedAtRef.current) : null;

    try {
      const { status, data } = await apiPost(urls.checkpoint, {
        checkpoint_id: activeCheckpoint.id,
        answer: letter,
        response_ms: responseMs,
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
          setCountdown(null);
          setTimerExpired(false);
          setSubmitting(false);
          resumePlayback();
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
            <div className="eyebrow">AI ASSESSMENT &amp; TUTORING</div>
            <h4 className="mb-1">Test what you actually learned</h4>
            <p className="muted mb-0">
              Ask the course-aware AI Tutor or take adaptive Gemini assessments for this course.
            </p>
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

        {videoError && (
          <div className="alert alert-warning rounded-4 mb-3" role="alert">
            <i className="bi bi-exclamation-triangle-fill me-2"></i>
            {videoError}
          </div>
        )}

        <div className="video-frame">
          {isYouTube ? (
            <div className="ratio ratio-16x9">
              <div ref={ytContainerRef} id="youtubePlayerHost" data-course-id={course.id}></div>
            </div>
          ) : course.video_url ? (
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
              onError={() =>
                setVideoError(
                  'Unable to load video stream. Verify the URL is a playable MP4/WebM file or YouTube link.'
                )
              }
            >
              <source src={course.video_url} type="video/mp4" />
              {course.captions_url && (
                <track kind="captions" src={course.captions_url} srcLang="en" label="English" default />
              )}
              Your browser does not support HTML5 video.
            </video>
          ) : (
            <div className="p-5 text-center text-white" data-course-id={course.id}>
              <i className="bi bi-camera-video-off fs-1 d-block mb-2 opacity-75"></i>
              <p className="mb-0 opacity-75">
                No video stream is attached to this lesson yet. Use the AI Tutor or assessments to
                continue learning.
              </p>
            </div>
          )}
        </div>

        <div className="chart-card mt-3">
          <div className="d-flex justify-content-between small align-items-center flex-wrap gap-2">
            <span className="muted">
              Course progress
              {checkpoints.length > 0 && (
                <span className="ms-2 badge bg-light text-dark border">
                  {passedIds.size} / {checkpoints.length} checkpoints verified
                </span>
              )}
              {course.captions_url && !isYouTube && (
                <span className="ms-2 badge bg-info-subtle text-info">CC Captions available</span>
              )}
            </span>
            <strong id="progressText">{Math.round(progress)}%</strong>
          </div>
          <div className="progress mt-2">
            <div id="progressBar" className="progress-bar" style={{ width: `${progress}%` }}></div>
          </div>
        </div>

        {course.transcript && (
          <div className="chart-card mt-3">
            <div className="d-flex justify-content-between align-items-center">
              <strong className="small">
                <i className="bi bi-card-text me-1"></i> Lesson Transcript
              </strong>
              <button
                type="button"
                className="btn btn-sm btn-outline-secondary"
                aria-expanded={showTranscript}
                onClick={() => setShowTranscript((v) => !v)}
              >
                {showTranscript ? 'Hide transcript' : 'Show transcript'}
              </button>
            </div>
            {showTranscript && (
              <div className="mt-3 pt-3 border-top small text-muted" style={{ whiteSpace: 'pre-wrap' }}>
                {course.transcript}
              </div>
            )}
          </div>
        )}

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
                              Pauses at {Math.round(cp.timestamp_seconds)}s
                              {Number(cp.time_limit_seconds || 0) > 0
                                ? ` · ${cp.time_limit_seconds}s timer`
                                : ''}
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
            <div className="d-flex justify-content-between align-items-start gap-2">
              <div>
                <div className="eyebrow">KNOWLEDGE CHECK</div>
                <h2 className="mt-1">Stay engaged 🎯</h2>
              </div>
              {countdown !== null ? (
                <div
                  className={`assessment-timer-badge ${
                    countdown <= 5 ? 'bg-danger-subtle text-danger border-danger-subtle' : ''
                  }`}
                >
                  <i className="bi bi-hourglass-split"></i>
                  <span>{countdown}s</span>
                </div>
              ) : (
                <div className="stat-icon">
                  <i className="bi bi-stars"></i>
                </div>
              )}
            </div>

            {timerExpired && (
              <div className="alert alert-warning py-2 px-3 small mt-3 d-flex justify-content-between align-items-center gap-2">
                <span>
                  Time elapsed — no penalty! Review the question carefully and answer whenever ready.
                </span>
                <button
                  type="button"
                  className="btn btn-sm btn-outline-warning flex-shrink-0"
                  onClick={handleRestartTimer}
                >
                  Restart timer
                </button>
              </div>
            )}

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
