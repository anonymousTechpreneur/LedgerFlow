/**
 * Home screen: active draft sessions + new session voice button.
 */
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { PlusCircle } from 'lucide-react';
import {
  api,
  formatINR,
  submitUtterance,
  newRequestId,
  type UtteranceResult,
  type SessionView,
} from '../lib/api';
import { useAuth } from '../lib/auth';
import { SessionCard } from '../components/SessionCard';
import { VoiceButton } from '../components/VoiceButton';
import { EmptyState, Spinner, AlertBar, Button, Card } from '../components/ui';

type FeedbackLevel = 'info' | 'warning' | 'error' | 'success';

interface Feedback {
  level: FeedbackLevel;
  text: string;
  rows?: Record<string, unknown>[];
  total?: number;
}

function formatAnswerValue(key: string, value: unknown): string {
  if (value == null) return '—';
  if (key.endsWith('_paise') && typeof value === 'number') return formatINR(value);
  if (typeof value === 'object') return JSON.stringify(value) ?? String(value);
  return String(value);
}

export function HomePage() {
  const { activeFirmId } = useAuth();
  const qc = useQueryClient();
  const [newText, setNewText] = useState('');
  const [loading, setLoading] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);

  const sessionsQuery = useQuery<SessionView[]>({
    queryKey: ['sessions', activeFirmId],
    enabled: !!activeFirmId,
    queryFn: async () => {
      const { data, error: requestError } = await api.GET('/api/v1/firms/{firm_id}/sessions', {
        params: { path: { firm_id: activeFirmId! } },
      });
      if (requestError) {
        const detail = typeof requestError === 'string' ? requestError : JSON.stringify(requestError);
        throw new Error(detail || 'Failed to load draft sessions.');
      }
      if (!Array.isArray(data)) {
        throw new Error('The server returned an invalid sessions response.');
      }
      return data as SessionView[];
    },
    staleTime: 10_000,
  });
  const sessions = sessionsQuery.data ?? [];

  const submit = async (text: string, source = 'wispr_dictation', conf?: number) => {
    if (!text.trim() || !activeFirmId) return;
    setLoading(true);
    setFeedback(null);
    try {
      const result = await submitUtterance(activeFirmId, {
        text: text.trim(),
        speech_source: source,
        stt_confidence: conf,
        active_session_id: null,
        client_request_id: newRequestId(),
      });
      if (result.outcome !== 'FAILED' && result.outcome !== 'LLM_NOT_CONFIGURED') {
        setNewText('');
      }
      handleResult(result);
    } catch (err) {
      setFeedback({ level: 'error', text: err instanceof Error ? err.message : 'Request failed' });
    } finally {
      setLoading(false);
    }
  };

  const handleResult = (result: UtteranceResult) => {
    const activeSession = result.active_session;
    if (activeSession && activeFirmId) {
      qc.setQueryData<SessionView[]>(['sessions', activeFirmId], (previous = []) => {
        const index = previous.findIndex((session) => session.id === activeSession.id);
        if (index >= 0) {
          const next = [...previous];
          next[index] = activeSession;
          return next;
        }
        return [activeSession, ...previous];
      });
    }
    void qc.invalidateQueries({ queryKey: ['sessions', activeFirmId] });

    if (result.transaction) {
      setFeedback({
        level: 'success',
        text: `Saved ${result.transaction.txn_no} for ${formatINR(result.transaction.total_paise)}.`,
      });
      return;
    }

    const message = result.messages.find((item) => item.text.trim());
    if (message) {
      const level: FeedbackLevel =
        message.level === 'error' || message.level === 'warning' || message.level === 'success'
          ? message.level
          : 'info';
      setFeedback({ level, text: message.text });
      return;
    }

    if (result.answer) {
      const answerRows = Array.isArray(result.answer.rows)
        ? result.answer.rows.filter(
            (row): row is Record<string, unknown> =>
              typeof row === 'object' && row !== null && !Array.isArray(row),
          )
        : [];
      const total = typeof result.answer.total === 'number' ? result.answer.total : answerRows.length;
      setFeedback({
        level: 'info',
        text: answerRows.length ? `Found ${total} result(s).` : 'No matching records found.',
        rows: answerRows.slice(0, 8),
        total,
      });
      return;
    }

    if (result.active_session) {
      setFeedback({
        level: 'info',
        text: 'Draft updated. Review it below and confirm when it is ready.',
      });
      return;
    }

    const fallback: Record<string, Feedback> = {
      FAILED: { level: 'error', text: 'The request could not be completed.' },
      LLM_NOT_CONFIGURED: {
        level: 'warning',
        text: 'The AI model is not configured for this request. Try a supported short command or configure the model.',
      },
      NOT_UNDERSTOOD: { level: 'warning', text: 'I could not understand that. Try rephrasing the request.' },
      IGNORED: { level: 'info', text: 'No action was needed for that message.' },
    };
    setFeedback(
      fallback[result.outcome] ?? {
        level: 'warning',
        text: `No draft or answer was returned (outcome: ${result.outcome}).`,
      },
    );
  };

  if (!activeFirmId) {
    return (
      <EmptyState icon="🏪" title="No firm selected" subtitle="Set up your firm in Settings" />
    );
  }

  return (
    <div className="space-y-4 pb-24">
      {/* New session input bar */}
      <div className="sticky top-0 z-30 bg-slate-50/95 backdrop-blur py-3 space-y-2">
        <div className="flex items-center gap-2">
          <VoiceButton
            firmId={activeFirmId}
            disabled={loading}
            onTranscript={(txt, conf) => void submit(txt, 'google_stt', conf)}
            onError={(msg) => setFeedback({ level: 'error', text: msg })}
          />
          <input
            className="flex-1 rounded-xl border border-slate-300 px-4 py-3 text-sm shadow-sm
              focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:opacity-50"
            placeholder="Speak or type… 'Ramesh ka 5 kg aata, 2 kg chawal'"
            value={newText}
            disabled={loading}
            onChange={(e) => setNewText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') void submit(newText); }}
          />
          <Button
            size="sm"
            disabled={loading || !newText.trim()}
            onClick={() => void submit(newText)}
          >
            {loading ? <Spinner size={16} /> : <PlusCircle size={18} />}
          </Button>
        </div>
        {feedback && <AlertBar level={feedback.level} text={feedback.text} />}
      </div>

      {feedback?.rows && feedback.rows.length > 0 && (
        <Card className="overflow-x-auto p-3">
          <p className="mb-2 text-xs text-slate-500">
            Showing {feedback.rows.length} of {feedback.total ?? feedback.rows.length} result(s)
          </p>
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left text-slate-500">
                {Object.keys(feedback.rows[0]).filter((key) => !key.endsWith('_id')).map((key) => (
                  <th key={key} className="px-2 py-1.5 font-medium">
                    {key.replace(/_paise$/, '').replace(/_/g, ' ')}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {feedback.rows.map((row, index) => (
                <tr key={index} className="border-b last:border-0">
                  {Object.entries(row)
                    .filter(([key]) => !key.endsWith('_id'))
                    .map(([key, value]) => (
                      <td key={key} className="px-2 py-1.5 text-slate-700">
                        {formatAnswerValue(key, value)}
                      </td>
                    ))}
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {/* Session cards */}
      {sessionsQuery.isLoading ? (
        <div className="flex justify-center py-8"><Spinner /></div>
      ) : sessionsQuery.error ? (
        <AlertBar level="error" text={`Failed to load drafts: ${sessionsQuery.error.message}`} />
      ) : sessions.length === 0 ? (
        <EmptyState
          icon="🎙️"
          title="No active sessions"
          subtitle="Start by speaking or typing an order above"
        />
      ) : (
        sessions.map((sess) => (
          <SessionCard
            key={sess.id}
            session={sess}
            firmId={activeFirmId}
            onUpdate={handleResult}
          />
        ))
      )}
    </div>
  );
}
