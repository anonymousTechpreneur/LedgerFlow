/**
 * Sync: drain offline outbox when network is restored.
 * Uses the backend POST /utterances endpoint (idempotent via client_request_id).
 */
import { db, type PendingOp } from './db';
import { submitUtterance } from './api';

let _draining = false;

/** Enqueue an utterance request for offline replay. */
export async function enqueueUtterance(firmId: string, payload: object & { client_request_id: string }) {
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
      await _replayOp(op);
    }
  } finally {
    _draining = false;
  }
}

async function _replayOp(op: PendingOp): Promise<void> {
  try {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    await submitUtterance(op.firmId, op.payload as any);
    if (op.id !== undefined) await db.pendingOps.delete(op.id);
  } catch {
    // Increment retry; remove after 5 failures
    if (op.id !== undefined) {
      if (op.retries >= 4) {
        await db.pendingOps.delete(op.id);
      } else {
        await db.pendingOps.update(op.id, { retries: op.retries + 1 });
      }
    }
  }
}

/** Register online/offline event listeners globally. */
export function initSync() {
  window.addEventListener('online', () => void drainOutbox());
  window.addEventListener('focus', () => void drainOutbox());
  // Initial drain on load
  if (navigator.onLine) void drainOutbox();
}
