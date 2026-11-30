/**
 * SessionView card: displays a draft session with lines, issues, and voice input.
 */
import { useEffect, useRef, useState } from 'react';
import { CheckCircle, Trash2 } from 'lucide-react';
import { type SessionView, type UtteranceResult, formatINR } from '../lib/api';
import { useRetryableUtterance } from '../lib/useRetryableUtterance';
import { usePersistentText } from '../lib/usePersistentText';
import { ClarificationModal } from './ClarificationModal';
import { PendingUtterance } from './PendingUtterance';
import { Badge, Button, Card, AlertBar } from './ui';

interface Props {
  session: SessionView;
  firmId: string;
  firmName: string | null;
  onUpdate: (result: UtteranceResult) => void;
}

export function SessionCard({ session, firmId, firmName, onUpdate }: Props) {
  const input = usePersistentText(firmId, `session:${session.id}`);
  const submission = useRetryableUtterance(firmId, session.id);
  const loading = submission.loading;
  const inputRef = useRef<HTMLInputElement>(null);
  const [clarification, setClarification] = useState(
    session.status === 'PAUSED' ? null : session.open_clarification ?? null,
  );

  useEffect(() => {
    setClarification(session.status === 'PAUSED' ? null : session.open_clarification ?? null);
  }, [session.open_clarification?.id, session.status]);

  const submit = async (text: string, source = 'wispr_dictation') => {
    if (!text.trim()) return;
    const result = await submission.submit(text, session.version, source);
    if (result) acceptResult(result, text);
  };

  const acceptResult = (result: UtteranceResult, submitted: string) => {
      if (!['FAILED', 'LLM_NOT_CONFIGURED', 'NOT_UNDERSTOOD'].includes(result.outcome)) {
        input.clearIfMatches(submitted);
      }
      if (result.clarification) {
        setClarification(result.clarification);
      } else {
        setClarification(null);
      }
      onUpdate(result);
  };

  const statusColor = session.status === 'DRAFT' ? 'info'
    : session.status === 'READY' ? 'success'
    : session.status === 'PAUSED' ? 'warning'
    : 'default';
  const totalPaise = session.total_paise ?? session.amount_paise;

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
      <p className="text-xs text-slate-500">Firm: {firmName ?? firmId}</p>
      <p className="text-xs text-slate-500">Order: {session.id.slice(0, 8)}</p>

      {/* Issues */}
      {session.issues.length > 0 && (
        <div className="space-y-1">
          {session.issues.map((iss, i) => (
            <AlertBar
              key={i}
              level={iss.severity === 'BLOCKING' ? 'error' : 'warning'}
              text={iss.message}
            />
          ))}
        </div>
      )}
      {session.warnings.length > 0 && (
        <div className="space-y-1">
          {session.warnings.map((warning, i) => (
            <AlertBar key={i} level="warning" text={warning.message} />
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
                    <span className="mr-1 text-xs text-slate-500">{ln.line_id}</span>
                    <span className="font-medium text-slate-900">{ln.product.label ?? '—'}</span>
                    {ln.issues.map((issue, i) => (
                      <span key={i} className="ml-1 text-xs text-amber-600">[{issue.code}]</span>
                    ))}
                  </td>
                  <td className="px-3 py-2 text-right text-slate-700">
                    {(ln.qty_display ?? [ln.quantity, ln.unit].filter(Boolean).join(' ')) || '—'}
                  </td>
                  <td className="px-3 py-2 text-right text-slate-500">
                    {ln.rate_paise == null ? '—' : `${formatINR(ln.rate_paise)}${ln.rate_unit ? ` / ${ln.rate_unit}` : ''}`}
                    {ln.rate_source && <span className="block text-xs">
                      {ln.rate_source === 'demo_reference' ? 'Demo reference price' :
                        `Last ${ln.rate_source === 'last_sale' ? 'sale' : 'purchase'} price`}
                    </span>}
                    {ln.rate_paise != null && ['DRAFT', 'READY'].includes(session.status) && (
                      <button
                        type="button"
                        className="block ml-auto text-xs text-teal-700 underline disabled:opacity-50"
                        aria-label={`Change price for ${ln.product.label ?? ln.line_id} (${ln.line_id})`}
                        disabled={loading || !!submission.pending || !!submission.error || !!input.text.trim()}
                        onClick={() => {
                          input.setText(`change rate of ${ln.line_id} to `);
                          inputRef.current?.focus();
                        }}
                      >
                        Change price
                      </button>
                    )}
                  </td>
                  <td className="px-3 py-2 text-right font-medium text-slate-900">
                    {ln.amount_paise == null ? '—' : formatINR(ln.amount_paise)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Total */}
      {totalPaise != null && (
        <div className="flex justify-end">
          <span className="text-base font-semibold text-slate-900">
            Total: {formatINR(totalPaise)}
          </span>
        </div>
      )}
      {session.payments.length > 0 && (
        <div className="text-sm text-slate-600">
          <p className="font-medium">Payment</p>
          {session.payments.map((payment, index) => (
            <p key={`${payment.mode}-${index}`}>
              {payment.mode}: {payment.amount_paise == null ? 'Amount not set' : formatINR(payment.amount_paise)}
            </p>
          ))}
        </div>
      )}

      {/* Voice + text input row */}
      <div className="flex items-center gap-2 pt-1">
        <input
          ref={inputRef}
          className="flex-1 rounded-lg border border-slate-300 px-3 py-2.5 text-sm
            focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:opacity-50"
          aria-label="Type or dictate a draft update"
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
          {loading ? '…' : 'Send'}
        </Button>
        {input.text.trim() && !loading && !submission.pending && !submission.error && (
          <Button size="sm" variant="secondary" onClick={() => input.setText('')}>
            Clear update
          </Button>
        )}
      </div>

      {input.error && <AlertBar level="error" text={input.error} />}
      {submission.pending && <PendingUtterance text={submission.pending.request.text}
        error={submission.error} loading={loading} alreadyReceived={submission.alreadyReceived}
        onRetry={() => {
          const text = submission.pending?.request.text ?? '';
          void submission.retry().then((result) => { if (result) acceptResult(result, text); });
        }}
        onClear={submission.clearAfterChecking} />}
      {!submission.pending && submission.error && <AlertBar level="error" text={submission.error} />}

      {['SALE', 'PURCHASE'].includes(session.kind) && ['DRAFT', 'READY'].includes(session.status)
        && !session.open_clarification && (
        <Button size="sm" variant="secondary"
          disabled={loading || !!submission.pending || !!submission.error}
          onClick={() => void submit('add item')}>Add another item</Button>
      )}

      {session.status === 'PAUSED' && <Button size="sm" variant="secondary"
        disabled={loading || !!submission.pending || !!submission.error}
        onClick={() => void submit('resume')}>Resume order</Button>}

      {session.status !== 'PAUSED' && !submission.pending && !clarification && session.open_clarification && (
        <Button size="sm" variant="secondary" onClick={() => setClarification(session.open_clarification ?? null)}>
          Answer pending question
        </Button>
      )}

      {/* Confirm / Cancel row for READY sessions */}
      {session.status === 'READY' && (
        <>
          {input.text.trim() && <p className="text-sm text-amber-700">
            Send or clear the unfinished draft update before confirming or cancelling.
          </p>}
          <div className="flex gap-2 pt-1">
            <Button
              className="flex-1"
              disabled={loading || !!submission.pending || !!submission.error || !!input.text.trim()}
              onClick={() => void submit('confirm', 'wispr_dictation')}
            >
              <CheckCircle size={16} /> Confirm &amp; Save
            </Button>
            <Button
              variant="danger"
              aria-label="Cancel order"
              disabled={loading || !!submission.pending || !!submission.error || !!input.text.trim()}
              onClick={() => void submit('cancel', 'wispr_dictation')}
            >
              <Trash2 size={16} />
            </Button>
          </div>
        </>
      )}

      {/* Clarification modal */}
      {session.status !== 'PAUSED' && !submission.pending && clarification && (
        <ClarificationModal
          key={clarification.id}
          clarification={clarification}
          onResolved={(res) => {
            setClarification(res.clarification ?? res.active_session?.open_clarification ?? null);
            onUpdate(res);
          }}
          onDismiss={() => setClarification(null)}
        />
      )}
    </Card>
  );
}
