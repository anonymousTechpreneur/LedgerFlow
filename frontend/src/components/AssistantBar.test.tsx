// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AssistantBar } from './AssistantBar';
import { submitUtterance } from '../lib/api';
import { AuthContext } from '../lib/auth';

vi.mock('../lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('../lib/api')>(),
  submitUtterance: vi.fn(),
  answerClarification: vi.fn(),
  newRequestId: () => 'request-123',
}));

afterEach(cleanup);

describe('application-wide assistant', () => {
  it('lets a dictated command navigate from another screen after explicit send', async () => {
    vi.mocked(submitUtterance).mockResolvedValue({
      run_id: 'run', trace_id: 'trace', outcome: 'NAVIGATED', messages: [],
      active_session: null, clarification: null, answer: null, transaction: null,
      transcript: null, llm_used: false,
      navigation: { destination: 'HISTORY', firm_id: null, party_id: null },
    });
    const client = new QueryClient();
    render(
      <QueryClientProvider client={client}>
        <AuthContext.Provider value={{
          loggedIn: true, username: 'test', businessId: 'business', activeFirmId: 'firm',
          setAuth: vi.fn(), clearAuth: vi.fn(),
        }}>
          <MemoryRouter initialEntries={['/inventory']}>
            <AssistantBar />
            <Routes>
              <Route path="/inventory" element={<p>Inventory screen</p>} />
              <Route path="/history" element={<p>History screen</p>} />
            </Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    fireEvent.change(screen.getByLabelText('Type or dictate a business request'), {
      target: { value: 'history' },
    });
    expect(submitUtterance).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(screen.getByText('History screen')).toBeTruthy());
    expect(submitUtterance).toHaveBeenCalledOnce();
  });

  it('opens a resolved product detail from a dictated command', async () => {
    vi.mocked(submitUtterance).mockResolvedValue({
      run_id: 'run', trace_id: 'trace', outcome: 'NAVIGATED', messages: [],
      active_session: null, clarification: null, answer: null, transaction: null,
      transcript: null, llm_used: true,
      navigation: { destination: 'INVENTORY', firm_id: null, party_id: null, product_id: 'rice' },
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AuthContext.Provider value={{
          loggedIn: true, username: 'test', businessId: 'business', activeFirmId: 'firm',
          setAuth: vi.fn(), clearAuth: vi.fn(),
        }}>
          <MemoryRouter initialEntries={['/history']}>
            <AssistantBar />
            <Routes><Route path="/inventory/:productId" element={<p>Rice details</p>} /></Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    fireEvent.change(screen.getByLabelText('Type or dictate a business request'), {
      target: { value: 'New Rice kholo' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('Rice details')).toBeTruthy();
  });

  it('switches to a newly created firm after confirmed navigation', async () => {
    vi.mocked(submitUtterance).mockResolvedValue({
      run_id: 'run', trace_id: 'trace', outcome: 'NAVIGATED', messages: [],
      active_session: null, clarification: null, answer: null, transaction: null,
      transcript: null, llm_used: false,
      navigation: { destination: 'HOME', firm_id: 'new-firm', party_id: null },
    });
    const setAuth = vi.fn();
    const client = new QueryClient();
    client.setQueryData(['firms'], [{ id: 'old-firm', name: 'Old' }]);
    render(
      <QueryClientProvider client={client}>
        <AuthContext.Provider value={{
          loggedIn: true, username: 'test', businessId: 'business', activeFirmId: 'old-firm',
          setAuth, clearAuth: vi.fn(),
        }}>
          <MemoryRouter initialEntries={['/settings']}>
            <AssistantBar />
            <Routes><Route path="/" element={<p>Home screen</p>} /></Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    fireEvent.change(screen.getByLabelText('Type or dictate a business request'), {
      target: { value: 'add firm' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('Home screen')).toBeTruthy();
    expect(setAuth).toHaveBeenCalledWith({ activeFirmId: 'new-firm' });
    expect(client.getQueryState(['firms'])?.isInvalidated).toBe(true);
  });

  it('shows the exact total returned for a spoken report question', async () => {
    vi.mocked(submitUtterance).mockResolvedValue({
      run_id: 'run', trace_id: 'trace', outcome: 'QUERY_ANSWERED', messages: [],
      active_session: null, clarification: null, transaction: null, transcript: null, llm_used: false,
      answer: { template: 'SALES_SUMMARY', truncated: false, rows: [],
        meta: { from_date: '2026-01-01', to_date: '2026-01-31', net_total_paise: '410000' } },
    });
    render(<QueryClientProvider client={new QueryClient()}>
      <AuthContext.Provider value={{
        loggedIn: true, username: 'test', businessId: 'business', activeFirmId: 'firm',
        setAuth: vi.fn(), clearAuth: vi.fn(),
      }}><MemoryRouter><AssistantBar /></MemoryRouter></AuthContext.Provider>
    </QueryClientProvider>);
    fireEvent.change(screen.getByLabelText('Type or dictate a business request'), {
      target: { value: 'pichhle mahine ki total sales batao' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('Net sales from 2026-01-01 to 2026-01-31: ₹4,100.00.')).toBeTruthy();
  });
});
