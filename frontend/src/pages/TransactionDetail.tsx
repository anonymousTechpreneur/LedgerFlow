import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { formatINR, getTransaction, reverseTransaction } from '../lib/api';
import { useAuth } from '../lib/auth';
import { AlertBar, Button, Card, EmptyState, SectionHeader, Spinner } from '../components/ui';

export function TransactionDetailPage() {
  const { transactionId } = useParams();
  const { activeFirmId } = useAuth();
  const qc = useQueryClient();
  const [reversing, setReversing] = useState(false);
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setReversing(false);
    setReason('');
    setError(null);
  }, [transactionId, activeFirmId]);
  const query = useQuery({
    queryKey: ['transaction', transactionId],
    enabled: !!transactionId,
    queryFn: () => getTransaction(transactionId!),
  });
  if (!transactionId || !activeFirmId) return <EmptyState icon="📋" title="Select a firm and transaction" />;
  if (query.isLoading) return <Spinner />;
  if (query.error || !query.data) return <AlertBar level="error" text="Failed to load this transaction." />;
  const txn = query.data;
  if (txn.firm_id !== activeFirmId) {
    return <AlertBar level="warning" text="This transaction belongs to a different firm. Switch firms to view it." />;
  }
  const kindLabel = txn.kind === 'SALE' ? 'Sale' : txn.kind === 'PURCHASE' ? 'Purchase' : txn.kind;
  const itemHeading = txn.kind === 'SALE' ? 'Items sold' : txn.kind === 'PURCHASE' ? 'Items purchased' : 'Items';
  const confirmReversal = async () => {
    if (!reason.trim() || saving) return;
    setSaving(true);
    setError(null);
    try {
      await reverseTransaction(txn.id, reason.trim());
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['transaction', txn.id] }),
        qc.invalidateQueries({ queryKey: ['history'] }),
        qc.invalidateQueries({ queryKey: ['balances'] }),
        qc.invalidateQueries({ queryKey: ['party-statement'] }),
        qc.invalidateQueries({ queryKey: ['inventory'] }),
        qc.invalidateQueries({ queryKey: ['product-detail'] }),
        qc.invalidateQueries({ queryKey: ['dashboard'] }),
      ]);
      setReversing(false);
      setReason('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to reverse the transaction.');
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="space-y-4 pb-24">
      <Link to="/history" className="text-sm text-teal-700">← Transaction history</Link>
      <SectionHeader title={txn.txn_no} />
      <Card className="space-y-1 p-4">
        <p className="font-semibold">{kindLabel} · {txn.status}</p>
        <p className="text-sm text-slate-600">
          {txn.party_id && txn.party_name ? (
            <>
              {txn.kind === 'SALE' && 'Sold to '}
              {txn.kind === 'PURCHASE' && 'Purchased from '}
              <Link to={`/balances/${encodeURIComponent(txn.party_id)}`} className="text-teal-700">{txn.party_name}</Link>
            </>
          ) : txn.party_name ?? 'No party'}
          {' · '}{txn.confirmed_at.slice(0, 10)}
        </p>
        <p className="text-xl font-semibold">{formatINR(txn.total_paise)}</p>
        {txn.note && <p className="text-sm text-slate-600">{txn.note}</p>}
        {txn.reverses_txn_id && <Link className="block text-sm text-teal-700" to={`/transactions/${txn.reverses_txn_id}`}>Original transaction</Link>}
        {txn.reversed_by_txn_id && <Link className="block text-sm text-teal-700" to={`/transactions/${txn.reversed_by_txn_id}`}>Reversal transaction</Link>}
      </Card>
      <h2 className="font-semibold">{itemHeading}</h2>
      {txn.lines.length === 0 && <p className="text-sm text-slate-500">No product line items recorded.</p>}
      {txn.lines.map((line) => (
        <Card key={line.line_no} className="flex justify-between gap-3 p-4">
          <div className="space-y-1">
            <p className="text-xs text-slate-500">Line {line.line_no}</p>
            <p className="font-medium">
              {line.product_id ? (
                <Link to={`/inventory/${encodeURIComponent(line.product_id)}`} className="text-teal-700">{line.product_name}</Link>
              ) : line.product_name}
            </p>
            <p className="text-sm text-slate-600">Quantity: {line.entered_qty} {line.entered_unit}</p>
            {line.qty_display && <p className="text-xs text-slate-500">Stock quantity: {line.qty_display}</p>}
            <p className="text-sm text-slate-500">Rate: {formatINR(line.rate_paise)} / {line.rate_unit}</p>
          </div>
          <p className="font-medium" aria-label={`Line ${line.line_no} amount`}>{formatINR(line.amount_paise)}</p>
        </Card>
      ))}
      {txn.payments.length > 0 && (
        <Card className="space-y-1 p-4">
          <p className="font-medium">Recorded payments</p>
          {txn.payments.map((payment, index) => (
            <p key={index} className="flex justify-between gap-3 text-sm">
              <span>{payment.mode.replaceAll('_', ' ')}</span>
              <span>{payment.amount_paise == null ? 'Amount not recorded' : formatINR(payment.amount_paise)}</span>
            </p>
          ))}
        </Card>
      )}
      {txn.status === 'POSTED' && txn.kind !== 'REVERSAL' && (
        <Card className="space-y-3 p-4">
          {!reversing ? (
            <Button variant="secondary" onClick={() => { setError(null); setReversing(true); }}>
              Reverse transaction
            </Button>
          ) : (
            <>
              <p className="text-sm text-slate-600">
                This records an auditable reversal of the ledger and stock movements. The original remains in history.
              </p>
              <label className="block text-sm">Reason for reversal
                <input className="mt-1 w-full rounded-lg border px-3 py-2" value={reason} maxLength={200}
                  onChange={(event) => setReason(event.target.value)} />
              </label>
              {error && <AlertBar level="error" text={error} />}
              <div className="flex gap-2">
                <Button variant="danger" disabled={!reason.trim() || saving} onClick={() => void confirmReversal()}>
                  {saving ? 'Reversing…' : 'Confirm reversal'}
                </Button>
                <Button variant="secondary" disabled={saving} onClick={() => setReversing(false)}>Cancel</Button>
              </div>
            </>
          )}
        </Card>
      )}
    </div>
  );
}
