import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { formatINR, getDashboard, listFirms } from '../lib/api';
import { useAuth } from '../lib/auth';
import { AlertBar, Card, Spinner } from './ui';

export function Dashboard() {
  const { activeFirmId, setAuth } = useAuth();
  const [day, setDay] = useState('');
  const firms = useQuery({ queryKey: ['firms'], queryFn: listFirms });
  const dashboard = useQuery({
    queryKey: ['dashboard', activeFirmId, day],
    enabled: !!activeFirmId,
    queryFn: () => getDashboard(activeFirmId!, day || undefined),
    refetchInterval: 60_000,
  });
  const data = dashboard.data;

  return (
    <section className="space-y-3" aria-label="Business overview">
      <div className="rounded-xl bg-teal-700 p-4 text-white">
        <p className="text-xs uppercase tracking-wide text-teal-100">Business overview</p>
        <label className="mt-1 block text-sm">
          <span className="sr-only">Active firm</span>
          {firms.data ? (
            <select className="w-full rounded-lg bg-white px-3 py-2 font-semibold text-slate-900"
              value={activeFirmId ?? ''} onChange={(event) => setAuth({ activeFirmId: event.target.value })}>
              {firms.data.map((firm) => <option key={firm.id} value={firm.id}>{firm.name}</option>)}
            </select>
          ) : <span className="font-semibold">{data?.firm_name ?? 'Loading firm…'}</span>}
        </label>
        {firms.error && <p className="mt-2 text-sm">Could not load firms for switching.</p>}
      </div>
      {dashboard.isLoading && <div className="flex justify-center p-4"><Spinner /></div>}
      {dashboard.error && <AlertBar level="error" text="Failed to load the business overview." />}
      {data && (
        <>
          <label className="flex items-center justify-between gap-3 text-sm text-slate-600">
            Activity date
            <input type="date" min="1900-01-01" max="9998-12-31"
              className="rounded-lg border border-slate-300 px-3 py-2"
              value={day || data.date} onChange={(event) => setDay(event.target.value)} />
          </label>
          <div className="grid grid-cols-2 gap-3">
            {([
              ['Sales', data.sales_paise],
              ['Purchases', data.purchases_paise],
              ['Payments received', data.received_paise],
              ['Payments made', data.paid_paise],
            ] as const).map(([label, amount]) => (
              <Card key={label} className="p-3">
                <p className="text-xs text-slate-500">{label}</p>
                <p className="mt-1 text-lg font-semibold text-slate-900">{formatINR(amount)}</p>
              </Card>
            ))}
          </div>
          <p className="text-xs text-slate-500">Activity is net of reversals recorded on this date.</p>
          <div className="grid grid-cols-2 gap-3">
            <Link to="/balances"><Card className="h-full p-3">
              <p className="text-xs text-slate-500">Currently to receive</p>
              <p className="mt-1 font-semibold text-teal-700">{formatINR(data.receivable_paise)}</p>
            </Card></Link>
            <Link to="/balances"><Card className="h-full p-3">
              <p className="text-xs text-slate-500">Currently to pay</p>
              <p className="mt-1 font-semibold text-amber-700">{formatINR(data.payable_paise)}</p>
            </Card></Link>
          </div>
          <p className="text-xs text-slate-500">Current balances include archived parties.</p>
          <Link to="/inventory" className="block"><Card className="p-3">
            <p className="font-medium">Inventory · {data.product_count} products</p>
            <p className="text-sm text-slate-600">{data.low_stock_count} at or below reorder level</p>
          </Card></Link>
          <div className="flex items-center justify-between">
            <h2 className="font-semibold text-slate-900">Recent transactions</h2>
            <Link to="/history" className="text-sm text-teal-700">View all</Link>
          </div>
          <Link to="/reports" className="block text-sm font-medium text-teal-700">View sales and purchase reports →</Link>
          {data.recent_transactions.length === 0 ? (
            <p className="text-sm text-slate-500">No transactions recorded for this firm.</p>
          ) : data.recent_transactions.map((txn) => (
            <Link key={txn.id} to={`/transactions/${encodeURIComponent(txn.id)}`} className="block">
              <Card className="flex justify-between gap-3 p-3 text-sm">
                <div><p className="font-medium">{txn.party_name ?? 'No party'}</p>
                  <p className="text-xs text-slate-500">{txn.txn_no} · {txn.kind} · {txn.status}</p></div>
                <p className="font-semibold">{formatINR(txn.total_paise)}</p>
              </Card>
            </Link>
          ))}
        </>
      )}
    </section>
  );
}
