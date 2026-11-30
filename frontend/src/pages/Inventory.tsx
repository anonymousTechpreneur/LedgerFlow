/**
 * Inventory page: current stock levels.
 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Search, AlertTriangle } from 'lucide-react';
import { Link } from 'react-router-dom';
import { formatINR, runQuery } from '../lib/api';
import { useAuth } from '../lib/auth';
import { Card, EmptyState, Spinner, SectionHeader, Badge } from '../components/ui';

interface StockRow {
  product_id: string;
  product_name: string;
  unit: string;
  quantity_base: number;
  category?: string | null;
  threshold_base?: number | null;
  last_purchase_rate_paise?: number | null;
  last_purchase_rate_unit?: string | null;
  last_sale_rate_paise?: number | null;
  last_sale_rate_unit?: string | null;
  reference_purchase_paise?: number | null;
  reference_sale_paise?: number | null;
  reference_price_unit?: string | null;
  reference_price_source?: string | null;
}

function formatQty(base: number, unit: string): string {
  if (unit === 'g') return base >= 1000 ? `${(base / 1000).toFixed(2)} kg` : `${base} g`;
  if (unit === 'ml') return base >= 1000 ? `${(base / 1000).toFixed(2)} L` : `${base} ml`;
  return `${base} ${unit}`;
}

export function InventoryPage() {
  const { activeFirmId } = useAuth();
  const [search, setSearch] = useState('');
  const [showLow, setShowLow] = useState(false);

  const template = showLow ? 'LOW_STOCK' : 'STOCK_LEVEL';
  const { data, isLoading, error } = useQuery({
    queryKey: ['inventory', activeFirmId, template],
    enabled: !!activeFirmId,
    queryFn: () => runQuery(activeFirmId!, template),
    staleTime: 30_000,
  });

  const rows = (data?.rows ?? []) as unknown as StockRow[];
  const filtered = rows.filter((r) =>
    r.product_name.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="space-y-4 pb-24">
      <SectionHeader
        title="Inventory"
        action={
          <button
            onClick={() => setShowLow((v) => !v)}
            className={`flex items-center gap-1 text-sm ${showLow ? 'text-red-600 font-semibold' : 'text-slate-500 hover:text-slate-800'}`}
          >
            <AlertTriangle size={16} /> {showLow ? 'Low stock only' : 'Show low'}
          </button>
        }
      />

      <div className="relative">
        <Search size={16} className="absolute left-3 top-3 text-slate-400" />
        <input
          className="w-full rounded-lg border border-slate-300 py-2.5 pl-9 pr-3 text-sm
            focus:outline-none focus:ring-2 focus:ring-teal-500"
          placeholder="Search product…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>

      {isLoading && <div className="flex justify-center py-10"><Spinner size={32} /></div>}
      {error && <p className="text-sm text-red-600">Failed to load inventory.</p>}
      {!isLoading && !error && filtered.length === 0 && (
        <EmptyState icon="📦" title="No stock data" subtitle="Add transactions to see stock levels" />
      )}

      {filtered.map((row) => {
        const isNeg = row.quantity_base < 0;
        const buy = row.last_purchase_rate_paise ?? row.reference_purchase_paise;
        const sell = row.last_sale_rate_paise ?? row.reference_sale_paise;
        const demoBuy = row.last_purchase_rate_paise == null && row.reference_price_source === 'DEMO';
        const demoSell = row.last_sale_rate_paise == null && row.reference_price_source === 'DEMO';
        return (
          <Link key={row.product_id} to={`/inventory/${encodeURIComponent(row.product_id)}`} className="block">
          <Card className="flex items-center justify-between px-4 py-3">
            <div className="min-w-0">
              <p className="font-medium text-slate-900">{row.product_name}</p>
              <p className="text-xs text-slate-500">
                {row.category || 'Uncategorized'}
                {row.threshold_base ? ` · Reorder at ${formatQty(row.threshold_base, row.unit)}` : ''}
              </p>
              <p className="text-xs text-slate-500">
                Buy {buy != null ? `${formatINR(buy)}/${demoBuy ? row.reference_price_unit : row.last_purchase_rate_unit}${demoBuy ? ' (demo)' : ''}` : '—'}
                {' · '}Sell {sell != null ? `${formatINR(sell)}/${demoSell ? row.reference_price_unit : row.last_sale_rate_unit}${demoSell ? ' (demo)' : ''}` : '—'}
              </p>
            </div>
            <div className="text-right">
              <p className={`font-semibold ${isNeg ? 'text-red-600' : 'text-slate-900'}`}>
                {formatQty(row.quantity_base, row.unit)}
              </p>
              {isNeg && <Badge variant="danger">Negative</Badge>}
            </div>
          </Card>
          </Link>
        );
      })}
    </div>
  );
}
