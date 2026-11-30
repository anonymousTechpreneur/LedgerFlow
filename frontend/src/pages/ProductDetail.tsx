import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { formatINR, getProductDetail } from '../lib/api';
import { useAuth } from '../lib/auth';
import { AlertBar, Card, EmptyState, SectionHeader, Spinner } from '../components/ui';
import { StockAdjustmentForm } from '../components/StockAdjustmentForm';

export function ProductDetailPage() {
  const { productId } = useParams();
  const { activeFirmId } = useAuth();
  const query = useQuery({
    queryKey: ['product-detail', activeFirmId, productId],
    enabled: !!activeFirmId && !!productId,
    queryFn: () => getProductDetail(activeFirmId!, productId!),
  });
  if (!activeFirmId || !productId) return <EmptyState icon="📦" title="Select a firm and product" />;
  if (query.isLoading) return <Spinner />;
  if (query.error || !query.data) return <AlertBar level="error" text="Failed to load this product." />;
  const product = query.data;
  return (
    <div className="space-y-4 pb-24">
      <Link to="/inventory" className="text-sm text-teal-700">← Inventory</Link>
      <SectionHeader title={product.name} />
      <Card className="space-y-1 p-4">
        <p className="text-sm text-slate-500">{product.category || 'Uncategorized'} · {product.is_loose ? 'Loose' : 'Packaged'}{!product.is_active && ' · Archived'}</p>
        <p className="text-sm text-slate-500">Current stock</p>
        <p className="text-xl font-semibold">{product.qty_display}</p>
        <p className="text-sm text-slate-500">Reorder level: {product.reorder_level_display}</p>
      </Card>
      {product.reference_price_source === 'DEMO' && (
        <Card className="space-y-1 p-4 text-sm">
          <p className="font-medium">Demo reference prices</p>
          <p>Buy: {product.reference_purchase_paise == null ? '—' :
            `${formatINR(product.reference_purchase_paise)} / ${product.reference_price_unit}`}</p>
          <p>Sell: {product.reference_sale_paise == null ? '—' :
            `${formatINR(product.reference_sale_paise)} / ${product.reference_price_unit}`}</p>
          <p className="text-xs text-slate-500">
            Illustrative prices shared across firms; not recorded transactions or market prices.
          </p>
        </Card>
      )}
      {product.is_active && <StockAdjustmentForm key={`${activeFirmId}:${product.id}`} firmId={activeFirmId} product={product} />}
      <h2 className="font-semibold">Stock movements</h2>
      {product.movements.length === 0 && <p className="text-sm text-slate-500">No stock movements for this firm.</p>}
      {product.movements.map((movement) => {
        const content = <Card className="flex justify-between gap-3 p-3 text-sm">
          <div><p className="font-medium">{movement.reason}</p>
            <p className="text-xs text-slate-500">{movement.txn_no ?? 'Stock entry'} · {new Date(movement.created_at).toLocaleDateString('en-IN')}</p></div>
          <p className="font-medium">{movement.qty_base_signed > 0 ? '+' : ''}{movement.qty_display}</p>
        </Card>;
        return movement.transaction_id ? (
          <Link key={movement.id} to={`/transactions/${encodeURIComponent(movement.transaction_id)}`} className="block">{content}</Link>
        ) : <div key={movement.id}>{content}</div>;
      })}
      {product.movements_truncated && <p className="text-xs text-slate-500">Showing the latest 100 movements.</p>}
      <h2 className="font-semibold">Recorded prices</h2>
      {product.prices.length === 0 && <p className="text-sm text-slate-500">No recorded sale or purchase prices for this firm.</p>}
      {product.prices.map((price, index) => (
        <Link key={`${price.transaction_id}-${index}`} to={`/transactions/${encodeURIComponent(price.transaction_id)}`} className="block">
          <Card className="flex justify-between gap-3 p-3 text-sm">
            <div><p className="font-medium">{price.kind} · {price.party_name ?? 'No party'}</p>
              <p className="text-xs text-slate-500">{price.txn_no} · {price.status} · {price.entered_qty} {price.entered_unit}</p></div>
            <p className="font-medium">{formatINR(price.rate_paise)} / {price.rate_unit}</p>
          </Card>
        </Link>
      ))}
      {product.prices_truncated && <p className="text-xs text-slate-500">Showing the latest 100 transaction lines.</p>}
      <p className="text-xs text-slate-500">Recorded prices are historical, not a current price or margin estimate.</p>
    </div>
  );
}
