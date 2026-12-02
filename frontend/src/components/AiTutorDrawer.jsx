import React, { useEffect, useRef, useState } from 'react';
import { apiDelete, apiGet, apiPost } from '../utils/api';

const QUICK_PROMPTS = [
  { label: 'Explain simply', text: 'Can you explain the core concept of this course in simple terms?' },
  { label: 'Give an example', text: 'Can you walk me through a practical real-world example?' },
  { label: 'Step-by-step', text: 'Break this topic down step by step so I can follow along.' },
  { label: 'Hint (no answer)', text: 'Give me a hint on how to approach the current topic without giving away the answer.' },
  { label: 'Practice question', text: 'Give me a short practice question on my weak areas and wait for my answer.' },
  { label: 'Summarize lesson', text: 'Summarize the key takeaways from this course so far.' },
];

/**
 * Accessible slide-over conversational AI Tutor panel scoped to a student and course.
 */
export default function AiTutorDrawer({ open, onClose, tutorUrl, courseTitle }) {
  const [messages, setMessages] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [hasNotes, setHasNotes] = useState(false);
  const [remaining, setRemaining] = useState(null);
  const [style, setStyle] = useState('balanced');
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');

  const endRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    if (!open || loaded || !tutorUrl) return;
    let active = true;
    apiGet(tutorUrl).then(({ ok, data }) => {
      if (!active) return;
      if (ok && data.ok) {
        setMessages(data.messages || []);
        setHasNotes(Boolean(data.has_lesson_notes));
        setRemaining(data.remaining_today);
        setLoaded(true);
      } else {
        setError(data.message || 'Unable to load AI Tutor.');
      }
    });
    return () => {
      active = false;
    };
  }, [open, loaded, tutorUrl]);

  useEffect(() => {
    if (open) {
      setTimeout(() => inputRef.current?.focus(), 60);
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  useEffect(() => {
    if (open) {
      endRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, open]);

  const sendMessage = async (textOverride) => {
    const text = (typeof textOverride === 'string' ? textOverride : input).trim();
    if (!text || sending || !tutorUrl) return;
    setSending(true);
    setError('');
    if (typeof textOverride !== 'string') setInput('');

    try {
      const { data } = await apiPost(tutorUrl, { message: text, style });
      if (data.ok) {
        setMessages((prev) => [...prev, data.user_message, data.assistant_message]);
        if (typeof data.remaining_today === 'number') setRemaining(data.remaining_today);
      } else {
        setError(data.message || 'Unable to reach AI Tutor.');
        if (typeof textOverride !== 'string') setInput(text);
      }
    } catch {
      setError('Network error while contacting AI Tutor.');
      if (typeof textOverride !== 'string') setInput(text);
    } finally {
      setSending(false);
    }
  };

  const handleClear = async () => {
    if (!tutorUrl || sending) return;
    if (!window.confirm('Clear your AI Tutor conversation for this course?')) return;
    const { ok, data } = await apiDelete(tutorUrl);
    if (ok && data.ok) {
      setMessages([]);
      setError('');
    }
  };

  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Course AI Tutor"
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(16, 19, 34, 0.45)',
        backdropFilter: 'blur(4px)',
        zIndex: 120,
        display: 'flex',
        justifyContent: 'flex-end',
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside
        style={{
          width: 'min(480px, 100vw)',
          height: '100vh',
          background: '#ffffff',
          display: 'flex',
          flexDirection: 'column',
          boxShadow: '-12px 0 40px rgba(15, 23, 42, 0.22)',
        }}
      >
        <div className="p-3 border-bottom d-flex justify-content-between align-items-center bg-light">
          <div>
            <div className="eyebrow" style={{ fontSize: '10px' }}>
              <i className="bi bi-stars me-1"></i> COURSE-AWARE AI TUTOR
            </div>
            <strong className="d-block" style={{ fontSize: '15px' }}>
              {courseTitle}
            </strong>
            <div className="d-flex align-items-center gap-2 mt-1 flex-wrap">
              <span
                className={`badge ${
                  hasNotes ? 'bg-success-subtle text-success' : 'bg-secondary-subtle text-secondary'
                }`}
                style={{ fontSize: '10px' }}
              >
                {hasNotes ? 'Grounded in instructor notes' : 'Course outline + general knowledge'}
              </span>
              {remaining !== null && (
                <span className="text-muted" style={{ fontSize: '11px' }}>
                  {remaining} messages left today
                </span>
              )}
            </div>
          </div>
          <div className="d-flex align-items-center gap-1">
            {messages.length > 0 && (
              <button
                type="button"
                className="btn btn-sm btn-outline-secondary"
                onClick={handleClear}
                title="Clear conversation"
              >
                <i className="bi bi-trash"></i>
              </button>
            )}
            <button
              type="button"
              className="btn btn-sm btn-outline-secondary"
              onClick={onClose}
              aria-label="Close AI Tutor"
            >
              <i className="bi bi-x-lg"></i>
            </button>
          </div>
        </div>

        <div className="px-3 py-2 border-bottom d-flex align-items-center justify-content-between gap-2 bg-white">
          <label htmlFor="tutorStyleSelect" className="small fw-semibold text-muted mb-0">
            Explanation style:
          </label>
          <select
            id="tutorStyleSelect"
            className="form-select form-select-sm"
            style={{ width: 'auto', minHeight: '34px' }}
            value={style}
            onChange={(e) => setStyle(e.target.value)}
          >
            <option value="balanced">Balanced</option>
            <option value="simple">Simple &amp; Intuitive</option>
            <option value="technical">Technical Deep Dive</option>
            <option value="socratic">Socratic Hints</option>
          </select>
        </div>

        <div className="flex-grow-1 overflow-auto p-3" style={{ background: '#f8fafc' }}>
          {messages.length === 0 ? (
            <div className="text-center py-4 px-2">
              <div className="stat-icon mx-auto mb-3">
                <i className="bi bi-chat-square-quote-fill"></i>
              </div>
              <h6>Ask anything about this lesson</h6>
              <p className="muted small">
                Request simpler explanations, examples, hints on tough concepts, or help understanding
                why an assessment answer was incorrect.
              </p>
            </div>
          ) : (
            messages.map((m, idx) => (
              <div
                key={m.id || idx}
                className={`mb-3 d-flex ${m.role === 'user' ? 'justify-content-end' : 'justify-content-start'}`}
              >
                <div
                  className={`p-3 rounded-4 shadow-sm ${
                    m.role === 'user' ? 'text-white' : 'bg-white border text-dark'
                  }`}
                  style={{
                    maxWidth: '88%',
                    fontSize: '13.5px',
                    lineHeight: '1.55',
                    whiteSpace: 'pre-wrap',
                    background: m.role === 'user' ? 'linear-gradient(135deg,#635bff,#7c3aed)' : undefined,
                  }}
                >
                  {m.content}
                </div>
              </div>
            ))
          )}
          {sending && (
            <div className="d-flex justify-content-start mb-3">
              <div className="p-3 rounded-4 bg-white border text-muted small">
                <span className="spinner-border spinner-border-sm me-2"></span>
                Thinking through the lesson…
              </div>
            </div>
          )}
          <div ref={endRef} />
        </div>

        <div className="px-3 pt-2 pb-1 border-top bg-white">
          <div className="d-flex gap-1 overflow-auto pb-2" style={{ scrollbarWidth: 'thin' }}>
            {QUICK_PROMPTS.map((qp) => (
              <button
                key={qp.label}
                type="button"
                disabled={sending}
                className="btn btn-sm btn-light border rounded-pill flex-shrink-0"
                style={{ fontSize: '11px' }}
                onClick={() => sendMessage(qp.text)}
              >
                {qp.label}
              </button>
            ))}
          </div>
          {error && (
            <div className="alert alert-danger py-2 px-3 small mb-2" role="alert">
              {error}
            </div>
          )}
          <form
            className="d-flex gap-2 pb-3 pt-1"
            onSubmit={(e) => {
              e.preventDefault();
              sendMessage();
            }}
          >
            <input
              ref={inputRef}
              type="text"
              className="form-control form-control-sm"
              style={{ minHeight: '42px' }}
              placeholder="Ask a question or ask for a hint..."
              value={input}
              maxLength={2000}
              disabled={sending}
              onChange={(e) => setInput(e.target.value)}
            />
            <button
              type="submit"
              className="btn btn-gradient px-3"
              disabled={sending || !input.trim()}
              aria-label="Send message to AI Tutor"
            >
              <i className="bi bi-send-fill"></i>
            </button>
          </form>
        </div>
      </aside>
    </div>
  );
}
