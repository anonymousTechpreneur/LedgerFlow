/**
 * Clarification modal – shown when pipeline returns NEEDS_CLARIFICATION.
 * Renders option buttons or a free-text input depending on clarification kind.
 */
import { useState } from 'react';
import { X } from 'lucide-react';
import { type ClarificationView, answerClarification, type UtteranceResult } from '../lib/api';
import { Button, Spinner } from './ui';

interface Props {
  clarification: ClarificationView;
  onResolved: (result: UtteranceResult) => void;
  onDismiss: () => void;
}

export function ClarificationModal({ clarification, onResolved, onDismiss }: Props) {
  const [loading, setLoading] = useState(false);
  const [valueText, setValueText] = useState('');
  const [error, setError] = useState<string | null>(null);

  const isTextInput = clarification.options.length === 0;

  const handleOption = async (key: string) => {
    setLoading(true);
    setError(null);
    try {
      const res = await answerClarification(clarification.id, { option_key: key });
      onResolved(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error answering clarification');
    } finally {
      setLoading(false);
    }
  };

  const handleTextSubmit = async () => {
    if (!valueText.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await answerClarification(clarification.id, { value_text: valueText.trim() });
      onResolved(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error answering clarification');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-4 sm:items-center">
      <div className="w-full max-w-sm rounded-2xl bg-white p-6 shadow-2xl">
        <div className="mb-4 flex items-start justify-between gap-2">
          <p className="text-base font-medium text-slate-900">{clarification.question}</p>
          <button onClick={onDismiss} className="text-slate-400 hover:text-slate-600">
            <X size={20} />
          </button>
        </div>

        {error && <p className="mb-3 text-sm text-red-600">{error}</p>}

        {isTextInput ? (
          <div className="flex gap-2">
            <input
              autoFocus
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
              placeholder="Type your answer…"
              value={valueText}
              onChange={(e) => setValueText(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') void handleTextSubmit(); }}
            />
            <Button onClick={() => void handleTextSubmit()} disabled={loading || !valueText.trim()}>
              {loading ? <Spinner size={16} /> : 'OK'}
            </Button>
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            {clarification.options.map((opt) => (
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
        )}
      </div>
    </div>
  );
}
