// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthContext } from './auth';
import { usePersistentText } from './usePersistentText';

function authWrapper(username: string) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <AuthContext.Provider value={{
      loggedIn: true, username, businessId: 'business', activeFirmId: 'firm',
      setAuth: vi.fn(), clearAuth: vi.fn(),
    }}>{children}</AuthContext.Provider>;
  };
}

describe('saved dictated text', () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('restores text after navigation and keeps firms and accounts separate', () => {
    const first = renderHook(({ firm }) => usePersistentText(firm, 'assistant'), {
      initialProps: { firm: 'firm-a' }, wrapper: authWrapper('owner'),
    });
    act(() => first.result.current.setText('Ramesh 50 kilo'));
    first.rerender({ firm: 'firm-b' });
    expect(first.result.current.text).toBe('');
    act(() => first.result.current.setText('Other firm'));
    first.rerender({ firm: 'firm-a' });
    expect(first.result.current.text).toBe('Ramesh 50 kilo');
    first.unmount();
    const restored = renderHook(() => usePersistentText('firm-a', 'assistant'), {
      wrapper: authWrapper('owner'),
    });
    expect(restored.result.current.text).toBe('Ramesh 50 kilo');
    const otherUser = renderHook(() => usePersistentText('firm-a', 'assistant'), {
      wrapper: authWrapper('other'),
    });
    expect(otherUser.result.current.text).toBe('');
  });

  it('only clears the submitted text and preserves newer device edits', () => {
    const { result } = renderHook(() => usePersistentText('firm', 'assistant'), {
      wrapper: authWrapper('owner'),
    });
    act(() => result.current.setText('unfinished request'));
    act(() => result.current.clearIfMatches('new sale'));
    expect(result.current.text).toBe('unfinished request');
    localStorage.setItem('ledgerflow:text:business:owner:firm:assistant', 'newer request');
    act(() => result.current.clearIfMatches('unfinished request'));
    expect(result.current.text).toBe('newer request');
    act(() => result.current.clearIfMatches('newer request'));
    expect(result.current.text).toBe('');
    expect(localStorage.length).toBe(0);
  });

  it('keeps unsaved text visible and reports browser storage failures', () => {
    const { result } = renderHook(() => usePersistentText('firm', 'assistant'), {
      wrapper: authWrapper('owner'),
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('full'); });
    act(() => result.current.setText('unsaved request'));
    expect(result.current.text).toBe('unsaved request');
    expect(result.current.error).toMatch(/could not be saved/i);
    act(() => result.current.clearIfMatches('unsaved request'));
    expect(result.current.text).toBe('unsaved request');
  });
});
