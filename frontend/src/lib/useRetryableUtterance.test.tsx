// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { newRequestId, submitUtterance, UtteranceError, type UtteranceResult } from './api';
import { useRetryableUtterance } from './useRetryableUtterance';

vi.mock('./api', async (importOriginal) => ({
  ...await importOriginal<typeof import('./api')>(),
  submitUtterance: vi.fn(),
}));

const response: UtteranceResult = {
  run_id: 'run', trace_id: 'trace', outcome: 'SUCCESS', messages: [], active_session: null,
  clarification: null, answer: null, transaction: null, transcript: null, llm_used: false,
};

describe('retryable utterances', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.clearAllMocks();
  });
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('creates secure request IDs when randomUUID is unavailable', () => {
    const getRandomValues = crypto.getRandomValues.bind(crypto);
    vi.stubGlobal('crypto', { getRandomValues });
    expect(newRequestId()).toMatch(/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/);
    expect(newRequestId()).not.toBe(newRequestId());
  });

  it('restores an uncertain confirmation and retries the identical request', async () => {
    vi.mocked(submitUtterance).mockRejectedValueOnce(new Error('Network failed'))
      .mockResolvedValueOnce(response);
    const first = renderHook(() => useRetryableUtterance('firm', 'draft'));
    await act(async () => { await first.result.current.submit('confirm', 7); });
    const original = vi.mocked(submitUtterance).mock.calls[0][1];
    expect(first.result.current.pending?.request).toEqual(original);
    first.unmount();
    const restored = renderHook(() => useRetryableUtterance('firm', 'draft'));
    expect(restored.result.current.pending?.request).toEqual(original);
    await act(async () => { await restored.result.current.retry(); });
    expect(vi.mocked(submitUtterance).mock.calls[1][1]).toEqual(original);
    expect(restored.result.current.pending).toBeNull();
    expect(localStorage.length).toBe(0);
  });

  it('requires an explicit check when the server already received the request', async () => {
    vi.mocked(submitUtterance).mockRejectedValueOnce(new Error('Connection lost'))
      .mockRejectedValueOnce(new UtteranceError('Already received', 'REQUEST_ALREADY_RECEIVED'));
    const { result } = renderHook(() => useRetryableUtterance('firm', null));
    await act(async () => { await result.current.submit('new purchase'); });
    await act(async () => { await result.current.retry(); });
    expect(result.current.alreadyReceived).toBe(true);
    expect(result.current.error).toMatch(/Check drafts and history/);
    await act(async () => { await result.current.submit('new purchase'); });
    expect(submitUtterance).toHaveBeenCalledTimes(2);
    act(() => result.current.clearAfterChecking());
    expect(result.current.pending).toBeNull();
  });

  it('does not send if the request cannot be stored before transmission', async () => {
    const { result } = renderHook(() => useRetryableUtterance('firm', 'draft'));
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('full'); });
    await act(async () => { await result.current.submit('confirm', 7); });
    expect(submitUtterance).not.toHaveBeenCalled();
    expect(result.current.error).toMatch(/Cannot save/);
  });
});
