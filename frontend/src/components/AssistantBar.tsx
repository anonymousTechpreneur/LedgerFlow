import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import {
  formatExactPaise, reportAnswerSummary,
  type ClarificationView, type SessionView, type UtteranceResult,
} from '../lib/api';
import { useAuth } from '../lib/auth';
import { useAssistantNavigation } from '../lib/assistantNavigation';
import { useRetryableUtterance } from '../lib/useRetryableUtterance';
import { usePersistentText } from '../lib/usePersistentText';
import { ClarificationModal } from './ClarificationModal';
import { PendingUtterance } from './PendingUtterance';
import { AlertBar, Button } from './ui';

export function AssistantBar() {
  const { activeFirmId } = useAuth();
  const navigate = useNavigate();
  const applyNavigation = useAssistantNavigation();
  const qc = useQueryClient();
  const input = usePersistentText(activeFirmId, 'assistant');
  const submission = useRetryableUtterance(activeFirmId, null);
  const loading = submission.loading;
  const [feedback, setFeedback] = useState<{ level: 'info' | 'warning' | 'error' | 'success'; text: string } | null>(null);
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [clarification, setClarification] = useState<ClarificationView | null>(null);

  const handleResult = (result: UtteranceResult) => {
    if (result.navigation?.firm_id) void qc.invalidateQueries({ queryKey: ['firms'] });
    if (result.transaction) {
      void qc.invalidateQueries({ queryKey: ['dashboard'] });
      void qc.invalidateQueries({ queryKey: ['balances'] });
      void qc.invalidateQueries({ queryKey: ['inventory'] });
      void qc.invalidateQueries({ queryKey: ['product-detail'] });
      void qc.invalidateQueries({ queryKey: ['history'] });
    }
    if (applyNavigation(result.navigation)) {
      setClarification(null);
      return;
    }
    if (result.active_session && activeFirmId) {
      const session = result.active_session;
      qc.setQueryData<SessionView[]>(['sessions', activeFirmId], (previous = []) => [
        session, ...previous.filter((item) => item.id !== session.id),
      ]);
      void qc.invalidateQueries({ queryKey: ['sessions', activeFirmId] });
      navigate('/');
      return;
    }
    setClarification(result.clarification);
    const answerRows = result.answer?.rows;
    setRows(Array.isArray(answerRows) ? answerRows.filter(
      (row): row is Record<string, unknown> =>
        typeof row === 'object' && row !== null && !Array.isArray(row),
    ).slice(0, 8) : []);
    const message = result.messages.find((item) => item.text.trim());
    if (message) {
      const level = ['warning', 'error', 'success'].includes(message.level)
        ? message.level as 'warning' | 'error' | 'success' : 'info';
      setFeedback({ level, text: message.text });
    } else if (result.answer) {
      setFeedback({ level: 'info', text: reportAnswerSummary(result.answer)
        ?? (Array.isArray(answerRows) && answerRows.length ? 'Results:' : 'No matching records found.') });
    } else if (result.clarification) {
      setFeedback({ level: 'info', text: 'Please answer the question to continue.' });
    } else {
      setFeedback({ level: 'warning', text: `No action was returned (${result.outcome}).` });
    }
  };

  const submit = async () => {
    if (!input.text.trim() || !activeFirmId || loading) return;
    setFeedback(null);
    const text = input.text;
    const result = await submission.submit(text);
    if (result) acceptResult(result, text);
  };

  const acceptResult = (result: UtteranceResult, submitted: string) => {
    if (!['FAILED', 'LLM_NOT_CONFIGURED', 'NOT_UNDERSTOOD'].includes(result.outcome)) {
      input.clearIfMatches(submitted);
    }
    handleResult(result);
  };

  return (
    <div className="sticky top-0 z-30 space-y-2 bg-slate-50/95 py-3 backdrop-blur">
      <div className="flex gap-2">
        <input
          aria-label="Type or dictate a business request"
          className="min-w-0 flex-1 rounded-xl border border-slate-300 px-4 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
          placeholder="Type or dictate with Wispr Flow…"
          value={input.text}
          disabled={!activeFirmId || loading || !!submission.pending || !!submission.error}
          onChange={(event) => input.setText(event.target.value)}
          onKeyDown={(event) => { if (event.key === 'Enter' && !loading) void submit(); }}
        />
        <Button size="sm" onClick={() => void submit()} disabled={!activeFirmId || loading || !!submission.pending || !!submission.error || !input.text.trim()}>
          {loading ? '…' : 'Send'}
        </Button>
      </div>
      {!activeFirmId && <p className="text-xs text-slate-600">Select a firm in Settings first.</p>}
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
      {rows.length > 0 && (
        <div className="overflow-x-auto rounded-lg border bg-white p-2 text-sm">
          {rows.map((row, index) => (
            <p key={index} className="border-b py-1 last:border-0">
              {Object.entries(row).filter(([key]) => !key.endsWith('_id')).map(([key, value]) => (
                <span key={key} className="mr-3">
                  {key.replace(/_/g, ' ')}: {key.endsWith('_paise') && typeof value === 'number'
                    ? (Number.isSafeInteger(value) ? formatExactPaise(BigInt(value)) : 'Amount too large to display safely')
                    : key.endsWith('_base') && typeof value === 'number' && !Number.isSafeInteger(value)
                      ? 'Quantity too large to display safely'
                    : typeof value === 'object' ? JSON.stringify(value) : String(value ?? '—')}
                </span>
              ))}
            </p>
          ))}
        </div>
      )}
      {clarification && (
        <ClarificationModal key={clarification.id} clarification={clarification}
          onResolved={handleResult} onDismiss={() => setClarification(null)} />
      )}
    </div>
  );
}
