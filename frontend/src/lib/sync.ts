/**
 * Sync: drain offline outbox when network is restored.
 * Uses the backend POST /utterances endpoint (idempotent via client_request_id).
 */
import { db, type PendingOp } from './db';
import { submitUtterance, type UtteranceRequest } from './api';

let _draining = false;

/** Enqueue an utterance request for offline replay. */
export async function enqueueUtterance(firmId: string, payload: UtteranceRequest) {
  await db.pendingOps.add({
    createdAt: Date.now(),
    firmId,
    clientRequestId: payload.client_request_id,
    payload,
    retries: 0,
  });
}

/** Drain all pending ops. Called on 'online' event or app focus. */
export async function drainOutbox(): Promise<void> {
  if (_draining || !navigator.onLine) return;
  _draining = true;
  try {
    const ops = await db.pendingOps.orderBy('createdAt').toArray();
    for (const op of ops) {
      if (!await _replayOp(op)) break;
    }
  } finally {
    _draining = false;
  }
}

async function _replayOp(op: PendingOp): Promise<boolean> {
  try {
    const result = await submitUtterance(op.firmId, op.payload);
    if (['FAILED', 'LLM_NOT_CONFIGURED', 'NOT_UNDERSTOOD'].includes(result.outcome)) {
      throw new Error('The saved request needs attention.');
    }
    if (op.id !== undefined) await db.pendingOps.delete(op.id);
    return true;
  } catch {
    if (op.id !== undefined) {
      await db.pendingOps.update(op.id, { retries: op.retries + 1 });
    }
    window.dispatchEvent(new Event('ledgerflow:sync-error'));
    return false;
  }
}

/** Register online/offline event listeners globally. */
export function initSync() {
  const drain = () => void drainOutbox();
  window.addEventListener('online', drain);
  window.addEventListener('focus', drain);
  // Initial drain on load
  if (navigator.onLine) void drainOutbox();
  return () => {
    window.removeEventListener('online', drain);
    window.removeEventListener('focus', drain);
  };
}
