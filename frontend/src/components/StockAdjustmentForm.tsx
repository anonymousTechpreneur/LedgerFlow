import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { adjustStock, AdjustmentError, newRequestId, type ProductDetail, type StockAdjustment } from '../lib/api';

type Stage = 'editing' | 'review' | 'negative' | 'uncertain';
type Draft = StockAdjustment & { stage: Stage; direction_text: string };

function isDraft(value: unknown, productId: string): value is Draft {
  if (!value || typeof value !== 'object') return false;
  const d = value as Record<string, unknown>;
  return d.product_id === productId && typeof d.client_request_id === 'string'
    && typeof d.quantity === 'string' && typeof d.unit === 'string' && typeof d.reason === 'string'
    && (d.direction === 'IN' || d.direction === 'OUT')
    && typeof d.direction_text === 'string'
    && typeof d.acknowledge_negative === 'boolean'
    && ['editing', 'review', 'negative', 'uncertain'].includes(String(d.stage));
}

export function StockAdjustmentForm({ firmId, product }: { firmId: string; product: ProductDetail }) {
  const key = `ledgerflow:stock-adjustment:${firmId}:${product.id}`;
  const queryClient = useQueryClient();
  const [initial] = useState(() => {
    try {
      const saved = localStorage.getItem(key);
      if (saved) {
        const parsed: unknown = JSON.parse(saved);
        if (!isDraft(parsed, product.id)) throw new Error('Unrecognised saved draft.');
        return { draft: parsed, error: '' };
      }
      return {
        draft: {
          product_id: product.id, quantity: '', unit: product.display_unit, direction: 'IN' as const,
          reason: '', client_request_id: newRequestId(), acknowledge_negative: false,
          stage: 'editing' as const, direction_text: 'Increase',
        },
        error: '',
      };
    } catch (error) {
      return { draft: null, error: `Cannot safely load the local adjustment draft: ${String(error)}` };
    }
  });
  const [draft, setDraft] = useState<Draft | null>(initial.draft);
  const [error, setError] = useState(initial.error);
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<{ id: string; txn_no: string } | null>(null);

  function save(next: Draft): boolean {
    try {
      localStorage.setItem(key, JSON.stringify(next));
      setDraft(next);
      setError('');
      return true;
    } catch {
      setError('Cannot save this draft locally. Free browser storage before continuing.');
      return false;
    }
  }

  async function submit(acknowledge: boolean) {
    if (!draft || pending) return;
    const request = { ...draft, acknowledge_negative: acknowledge, stage: 'uncertain' as const };
    if (!save(request)) return;
    setPending(true);
    try {
      const { stage: _stage, direction_text: _directionText, ...body } = request;
      const transaction = await adjustStock(firmId, body);
      setResult(transaction);
      await queryClient.invalidateQueries({ queryKey: ['product-detail', firmId, product.id] });
      await queryClient.invalidateQueries({ queryKey: ['inventory', firmId] });
      await queryClient.invalidateQueries({ queryKey: ['dashboard', firmId] });
      await queryClient.invalidateQueries({ queryKey: ['history', firmId] });
      try {
        localStorage.removeItem(key);
        setDraft(null);
      } catch {
        setError('Adjustment saved, but its local retry record could not be cleared.');
      }
    } catch (failure) {
      if (failure instanceof AdjustmentError && failure.code === 'NEEDS_ACK') {
        if (save({ ...request, stage: 'negative', acknowledge_negative: false })) {
          setError('This adjustment would make stock negative. Review and explicitly confirm if intended.');
        }
      } else if (failure instanceof AdjustmentError && failure.status < 500 && failure.code !== 'IDEMPOTENCY_CONFLICT') {
        if (save({ ...request, stage: 'editing', acknowledge_negative: false })) setError(failure.message);
      } else {
        setError('The outcome is unknown. Retry this exact adjustment; do not make a new one until it is resolved.');
      }
    } finally {
      setPending(false);
    }
  }

  if (result) return <div className="rounded-xl bg-emerald-50 p-4 text-sm">
    Adjustment saved: <Link className="underline" to={`/transactions/${encodeURIComponent(result.id)}`}>{result.txn_no}</Link>.
    {error && <p role="alert">{error}</p>}
    {!error && <button type="button" className="ml-3 underline" onClick={() => {
      let requestId: string;
      try {
        requestId = newRequestId();
      } catch {
        setError('Secure request IDs are unavailable.');
        return;
      }
      if (save({
        product_id: product.id, quantity: '', unit: product.display_unit, direction: 'IN',
        reason: '', client_request_id: requestId, acknowledge_negative: false,
        stage: 'editing', direction_text: 'Increase',
      })) setResult(null);
    }}>Record another adjustment</button>}
  </div>;
  if (!draft) return <p role="alert" className="text-sm text-red-700">{error}</p>;

  function review() {
    if (!draft || !/^(?:\d{1,15}(?:\.\d{1,4})?|\.\d{1,4})$/.test(draft.quantity)
      || Number(draft.quantity) <= 0 || !draft.unit.trim() || !draft.reason.trim()) {
      setError('Enter a positive quantity, unit and reason before reviewing.');
      return;
    }
    const change = draft.direction_text.trim().toLowerCase();
    const direction = ['in', 'increase', 'add'].includes(change) ? 'IN'
      : ['out', 'decrease', 'remove'].includes(change) ? 'OUT' : null;
    if (!direction) {
      setError('Enter increase or decrease for the stock change.');
      return;
    }
    save({ ...draft, direction, unit: draft.unit.trim(), reason: draft.reason.trim(), stage: 'review' });
  }

  return <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
    <h2 className="font-semibold">Adjust stock</h2>
    <p className="text-sm text-slate-500">For physical count corrections, damage or other stock changes. Type or dictate into the fields.</p>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {draft.stage === 'editing' ? <>
      <label className="block text-sm">Quantity
        <input aria-label="Adjustment quantity" className="mt-1 w-full rounded border p-2" value={draft.quantity}
          onChange={(e) => save({ ...draft, quantity: e.target.value })} inputMode="decimal" />
      </label>
      <label className="block text-sm">Unit
        <input aria-label="Adjustment unit" className="mt-1 w-full rounded border p-2" value={draft.unit}
          onChange={(e) => save({ ...draft, unit: e.target.value })} />
      </label>
      <fieldset className="text-sm"><legend>Stock change</legend>
        <input aria-label="Stock change" className="my-1 w-full rounded border p-2" value={draft.direction_text}
          onChange={(e) => save({ ...draft, direction_text: e.target.value })} placeholder="Increase or decrease" />
        {(['IN', 'OUT'] as const).map((direction) => <label key={direction} className="mr-4">
          <input type="radio" name={`direction-${product.id}`}
            checked={draft.direction_text.toLowerCase() === (direction === 'IN' ? 'increase' : 'decrease')}
            onChange={() => save({ ...draft, direction, direction_text: direction === 'IN' ? 'Increase' : 'Decrease' })} /> {direction === 'IN' ? 'Increase' : 'Decrease'}
        </label>)}
      </fieldset>
      <label className="block text-sm">Reason
        <input aria-label="Adjustment reason" className="mt-1 w-full rounded border p-2" maxLength={200} value={draft.reason}
          onChange={(e) => save({ ...draft, reason: e.target.value })} />
      </label>
      <button type="button" className="rounded bg-teal-700 px-4 py-2 text-sm text-white" onClick={review}>Review adjustment</button>
    </> : <>
      <p className="text-sm"><strong>{product.firm_name}</strong> · {product.name}</p>
      <p className="text-sm">{draft.direction === 'IN' ? 'Increase' : 'Decrease'} by <strong>{draft.quantity} {draft.unit}</strong> · {draft.reason}</p>
      <p className="text-sm">Current stock: {product.qty_display}</p>
      {draft.stage === 'uncertain' && <p className="text-sm text-amber-700">A previous request may have been saved. Retry with the same request ID to check safely.</p>}
      {draft.stage === 'negative' && <p className="text-sm text-amber-700">Confirm only if negative stock is intended.</p>}
      <button type="button" disabled={pending} className="rounded bg-teal-700 px-4 py-2 text-sm text-white disabled:opacity-50"
        onClick={() => void submit(draft.stage === 'negative' || draft.acknowledge_negative)}>
        {pending ? 'Saving…' : draft.stage === 'negative' ? 'Confirm negative stock' : draft.stage === 'uncertain' ? 'Retry safely' : 'Confirm adjustment'}
      </button>
      {(draft.stage === 'review' || draft.stage === 'negative') && <button type="button" disabled={pending}
        className="ml-3 text-sm text-slate-700 underline" onClick={() => save({ ...draft, stage: 'editing', acknowledge_negative: false })}>Edit</button>}
    </>}
  </section>;
}
