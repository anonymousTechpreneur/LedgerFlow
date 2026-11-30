// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getDashboard, runQuery } from '../lib/api';
import { AuthContext } from '../lib/auth';
import { ReportsPage } from './Reports';

vi.mock('../lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('../lib/api')>(),
  getDashboard: vi.fn(),
  runQuery: vi.fn(),
}));

function show() {
  vi.mocked(getDashboard).mockResolvedValue({
    firm_id: 'firm', firm_name: 'Shree Ganesh', date: '2026-01-03',
    sales_paise: 0, purchases_paise: 0, received_paise: 0, paid_paise: 0,
    receivable_paise: 0, payable_paise: 0, product_count: 0, low_stock_count: 0,
    recent_transactions: [],
  });
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <AuthContext.Provider value={{
      loggedIn: true, username: 'test', businessId: 'business', activeFirmId: 'firm',
      setAuth: vi.fn(), clearAuth: vi.fn(),
    }}><ReportsPage /></AuthContext.Provider>
  </QueryClientProvider>);
}

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('sales and purchase reports', () => {
  it('shows firm-scoped net totals with reversals and switches report types', async () => {
    vi.mocked(runQuery).mockResolvedValue({
      template: 'SALES_SUMMARY', total: 2, truncated: false, meta: {},
      rows: [
        { date: '2026-01-03', total_amount_paise: -5000, txn_count: 0, reversal_count: 1 },
        { date: '2026-01-02', total_amount_paise: 12000, txn_count: 1, reversal_count: 0 },
      ],
    });
    show();
    expect(await screen.findByText('₹70.00')).toBeTruthy();
    expect(screen.getByText('-₹50.00')).toBeTruthy();
    expect(runQuery).toHaveBeenCalledWith('firm', 'SALES_SUMMARY', {
      from_date: '2026-01-01', to_date: '2026-01-03',
    });
    fireEvent.click(screen.getByRole('button', { name: 'Purchases' }));
    await waitFor(() => expect(runQuery).toHaveBeenCalledWith('firm', 'PURCHASE_SUMMARY', {
      from_date: '2026-01-01', to_date: '2026-01-03',
    }));
  });

  it('does not present a partial range as a complete total', async () => {
    vi.mocked(runQuery).mockResolvedValue({
      template: 'SALES_SUMMARY', total: 1, truncated: true, meta: {},
      rows: [{ date: '2026-01-03', total_amount_paise: 10000, txn_count: 1, reversal_count: 0 }],
    });
    show();
    expect(await screen.findByText(/Only part of this date range/)).toBeTruthy();
    expect(screen.queryByText(/Net sales for the selected dates/)).toBeNull();
  });

  it('refuses amounts that have already lost integer precision', async () => {
    vi.mocked(runQuery).mockResolvedValue({
      template: 'SALES_SUMMARY', total: 1, truncated: false, meta: {},
      rows: [{ date: '2026-01-03', total_amount_paise: Number.MAX_SAFE_INTEGER + 1,
        txn_count: 1, reversal_count: 0 }],
    });
    show();
    expect(await screen.findByText(/cannot be displayed safely/)).toBeTruthy();
    expect(screen.queryByText(/Net sales for the selected dates/)).toBeNull();
  });
});
