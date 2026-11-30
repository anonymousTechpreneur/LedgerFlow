/**
 * Dexie (IndexedDB) database for offline cache and sync outbox.
 */
import Dexie, { type Table } from 'dexie';
import type { UtteranceRequest } from './api';

export interface PendingOp {
  id?: number;              // auto-increment
  createdAt: number;        // Date.now()
  firmId: string;
  clientRequestId: string;
  payload: UtteranceRequest;
  retries: number;
}

export interface CachedSession {
  id: string;               // session UUID
  firmId: string;
  data: object;             // SessionView JSON
  updatedAt: number;
}

export interface CachedCatalogue {
  businessId: string;       // primary key
  products: object[];
  parties: object[];
  updatedAt: number;
}

class LedgerFlowDB extends Dexie {
  pendingOps!: Table<PendingOp, number>;
  cachedSessions!: Table<CachedSession, string>;
  cachedCatalogue!: Table<CachedCatalogue, string>;

  constructor() {
    super('LedgerFlowDB');
    this.version(1).stores({
      pendingOps: '++id, firmId, clientRequestId, createdAt',
      cachedSessions: 'id, firmId, updatedAt',
      cachedCatalogue: 'businessId',
    });
  }
}

export const db = new LedgerFlowDB();
