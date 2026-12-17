import React, { useState, useEffect, useRef, useCallback } from 'react';
import Icon from '../../components/icons/Icon.jsx';
import api from '../../services/api.js';
import { GeminiSetupModal, GeminiStatusBadge } from '../../components/ai/GeminiSetup.jsx';
import { useAuth } from '../../context/AuthContext.jsx';
import LocationPicker from '../../components/map/LocationPicker.jsx';

// Quick replies that open the location panel instead of being sent as a message.
const LOCATION_BUTTON = /^\s*(add|change|set|pick)\s+location\s*$/i;

/* ─── Markdown-lite renderer ────────────────────────────────────────────── */
function renderMarkdown(text) {
  if (!text) return '';
  // Bold **text**
  let html = text.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  // Italic *text*
  html = html.replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, '<em>$1</em>');
  // Inline code `code`
  html = html.replace(/`([^`]+)`/g, '<code class="ai-code">$1</code>');
  // Bullet points "• text" or "- text"
  html = html.replace(/(^|\n)[•\-]\s+(.+)/g, '$1<li>$2</li>');
  if (html.includes('<li>')) {
    html = html.replace(/(<li>.*<\/li>)/s, '<ul class="ai-list">$1</ul>');
  }
  // Numbered list
  html = html.replace(/(^|\n)(\d+)\.\s+(.+)/g, '$1<li><span class="ai-num">$2.</span> $3</li>');
  // Line breaks
  html = html.replace(/\n\n/g, '</p><p>').replace(/\n/g, '<br/>');
  return html;
}

/* ─── Animated typing dots ───────────────────────────────────────────────── */
function TypingDots() {
  return (
    <div className="ai-typing-row">
      <div className="ai-avatar ai-avatar--bot">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
          <path d="M12 8V4H8M4 8h16v12H4zM9 13v2M15 13v2" />
        </svg>
      </div>
      <div className="ai-bubble ai-bubble--bot ai-typing-bubble">
        <span className="ai-dot" />
        <span className="ai-dot" />
        <span className="ai-dot" />
      </div>
    </div>
  );
}

/* ─── Individual message bubble ─────────────────────────────────────────── */
function MessageBubble({ msg, onQuickReply }) {
  const isUser = msg.role === 'user';

  return (
    <div className={`ai-msg-row ${isUser ? 'ai-msg-row--user' : 'ai-msg-row--bot'}`}>
      {!isUser && (
        <div className="ai-avatar ai-avatar--bot">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M12 8V4H8M4 8h16v12H4zM9 13v2M15 13v2" />
          </svg>
        </div>
      )}

      <div className={`ai-bubble-wrap ${isUser ? 'ai-bubble-wrap--user' : ''}`}>
        <div className={`ai-bubble ${isUser ? 'ai-bubble--user' : 'ai-bubble--bot'}`}>
          {msg.intent && !isUser && msg.intent !== 'greeting' && (
            <span className={`ai-intent-badge ai-intent-${msg.intent}`}>
              {intentLabel(msg.intent)}
            </span>
          )}

          {/* Draft card */}
          {msg.draft && (
            <div className="ai-draft-card">
              <div className="ai-draft-header">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                  <path d="M12 5v14M5 12h14" />
                </svg>
                Draft Incident Report
              </div>
              <div className="ai-draft-row"><span>Category</span><strong>{msg.draft.cat}</strong></div>
              <div className="ai-draft-row"><span>Department</span><strong>{msg.draft.dept}</strong></div>
              <div className="ai-draft-row">
                <span>Severity</span>
                <strong className={`ai-sev ai-sev--${(msg.draft.sev || '').toLowerCase()}`}>
                  {msg.draft.sev}
                </strong>
              </div>
              {msg.draft.loc && <div className="ai-draft-row"><span>Location</span><strong>{msg.draft.loc}</strong></div>}
              {msg.draft.sla_hours && (
                <div className="ai-draft-row"><span>SLA</span><strong>{msg.draft.sla_hours}h resolution</strong></div>
              )}
              {msg.draft.confidence && (
                <div className="ai-draft-row">
                  <span>AI Confidence</span>
                  <strong>{Math.round(msg.draft.confidence * 100)}%</strong>
                </div>
              )}
            </div>
          )}

          {/* Helplines card */}
          {msg.data?.helplines && (
            <div className="ai-helplines">
              {msg.data.helplines.slice(0, 4).map((h, i) => (
                <a key={i} href={`tel:${h.number}`} className="ai-helpline-pill">
                  <span className="ai-helpline-num">{h.number}</span>
                  <span className="ai-helpline-name">{h.name.split('(')[0].trim()}</span>
                </a>
              ))}
            </div>
          )}

          {/* Main message text */}
          <div
            className="ai-text"
            dangerouslySetInnerHTML={{ __html: renderMarkdown(msg.text) }}
          />

          {/* Timestamp */}
          <div className="ai-ts">{msg.time}</div>
        </div>

        {/* Quick reply chips */}
        {!isUser && msg.quickReplies?.length > 0 && (
          <div className="ai-quick-replies">
            {msg.quickReplies.map((qr, i) => (
              <button
                key={i}
                type="button"
                className="ai-qr-chip"
                onClick={() => onQuickReply(qr)}
              >
                {qr}
              </button>
            ))}
          </div>
        )}
      </div>

      {isUser && (
        <div className="ai-avatar ai-avatar--user">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M20 21v-2a4 4 0 00-4-4H8a4 4 0 00-4 4v2M12 3a4 4 0 100 8 4 4 0 000-8" />
          </svg>
        </div>
      )}
    </div>
  );
}

function intentLabel(intent) {
  const map = {
    report_issue: '🚨 Reporting Issue',
    track_status: '🔍 Tracking',
    citizen_faq: '💡 Civic Info',
    check_sla: '⏱️ SLA',
    emergency_helpline: '📞 Helpline',
    confirm_report: '✅ Confirmed',
    cancel_report: '❌ Cancelled',
    update_draft_location: '📍 Location added',
    greeting: '👋 Hello',
  };
  return map[intent] || intent;
}

function nowTime() {
  return new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

/* ─── AI Stats badge ─────────────────────────────────────────────────────── */
function AIStatusBadge({ stats }) {
  if (!stats) return null;
  return (
    <div className="ai-status-badge">
      <span className="ai-status-dot" />
      Local AI · {stats.categories_count} categories · {stats.subcategories_count} sub-issues · {stats.faqs_count} FAQs
    </div>
  );
}

/* ─── Main component ─────────────────────────────────────────────────────── */
export const AIAssistant = ({ c }) => {
  const WELCOME = {
    id: 'welcome',
    role: 'bot',
    text:
      "👋 **Hello! I'm the CivicResolve Municipal AI Assistant.**\n\n" +
      "I'm trained on India's municipal charters, department SLAs, and smart grievance classification. Here's what I can do:\n\n" +
      "1. 🚨 **Report an Issue:** Describe it naturally (e.g., *'Huge pothole near Silk Board'*)\n" +
      "2. 🔍 **Track a Report:** Share an ID like `INC-1042` or ask *'Show my active reports'*\n" +
      "3. ⏱️ **Check SLAs & Bylaws:** *'How long does pothole repair take?'*\n" +
      "4. 📞 **Helplines:** *'Give me BESCOM emergency number'*\n\n" +
      "What would you like to resolve today?",
    intent: 'greeting',
    quickReplies: [
      '🚨 Report Pothole',
      '🗑️ Overflowing Waste',
      '💡 Streetlight Dead',
      '🚰 Water Pipeline Leak',
      '🔍 Track INC-1042',
    ],
    time: nowTime(),
    draft: null,
    data: null,
  };

  // Only authorities may set the model's API key on the server, so only they see the setup form.
  const { user } = useAuth();
  const canSetKey = user?.role === 'AUTHORITY';
  const [msgs, setMsgs] = useState([WELCOME]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [activeDraft, setActiveDraft] = useState(null);
  const [stats, setStats] = useState(null);
  const [error, setError] = useState(null);
  const [geminiStatus, setGeminiStatus] = useState(null);
  const [showGeminiSetup, setShowGeminiSetup] = useState(false);
  const [sessionId] = useState(() => Date.now().toString(36));
  // Location panel: open while the citizen chooses where the problem is.
  const [picking, setPicking] = useState(false);
  const [picked, setPicked] = useState({ loc: '', lat: '', lng: '' });

  const endRef = useRef(null);
  const inputRef = useRef(null);
  const historyRef = useRef([]);

  // Scroll to bottom whenever messages change
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [msgs, loading, picking]);

  // Fetch AI engine stats + Gemini status on mount
  useEffect(() => {
    api.aiStats().then(setStats).catch(() => {});
    api.aiStatus()
      .then((s) => {
        setGeminiStatus(s.gemini_bridge);
        // Auto-prompt setup if Gemini is not connected yet (first visit)
        if (canSetKey && !s.gemini_bridge?.available) {
          const dismissed = sessionStorage.getItem('gemini_setup_dismissed');
          if (!dismissed) setShowGeminiSetup(true);
        }
      })
      .catch(() => {});
  }, []);

  const appendMsg = (msg) => {
    setMsgs((prev) => [...prev, msg]);
  };

  const sendMessage = useCallback(
    async (text) => {
      const trimmed = (text || input).trim();
      if (!trimmed || loading) return;
      setInput('');
      setError(null);
      setPicking(false);
      inputRef.current?.focus();

      // Optimistically show user bubble
      const userMsg = {
        id: `u-${Date.now()}`,
        role: 'user',
        text: trimmed,
        time: nowTime(),
        draft: null,
        data: null,
        intent: null,
        quickReplies: [],
      };
      appendMsg(userMsg);
      historyRef.current.push({ sender: 'user', text: trimmed });

      setLoading(true);
      try {
        const res = await api.aiChat({
          message: trimmed,
          history: historyRef.current.slice(-10),
          draft: activeDraft,
          incidentsContext: (c.inc || []).slice(0, 20),
        });

        const botMsg = {
          id: `b-${Date.now()}`,
          role: 'bot',
          text: res.reply,
          intent: res.intent,
          action: res.action,
          draft: res.draft || null,
          data: res.data || null,
          quickReplies: res.quick_replies || [],
          time: nowTime(),
        };
        historyRef.current.push({ sender: 'assistant', text: res.reply });

        appendMsg(botMsg);

        // Handle draft state
        if (res.action === 'draft_incident' && res.draft) {
          setActiveDraft(res.draft);
        } else if (res.action === 'clear_draft' || res.action === 'cancel_report') {
          setActiveDraft(null);
        } else if (res.action === 'update_draft_location' && res.draft) {
          setActiveDraft(res.draft);
        } else if (res.action === 'submit_incident' && res.draft) {
          // File the incident through the backend pipeline
          try {
            const created = await api.createIncident(res.draft);
            await c.refresh();
            setActiveDraft(null);
            appendMsg({
              id: `b-${Date.now()}`,
              role: 'bot',
              text: created.merged
                ? `🔗 **This problem is already on record as ${created.id}.** I've added your report to it (${created.reports} reports so far), which raises its priority with the **${created.dept} Department**. You can track it from My Reports or type \`${created.id}\` anytime here.`
                : `✅ **Incident ${created.id} successfully filed!** It has been routed to the **${created.dept} Department** for action. You can track it from My Reports or type \`${created.id}\` anytime here.`,
              intent: 'confirm_report',
              quickReplies: ['View My Reports', `Track ${created.id}`, 'Report Another Issue'],
              time: nowTime(),
              draft: null,
              data: null,
            });
            c.tst(`${created.id} submitted!`);
          } catch {
            setActiveDraft(null);
          }
        }
      } catch (err) {
        setError('Backend unreachable. Retrying with local fallback…');
        // Local fallback for when server is down
        const fallback = localFallback(trimmed, activeDraft, c.inc || []);
        appendMsg({
          id: `b-${Date.now()}`,
          role: 'bot',
          text: fallback,
          intent: 'general',
          quickReplies: ['Report Issue', 'Track INC-1042', 'Helplines'],
          time: nowTime(),
          draft: null,
          data: null,
        });
      } finally {
        setLoading(false);
      }
    },
    [input, loading, activeDraft, c]
  );

  // Basic local fallback (when backend is down)
  function localFallback(text, draft, incidents) {
    const l = text.toLowerCase();
    const incMatch = text.match(/INC-\d+/i);
    if (incMatch) {
      const found = incidents.find((i) => i.id === incMatch[0].toUpperCase());
      return found
        ? `**${found.id}** — *${found.title}* | Status: \`${found.status}\` | Dept: ${found.dept}`
        : `Couldn't find ${incMatch[0]}. Please check the ID.`;
    }
    if (/pothole|road|broken asphalt/.test(l)) return 'Sounds like a road damage issue. Please share the street location.';
    if (/garbage|waste|trash|kachra/.test(l)) return 'Waste management concern noted. Where is the garbage located?';
    if (/light|streetlight|bulb/.test(l)) return 'Streetlight issue detected. Which road or area is affected?';
    if (/water|pipe|leak/.test(l)) return 'Water supply issue noted. Can you share more details and your locality?';
    if (/hello|hi|hey/.test(l)) return "👋 Hello! Tell me about any civic issue in your area and I'll help you file a report.";
    return 'I can help you report civic issues, track reports, or look up helplines. Try describing a problem near you!';
  }

  const handleKey = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  const openLocationPanel = () => {
    setPicked({
      loc: activeDraft?.loc || '',
      lat: activeDraft?.lat ?? '',
      lng: activeDraft?.lng ?? '',
    });
    setPicking(true);
  };

  // Put the chosen place into the draft, show the updated draft, and offer to submit.
  const confirmLocation = () => {
    const loc = (picked.loc || '').trim();
    if (!loc || !activeDraft) return;
    const updated = {
      ...activeDraft,
      loc,
      lat: picked.lat === '' ? null : Number(picked.lat),
      lng: picked.lng === '' ? null : Number(picked.lng),
      title: `${activeDraft.cat || 'Civic issue'} at ${loc}`,
    };
    setActiveDraft(updated);
    setPicking(false);
    const userText = `📍 ${loc}`;
    const botText =
      `📍 **Location recorded:** *${loc}*\n\nHere is your updated draft. Would you like to **Submit** this report now?`;
    historyRef.current.push({ sender: 'user', text: userText }, { sender: 'assistant', text: botText });
    appendMsg({
      id: `u-${Date.now()}`, role: 'user', text: userText, time: nowTime(),
      draft: null, data: null, intent: null, quickReplies: [],
    });
    appendMsg({
      id: `b-${Date.now()}`, role: 'bot', text: botText, intent: 'update_draft_location',
      draft: updated, data: null, time: nowTime(),
      quickReplies: ['Submit Report', 'Change Location', 'Discard'],
    });
  };

  const handleQuickReply = (text) => {
    if (LOCATION_BUTTON.test(text) && activeDraft) {
      openLocationPanel();
      return;
    }
    setPicking(false);
    sendMessage(text);
  };

  const handleClearChat = () => {
    setMsgs([WELCOME]);
    setActiveDraft(null);
    setPicking(false);
    historyRef.current = [];
    setError(null);
  };

  return (
    <div className="ai-container">
      {/* ── Gemini setup modal ── */}
      {showGeminiSetup && (
        <GeminiSetupModal
          onClose={() => {
            sessionStorage.setItem('gemini_setup_dismissed', '1');
            setShowGeminiSetup(false);
          }}
          onSuccess={(status) => {
            setGeminiStatus(status);
            setShowGeminiSetup(false);
            // Celebrate with a bot message
            setMsgs((prev) => [
              ...prev,
              {
                id: `b-gem-${Date.now()}`,
                role: 'bot',
                text: '✨ **Gemini AI is now connected!** I can now hold natural, nuanced conversations — not just keyword matching. Ask me anything about your city\'s civic issues!',
                intent: 'greeting',
                quickReplies: ['🚨 Report a Pothole', '📞 Emergency Helplines', '⏱️ SLA for Potholes'],
                time: nowTime(),
                draft: null,
                data: null,
              },
            ]);
          }}
        />
      )}

      {/* ── Header ── */}
      <div className="ai-header">
        <div className="ai-header-left">
          <div className="ai-header-icon">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M12 8V4H8M4 8h16v12H4zM9 13v2M15 13v2" />
            </svg>
            <span className="ai-online-dot" />
          </div>
          <div>
            <div className="ai-header-title">CivicAI Assistant</div>
            <AIStatusBadge stats={stats} />
          </div>
        </div>
        <div className="ai-header-actions">
          <GeminiStatusBadge
            status={geminiStatus}
            onClick={canSetKey ? () => setShowGeminiSetup(true) : undefined}
          />
          {activeDraft && (
            <div className="ai-draft-pill">
              <span className="ai-draft-pill-dot" />
              Draft active
            </div>
          )}
          <button
            type="button"
            className="ai-icon-btn"
            title="Clear chat"
            onClick={handleClearChat}
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6" />
            </svg>
          </button>
        </div>
      </div>

      {/* ── Error banner ── */}
      {error && (
        <div className="ai-error-banner">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <circle cx="12" cy="12" r="10" />
            <path d="M12 8v4M12 16h.01" />
          </svg>
          {error}
        </div>
      )}

      {/* ── Messages ── */}
      <div className="ai-messages" aria-live="polite" aria-label="Chat messages">
        {msgs.map((msg) => (
          <MessageBubble
            key={msg.id}
            msg={msg}
            onQuickReply={handleQuickReply}
          />
        ))}
        {loading && <TypingDots />}
        <div ref={endRef} />
      </div>

      {/* ── Location panel ── */}
      {picking && activeDraft && (
        <div className="ai-location-panel" role="dialog" aria-label="Choose the location">
          <div className="ai-location-head">
            <strong>Where is the problem?</strong>
            <span>Use your current location, search for a place, or tap the map and drag the pin.</span>
          </div>
          <LocationPicker value={picked} onChange={(v) => setPicked((p) => ({ ...p, ...v }))} notify={c.tst} />
          <div className="ai-location-selected">
            Selected: <b>{picked.loc || 'none yet'}</b>
          </div>
          <div className="ai-location-actions">
            <button type="button" className="ai-qr-chip" onClick={() => setPicking(false)}>
              Cancel
            </button>
            <button
              type="button"
              id="ai-location-confirm"
              className="ai-location-confirm"
              disabled={!picked.loc?.trim()}
              onClick={confirmLocation}
            >
              Use this location
            </button>
          </div>
          <div className="ai-hint">You can also type the landmark or street in the message box below.</div>
        </div>
      )}

      {/* ── Input area ── */}
      <div className="ai-input-area">
        <div className="ai-input-row">
          <div className="ai-input-wrap">
            <textarea
              ref={inputRef}
              className="ai-input"
              placeholder="Describe an issue, track a report, or ask about city services…"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKey}
              rows={1}
              aria-label="Type your message"
              id="ai-message-input"
            />
          </div>
          <button
            id="ai-send-btn"
            type="button"
            className={`ai-send-btn ${!input.trim() || loading ? 'ai-send-btn--disabled' : ''}`}
            disabled={!input.trim() || loading}
            onClick={() => sendMessage()}
            aria-label="Send message"
          >
            {loading ? (
              <svg className="ai-spinner" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                <path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83" />
              </svg>
            ) : (
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                <path d="M22 2L11 13M22 2l-7 20-4-9-9-4z" />
              </svg>
            )}
          </button>
        </div>
        <div className="ai-hint">
          Press <kbd>Enter</kbd> to send · <kbd>Shift+Enter</kbd> for new line
        </div>
      </div>
    </div>
  );
};

export default AIAssistant;
