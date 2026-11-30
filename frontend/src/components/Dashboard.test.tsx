// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { Dashboard } from './Dashboard';
import { getDashboard, listFirms } from '../lib/api';
import { AuthContext } from '../lib/auth';

vi.mock('../lib/api', () => ({
  getDashboard: vi.fn(),
  listFirms: vi.fn(),
  formatINR: (value: number) => `₹${value / 100}`,
}));

describe('business overview', () => {
  it('shows firm-scoped figures and requests the selected date', async () => {
    vi.mocked(listFirms).mockResolvedValue([
      { id: 'one', name: 'First firm', short_code: 'ONE', is_active: true },
      { id: 'two', name: 'Second firm', short_code: 'TWO', is_active: true },
    ]);
    vi.mocked(getDashboard).mockResolvedValue({
      firm_id: 'one', firm_name: 'First firm', date: '2026-01-03',
      sales_paise: 12000, purchases_paise: 5000, received_paise: 7000, paid_paise: 3000,
      receivable_paise: 7000, payable_paise: 2000, product_count: 2, low_stock_count: 1,
      recent_transactions: [{
        id: 'sale', txn_no: 'ONE-1', kind: 'SALE', status: 'POSTED',
        party_name: 'Ravi', total_paise: 12000,
      }],
    });
    const setAuth = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AuthContext.Provider value={{
          loggedIn: true, username: 'test', businessId: 'business', activeFirmId: 'one',
          setAuth, clearAuth: vi.fn(),
        }}>
          <MemoryRouter><Dashboard /></MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    await screen.findByText('Ravi');
    expect(screen.getAllByText('₹120')).toHaveLength(2);
    expect(screen.getByText('1 at or below reorder level')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Active firm'), { target: { value: 'two' } });
    expect(setAuth).toHaveBeenCalledWith({ activeFirmId: 'two' });
    fireEvent.change(screen.getByLabelText('Activity date'), { target: { value: '2026-01-02' } });
    await waitFor(() => expect(getDashboard).toHaveBeenCalledWith('one', '2026-01-02'));
  });
});
