// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { ProductDetailPage } from './ProductDetail';
import { getProductDetail } from '../lib/api';
import { AuthContext } from '../lib/auth';

vi.mock('../lib/api', () => ({
  getProductDetail: vi.fn(),
  newRequestId: () => 'request-123',
  formatINR: (amount: number) => `₹${amount / 100}`,
}));

describe('product detail', () => {
  it('shows firm-scoped movements and labels a reversed historical price', async () => {
    vi.mocked(getProductDetail).mockResolvedValue({
      id: 'rice', firm_name: 'Firm', name: 'Rice', category: null, display_unit: 'kg', is_loose: true,
      is_active: true, qty_base: 2000, qty_display: '2 kg', reorder_level_display: '1 kg',
      movements_truncated: false, prices_truncated: false,
      reference_purchase_paise: 4000, reference_sale_paise: 5000,
      reference_price_unit: 'kg', reference_price_source: 'DEMO',
      movements: [{
        id: 'movement', transaction_id: 'sale', txn_no: 'T-1', reason: 'SALE',
        qty_base_signed: -2000, qty_display: '-2 kg', created_at: '2026-01-03T00:00:00Z',
      }],
      prices: [{
        transaction_id: 'sale', txn_no: 'T-1', kind: 'SALE', status: 'REVERSED',
        party_name: 'Ravi', entered_qty: '2', entered_unit: 'kg', rate_paise: 6000,
        rate_unit: 'kg', confirmed_at: '2026-01-03T00:00:00Z',
      }],
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AuthContext.Provider value={{
          loggedIn: true, username: 'test', businessId: 'business', activeFirmId: 'firm',
          setAuth: vi.fn(), clearAuth: vi.fn(),
        }}>
          <MemoryRouter initialEntries={['/inventory/rice']}>
            <Routes><Route path="/inventory/:productId" element={<ProductDetailPage />} /></Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    expect(await screen.findByText('2 kg')).toBeTruthy();
    expect(screen.getByText('-2 kg')).toBeTruthy();
    expect(screen.getByText(/REVERSED/)).toBeTruthy();
    expect(screen.getByText('₹60 / kg')).toBeTruthy();
    expect(screen.getByText('Demo reference prices')).toBeTruthy();
    expect(screen.getByText('Buy: ₹40 / kg')).toBeTruthy();
    expect(screen.getByText('Sell: ₹50 / kg')).toBeTruthy();
    expect(screen.getByText(/not recorded transactions or market prices/)).toBeTruthy();
    expect(getProductDetail).toHaveBeenCalledWith('firm', 'rice');
  });
});
