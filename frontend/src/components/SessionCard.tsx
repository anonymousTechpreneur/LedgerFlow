/**
 * SessionView card: displays a draft session with lines, issues, and voice input.
 */
import { useState } from 'react';
import { CheckCircle, AlertTriangle, Trash2 } from 'lucide-react';
import { type SessionView, type UtteranceResult, submitUtterance, newRequestId, formatINR } from '../lib/api';
import { VoiceButton } from './VoiceButton';
import { ClarificationModal } from './ClarificationModal';
import { Badge, Button, Card, AlertBar } from './ui';

interface Props {
  session: SessionView;
  firmId: string;
  onUpdate: (result: UtteranceResult) => void;
}

export function SessionCard({ session, firmId, onUpdate }: Props) {
  const [inputText, setInputText] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [clarification, setClarification] = useState(session.clarification ?? null);

  const submit = async (text: string, source = 'wispr_dictation', conf?: number) => {
    if (!text.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const result = await submitUtterance(firmId, {
        text: text.trim(),
        speech_source: source,
        stt_confidence: conf,
        active_session_id: session.id,
        active_session_version: session.version,
        client_request_id: newRequestId(),
      });
      setInputText('');
      if (result.clarification) {
        setClarification(result.clarification);
      } else {
        setClarification(null);
      }
      onUpdate(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed');
    } finally {
      setLoading(false);
    }
  };

  const statusColor = session.status === 'ACTIVE' ? 'info'
    : session.status === 'READY' ? 'success'
    : session.status === 'PAUSED' ? 'warning'
    : 'default';

  return (
    <Card className="p-4 space-y-3">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-slate-900">{session.party.label ?? 'No party'}</span>
          <Badge variant={statusColor as 'info' | 'success' | 'warning' | 'default'}>{session.status}</Badge>
          <Badge variant="default">{session.kind}</Badge>
        </div>
        <span className="text-sm text-slate-500">{session.lines.length} line(s)</span>
      </div>

      {/* Issues */}
      {session.issues.length > 0 && (
        <div className="space-y-1">
          {session.issues.map((iss, i) => (
            <AlertBar
              key={i}
              level={iss.severity === 'ERROR' ? 'error' : 'warning'}
              text={iss.message}
            />
          ))}
        </div>
      )}

      {/* Lines table */}
      {session.lines.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-slate-100">
          <table className="w-full text-sm">
            <thead>
              <tr className="bg-slate-50 text-left text-slate-500">
                <th className="px-3 py-2 font-medium">Product</th>
                <th className="px-3 py-2 font-medium text-right">Qty</th>
                <th className="px-3 py-2 font-medium text-right">Rate</th>
                <th className="px-3 py-2 font-medium text-right">Amount</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {session.lines.map((ln) => (
                <tr key={ln.line_id} className={ln.issues.length > 0 ? 'bg-amber-50' : ''}>
                  <td className="px-3 py-2">
                    <span className="font-medium text-slate-900">{ln.product.label ?? '—'}</span>
                    {ln.issues.map((code, i) => (
                      <span key={i} className="ml-1 text-xs text-amber-600">[{code}]</span>
                    ))}
                  </td>
                  <td className="px-3 py-2 text-right text-slate-700">{ln.quantity_display}</td>
                  <td className="px-3 py-2 text-right text-slate-500">{ln.rate_display ?? '—'}</td>
                  <td className="px-3 py-2 text-right font-medium text-slate-900">{ln.amount_display}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Total */}
      {session.amount_paise != null && (
        <div className="flex justify-end">
          <span className="text-base font-semibold text-slate-900">
            Total: {formatINR(session.amount_paise)}
          </span>
        </div>
      )}

      {/* Voice + text input row */}
      <div className="flex items-center gap-2 pt-1">
        <VoiceButton
          firmId={firmId}
          disabled={loading}
          onTranscript={(txt, conf) => void submit(txt, 'google_stt', conf)}
          onError={(msg) => setError(msg)}
        />
        <input
          className="flex-1 rounded-lg border border-slate-300 px-3 py-2.5 text-sm
            focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:opacity-50"
          placeholder="Type or speak… e.g. '2 kg aata, 500g dhaniya'"
          value={inputText}
          disabled={loading}
          onChange={(e) => setInputText(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') void submit(inputText); }}
        />
        <Button
          size="sm"
          disabled={loading || !inputText.trim()}
          onClick={() => void submit(inputText)}
        >
          {loading ? '…' : 'Send'}
        </Button>
      </div>

      {error && <AlertBar level="error" text={error} />}

      {/* Confirm / Cancel row for READY sessions */}
      {session.status === 'READY' && (
        <div className="flex gap-2 pt-1">
          <Button
            className="flex-1"
            disabled={loading}
            onClick={() => void submit('confirm', 'wispr_dictation')}
          >
            <CheckCircle size={16} /> Confirm &amp; Save
          </Button>
          <Button
            variant="danger"
            disabled={loading}
            onClick={() => void submit('cancel', 'wispr_dictation')}
          >
            <Trash2 size={16} />
          </Button>
        </div>
      )}

      {/* Clarification modal */}
      {clarification && (
        <ClarificationModal
          clarification={clarification}
          onResolved={(res) => {
            setClarification(null);
            onUpdate(res);
          }}
          onDismiss={() => setClarification(null)}
        />
      )}
    </Card>
  );
}
