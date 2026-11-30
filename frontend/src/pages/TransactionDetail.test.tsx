// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { TransactionDetailPage } from './TransactionDetail';
import { getTransaction, reverseTransaction } from '../lib/api';
import { AuthContext } from '../lib/auth';

vi.mock('../lib/api', () => ({
  getTransaction: vi.fn(),
  reverseTransaction: vi.fn(),
  formatINR: (amount: number) => `₹${amount / 100}`,
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function renderTransactionDetail() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AuthContext.Provider value={{
        loggedIn: true, username: 'test', businessId: 'business', activeFirmId: 'firm',
        setAuth: vi.fn(), clearAuth: vi.fn(),
      }}>
        <MemoryRouter initialEntries={['/transactions/txn']}>
          <Routes><Route path="/transactions/:transactionId" element={<TransactionDetailPage />} /></Routes>
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe('transaction reversal', () => {
  it('requires a reason and explicit confirmation, then exposes the reversal history', async () => {
    const txn = {
      id: 'txn', txn_no: 'T-1', txn_date: '2026-01-03', kind: 'SALE',
      total_paise: 12000, firm_id: 'firm', party_id: 'party', party_name: 'Ravi',
      status: 'POSTED', reverses_txn_id: null, reversed_by_txn_id: null, note: null,
      confirmed_at: '2026-01-03T00:00:00Z', lines: [], payments: [],
    };
    vi.mocked(getTransaction).mockResolvedValueOnce(txn).mockResolvedValue({
      ...txn, status: 'REVERSED', reversed_by_txn_id: 'reversal',
    });
    vi.mocked(reverseTransaction).mockResolvedValue({
      ...txn, id: 'reversal', kind: 'REVERSAL', reverses_txn_id: 'txn',
    });
    renderTransactionDetail();
    fireEvent.click(await screen.findByRole('button', { name: 'Reverse transaction' }));
    expect(reverseTransaction).not.toHaveBeenCalled();
    expect((screen.getByRole('button', { name: 'Confirm reversal' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Reason for reversal'), { target: { value: 'Wrong amount' } });
    fireEvent.click(screen.getByRole('button', { name: 'Confirm reversal' }));
    await waitFor(() => expect(reverseTransaction).toHaveBeenCalledWith('txn', 'Wrong amount'));
    expect(await screen.findByRole('link', { name: 'Reversal transaction' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Reverse transaction' })).toBeNull();
  });

  it.each([
    { kind: 'SALE', heading: 'Items sold' },
    { kind: 'PURCHASE', heading: 'Items purchased' },
  ])('shows real $kind line item, party and payment details', async ({ kind, heading }) => {
    vi.mocked(getTransaction).mockResolvedValue({
      id: 'txn', txn_no: 'T-2', txn_date: '2026-01-03', kind,
      total_paise: 12500, firm_id: 'firm', party_id: 'party-1', party_name: 'Supplier One',
      status: 'POSTED', reverses_txn_id: null, reversed_by_txn_id: null, note: 'Order note',
      confirmed_at: '2026-01-03T00:00:00Z',
      lines: [{
        line_no: 1, product_id: 'product-1', product_name: 'Rice', entered_qty: '2',
        entered_unit: 'kg', qty_base: 2000, qty_display: '2 kg', rate_paise: 6250, rate_unit: 'kg',
        amount_paise: 12500,
      }],
      payments: [{ mode: 'CASH', amount_paise: 5000 }, { mode: 'UDHAAR', amount_paise: null }],
    });

    renderTransactionDetail();

    expect(await screen.findByRole('heading', { name: heading })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Supplier One' }).getAttribute('href')).toBe('/balances/party-1');
    expect(screen.getByRole('link', { name: 'Supplier One' }).parentElement?.textContent)
      .toContain(kind === 'SALE' ? 'Sold to' : 'Purchased from');
    expect(screen.getByRole('link', { name: 'Rice' }).getAttribute('href')).toBe('/inventory/product-1');
    expect(screen.getByText('Quantity: 2 kg')).toBeTruthy();
    expect(screen.getByText('Stock quantity: 2 kg')).toBeTruthy();
    expect(screen.getByText('Rate: ₹62.5 / kg')).toBeTruthy();
    expect(screen.getByLabelText('Line 1 amount').textContent).toBe('₹125');
    expect(screen.getByText('Recorded payments')).toBeTruthy();
    expect(screen.getByText('CASH')).toBeTruthy();
    expect(screen.getByText('UDHAAR')).toBeTruthy();
    expect(screen.getByText('Amount not recorded')).toBeTruthy();
    expect(screen.getByText('Order note')).toBeTruthy();
  });
});
