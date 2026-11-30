import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { formatExactPaise, getDashboard, runQuery } from '../lib/api';
import { useAuth } from '../lib/auth';
import { AlertBar, Card, EmptyState, SectionHeader, Spinner } from '../components/ui';

type SummaryRow = {
  date: string;
  total_amount_paise: number;
  txn_count: number;
  reversal_count: number;
};

function isSummaryRow(row: Record<string, unknown>): row is Record<string, unknown> & SummaryRow {
  return typeof row.date === 'string'
    && typeof row.total_amount_paise === 'number' && Number.isSafeInteger(row.total_amount_paise)
    && typeof row.txn_count === 'number' && Number.isSafeInteger(row.txn_count)
    && typeof row.reversal_count === 'number' && Number.isSafeInteger(row.reversal_count);
}

export function ReportsPage() {
  const { activeFirmId } = useAuth();
  const [kind, setKind] = useState<'SALES_SUMMARY' | 'PURCHASE_SUMMARY'>('SALES_SUMMARY');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const today = useQuery({
    queryKey: ['dashboard', activeFirmId, ''],
    enabled: !!activeFirmId,
    queryFn: () => getDashboard(activeFirmId!),
  });
  const fromDate = from || (today.data ? `${today.data.date.slice(0, 7)}-01` : '');
  const toDate = to || today.data?.date || '';
  const validRange = !!fromDate && !!toDate && fromDate <= toDate;
  const report = useQuery({
    queryKey: ['report', activeFirmId, kind, fromDate, toDate],
    enabled: !!activeFirmId && validRange,
    queryFn: () => runQuery(activeFirmId!, kind, { from_date: fromDate, to_date: toDate }),
  });
  const rows = report.data?.rows;
  const validRows = rows?.every(isSummaryRow) ?? true;
  let total = 0n;
  if (rows && validRows) {
    for (const row of rows) {
      if (!isSummaryRow(row)) continue;
      total += BigInt(row.total_amount_paise);
    }
  }

  if (!activeFirmId) return <EmptyState icon="📊" title="Select a firm first" />;
  return <div className="space-y-4 pb-24">
    <SectionHeader title="Reports" />
    <p className="text-sm text-slate-600">Sales and purchases for {today.data?.firm_name ?? 'the selected firm'}.</p>
    <div className="flex gap-2">
      {([['SALES_SUMMARY', 'Sales'], ['PURCHASE_SUMMARY', 'Purchases']] as const).map(([value, label]) => (
        <button key={value} type="button" aria-pressed={kind === value} onClick={() => setKind(value)}
          className={`rounded-lg px-4 py-2 text-sm ${kind === value ? 'bg-teal-700 text-white' : 'bg-slate-100 text-slate-700'}`}>
          {label}
        </button>
      ))}
    </div>
    {today.isLoading && <Spinner />}
    {today.error && <AlertBar level="error" text="Could not load the firm's current date." />}
    {today.data && <>
      <div className="grid grid-cols-2 gap-3">
        <label className="text-sm text-slate-600">From
          <input type="date" className="mt-1 w-full rounded-lg border p-2" value={fromDate}
            onChange={(event) => setFrom(event.target.value)} />
        </label>
        <label className="text-sm text-slate-600">To
          <input type="date" className="mt-1 w-full rounded-lg border p-2" value={toDate}
            onChange={(event) => setTo(event.target.value)} />
        </label>
      </div>
      {!validRange && <AlertBar level="error" text="Choose a valid date range." />}
      {validRange && report.isLoading && <Spinner />}
      {report.error && <AlertBar level="error" text="Could not load this report." />}
      {report.data && !report.error && validRange && <>
        {!validRows && <AlertBar level="error" text="This report contains amounts that cannot be displayed safely." />}
        {report.data.truncated && <AlertBar level="warning" text="Only part of this date range is shown. Narrow the dates to see a complete total." />}
        {validRows && !report.data.truncated && <Card className="p-4">
          <p className="text-sm text-slate-500">Net {kind === 'SALES_SUMMARY' ? 'sales' : 'purchases'} for the selected dates</p>
          <p className="text-xl font-semibold">{formatExactPaise(total)}</p>
        </Card>}
        {validRows && rows?.length === 0 && <p className="text-sm text-slate-500">No activity for these dates.</p>}
        {validRows && rows?.filter(isSummaryRow).map((row) => <Card key={row.date} className="flex justify-between gap-3 p-3 text-sm">
          <div><p className="font-medium">{row.date}</p>
            <p className="text-xs text-slate-500">{row.txn_count} transactions · {row.reversal_count} reversals</p></div>
          <p className="font-semibold">{formatExactPaise(BigInt(row.total_amount_paise))}</p>
        </Card>)}
        <p className="text-xs text-slate-500">Reversals are counted on their posting date; daily totals can be negative.</p>
      </>}
    </>}
  </div>;
}
