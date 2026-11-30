// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthContext } from '../lib/auth';
import { listFirms, login, setupOwner } from '../lib/api';
import { LoginPage } from './Login';

vi.mock('../lib/api', () => ({
  listFirms: vi.fn(),
  login: vi.fn(),
  setupOwner: vi.fn(),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function renderLogin(setAuth = vi.fn()) {
  render(
    <AuthContext.Provider value={{
      loggedIn: false, username: null, businessId: null, activeFirmId: null,
      setAuth, clearAuth: vi.fn(),
    }}>
      <MemoryRouter initialEntries={['/login']}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/settings" element={<p>Set up a firm</p>} />
        </Routes>
      </MemoryRouter>
    </AuthContext.Provider>,
  );
  return setAuth;
}

describe('first-time setup', () => {
  it('creates an owner and moves to firm setup', async () => {
    vi.mocked(setupOwner).mockResolvedValue({
      user: { username: 'owner' }, business: { id: 'business' },
    });
    const setAuth = renderLogin();
    fireEvent.click(screen.getByRole('button', { name: 'First-time setup' }));
    fireEvent.change(screen.getByLabelText('Business name'), { target: { value: 'Test Business' } });
    fireEvent.change(screen.getByPlaceholderText('demo'), { target: { value: 'owner' } });
    fireEvent.change(screen.getByPlaceholderText('••••••••'), { target: { value: 'test-password' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create owner' }));
    expect(await screen.findByText('Set up a firm')).toBeTruthy();
    expect(setupOwner).toHaveBeenCalledWith('Test Business', 'owner', 'test-password');
    expect(setAuth).toHaveBeenCalledWith({
      loggedIn: true, username: 'owner', businessId: 'business', activeFirmId: null,
    });
  });

  it('shows firm-loading failures instead of treating them as no firms', async () => {
    vi.mocked(login).mockResolvedValue({ user: { username: 'owner' }, business: { id: 'business' } });
    vi.mocked(listFirms).mockRejectedValue(new Error('Failed to load firms'));
    const setAuth = renderLogin();
    fireEvent.change(screen.getByPlaceholderText('demo'), { target: { value: 'owner' } });
    fireEvent.change(screen.getByPlaceholderText('••••••••'), { target: { value: 'test-password' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    await waitFor(() => expect(screen.getByText('Failed to load firms')).toBeTruthy());
    expect(setAuth).not.toHaveBeenCalled();
  });
});
