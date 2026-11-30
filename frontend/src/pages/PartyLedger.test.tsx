// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { PartyLedgerPage } from './PartyLedger';
import { AuthContext } from '../lib/auth';
import { updateParty } from '../lib/api';

vi.mock('../lib/api', () => ({
  formatINR: (value: number) => String(value),
  getParty: vi.fn().mockResolvedValue({
    id: 'party', name: 'Shubham', kind: 'CUSTOMER', locality: 'Pune', phone_last4: '1234',
  }),
  getPartyStatement: vi.fn().mockResolvedValue({
    firm_id: 'firm', party_id: 'party', party_name: 'Shubham',
    opening_paise: 0, closing_paise: 0, entries: [],
  }),
  updateParty: vi.fn().mockResolvedValue({}),
}));

describe('party ledger details', () => {
  it('updates locality without replacing a masked phone when phone is blank', async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AuthContext.Provider value={{
          loggedIn: true, username: 'test', businessId: 'business', activeFirmId: 'firm',
          setAuth: vi.fn(), clearAuth: vi.fn(),
        }}>
          <MemoryRouter initialEntries={['/balances/party']}>
            <Routes><Route path="/balances/:partyId" element={<PartyLedgerPage />} /></Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    fireEvent.change(screen.getByLabelText('Locality'), { target: { value: 'Mumbai' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save details' }));
    await waitFor(() => expect(updateParty).toHaveBeenCalledWith('party', {
      name: 'Shubham', kind: 'CUSTOMER', locality: 'Mumbai',
    }));
    expect(await screen.findByText('Party details saved.')).toBeTruthy();
  });
});
