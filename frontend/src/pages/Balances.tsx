/**
 * Balances page: party ledger balances (AR/AP).
 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Search, Download } from 'lucide-react';
import { runQuery, formatINR } from '../lib/api';
import { useAuth } from '../lib/auth';
import { Card, EmptyState, Spinner, SectionHeader, Badge } from '../components/ui';

interface BalanceRow {
  party_id: string;
  party_name: string;
  locality: string | null;
  balance_paise: number;
}

export function BalancesPage() {
  const { activeFirmId } = useAuth();
  const [search, setSearch] = useState('');

  const { data, isLoading, error } = useQuery({
    queryKey: ['balances', activeFirmId],
    enabled: !!activeFirmId,
    queryFn: () => runQuery(activeFirmId!, 'PARTY_BALANCE'),
    staleTime: 30_000,
  });

  const rows = (data?.rows ?? []) as unknown as BalanceRow[];
  const filtered = rows.filter((r) =>
    r.party_name.toLowerCase().includes(search.toLowerCase()) ||
    (r.locality ?? '').toLowerCase().includes(search.toLowerCase())
  );

  const exportCsv = () => {
    if (!activeFirmId) return;
    window.open(`/api/v1/firms/${activeFirmId}/export?format=csv&type=balances`, '_blank');
  };

  return (
    <div className="space-y-4 pb-24">
      <SectionHeader
        title="Party Balances"
        action={
          <button onClick={exportCsv} className="flex items-center gap-1 text-sm text-teal-600 hover:text-teal-700">
            <Download size={16} /> CSV
          </button>
        }
      />

      {/* Search */}
      <div className="relative">
        <Search size={16} className="absolute left-3 top-3 text-slate-400" />
        <input
          className="w-full rounded-lg border border-slate-300 py-2.5 pl-9 pr-3 text-sm
            focus:outline-none focus:ring-2 focus:ring-teal-500"
          placeholder="Search party name or locality…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>

      {isLoading && <div className="flex justify-center py-10"><Spinner size={32} /></div>}
      {error && <p className="text-sm text-red-600">Failed to load balances.</p>}

      {!isLoading && filtered.length === 0 && (
        <EmptyState icon="📒" title="No balances" subtitle="Transactions will appear here" />
      )}

      {filtered.map((row) => {
        const isDebt = row.balance_paise < 0;   // customer owes us
        const isDue  = row.balance_paise > 0;   // we owe supplier
        return (
          <Card key={row.party_id} className="flex items-center justify-between px-4 py-3">
            <div>
              <p className="font-medium text-slate-900">{row.party_name}</p>
              {row.locality && <p className="text-xs text-slate-500">{row.locality}</p>}
            </div>
            <div className="text-right">
              <p className={`font-semibold ${isDebt ? 'text-red-600' : isDue ? 'text-amber-600' : 'text-slate-500'}`}>
                {formatINR(Math.abs(row.balance_paise))}
              </p>
              <Badge variant={isDebt ? 'danger' : isDue ? 'warning' : 'default'}>
                {isDebt ? 'To Receive' : isDue ? 'To Pay' : 'Settled'}
              </Badge>
            </div>
          </Card>
        );
      })}
    </div>
  );
}
