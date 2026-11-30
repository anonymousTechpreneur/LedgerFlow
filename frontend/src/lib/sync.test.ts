// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { drainOutbox } from './sync';

const mocks = vi.hoisted(() => ({
  orderBy: vi.fn(),
  delete: vi.fn(),
  update: vi.fn(),
  submit: vi.fn(),
}));
vi.mock('./db', () => ({
  db: {
    pendingOps: {
      orderBy: mocks.orderBy,
      delete: mocks.delete,
      update: mocks.update,
    },
  },
}));
vi.mock('./api', () => ({ submitUtterance: mocks.submit }));

describe('offline outbox', () => {
  const pending = {
    id: 1,
    createdAt: 1,
    firmId: 'firm',
    clientRequestId: 'request-1',
    payload: { text: 'sale', client_request_id: 'request-1' },
    retries: 4,
  };

  beforeEach(() => {
    vi.clearAllMocks();
    mocks.orderBy.mockReturnValue({
      toArray: vi.fn().mockResolvedValue([pending, { ...pending, id: 2 }]),
    });
  });

  it('retains failed requests and stops before replaying later requests', async () => {
    mocks.submit.mockRejectedValue(new Error('network'));
    const notify = vi.fn();
    window.addEventListener('ledgerflow:sync-error', notify, { once: true });

    await drainOutbox();

    expect(mocks.delete).not.toHaveBeenCalled();
    expect(mocks.update).toHaveBeenCalledWith(1, { retries: 5 });
    expect(mocks.submit).toHaveBeenCalledTimes(1);
    expect(notify).toHaveBeenCalledOnce();
  });

  it('retains a request when the server reports an unsuccessful outcome', async () => {
    mocks.submit.mockResolvedValue({ outcome: 'FAILED' });

    await drainOutbox();

    expect(mocks.delete).not.toHaveBeenCalled();
    expect(mocks.update).toHaveBeenCalledWith(1, { retries: 5 });
    expect(mocks.submit).toHaveBeenCalledTimes(1);
  });
});
