// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { adjustStock, AdjustmentError, type ProductDetail, type TransactionDetail } from '../lib/api';
import { StockAdjustmentForm } from './StockAdjustmentForm';

vi.mock('../lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('../lib/api')>(),
  adjustStock: vi.fn(),
}));

const product: ProductDetail = {
  id: 'product', firm_name: 'Shree Ganesh', name: 'Rice', category: null,
  display_unit: 'kg', is_loose: true, is_active: true, qty_base: 2000, qty_display: '2 kg',
  reorder_level_display: '1 kg', movements: [], movements_truncated: false,
  prices: [], prices_truncated: false,
};
function transaction(txn_no: string): TransactionDetail {
  return {
    id: 'txn', txn_no, txn_date: '2026-01-01', kind: 'ADJUSTMENT', total_paise: 0,
    firm_id: 'firm', party_id: null, party_name: null, status: 'POSTED',
    reverses_txn_id: null, reversed_by_txn_id: null, note: 'Spoilage',
    confirmed_at: '2026-01-01T00:00:00Z', lines: [], payments: [],
  };
}

function show() {
  return render(<QueryClientProvider client={new QueryClient()}>
    <MemoryRouter><StockAdjustmentForm firmId="firm" product={product} /></MemoryRouter>
  </QueryClientProvider>);
}

function prepare() {
  fireEvent.change(screen.getByLabelText('Adjustment quantity'), { target: { value: '3' } });
  fireEvent.change(screen.getByLabelText('Adjustment reason'), { target: { value: 'Spoilage' } });
  fireEvent.click(screen.getByLabelText('Decrease'));
  fireEvent.click(screen.getByText('Review adjustment'));
  expect(screen.getByText(/Shree Ganesh/)).toBeTruthy();
}

describe('stock adjustment', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.clearAllMocks();
  });

  it('requires explicit negative-stock confirmation', async () => {
    vi.mocked(adjustStock).mockRejectedValueOnce(new AdjustmentError('Warning', 409, 'NEEDS_ACK'))
      .mockResolvedValueOnce(transaction('T-1'));
    show();
    prepare();
    fireEvent.click(screen.getByText('Confirm adjustment'));
    fireEvent.click(await screen.findByText('Confirm negative stock'));
    expect(await screen.findByText('T-1')).toBeTruthy();
    expect(vi.mocked(adjustStock).mock.calls[0][1].acknowledge_negative).toBe(false);
    expect(vi.mocked(adjustStock).mock.calls[1][1].acknowledge_negative).toBe(true);
    expect(vi.mocked(adjustStock).mock.calls[0][1].client_request_id)
      .toBe(vi.mocked(adjustStock).mock.calls[1][1].client_request_id);
    expect(localStorage.length).toBe(0);
  });

  it('locks an uncertain request across reload and retries the same payload', async () => {
    vi.mocked(adjustStock).mockRejectedValueOnce(new Error('Network failed'))
      .mockResolvedValueOnce(transaction('T-2'));
    const mounted = show();
    prepare();
    fireEvent.click(screen.getByText('Confirm adjustment'));
    await screen.findByText('Retry safely');
    const original = vi.mocked(adjustStock).mock.calls[0][1];
    mounted.unmount();
    show();
    expect(screen.queryByText('Edit')).toBeNull();
    fireEvent.click(screen.getByText('Retry safely'));
    await screen.findByText('T-2');
    expect(vi.mocked(adjustStock).mock.calls[1][1]).toEqual(original);
    await waitFor(() => expect(localStorage.length).toBe(0));
  });
});
