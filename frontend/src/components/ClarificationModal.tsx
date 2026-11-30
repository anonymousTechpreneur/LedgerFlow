/**
 * Clarification modal – shown when pipeline returns NEEDS_CLARIFICATION.
 * Supports both selectable options and dictated or typed answers.
 */
import { useState } from 'react';
import { Plus, X } from 'lucide-react';
import { type ClarificationView, answerClarification, type UtteranceResult } from '../lib/api';
import { useAuth } from '../lib/auth';
import { usePersistentText } from '../lib/usePersistentText';
import { Button, Spinner } from './ui';

interface Props {
  clarification: ClarificationView;
  onResolved: (result: UtteranceResult) => void;
  onDismiss: () => void;
}

export function ClarificationModal({ clarification, onResolved, onDismiss }: Props) {
  const { activeFirmId } = useAuth();
  const input = usePersistentText(activeFirmId, `clarification:${clarification.id}`);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [visibleOptions, setVisibleOptions] = useState(5);
  const choices = clarification.options.filter((option) => option.key !== 'new');
  const createOption = clarification.options.find((option) => option.key === 'new');

  const handleOption = async (key: string) => {
    setLoading(true);
    setError(null);
    try {
      const res = await answerClarification(clarification.id, { option_key: key });
      if (['FAILED', 'NOT_UNDERSTOOD', 'LLM_NOT_CONFIGURED'].includes(res.outcome)) {
        setError(res.messages[0]?.text ?? 'Unable to answer this question.');
        return;
      }
      input.clearIfMatches(input.text);
      onResolved(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error answering clarification');
    } finally {
      setLoading(false);
    }
  };

  const handleTextSubmit = async (text: string) => {
    if (!text.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await answerClarification(clarification.id, { value_text: text.trim() });
      if (['FAILED', 'NOT_UNDERSTOOD', 'LLM_NOT_CONFIGURED'].includes(res.outcome)) {
        setError(res.messages[0]?.text ?? 'Unable to answer this question.');
        return;
      }
      input.clearIfMatches(text);
      onResolved(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error answering clarification');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-4 sm:items-center">
      <div className="max-h-[calc(100dvh-2rem)] w-full max-w-sm overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
        <div className="mb-4 flex items-start justify-between gap-2">
          <p className="text-base font-medium text-slate-900">{clarification.question}</p>
          <button onClick={onDismiss} className="text-slate-400 hover:text-slate-600">
            <X size={20} />
          </button>
        </div>

        {error && <p className="mb-3 text-sm text-red-600">{error}</p>}
        {input.error && <p className="mb-3 text-sm text-red-600">{input.error}</p>}

        {createOption && (
          <Button
            className="mb-3 w-full justify-start text-left"
            disabled={loading}
            onClick={() => void handleOption(createOption.key)}
          >
            {loading ? <Spinner size={16} /> : <><Plus size={16} /> {createOption.label}</>}
          </Button>
        )}
        {choices.length > 0 && (
          <div className="mb-3">
            <div className="flex max-h-[35dvh] flex-col gap-2 overflow-y-auto">
            {choices.slice(0, visibleOptions).map((opt) => (
              <Button
                key={opt.key}
                variant="secondary"
                className="justify-start text-left"
                disabled={loading}
                onClick={() => void handleOption(opt.key)}
              >
                {loading ? <Spinner size={16} /> : opt.label}
              </Button>
            ))}
            </div>
            {visibleOptions < choices.length && (
              <button
                type="button"
                className="w-full py-2 text-sm font-medium text-teal-700"
                onClick={() => setVisibleOptions((count) => count + 5)}
                disabled={loading}
              >
                Load more ({choices.length - visibleOptions} remaining)
              </button>
            )}
          </div>
        )}
        <label className="mb-2 block text-sm text-slate-600" htmlFor={`answer-${clarification.id}`}>
          Type or dictate with Wispr Flow, then review and send.
        </label>
        <div className="flex gap-2">
          <input
            id={`answer-${clarification.id}`}
            autoFocus
            className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
            placeholder="Type or dictate your answer"
            value={input.text}
            disabled={loading}
            onChange={(e) => input.setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !loading) void handleTextSubmit(input.text); }}
          />
          <Button onClick={() => void handleTextSubmit(input.text)} disabled={loading || !input.text.trim()}>
            {loading ? <Spinner size={16} /> : 'Send'}
          </Button>
        </div>
      </div>
    </div>
  );
}
