/**
 * Auth state store using React context + localStorage.
 * Session cookie is httpOnly (managed by backend), so we just track whether
 * the user is logged in and their business/firm IDs locally.
 */
import { createContext, useContext } from 'react';

export interface AuthState {
  loggedIn: boolean;
  username: string | null;
  businessId: string | null;
  activeFirmId: string | null;
}

export interface AuthContextValue extends AuthState {
  setAuth: (state: Partial<AuthState>) => void;
  clearAuth: () => void;
}

const DEFAULT: AuthState = {
  loggedIn: false,
  username: null,
  businessId: null,
  activeFirmId: null,
};

export const AuthContext = createContext<AuthContextValue>({
  ...DEFAULT,
  setAuth: () => undefined,
  clearAuth: () => undefined,
});

export function useAuth() {
  return useContext(AuthContext);
}

const KEY = 'lf_auth';

export function loadAuthFromStorage(): AuthState {
  try {
    const raw = localStorage.getItem(KEY);
    if (raw) return { ...DEFAULT, ...JSON.parse(raw) };
  } catch {
    /* ignore */
  }
  return DEFAULT;
}

export function saveAuthToStorage(state: AuthState) {
  localStorage.setItem(KEY, JSON.stringify(state));
}

export function clearAuthStorage() {
  localStorage.removeItem(KEY);
}
