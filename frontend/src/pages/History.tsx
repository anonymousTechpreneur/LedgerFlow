/**
 * Transaction history page.
 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Download } from 'lucide-react';
import { Link } from 'react-router-dom';
import { runQuery, formatINR } from '../lib/api';
import { useAuth } from '../lib/auth';
import { Card, EmptyState, Spinner, SectionHeader, Badge } from '../components/ui';

interface TxnRow {
  txn_id: string;
  txn_no: string;
  txn_date: string;
  kind: string;
  party_name: string | null;
  amount_paise: number;
  notes: string | null;
}

const KIND_BADGE: Record<string, 'info' | 'success' | 'warning' | 'danger' | 'default'> = {
  SALE: 'success',
  PURCHASE: 'info',
  SALE_RETURN: 'warning',
  PURCHASE_RETURN: 'warning',
  PAYMENT_IN: 'success',
  PAYMENT_OUT: 'danger',
};

export function HistoryPage() {
  const { activeFirmId } = useAuth();
  const [fromDate] = useState(() => {
    const d = new Date(); d.setDate(d.getDate() - 30);
    return d.toISOString().slice(0, 10);
  });
  const toDate = new Date().toISOString().slice(0, 10);

  const { data, isLoading, error } = useQuery({
    queryKey: ['history', activeFirmId, fromDate],
    enabled: !!activeFirmId,
    queryFn: () => runQuery(activeFirmId!, 'TXN_SEARCH', { from_date: fromDate, to_date: toDate }),
    staleTime: 20_000,
  });

  const rows = (data?.rows ?? []) as unknown as TxnRow[];

  const exportCsv = () => {
    if (!activeFirmId) return;
    window.open(`/api/v1/firms/${activeFirmId}/export?format=csv&type=transactions&from_date=${fromDate}&to_date=${toDate}`, '_blank');
  };

  return (
    <div className="space-y-3 pb-24">
      <SectionHeader
        title="Transaction History"
        action={
          <button onClick={exportCsv} className="flex items-center gap-1 text-sm text-teal-600 hover:text-teal-700">
            <Download size={16} /> CSV
          </button>
        }
      />
      <p className="text-xs text-slate-500">Last 30 days</p>

      {isLoading && <div className="flex justify-center py-10"><Spinner size={32} /></div>}
      {error && <p className="text-sm text-red-600">Failed to load history.</p>}
      {!isLoading && rows.length === 0 && (
        <EmptyState icon="📋" title="No transactions" subtitle="Transactions appear after committing sessions" />
      )}

      {rows.map((row) => (
        <Link key={row.txn_id} to={`/transactions/${encodeURIComponent(row.txn_id)}`}>
        <Card className="flex items-center justify-between px-4 py-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="font-mono text-xs text-slate-500">{row.txn_no}</span>
              <Badge variant={KIND_BADGE[row.kind] ?? 'default'}>{row.kind}</Badge>
            </div>
            <p className="mt-0.5 text-sm font-medium text-slate-900">{row.party_name ?? '—'}</p>
            {row.notes && <p className="text-xs text-slate-400 truncate max-w-[180px]">{row.notes}</p>}
          </div>
          <div className="text-right">
            <p className="font-semibold text-slate-900">{formatINR(row.amount_paise)}</p>
            <p className="text-xs text-slate-500">{row.txn_date}</p>
          </div>
        </Card>
        </Link>
      ))}
    </div>
  );
}
