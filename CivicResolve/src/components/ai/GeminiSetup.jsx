import React, { useState, useEffect } from 'react';
import api from '../../services/api.js';

/**
 * GeminiSetupModal — shown when Gemini is not yet configured.
 * Lets user enter their key, validates it against the backend, then dismisses.
 */
export function GeminiSetupModal({ onClose, onSuccess }) {
  const [key, setKey] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [step, setStep] = useState(1); // 1=instructions, 2=enter key

  const handleSubmit = async () => {
    if (!key.trim() || key.trim().length < 20) {
      setError('Please paste a valid Gemini API key (starts with "AIza...")');
      return;
    }
    setLoading(true);
    setError('');
    try {
      const res = await api.setGeminiKey(key.trim());
      if (res.success) {
        onSuccess(res.gemini_status);
      } else {
        setError(res.message || 'Key was saved but Gemini could not connect. Check the key and try again.');
      }
    } catch (e) {
      setError(e.message || 'Failed to connect. Please check the key and try again.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="gem-overlay" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="gem-modal" role="dialog" aria-modal="true" aria-labelledby="gem-modal-title">
        {/* Header */}
        <div className="gem-modal-header">
          <div className="gem-modal-icon">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
            </svg>
          </div>
          <div>
            <div id="gem-modal-title" className="gem-modal-title">Connect Google Gemini AI</div>
            <div className="gem-modal-sub">Free · 1,500 requests/day · No credit card needed</div>
          </div>
          <button className="gem-close-btn" onClick={onClose} aria-label="Close">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M18 6L6 18M6 6l12 12" />
            </svg>
          </button>
        </div>

        {step === 1 ? (
          /* Step 1: Instructions */
          <div className="gem-modal-body">
            <div className="gem-steps">
              <div className="gem-step">
                <div className="gem-step-num">1</div>
                <div>
                  <div className="gem-step-title">Open Google AI Studio</div>
                  <div className="gem-step-desc">
                    Go to{' '}
                    <a
                      href="https://aistudio.google.com/apikey"
                      target="_blank"
                      rel="noreferrer"
                      className="gem-link"
                    >
                      aistudio.google.com/apikey ↗
                    </a>
                    {' '}and sign in with your Google account.
                  </div>
                </div>
              </div>
              <div className="gem-step">
                <div className="gem-step-num">2</div>
                <div>
                  <div className="gem-step-title">Click "Create API Key"</div>
                  <div className="gem-step-desc">
                    Select <strong>Create API key in new project</strong> (or pick an existing project). It is completely free.
                  </div>
                </div>
              </div>
              <div className="gem-step">
                <div className="gem-step-num">3</div>
                <div>
                  <div className="gem-step-title">Copy & Paste Your Key</div>
                  <div className="gem-step-desc">
                    Your key starts with <code className="gem-code">AIza...</code>. Copy it and paste it on the next step.
                  </div>
                </div>
              </div>
            </div>

            <div className="gem-free-badge">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
              </svg>
              Free tier: gemini-2.5-flash · no credit card · keep billing disabled to stay free
            </div>

            <button className="gem-btn-primary" onClick={() => setStep(2)}>
              I have my key, continue →
            </button>
            <button className="gem-btn-secondary" onClick={onClose}>
              Skip for now (use local AI)
            </button>
          </div>
        ) : (
          /* Step 2: Key input */
          <div className="gem-modal-body">
            <div className="gem-key-label">Paste your Gemini API key below</div>
            <div className="gem-input-wrap">
              <input
                id="gemini-key-input"
                type="password"
                className="gem-key-input"
                placeholder="AIzaSyXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"
                value={key}
                onChange={(e) => { setKey(e.target.value); setError(''); }}
                onKeyDown={(e) => e.key === 'Enter' && handleSubmit()}
                autoFocus
                autoComplete="off"
              />
              {key && (
                <button className="gem-clear" onClick={() => setKey('')} aria-label="Clear">✕</button>
              )}
            </div>

            {error && (
              <div className="gem-error">
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <circle cx="12" cy="12" r="10" /><path d="M12 8v4M12 16h.01" />
                </svg>
                {error}
              </div>
            )}

            <div className="gem-security-note">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <rect x="3" y="11" width="18" height="11" rx="2" ry="2" />
                <path d="M7 11V7a5 5 0 0110 0v4" />
              </svg>
              Your key is stored only in your local <code>.env</code> file — never sent to any third party.
            </div>

            <button
              id="gem-connect-btn"
              className={`gem-btn-primary ${loading ? 'gem-btn-loading' : ''}`}
              onClick={handleSubmit}
              disabled={loading || !key.trim()}
            >
              {loading ? (
                <>
                  <svg className="gem-spin" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                    <path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83" />
                  </svg>
                  Connecting to Gemini…
                </>
              ) : (
                '🚀 Connect Gemini AI'
              )}
            </button>
            <button className="gem-btn-secondary" onClick={() => setStep(1)}>
              ← Back to instructions
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

/**
 * GeminiStatusBadge — small badge shown in the AI assistant header
 */
export function GeminiStatusBadge({ status, onClick }) {
  if (!status) return null;

  const isConnected = status.available;
  // The Gemini key form only applies to Gemini; other providers are set on the server.
  const isGemini = !isConnected || status.provider === 'gemini';
  // Without onClick the viewer cannot set a key (only authorities can), so don't invite them to.
  const label = !isConnected
    ? onClick ? 'Connect Gemini AI ✨' : 'Built-in assistant'
    : { gemini: 'Gemini · Flash', fcc: 'Nemotron Ultra · NVIDIA', openai: 'OpenAI GPT' }[status.provider] ||
      status.model;
  return (
    <button
      className={`gem-badge ${isConnected ? 'gem-badge--on' : 'gem-badge--off'}`}
      onClick={isGemini ? onClick : undefined}
      title={isConnected ? `Assistant model: ${status.model}` : onClick ? `Click to connect Gemini AI` : 'No AI model is connected on the server'}
    >
      <span className={`gem-badge-dot ${isConnected ? 'gem-badge-dot--on' : 'gem-badge-dot--off'}`} />
      {label}
    </button>
  );
}

export default GeminiSetupModal;
