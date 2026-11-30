/**
 * Home screen: active draft sessions + new session voice button.
 */
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { PlusCircle } from 'lucide-react';
import {
  api,
  formatINR,
  formatExactPaise,
  reportAnswerSummary,
  listFirms,
  type UtteranceResult,
  type SessionView,
  type ClarificationView,
} from '../lib/api';
import { useAuth } from '../lib/auth';
import { useAssistantNavigation } from '../lib/assistantNavigation';
import { useRetryableUtterance } from '../lib/useRetryableUtterance';
import { usePersistentText } from '../lib/usePersistentText';
import { SessionCard } from '../components/SessionCard';
import { Dashboard } from '../components/Dashboard';
import { ClarificationModal } from '../components/ClarificationModal';
import { PendingUtterance } from '../components/PendingUtterance';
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
  if (key.endsWith('_base') && typeof value === 'number' && !Number.isSafeInteger(value)) {
    return 'Quantity too large to display safely';
  }
  if (key.endsWith('_paise') && typeof value === 'number') {
    return Number.isSafeInteger(value) ? formatExactPaise(BigInt(value)) : 'Amount too large to display safely';
  }
  if (typeof value === 'object') return JSON.stringify(value) ?? String(value);
  return String(value);
}

export function HomePage() {
  const { activeFirmId } = useAuth();
  const qc = useQueryClient();
  const applyNavigation = useAssistantNavigation();
  const input = usePersistentText(activeFirmId, 'assistant');
  const submission = useRetryableUtterance(activeFirmId, null);
  const loading = submission.loading;
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [standaloneClarification, setStandaloneClarification] = useState<ClarificationView | null>(null);

  const firmsQuery = useQuery({ queryKey: ['firms'], queryFn: listFirms, enabled: !!activeFirmId });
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

  const submit = async (text: string) => {
    if (!text.trim() || !activeFirmId) return;
    setFeedback(null);
    const result = await submission.submit(text);
    if (result) acceptResult(result, text);
  };

  const acceptResult = (result: UtteranceResult, submitted: string) => {
    if (!['FAILED', 'LLM_NOT_CONFIGURED', 'NOT_UNDERSTOOD'].includes(result.outcome)) {
      input.clearIfMatches(submitted);
    }
    handleResult(result);
  };

  const handleResult = (result: UtteranceResult) => {
    if (result.navigation?.firm_id) void qc.invalidateQueries({ queryKey: ['firms'] });
    if (applyNavigation(result.navigation)) {
      setStandaloneClarification(null);
      setFeedback(null);
      return;
    }
    const activeSession = result.active_session;
    setStandaloneClarification(activeSession ? null : result.clarification);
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
      void qc.invalidateQueries({ queryKey: ['balances'] });
      void qc.invalidateQueries({ queryKey: ['inventory'] });
      void qc.invalidateQueries({ queryKey: ['product-detail'] });
      void qc.invalidateQueries({ queryKey: ['history'] });
      void qc.invalidateQueries({ queryKey: ['dashboard'] });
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

    if (result.clarification && !result.active_session) {
      setFeedback({ level: 'info', text: 'Please answer the question to continue.' });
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
        text: reportAnswerSummary(result.answer)
          ?? (answerRows.length ? `Found ${total} result(s).` : 'No matching records found.'),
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
          <input
            className="flex-1 rounded-xl border border-slate-300 px-4 py-3 text-sm shadow-sm
              focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:opacity-50"
            aria-label="Type or dictate a business request"
            placeholder="Type or dictate with Wispr Flow…"
            value={input.text}
            disabled={loading || !!submission.pending || !!submission.error}
            onChange={(e) => input.setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') void submit(input.text); }}
          />
          <Button
            size="sm"
            disabled={loading || !!submission.pending || !!submission.error || !input.text.trim()}
            onClick={() => void submit(input.text)}
          >
            {loading ? <Spinner size={16} /> : <><PlusCircle size={18} /> Send</>}
          </Button>
        </div>
        <p className="text-xs text-slate-500">Focus the box, dictate with Wispr Flow, then review and send.</p>
        {input.error && <AlertBar level="error" text={input.error} />}
        {submission.pending && <PendingUtterance text={submission.pending.request.text}
          error={submission.error} loading={loading} alreadyReceived={submission.alreadyReceived}
          onRetry={() => {
            const text = submission.pending?.request.text ?? '';
            void submission.retry().then((result) => { if (result) acceptResult(result, text); });
          }}
          onClear={submission.clearAfterChecking} />}
        {!submission.pending && submission.error && <AlertBar level="error" text={submission.error} />}
        {feedback && <AlertBar level={feedback.level} text={feedback.text} />}
      </div>

      <section aria-label="Start a business transaction" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {[
          ['New sale', 'new sale'],
          ['New purchase', 'new purchase'],
          ['Payment received', 'payment received'],
          ['Payment made', 'payment made'],
        ].map(([label, command]) => (
          <Button
            key={command}
            variant="secondary"
            disabled={loading || !!submission.pending || !!submission.error}
            onClick={() => void submit(command)}
          >
            {label}
          </Button>
        ))}
      </section>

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
      {standaloneClarification && (
        <ClarificationModal
          key={standaloneClarification.id}
          clarification={standaloneClarification}
          onResolved={handleResult}
          onDismiss={() => setStandaloneClarification(null)}
        />
      )}

      {/* Session cards */}
      {sessionsQuery.isLoading ? (
        <div className="flex justify-center py-8"><Spinner /></div>
      ) : sessionsQuery.error ? (
        <AlertBar level="error" text={`Failed to load drafts: ${sessionsQuery.error.message}`} />
      ) : sessions.length > 0 ? (
        <section className="space-y-3" aria-label="Draft sessions">
          <h2 className="font-semibold text-slate-900">Draft sessions</h2>
          {sessions.map((sess) => (
          <SessionCard
            key={sess.id}
            session={sess}
            firmId={activeFirmId}
            firmName={firmsQuery.data?.find((firm) => firm.id === activeFirmId)?.name ?? null}
            onUpdate={handleResult}
          />
          ))}
        </section>
      ) : null}
      <Dashboard />
      {!sessionsQuery.isLoading && !sessionsQuery.error && sessions.length === 0 && (
        <EmptyState icon="🎙️" title="No active sessions" subtitle="Start by speaking or typing an order above" />
      )}
    </div>
  );
}
