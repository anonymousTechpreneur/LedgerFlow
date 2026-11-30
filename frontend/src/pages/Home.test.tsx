// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthContext } from '../lib/auth';
import { useRetryableUtterance } from '../lib/useRetryableUtterance';
import { HomePage } from './Home';

vi.mock('../components/Dashboard', () => ({ Dashboard: () => null }));
vi.mock('../lib/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('../lib/api')>(),
  api: { GET: vi.fn().mockResolvedValue({ data: [] }) },
  listFirms: vi.fn().mockResolvedValue([]),
}));
vi.mock('../lib/useRetryableUtterance', () => ({ useRetryableUtterance: vi.fn() }));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  localStorage.clear();
});

describe('transaction shortcuts', () => {
  it.each([
    ['New sale', 'new sale'],
    ['New purchase', 'new purchase'],
    ['Payment received', 'payment received'],
    ['Payment made', 'payment made'],
  ])('starts %s through the normal retryable assistant', async (label, command) => {
    const submit = vi.fn().mockResolvedValue(null);
    vi.mocked(useRetryableUtterance).mockReturnValue({
      submit, retry: vi.fn(), clearAfterChecking: vi.fn(),
      pending: null, error: null, loading: false, alreadyReceived: false,
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AuthContext.Provider value={{
          loggedIn: true, username: 'test', businessId: 'business', activeFirmId: 'firm',
          setAuth: vi.fn(), clearAuth: vi.fn(),
        }}>
          <MemoryRouter><HomePage /></MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: label }));
    await waitFor(() => expect(submit).toHaveBeenCalledWith(command));
  });

  it('preserves unfinished text when a quick action completes', async () => {
    const submit = vi.fn().mockResolvedValue({
      run_id: 'run', trace_id: 'trace', outcome: 'DRAFT_UPDATED', messages: [],
      active_session: null, clarification: null, answer: null, transaction: null,
      transcript: null, llm_used: false,
    });
    vi.mocked(useRetryableUtterance).mockReturnValue({
      submit, retry: vi.fn(), clearAfterChecking: vi.fn(),
      pending: null, error: null, loading: false, alreadyReceived: false,
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AuthContext.Provider value={{
          loggedIn: true, username: 'test', businessId: 'business', activeFirmId: 'firm',
          setAuth: vi.fn(), clearAuth: vi.fn(),
        }}>
          <MemoryRouter><HomePage /></MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    const input = screen.getByLabelText('Type or dictate a business request') as HTMLInputElement;
    fireEvent.change(input, { target: { value: 'Ramesh 50 kilo' } });
    fireEvent.click(screen.getByRole('button', { name: 'New sale' }));
    await waitFor(() => expect(submit).toHaveBeenCalledWith('new sale'));
    expect(input.value).toBe('Ramesh 50 kilo');
  });
});
